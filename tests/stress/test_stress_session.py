"""Stress tests for the Session: long edit/undo runs, failed tasks, Save
going wrong, and files that cannot be opened.

These start real background threads, so they wait for each task to finish.
"""

from __future__ import annotations

import time
from pathlib import Path

import pdf_factory as F
import pikepdf
import pytest

import pdf_toolkit.gui.session as session_module
from pdf_toolkit.core import operations as ops
from pdf_toolkit.gui.session import MAX_UNDO, Session


def wait(qapp, session: Session, seconds: float = 30) -> None:
    """Let the background task finish (its signals arrive via the event loop)."""
    end = time.monotonic() + seconds
    while session.busy:
        qapp.processEvents()
        if time.monotonic() > end:
            raise TimeoutError("task did not finish")
        time.sleep(0.005)
    qapp.processEvents()


def apply(qapp, session: Session, op, **opts) -> None:
    assert session.apply(op, **opts)
    wait(qapp, session)


def pages(path: Path) -> int:
    with pikepdf.open(path) as pdf:
        return len(pdf.pages)


@pytest.fixture
def opened(qapp, tmp_path):
    session = Session()
    errors: list[str] = []
    session.errorMessage.connect(errors.append)
    doc = F.plain(tmp_path, 10)
    assert session.open(doc)
    yield session, doc, errors
    session.cleanup()


def temp_pdfs(session: Session) -> int:
    return len(list(Path(session.temp_dir.name).glob("*.pdf")))


def test_many_edits_keep_only_ten_undo_steps(qapp, opened):
    session, _, errors = opened
    for _ in range(15):
        apply(qapp, session, ops.rotate_pages, angle=90)

    assert not errors
    assert len(session.undo_stack) == MAX_UNDO
    # old steps are deleted from disk, so temp files do not pile up
    assert temp_pdfs(session) <= MAX_UNDO + 2

    for _ in range(MAX_UNDO):
        assert session.undo()
    assert not session.can_undo
    assert not session.undo()  # one more Undo does nothing
    assert session.modified  # the 5 oldest edits can no longer be undone


def test_failed_task_changes_nothing(qapp, opened):
    session, _, errors = opened
    before = (session.current, session.page_count, list(session.undo_stack))

    apply(qapp, session, ops.delete_pages, pages=list(range(10)))  # all pages

    assert errors == ["Cannot delete all pages from the document."]
    assert (session.current, session.page_count, list(session.undo_stack)) == before
    assert not session.busy


def test_save_then_undo_marks_modified_again(qapp, opened):
    session, doc, _ = opened
    apply(qapp, session, ops.delete_pages, pages=[0])
    assert session.save()
    assert not session.modified and pages(doc) == 9

    session.undo()
    assert session.modified


def test_failed_save_leaves_the_original_untouched(qapp, opened, monkeypatch):
    """Disk full or USB stick pulled out half-way through Save: before the
    fix, the user's own file was left cut in half."""
    session, doc, errors = opened
    original = doc.read_bytes()
    apply(qapp, session, ops.rotate_pages, angle=90)

    def copy_that_breaks(src, dst, *args, **kwargs):
        Path(dst).write_bytes(Path(src).read_bytes()[:300])
        raise OSError(28, "No space left on device")

    # Save copies with shutil.copyfile (it used copy2 before round 2)
    monkeypatch.setattr(session_module.shutil, "copyfile", copy_that_breaks)
    assert not session.save()

    assert doc.read_bytes() == original
    assert session.modified  # still unsaved, so the user is warned on close
    assert errors and "No space left" in errors[-1]
    assert not list(doc.parent.glob(".*saving"))  # no hidden leftovers


def test_save_as_into_a_new_folder_with_unicode_name(qapp, opened, tmp_path):
    session, _, _ = opened
    target = tmp_path / "नया फ़ोल्डर" / "रिपोर्ट – final.pdf"
    assert session.save_as(target)
    assert pages(target) == 10 and session.source == target


@pytest.mark.parametrize("kind", ["encrypted", "not_a_pdf", "empty_file"])
def test_unusable_file_is_refused_and_current_document_stays(
    qapp, opened, tmp_path, kind
):
    session, _, errors = opened
    bad = getattr(F, kind)(tmp_path)

    assert not session.open(bad)

    assert errors, "the user must be told why"
    assert session.has_document and session.page_count == 10


def test_missing_file_is_refused(qapp, opened, tmp_path):
    session, _, errors = opened
    assert not session.open(tmp_path / "gone.pdf")
    assert errors


def test_second_task_while_busy_is_refused(qapp, opened):
    session, _, _ = opened
    assert session.apply(ops.rotate_pages, angle=90)
    if session.busy:  # usually still running
        assert not session.apply(ops.rotate_pages, angle=90)
        assert not session.undo()
    wait(qapp, session)
    assert len(session.undo_stack) == 1


def test_cleanup_removes_every_temp_file(qapp, tmp_path):
    session = Session()
    session.open(F.plain(tmp_path, 3))
    apply(qapp, session, ops.rotate_pages, angle=90)
    folder = Path(session.temp_dir.name)
    session.cleanup()
    assert not folder.exists()
