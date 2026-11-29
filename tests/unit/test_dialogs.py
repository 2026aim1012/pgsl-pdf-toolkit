"""The app's pop-up windows (gui/widgets/dialogs.py) and where they are used.

Run with:  uv run pytest tests/unit/test_dialogs.py -v
"""

from __future__ import annotations

from pathlib import Path

import pikepdf
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel

from pdf_toolkit.core.page_ops import insert_pages
from pdf_toolkit.gui.session import Session
from pdf_toolkit.gui.widgets import dialogs
from pdf_toolkit.gui.widgets.dialogs import (
    KINDS,
    Choice,
    FilesSavedDialog,
    MessageDialog,
    TextResultDialog,
)


class Shown(list):
    """The windows that would have opened. `answer` = the button key a test
    wants "pressed" (None = the window was just closed)."""

    answer: str | None = None


@pytest.fixture
def shown(monkeypatch):
    """Stop windows from really opening; collect them instead."""
    seen = Shown()

    def fake_exec(dialog):
        seen.append(dialog)
        dialog.choice = seen.answer
        return 0

    monkeypatch.setattr(MessageDialog, "exec", fake_exec)
    return seen


def press(shown, key):
    shown.answer = key


def texts(dialog) -> str:
    return " ".join(label.text() for label in dialog.findChildren(QLabel))


# ── The window itself ────────────────────────────────────────────────


@pytest.mark.parametrize("kind", list(KINDS))
def test_every_kind_has_its_symbol_title_and_message(qapp, kind):
    dialog = MessageDialog(None, kind, "Title here", "A message.")
    assert dialog.badge.text() == KINDS[kind][0]
    assert dialog.title_label.text() == "Title here"
    assert dialog.message_label.text() == "A message."
    assert dialog.buttons["ok"].isDefault()


def test_buttons_return_their_key(qapp):
    dialog = MessageDialog(
        None,
        "question",
        "Pick",
        choices=[Choice("no", "Cancel", "cancel"), Choice("yes", "Go", "primary")],
    )
    dialog.buttons["yes"].click()
    assert dialog.choice == "yes"


def test_escape_or_close_counts_as_cancel(qapp):
    dialog = MessageDialog(
        None,
        "question",
        "Pick",
        choices=[Choice("stop", "Cancel", "cancel"), Choice("go", "Go", "primary")],
    )
    dialog.reject()  # what Esc and the window's close button do
    assert dialog.choice == "stop"


def test_primary_is_default_unless_told_otherwise(qapp):
    choices = [Choice("cancel", "Cancel", "cancel"), Choice("del", "Delete", "danger")]
    dialog = MessageDialog(
        None, "warning", "Delete?", choices=choices, default="cancel"
    )
    assert dialog.buttons["cancel"].isDefault()
    assert not dialog.buttons["del"].isDefault()


def test_buttons_that_do_not_close(qapp):
    clicks = []
    dialog = MessageDialog(
        None,
        "info",
        "Hi",
        choices=[
            Choice(
                "extra",
                "Extra",
                left=True,
                action=lambda: clicks.append(1),
                closes=False,
            ),
            Choice("ok", "OK", "primary"),
        ],
    )
    dialog.buttons["extra"].click()
    assert clicks == [1] and dialog.choice is None


def test_technical_details_are_folded_away(qapp):
    dialog = MessageDialog(None, "error", "Oops", "Plain words.", details="Trace 123")
    assert not dialog.details_text.isVisibleTo(dialog)
    dialog.details_button.click()
    assert dialog.details_text.isVisibleTo(dialog)
    assert dialog.details_text.toPlainText() == "Trace 123"
    assert "Hide" in dialog.details_button.text()


def _visible_windows() -> set:
    return {w for w in QApplication.topLevelWidgets() if w.isVisible()}


@pytest.mark.parametrize(
    "make",
    [
        lambda p: MessageDialog(None, "warning", "Delete 1 page?", "Some text."),
        lambda p: MessageDialog(None, "info", "No message"),
        lambda p: MessageDialog(None, "error", "Oops", "Plain words.", details="Trace"),
        lambda p: TextResultDialog(None, "Text", "hello"),
        lambda p: FilesSavedDialog(None, "Saved", "1 file.", [p / "a.pdf"]),
    ],
)
def test_building_a_popup_never_flashes_a_window(qapp, tmp_path, make):
    """Bug from user testing (macOS full screen): a label was shown before
    it was put in the pop-up's layout, so for a moment it was a window of
    its own. macOS opened that window on the desktop and the whole screen
    switched there and back. Building a pop-up must not show any window."""
    before = _visible_windows()
    dialog = make(tmp_path)
    assert _visible_windows() == before
    dialog.deleteLater()


def test_merge_order_window_never_flashes_a_window(qapp, tmp_path):
    from pdf_toolkit.gui.explorer import MergeOrderDialog

    before = _visible_windows()
    MergeOrderDialog([tmp_path / "a.pdf", tmp_path / "b.pdf"]).deleteLater()
    assert _visible_windows() == before


