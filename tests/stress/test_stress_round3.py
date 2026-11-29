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
import pikepdf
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


# ── R3-07  PDF -> Images left half a set of pictures when cancelled ───────


class CancelAtPage:
    """A reporter that cancels when the tool reaches page `page` (1-based)."""

    def __init__(self, page: int) -> None:
        self.page = page

    def __call__(self, done: int, total: int, msg: str = "") -> None:
        if done + 1 >= self.page:
            from pdf_toolkit.gui.session import Cancelled

            raise Cancelled("Operation cancelled by user")

    def check_cancelled(self) -> None:
        pass


def pictures_folder(tmp_path: Path) -> Path:
    """A folder that already holds a picture with the name the export wants
    first, and another file: both must survive."""
    out = tmp_path / "pictures"
    out.mkdir()
    (out / "doc_page001.png").write_bytes(b"an older picture")
    (out / "notes.txt").write_text("keep me")
    return out


def test_pdf_to_images_takes_back_its_pictures_when_cancelled(tmp_path):
    from pdf_toolkit.core import converter
    from pdf_toolkit.gui.session import Cancelled

    pdf = F.plain(tmp_path, 6, "doc.pdf")
    out = pictures_folder(tmp_path)

    with pytest.raises(Cancelled):
        converter.pdf_to_images(CancelAtPage(4), pdf, out, dpi=30)

    assert sorted(p.name for p in out.iterdir()) == ["doc_page001.png", "notes.txt"]
    assert (out / "doc_page001.png").read_bytes() == b"an older picture"


def test_pdf_to_images_takes_back_its_pictures_when_the_disk_is_full(
    tmp_path, monkeypatch
):
    from PIL import Image

    from pdf_toolkit.core import converter

    pdf = F.plain(tmp_path, 6, "doc.pdf")
    out = pictures_folder(tmp_path)
    real_save = Image.Image.save
    saved = []

    def save_until_full(self, path, *args, **kwargs):
        if len(saved) == 3:  # the 4th picture: half written, then the disk is full
            Path(path).write_bytes(b"half a picture")
            raise OSError(28, "No space left on device")
        saved.append(path)
        return real_save(self, path, *args, **kwargs)

    monkeypatch.setattr(Image.Image, "save", save_until_full)
    with pytest.raises(OSError, match="No space left"):
        converter.pdf_to_images(lambda *a: None, pdf, out, dpi=30)

    assert sorted(p.name for p in out.iterdir()) == ["doc_page001.png", "notes.txt"]


def test_cancel_in_the_app_leaves_no_pictures(qapp, tmp_path):
    """Through the Session and its thread, as the Cancel button does it."""
    session = Session()
    started = []
    session.progress.connect(lambda done, total: started.append(done))
    out = tmp_path / "pictures"
    pdf = F.plain(tmp_path, 120, "long.pdf")
    try:
        assert session.run(ops.pdf_to_images, None, "", pdf, out, 100)
        end = time.monotonic() + 30
        while not any(d > 1 for d in started) and time.monotonic() < end:
            qapp.processEvents()
            time.sleep(0.002)
        session.cancel()
        wait(qapp, session)
        assert not session.busy
        assert list(out.glob("*.png")) == []
    finally:
        session.cleanup()


# ── round-3 stress: memory, repeated use, the window under load ───────────


def test_repeated_edits_and_undo_do_not_keep_growing_memory(qapp, tmp_path):
    """60 edit + undo rounds on a 60-page PDF: memory must settle, not keep
    growing (a leak would show here: each round copies the PDF twice).

    Single readings are not enough: the memory allocator sometimes keeps a
    large freed block (about 56 MB, the size of the watermark picture) for a
    while, so a reading jumps up and later comes back down (measured: 82 MB,
    then 138 MB, then 82 MB again, over 120 rounds). A leak instead raises
    the floor, so the lowest readings early and late are compared."""
    import gc

    import psutil

    process = psutil.Process()
    session = Session()
    assert session.open(F.plain(tmp_path, 60))

    def rounds(count: int) -> None:
        for _ in range(count):
            assert session.apply(ops.rotate_pages, angle=90)
            wait(qapp, session)
            assert session.apply(ops.apply_watermark, text="DRAFT")
            wait(qapp, session)
            assert session.undo()
            assert session.undo()

    try:
        rounds(10)  # warm up: caches, fonts, Qt
        readings = []
        for _ in range(6):
            rounds(10)
            gc.collect()
            readings.append(process.memory_info().rss)
        early, late = min(readings[:3]), min(readings[3:])
        shown = [round(r / 2**20) for r in readings]
        assert late - early < 30 * 2**20, (
            f"memory floor rose: MB after each 10 rounds {shown}"
        )
        # still a good document after all that, and it saves
        out = tmp_path / "after.pdf"
        assert session.apply(ops.rotate_pages, angle=180)
        wait(qapp, session)
        assert session.save_as(out)
        with pikepdf.open(out) as pdf:
            assert len(pdf.pages) == 60
    finally:
        session.cleanup()


