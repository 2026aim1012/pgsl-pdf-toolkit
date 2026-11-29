"""Stress test, round 3: regression tests for what round 3 found and fixed.

Each test names the finding it covers (R3-xx); see docs/STRESS_TEST_ROUND3.md.
The wheel-scrolling fix (R3-01) has its own file: tests/unit/test_toolkit_wheel.py.

Run with:  uv run pytest tests/stress/test_stress_round3.py -v
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pdf_factory as F
import pytest
from PySide6.QtCore import QLockFile

from pdf_toolkit.core import operations as ops
from pdf_toolkit.gui import session as session_module
from pdf_toolkit.gui.session import LOCK_NAME, Session, remove_stale_temp_folders


def wait(qapp, session, seconds: float = 60) -> None:
    """Let the background task finish (its signals arrive via the event loop)."""
    end = time.monotonic() + seconds
    while session.busy:
        qapp.processEvents()
        if time.monotonic() > end:
            raise TimeoutError("task did not finish")
        time.sleep(0.005)
    for _ in range(3):
        qapp.processEvents()


# ── R3-02  undo copies could fill the disk (round 2: N-05) ────────────────


def edited_and_saved(qapp, tmp_path, edits: int) -> Session:
    """A session with `edits` undo steps, saved, so every step can go."""
    session = Session()
    assert session.open(F.plain(tmp_path, 3))
    for _ in range(edits):
        assert session.apply(ops.rotate_pages, angle=90)
        wait(qapp, session)
    assert session.save()
    return session


def test_low_disk_space_removes_the_oldest_undo_steps_first(
    qapp, tmp_path, monkeypatch
):
    session = edited_and_saved(qapp, tmp_path, edits=3)
    messages: list[str] = []
    session.statusMessage.connect(messages.append)
    try:
        undo = list(session.undo_stack)  # oldest first
        assert len(undo) == 3
        sizes = {p: p.stat().st_size for p in undo}
        needed = 2 * session.current.stat().st_size
        short = sizes[undo[0]] + sizes[undo[1]]  # freeing the 2 oldest is enough

        def fake_free(_path):
            freed = sum(size for p, size in sizes.items() if not p.exists())
            return session_module.FREE_SPACE_RESERVE + needed - short + freed

        monkeypatch.setattr(session_module, "free_space", fake_free)
        assert session.apply(ops.rotate_pages, angle=90)
        wait(qapp, session)

        assert not undo[0].exists()
        assert not undo[1].exists()
        assert undo[2].exists()  # only as many as needed
        assert session.undo_stack[0] == undo[2]
        assert "Low on disk space: the 2 oldest undo steps were removed." in messages
    finally:
        session.cleanup()


def test_too_little_disk_space_refuses_the_task_and_keeps_undo(
    qapp, tmp_path, monkeypatch
):
    from pdf_toolkit.gui.toolkit import friendly_error

    session = edited_and_saved(qapp, tmp_path, edits=2)
    errors: list[str] = []
    session.errorMessage.connect(errors.append)
    try:
        before = (session.current, list(session.undo_stack))
        # 10 MB free: deleting every undo step would not make enough room
        monkeypatch.setattr(session_module, "free_space", lambda _p: 10 * 2**20)

        assert not session.apply(ops.rotate_pages, angle=90)

        assert not session.busy  # nothing started
        assert (session.current, session.undo_stack) == before
        assert all(p.exists() for p in session.undo_stack)  # undo kept
        assert errors and errors[-1].startswith("No space left for this task")
        assert friendly_error(errors[-1])[0] == "Not enough disk space"
    finally:
        session.cleanup()


def test_enough_disk_space_changes_nothing(qapp, tmp_path):
    session = edited_and_saved(qapp, tmp_path, edits=2)
    messages: list[str] = []
    session.statusMessage.connect(messages.append)
    try:
        undo = list(session.undo_stack)
        assert session.apply(ops.rotate_pages, angle=90)
        wait(qapp, session)
        assert all(p.exists() for p in undo)
        assert not any("disk space" in m for m in messages)
    finally:
        session.cleanup()


# ── R3-03  a crash left copies of the open documents in the temp folder ───
#           (round 2: N-07)


def leave_stale_lock(folder: Path) -> None:
    """Lock `folder` from a program that then dies, as a crashed app would."""
    code = (
        "import os, sys\n"
        "from PySide6.QtCore import QLockFile\n"
        "lock = QLockFile(sys.argv[1])\n"
        "lock.setStaleLockTime(0)\n"
        "assert lock.tryLock(0)\n"
        "os._exit(0)  # no clean-up: the lock file stays\n"
    )
    subprocess.run(
        [sys.executable, "-c", code, str(folder / LOCK_NAME)], check=True, timeout=60
    )
    assert (folder / LOCK_NAME).is_file()


def test_a_killed_app_leaves_its_copies_and_the_next_start_removes_them(tmp_path):
    """A real Session in another process opens a PDF and is killed."""
    temp_root = tmp_path / "temp"
    temp_root.mkdir()
    pdf = F.plain(tmp_path, 4, "private.pdf")
    code = (
        "import sys, time\n"
        "from pathlib import Path\n"
        "from pdf_toolkit.gui.session import Session\n"
        "s = Session()\n"
        "assert s.open(Path(sys.argv[1]))\n"
        "print(s.temp_path, flush=True)\n"
        "time.sleep(120)\n"
    )
    env = {**os.environ, "TMPDIR": str(temp_root), "TEMP": str(temp_root)}
    env["TMP"] = str(temp_root)
    child = subprocess.Popen(
        [sys.executable, "-c", code, str(pdf)],
        stdout=subprocess.PIPE,
        env=env,
        text=True,
    )
    try:
        folder = Path(child.stdout.readline().strip())
        assert folder.parent == temp_root
        # While it runs, its folder is in use and must be kept
        assert remove_stale_temp_folders(temp_root) == []
        assert any(p.suffix == ".pdf" for p in folder.iterdir())
    finally:
        child.kill()  # like a crash: no clean-up at all
        child.wait(timeout=30)
        child.stdout.close()

    assert folder.is_dir()  # the copy of private.pdf is still there...
    assert remove_stale_temp_folders(temp_root) == [folder]
    assert not folder.exists()  # ...until the next start


def test_folders_in_use_or_not_ours_are_kept(qapp, tmp_path):
    in_use = tmp_path / "pgsl_in_use"
    in_use.mkdir()
    held = QLockFile(str(in_use / LOCK_NAME))
    held.setStaleLockTime(0)
    assert held.tryLock(0)

    older_version = tmp_path / "pgsl_older_version"  # no lock file at all
    older_version.mkdir()
    (older_version / "temp_001.pdf").write_bytes(b"%PDF-1.4")

    not_ours = tmp_path / "other_app_folder"
    not_ours.mkdir()
    leave_stale_lock(not_ours)

    crashed = tmp_path / "pgsl_crashed"
    crashed.mkdir()
    (crashed / "temp_001.pdf").write_bytes(b"%PDF-1.4")
    leave_stale_lock(crashed)

    if sys.platform != "win32":  # a link named like ours is never followed
        target = tmp_path / "target"
        target.mkdir()
        leave_stale_lock(target)
        (tmp_path / "pgsl_link").symlink_to(target, target_is_directory=True)

    try:
        assert remove_stale_temp_folders(tmp_path) == [crashed]
        assert in_use.is_dir()
        assert older_version.is_dir()
        assert not_ours.is_dir()
        if sys.platform != "win32":
            assert (tmp_path / "target" / LOCK_NAME).is_file()
    finally:
        held.unlock()


def test_a_session_marks_its_folder_and_removes_it_when_closed(qapp):
    session = Session()
    folder = session.temp_path
    assert (folder / LOCK_NAME).is_file()
    assert folder not in remove_stale_temp_folders(folder.parent)  # in use
    session.cleanup()
    assert not folder.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_an_unreadable_temp_folder_is_skipped(tmp_path):
    root = tmp_path / "locked_root"
    root.mkdir()
    root.chmod(0o000)
    try:
        assert remove_stale_temp_folders(root) == []
    finally:
        root.chmod(0o700)