def test_windows_without_a_parent_stay_normal_dialogs(qapp):
    dialog = MessageDialog(None, "info", "Hello")
    assert dialog.windowType() == Qt.WindowType.Dialog


@pytest.mark.parametrize("key", ["save", "discard", "cancel", None])
def test_ask_save_changes(qapp, shown, key):
    press(shown, key)
    result = dialogs.ask_save_changes(None, "report.pdf", "closing it")
    assert result == (key or "cancel")
    dialog = shown[0]
    assert "report.pdf" in dialog.title_label.text()
    assert set(dialog.buttons) == {"save", "discard", "cancel"}
    assert dialog.buttons["save"].isDefault()


# ── Text results ─────────────────────────────────────────────────────


def test_text_result_copy_and_save(qapp, tmp_path, monkeypatch):
    dialog = TextResultDialog(None, "Text from this PDF", "hello world\nपृष्ठ")
    assert "3 words" in dialog.message_label.text()

    dialog.buttons["copy"].click()
    assert QApplication.clipboard().text() == "hello world\nपृष्ठ"

    target = tmp_path / "out"  # no .txt: it is added
    monkeypatch.setattr(
        dialogs.QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *a, **k: (str(target), "")),
    )
    dialog.buttons["save"].click()
    assert (tmp_path / "out.txt").read_text(encoding="utf-8") == "hello world\nपृष्ठ"
    assert dialog.choice is None  # still open


# ── Files saved ──────────────────────────────────────────────────────


def test_files_saved_dialog_opens_folder_and_files(qapp, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(dialogs, "open_with_system", lambda p: opened.append(str(p)))
    files = [tmp_path / "x_part1_page1.pdf", tmp_path / "x_part2_pages2-9.pdf"]
    dialog = FilesSavedDialog(
        None,
        "Split complete",
        "2 new PDFs saved.",
        files,
        headings=["Part 1", "Part 2"],
        notes=[dialogs.page_text(1, 1), dialogs.page_text(2, 9)],
    )

    dialog.buttons["folder"].click()
    dialog.file_list.itemDoubleClicked.emit(dialog.file_list.item(1))

    assert opened == [str(tmp_path), str(files[1])]
    assert dialog.buttons["done"].isDefault()
    assert "Pages 2–9 · 8 pages" in texts(dialog)


def test_page_text():
    assert dialogs.page_text(7, 7) == "Page 7 · 1 page"
    assert dialogs.page_text(150, 254) == "Pages 150–254 · 105 pages"


# ── Where the app uses them ──────────────────────────────────────────


def make_pdf(path: Path, pages: int) -> Path:
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page(page_size=(200, 300))
    pdf.save(path)
    return path


def test_toolkit_errors_are_red_with_details(qapp, shown):
    from pdf_toolkit.gui.toolkit import Toolkit

    session = Session()
    toolkit = Toolkit(session, operations={})
    toolkit._on_operation_error("Failed to load document (PDFium: Data format error).")

    dialog = shown[0]
    assert dialog.kind == "error"
    assert "damaged" in dialog.message_label.text()
    assert "PDFium" in dialog.details_text.toPlainText()  # folded away
    session.cleanup()


@pytest.mark.parametrize(
    "key, deleted", [("delete", True), ("cancel", False), (None, False)]
)
def test_delete_asks_first(qapp, shown, key, deleted):
    from pdf_toolkit.gui.toolkit import Toolkit

    session = Session()
    applied = []
    session.apply = lambda op, **kw: applied.append(kw)
    toolkit = Toolkit(session, operations={"delete": lambda *a, **k: None})
    toolkit.selected_pages = [0, 2]
    press(shown, key)

    toolkit._delete()

    assert shown[0].title_label.text() == "Delete 2 pages?"
    assert bool(applied) == deleted
    session.cleanup()


def _window_with_changes(tmp_path):
    from pdf_toolkit.gui.main_window import MainWindow

    session = Session()
    window = MainWindow(session=session)
    doc = make_pdf(tmp_path / "doc.pdf", 4)
    extra = make_pdf(tmp_path / "extra.pdf", 1)
    assert session.open(doc)
    out = session._new_temp(".pdf")
    insert_pages(session.current, out, None, insert_path=extra, at=0)
    session._applied(out, keep_page=True)
    assert session.modified
    return session, window


@pytest.mark.parametrize(
    "key, save_works, closed",
    [
        ("discard", True, True),
        ("cancel", True, False),
        ("save", True, True),
        ("save", False, False),  # Save failed: keep the document open
    ],
)
def test_close_document_with_changes(qapp, shown, tmp_path, key, save_works, closed):
    session, window = _window_with_changes(tmp_path)
    press(shown, key)
    window._on_save = (lambda: session.save()) if save_works else (lambda: None)

    window._on_close_document()

    assert "doc.pdf" in shown[0].title_label.text()
    assert session.has_document != closed
    session.close()
    window.close()
    session.cleanup()