def test_the_window_stays_usable_under_rapid_use(qapp, tmp_path, monkeypatch):
    """Open and close documents, flip pages, switch tool groups and themes,
    resize; then scroll the Toolkit and turn pages while a long task runs.
    No error may escape, and the window must keep reacting."""
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtTest import QTest

    from pdf_toolkit.gui.main_window import MainWindow

    errors: list[BaseException] = []
    monkeypatch.setattr(sys, "excepthook", lambda _t, value, _tb: errors.append(value))
    window = MainWindow(session=Session())
    window.session.confirm_discard = None
    window.resize(1280, 720)
    window.show()
    QTest.qWaitForWindowExposed(window)
    session, toolkit = window.session, window.toolkit_panel
    docs = [F.plain(tmp_path, 40, f"doc{i}.pdf") for i in range(3)]
    docs.append(F.mixed(tmp_path))
    slowest = 0.0

    def pump() -> None:
        nonlocal slowest
        started = time.perf_counter()
        qapp.processEvents()
        slowest = max(slowest, time.perf_counter() - started)

    for round_number in range(4):
        for doc in docs:
            assert session.open(doc)
            for index in range(session.page_count * 2):
                session.set_page(index % session.page_count)
                pump()
        for category in [0, 3, 1, 4, 2] * 3:
            toolkit._show_category(category)
            pump()
        window.set_dark_mode(round_number % 2 == 0)
        window.resize(1000 + 60 * round_number, 640 + 20 * round_number)
        pump()
        session.close()
        pump()

    # A long task in the background; meanwhile the user scrolls the tools
    # and keeps turning pages
    assert session.open(F.plain(tmp_path, 300, "long.pdf"))
    toolkit._show_category(0)
    bar = toolkit.tools_scroll.verticalScrollBar()
    viewport = toolkit.tools_scroll.viewport()
    point = QPointF(viewport.mapTo(window, viewport.rect().center()))
    assert session.apply(ops.apply_watermark, text="DRAFT")
    turns = 0
    end = time.monotonic() + 120
    while session.busy and time.monotonic() < end:
        QTest.wheelEvent(
            window.windowHandle(), point, QPoint(0, -120 if turns % 20 < 10 else 120)
        )
        session.set_page(turns % session.page_count)
        turns += 1
        pump()
    wait(qapp, session)

    assert not session.busy
    assert session.page_count == 300
    assert turns > 0 and bar.maximum() > 0
    assert errors == []
    assert slowest < 2.0, f"the window froze for {slowest:.1f} s"
    window.set_dark_mode(False)
    session.cleanup()


def test_closing_after_work_removes_the_working_copies(qapp, tmp_path, monkeypatch):
    import pdf_toolkit.gui.main_window as main_window_module
    from pdf_toolkit.gui.main_window import MainWindow

    monkeypatch.setattr(main_window_module, "ask_save_changes", lambda *a: "discard")
    window = MainWindow(session=Session())
    session = window.session
    folder = session.temp_path
    assert session.open(F.plain(tmp_path, 10))
    assert session.apply(ops.rotate_pages, angle=90)
    wait(qapp, session)
    assert session.modified

    assert window.close()  # "Discard" was chosen

    assert not folder.exists()
    assert not session.busy


# ── R3-11  a page PDFium cannot load showed its raw words ────────────────


@pytest.mark.parametrize(
    "raw", ["Failed to load page.", "PdfiumError: Failed to load page."]
)
def test_a_page_that_cannot_load_gets_the_damaged_file_message(raw):
    """Pages-tree-refs.pdf (pdf.js corpus): Export Text and PDF -> Images
    said "Can't do that: Failed to load page." """
    from pdf_toolkit.gui.toolkit import friendly_error

    title, message = friendly_error(raw)
    assert title == "This PDF can\u2019t be read"
    assert "damaged" in message
