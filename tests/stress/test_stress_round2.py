"""Stress test, round 2 (before the beta): regression tests for the bugs in
docs/STRESS_TEST_ROUND2.md. Each test names the finding it covers (R2-xx).

Run: uv run pytest tests/stress -q
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pdf_factory as F
import pikepdf
import pypdfium2 as pdfium
import pytest
from PySide6.QtGui import QCloseEvent

from pdf_toolkit.core import operations as ops
from pdf_toolkit.gui.app_settings import SETTINGS_FILE_VARIABLE, app_settings
from pdf_toolkit.gui.session import Session

HERE = Path(__file__).resolve().parent


# ── R2-01  PDFium used by two threads at once crashed the app ────────────


def test_preview_and_background_task_can_use_pdfium_together(tmp_path):
    """A background task (PDF -> Images, Export Text) and the preview used
    PDFium at the same time; that crashed the whole app (segfault) within a
    second. Runs in its own process, so a crash fails the test instead of
    killing pytest."""
    done = subprocess.run(
        [sys.executable, str(HERE / "pdfium_threads_check.py"), str(tmp_path), "5"],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
    )
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]


def test_preview_draws_a_page_with_a_broken_size(qapp, tmp_path):
    """A real file had a page of size 0 x 0: the preview raised
    ZeroDivisionError, kept showing the previous page, and stopped drawing
    every later thumbnail."""
    from pdf_toolkit.gui.preview import render_page

    path = F.plain(tmp_path, 2)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        # like the real file: the crop box lies outside the page
        pdf.pages[1].obj.CropBox = [612, 792, 1000, 1000]
        pdf.save(path)
    doc = pdfium.PdfDocument(path.read_bytes())
    try:
        assert doc[1].get_size() == (0, 0)  # what PDFium makes of it
        for index in range(2):
            pixmap = render_page(doc, index, 60, 80)
            assert not pixmap.isNull()
    finally:
        doc.close()


# ── R2-02  the tests changed (even cleared) the real app settings ────────


def test_tests_use_a_throwaway_settings_file():
    path = os.environ.get(SETTINGS_FILE_VARIABLE)
    assert path, "conftest.py must set PGSL_SETTINGS_FILE"
    assert Path(app_settings().fileName()) == Path(path)


# ── helpers for tests that run real background tasks ─────────────────────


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


def edited_session(qapp, doc: Path):
    """A Session with `doc` open and one unsaved edit (all pages turned)."""
    session = Session()
    errors: list[str] = []
    session.errorMessage.connect(errors.append)
    assert session.open(doc)
    assert session.apply(ops.rotate_pages, angle=90)
    wait(qapp, session)
    assert session.modified
    return session, errors


def rotation(path: Path) -> int:
    with pikepdf.open(path) as pdf:
        return int(pdf.pages[0].get("/Rotate", 0))


# ── R2-03  Save failed silently for long file names; quitting lost work ──

LONG_HINDI_NAME = "र" * 82 + ".pdf"  # 250 bytes: allowed, but near the limit


def test_save_works_for_a_name_near_the_length_limit(qapp, tmp_path):
    doc = F.plain(tmp_path, 3, LONG_HINDI_NAME)
    session, errors = edited_session(qapp, doc)
    try:
        assert session.save(), errors
        assert rotation(doc) == 90
        assert not list(tmp_path.glob(".*saving"))  # no hidden file left
    finally:
        session.cleanup()


def test_a_failing_save_reports_and_never_raises(qapp, tmp_path):
    folder = tmp_path / "read_only"
    folder.mkdir()
    doc = F.plain(folder, 2)
    session, errors = edited_session(qapp, doc)
    folder.chmod(0o555)
    try:
        if os.access(folder, os.W_OK):
            pytest.skip("running as an administrator: the folder stays writable")
        assert session.save() is False
        assert errors and errors[-1].startswith("Failed to save")
        assert session.modified
    finally:
        folder.chmod(0o755)
        session.cleanup()


def test_quitting_keeps_the_window_open_when_save_fails(qapp, tmp_path, monkeypatch):
    from pdf_toolkit.gui import main_window

    window = main_window.MainWindow(session=Session())
    session = window.session
    session.open(F.plain(tmp_path, 2))
    assert session.apply(ops.rotate_pages, angle=90)
    wait(qapp, session)
    monkeypatch.setattr(main_window, "ask_save_changes", lambda *a, **k: "save")

    def broken_save():
        raise RuntimeError("unexpected")

    monkeypatch.setattr(session, "save", broken_save)
    event = QCloseEvent()
    with pytest.raises(RuntimeError):
        window.closeEvent(event)
    assert not event.isAccepted()  # the window stays open, nothing is lost
    session.cleanup()


# ── R2-04  Save made private files readable by all; broke shortcuts ──────


@pytest.mark.skipif(sys.platform == "win32", reason="Unix file permissions")
def test_save_keeps_the_file_permissions(qapp, tmp_path):
    doc = F.plain(tmp_path, 2, "private.pdf")
    doc.chmod(0o600)
    session, _ = edited_session(qapp, doc)
    try:
        assert session.save()
        assert stat.S_IMODE(doc.stat().st_mode) == 0o600
    finally:
        session.cleanup()


@pytest.mark.skipif(sys.platform == "win32", reason="symbolic links need admin rights")
def test_save_through_a_shortcut_updates_the_real_file(qapp, tmp_path):
    real = F.plain(tmp_path, 2, "real.pdf")
    link = tmp_path / "shortcut.pdf"
    link.symlink_to(real)
    session, _ = edited_session(qapp, link)
    try:
        assert session.save()
        assert link.is_symlink()
        assert rotation(real) == 90
    finally:
        session.cleanup()


# ── R2-05  every opened document stayed in the temp folder ───────────────


def test_temp_copies_do_not_pile_up(qapp, tmp_path):
    session = Session()
    try:
        for i in range(6):
            assert session.open(F.plain(tmp_path, 2, f"doc{i}.pdf"))
        assert len(list(session.temp_path.iterdir())) == 1
        # save, then many edits, then save again: no copy is left behind
        for _ in range(3):
            for _ in range(4):
                assert session.apply(ops.rotate_pages, angle=90)
                wait(qapp, session)
            assert session.save()
        kept = {session.current, *session.undo_stack}
        assert set(session.temp_path.iterdir()) <= kept
        session.close()
        assert list(session.temp_path.iterdir()) == []
    finally:
        session.cleanup()
