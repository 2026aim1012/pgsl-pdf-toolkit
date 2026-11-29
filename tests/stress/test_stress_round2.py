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


def dispose(*widgets) -> None:
    """Delete windows a test made. Left alive, every later style change
    (dark mode) has to restyle them too, which slowed the whole suite."""
    from PySide6.QtCore import QCoreApplication, QEvent

    for widget in widgets:
        widget.hide()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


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
    dispose(window)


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
    from pdf_toolkit.gui.session import LOCK_NAME

    session = Session()

    def copies() -> set[Path]:  # the lock file only marks the folder in use
        return {p for p in session.temp_path.iterdir() if p.name != LOCK_NAME}

    try:
        for i in range(6):
            assert session.open(F.plain(tmp_path, 2, f"doc{i}.pdf"))
        assert len(copies()) == 1
        # save, then many edits, then save again: no copy is left behind
        for _ in range(3):
            for _ in range(4):
                assert session.apply(ops.rotate_pages, angle=90)
                wait(qapp, session)
            assert session.save()
        kept = {session.current, *session.undo_stack}
        assert copies() <= kept
        session.close()
        assert copies() == set()
    finally:
        session.cleanup()


# ── Toolkit tests: the real panel, with file windows and pop-ups replaced ─


@pytest.fixture
def app_window(qapp, monkeypatch):
    """The main window; pop-ups are recorded instead of shown."""
    import pdf_toolkit.gui.toolkit as toolkit_module
    from pdf_toolkit.gui.main_window import MainWindow

    shown: list[tuple[str, str]] = []
    monkeypatch.setattr(
        toolkit_module,
        "show_message",
        lambda _p, kind, title, *a, **k: shown.append((kind, title)),
    )
    monkeypatch.setattr(
        toolkit_module, "show_text", lambda *a, **k: shown.append(("text", a[1]))
    )
    monkeypatch.setattr(
        toolkit_module,
        "show_files_saved",
        lambda *a, **k: shown.append(("files", a[1])),
    )
    window = MainWindow(session=Session())
    window.session.confirm_discard = None  # "discard" without asking
    yield window, window.toolkit_panel, window.session, shown
    window.session.cleanup()
    dispose(window)


def answer_file_dialogs(monkeypatch, *, save=None, folder=None, open_many=None):
    from PySide6.QtWidgets import QFileDialog

    if save is not None:
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            staticmethod(lambda *a, **k: (str(save), "")),
        )
    if folder is not None:
        monkeypatch.setattr(
            QFileDialog,
            "getExistingDirectory",
            staticmethod(lambda *a, **k: str(folder)),
        )
    if open_many is not None:
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileNames",
            staticmethod(lambda *a, **k: ([str(p) for p in open_many], "")),
        )


# ── R2-06  Merge replaced the open PDF but kept its name ─────────────────


def test_merge_makes_a_new_file_and_leaves_the_open_pdf_alone(
    qapp, app_window, tmp_path, monkeypatch
):
    _, toolkit, session, _ = app_window
    main = F.plain(tmp_path, 2, "main.pdf")
    extra = [F.plain(tmp_path, 3, "b.pdf"), F.plain(tmp_path, 4, "c.pdf")]
    assert session.open(main)
    session.set_picked_files(extra)
    merged = tmp_path / "merged.pdf"
    answer_file_dialogs(monkeypatch, save=merged)

    toolkit._merge()
    wait(qapp, session)

    with pikepdf.open(merged) as pdf:
        assert len(pdf.pages) == 7
    with pikepdf.open(main) as pdf:
        assert len(pdf.pages) == 2  # the open file was not touched
    assert session.source == merged  # the new file is open now
    assert session.save()  # and Save writes the merged file, not main.pdf
    with pikepdf.open(main) as pdf:
        assert len(pdf.pages) == 2


def test_merge_needs_no_open_document(qapp, app_window, tmp_path):
    _, toolkit, session, _ = app_window
    session.set_picked_files(
        [F.plain(tmp_path, 1, "a.pdf"), F.plain(tmp_path, 1, "b.pdf")]
    )
    assert toolkit.merge_button.isEnabled()


def test_new_pdf_may_not_overwrite_the_open_pdf(
    qapp, app_window, tmp_path, monkeypatch
):
    """Images -> PDF onto the open PDF replaced it on disk, while the app kept
    showing the old one (and Save then undid the conversion)."""
    _, toolkit, session, shown = app_window
    doc = F.plain(tmp_path, 5, "open.pdf")
    session.open(doc)
    pictures = F.images(tmp_path)
    answer_file_dialogs(monkeypatch, save=doc, open_many=[pictures["jpg"]])

    toolkit._images_to_pdf()
    wait(qapp, session)

    assert ("warning", "Choose another name") in shown
    with pikepdf.open(doc) as pdf:
        assert len(pdf.pages) == 5


# ── R2-07  PDF -> Images named every file temp_001_page001.png ───────────


def test_pdf_to_images_uses_the_document_name_and_never_overwrites(
    qapp, app_window, tmp_path, monkeypatch
):
    _, toolkit, session, _ = app_window
    session.open(F.plain(tmp_path, 2, "report.pdf"))
    out = tmp_path / "images"
    answer_file_dialogs(monkeypatch, folder=out)
    for _ in range(2):
        toolkit._pdf_to_images()
        wait(qapp, session)
    names = sorted(p.name for p in out.iterdir())
    assert names == [
        "report_page001 (2).png",
        "report_page001.png",
        "report_page002 (2).png",
        "report_page002.png",
    ]


# ── R2-08  the Toolkit's Images -> PDF ignored Cancel ────────────────────


def test_toolkit_images_to_pdf_can_be_cancelled(
    qapp, app_window, tmp_path, monkeypatch
):
    from PIL import Image

    _, toolkit, session, _ = app_window
    statuses: list[str] = []
    session.statusMessage.connect(statuses.append)
    pictures = []
    for i in range(30):
        Image.new("RGBA", (400, 400), (i, 0, 0, 128)).save(p := tmp_path / f"p{i}.png")
        pictures.append(p)
    out = tmp_path / "pictures.pdf"
    answer_file_dialogs(monkeypatch, save=out, open_many=pictures)

    toolkit._images_to_pdf()
    session.cancel()  # straight away
    wait(qapp, session)

    assert "Cancelled" in statuses
    assert not out.exists()


# ── R2-09  two pictures with the same name gave two copies of one ─────────


def test_same_named_transparent_images_stay_different(tmp_path):
    from PIL import Image

    from pdf_toolkit.core.converter import images_to_pdf

    for folder, colour in (("one", (255, 0, 0, 255)), ("two", (0, 0, 255, 255))):
        (tmp_path / folder).mkdir()
        Image.new("RGBA", (100, 100), colour).save(tmp_path / folder / "logo.png")
    out = tmp_path / "logos.pdf"
    images_to_pdf(
        ops._NullReporter(),
        [tmp_path / "one" / "logo.png", tmp_path / "two" / "logo.png"],
        out,
    )
    doc = pdfium.PdfDocument(str(out))
    try:
        first, second = (
            doc[i].render(scale=0.2).to_pil().getpixel((5, 5)) for i in range(2)
        )
    finally:
        doc.close()
    assert first[0] > 200 and second[2] > 200  # red page, then blue page


# ── R2-10  "Selected pages" with nothing selected did nothing, silently ──


def test_selected_pages_scope_without_a_selection_warns(qapp, app_window, tmp_path):
    _, toolkit, session, shown = app_window
    session.open(F.plain(tmp_path, 4))
    session.set_selected_pages([])  # Ctrl + click took away the last selected page
    toolkit.scope_combo.setCurrentIndex(toolkit.scope_combo.findData("selected"))
    toolkit._rotate()
    wait(qapp, session)
    assert ("warning", "No pages selected") in shown
    assert not session.modified and not session.undo_stack


def test_watermark_has_its_own_visible_scope(qapp, app_window, tmp_path):
    """The watermark (Stamp group) used the Page Scope box of the hidden
    Pages group: set to "Current page" there, it marked one page only."""
    _, toolkit, session, _ = app_window
    session.open(F.plain(tmp_path, 3))
    toolkit.scope_combo.setCurrentIndex(toolkit.scope_combo.findData("current"))
    toolkit._show_category(3)  # Stamp
    toolkit.watermark_text.setText("DRAFT")
    assert toolkit.sections[3].isAncestorOf(toolkit.watermark_scope)
    toolkit._watermark()
    wait(qapp, session)
    with pikepdf.open(session.current) as pdf:
        marked = [bool(p.obj.Resources.get("/XObject")) for p in pdf.pages]
    assert marked == [True, True, True]


# ── R2-11  "No text found" never appeared ────────────────────────────────


def test_export_text_of_a_scan_says_no_text_found(qapp, app_window):
    _, toolkit, session, shown = app_window
    session.open(F.FIXTURES / "scanned.pdf")
    toolkit._export_text()
    wait(qapp, session)
    assert shown == [("info", "No text found")]


# ── R2-12  long names: Split and PDF -> Images failed ───────────────────


def test_split_and_images_shorten_names_that_would_be_too_long(tmp_path):
    from pdf_toolkit.core import page_ops

    stem = "र" * 82  # the PDF itself (82 letters + .pdf) is a valid name
    src = F.plain(tmp_path, 3, stem + ".pdf")
    parts = page_ops.split_pdf(
        None, src_path=src, out_dir=tmp_path / "parts", starts=[2], stem=stem
    )
    images = ops.pdf_to_images(None, src, tmp_path / "images", dpi=36, stem=stem)
    for path in (*parts, *images):
        assert path.is_file() and len(path.name.encode()) <= 255


# ── R2-13  a long pasted watermark needed gigabytes of memory ───────────


def test_watermark_text_length_is_limited(qapp, tmp_path):
    from pdf_toolkit.core.operations import MAX_WATERMARK_CHARS
    from pdf_toolkit.gui.toolkit import Toolkit, friendly_error

    src = F.plain(tmp_path, 1)
    with pytest.raises(ValueError) as error:
        ops.apply_watermark(src, tmp_path / "out.pdf", None, text="CONFIDENTIAL " * 400)
    _, message = friendly_error(str(error.value))
    assert (
        message
        == f"Watermark text can be at most {MAX_WATERMARK_CHARS} characters long."
    )

    started = time.perf_counter()
    ops.apply_watermark(src, tmp_path / "ok.pdf", None, text="X" * MAX_WATERMARK_CHARS)
    assert time.perf_counter() - started < 5

    session = Session()
    toolkit = Toolkit(session, operations={})
    assert toolkit.watermark_text.maxLength() == MAX_WATERMARK_CHARS
    session.cleanup()
    dispose(toolkit)


# ── R2-14  OCR problems were hidden behind "no text" ─────────────────────


def test_ocr_says_when_the_engine_is_missing(monkeypatch):
    from pdf_toolkit.gui.toolkit import friendly_error

    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", None)  # import fails
    with pytest.raises(RuntimeError) as error:
        ops.ocr_document(None, src_path=F.FIXTURES / "scanned.pdf")
    assert (
        friendly_error(str(error.value))[1]
        == "OCR is not available in this copy of the app."
    )


def test_ocr_engine_errors_are_not_swallowed(monkeypatch):
    rapidocr = pytest.importorskip("rapidocr_onnxruntime")

    class Broken:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("model file is damaged")

    monkeypatch.setattr(rapidocr, "RapidOCR", Broken)
    with pytest.raises(RuntimeError, match="model file is damaged"):
        ops.ocr_document(None, src_path=F.FIXTURES / "scanned.pdf")


def test_ocr_still_reads_a_scanned_page(tmp_path):
    pytest.importorskip("rapidocr_onnxruntime")
    one_page = tmp_path / "one.pdf"
    with pikepdf.open(F.FIXTURES / "scanned.pdf") as pdf:
        del pdf.pages[1:]
        pdf.save(one_page)
    text = ops.ocr_document(None, src_path=one_page)
    assert text.startswith("--- Page 1 ---\n") and len(text) > 40


# ── R2-15..17  Explorer: empty folder label, slow ticking, image types ───


def test_explorer_shows_the_folder_it_opened(qapp, tmp_path):
    from pdf_toolkit.gui.explorer import ExplorerPanel

    session = Session()
    panel = ExplorerPanel(session)
    panel.resize(400, 600)
    session.set_folder(tmp_path)
    assert panel.path_label.toolTip() == str(tmp_path)
    assert panel.path_label.text()  # it used to stay empty
    session.cleanup()
    dispose(panel)


def test_explorer_ticks_many_files_at_once_quickly(qapp, tmp_path):
    from PySide6.QtCore import Qt

    from pdf_toolkit.gui.explorer import ExplorerPanel

    for i in range(2000):
        (tmp_path / f"scan_{i:04d}.pdf").touch()
    session = Session()
    panel = ExplorerPanel(session)
    session.set_folder(tmp_path)
    panel.list.selectAll()
    started = time.perf_counter()
    panel.tick_selected(Qt.CheckState.Checked)
    assert time.perf_counter() - started < 2
    assert len(session.picked_files) == 2000
    # one tick more or less is handled on its own
    panel.list.item(1).setCheckState(Qt.CheckState.Unchecked)
    assert len(session.picked_files) == 1999
    session.cleanup()
    dispose(panel)


def test_explorer_lists_every_image_type_images_to_pdf_takes(qapp, tmp_path):
    from pdf_toolkit.gui.explorer import ExplorerPanel

    names = ["a.png", "b.jpg", "c.jpeg", "d.bmp", "e.tif", "f.tiff", "g.webp"]
    for name in names:
        (tmp_path / name).touch()
    session = Session()
    panel = ExplorerPanel(session)
    session.set_folder(tmp_path)
    listed = {panel.list.item(i).text() for i in range(panel.list.count())}
    assert set(names) <= listed
    session.cleanup()
    dispose(panel)


# ── R2-18  a long name or message made the window wider than the screen ──


def test_long_status_text_does_not_widen_the_window(qapp, tmp_path):
    from pdf_toolkit.gui.main_window import MainWindow

    window = MainWindow(session=Session())
    window.show()
    before = window.minimumSizeHint().width()
    long_name = "Quotation_Comparative_Statement_Store_and_Purchase_" * 4 + ".pdf"
    window.session.open(F.plain(tmp_path, 1, long_name[:200] + ".pdf"))
    window.session.statusMessage.emit(
        f"Inserted 12 pages from {long_name} after page 4."
    )
    qapp.processEvents()
    bar = window.status_bar_widget
    assert window.minimumSizeHint().width() <= before + 50
    assert bar.status_message_label.text().startswith("Inserted 12 pages")
    assert long_name in bar.status_message_label.toolTip()  # the full text
    window.session.cleanup()
    dispose(window)


# ── R2-19  arrow and Page keys turned the page instead of moving a control ─


def test_sliders_and_number_boxes_keep_their_keys(qapp, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from pdf_toolkit.gui.main_window import MainWindow

    window = MainWindow(session=Session())
    window.show()
    session, toolkit = window.session, window.toolkit_panel
    session.open(F.plain(tmp_path, 30))
    session.set_page(10)

    toolkit._show_category(1)  # Compress
    slider = toolkit.compress_quality
    slider.setFocus()
    QTest.keyClick(slider, Qt.Key.Key_Right)
    QTest.keyClick(slider, Qt.Key.Key_PageUp)
    assert slider.value() > 70

    toolkit._show_category(3)  # Stamp
    opacity = toolkit.watermark_opacity
    opacity.setFocus()
    QTest.keyClick(opacity, Qt.Key.Key_PageUp)
    assert opacity.value() == 40

    assert session.page == 10  # no key turned the page
    window.session.cleanup()
    dispose(window)


def test_dpi_box_steps_through_the_usual_resolutions(qapp):
    from pdf_toolkit.gui.toolkit import Toolkit

    session = Session()
    toolkit = Toolkit(session, operations={})
    box = toolkit.convert_dpi
    box.stepBy(1)
    assert box.value() == 200
    box.stepBy(1)
    assert box.value() == 300
    box.setValue(150)
    box.stepBy(-1)
    assert box.value() == 96
    box.setValue(123)  # any value can still be typed
    assert box.value() == 123
    session.cleanup()
    dispose(toolkit)


# ── R2-20  a window saved on a missing monitor opened off-screen ─────────


def test_window_saved_off_screen_comes_back(qapp):
    from PySide6.QtCore import QPoint

    from pdf_toolkit.gui.main_window import MainWindow

    settings = app_settings()
    settings.remove("geometry")
    settings.setValue("window_pos", QPoint(9000, 9000))
    try:
        window = MainWindow(session=Session())
        area = qapp.primaryScreen().availableGeometry()
        assert area.intersects(window.frameGeometry())
        window.session.cleanup()
        dispose(window)
    finally:
        settings.remove("window_pos")


# ── R2-21  wrong error messages (file names and paths decided them) ──────


@pytest.mark.parametrize(
    ("raw", "title"),
    [
        (  # a damaged file whose NAME contains "password" was called locked
            "Could not open Password Policy.pdf: Failed to load document (PDFium: Data format error).",
            "This PDF can’t be read",
        ),
        (  # a PDF with no pages
            "Could not open empty.pdf: Failed to load document (PDFium: Success).",
            "This PDF can’t be read",
        ),
        (  # a folder, not a file that "could not be changed"
            "Cannot read folder: [Errno 13] Permission denied: '/root'",
            "Can’t open this folder",
        ),
        (  # was "File not found ... moved or deleted"
            "Noto Sans Devanagari font not found in resources directory: /app/resources",
            "A font is missing",
        ),
        (  # was "File not found" (a real file with JBIG2 pictures)
            "jbig2dec - not installed or not found",
            "Can’t change this PDF",
        ),
        (  # the folder name must not make it "Access denied"
            "/home/u/Permissions/scan.pdf: unable to find /Root dictionary",
            "This PDF can’t be read",
        ),
        (
            "/home/u/a.pdf (object 3 0): Loop detected in /Pages structure (getAllPages)",
            "This PDF can’t be read",
        ),
        ("/home/u/q.pdf: invalid password", "This PDF is locked"),
        ("[Errno 2] No such file or directory: '/tmp/gone.pdf'", "File not found"),
        (
            "Failed to save r.pdf: [Errno 28] No space left on device",
            "Not enough disk space",
        ),
        ("Cannot delete all pages from the document.", "Can’t do that"),
    ],
)
def test_error_messages_fit_the_error(raw, title):
    from pdf_toolkit.gui.toolkit import friendly_error

    assert friendly_error(raw)[0] == title


# ── R2-22  small engine guards ───────────────────────────────────────────


def test_rotate_refuses_angles_that_are_not_quarter_turns(tmp_path):
    src = F.plain(tmp_path, 1)
    with pytest.raises(ValueError, match="90, 180 or 270"):
        ops.rotate_pages(src, tmp_path / "out.pdf", None, angle=45)


def test_delete_counts_only_pages_that_exist(tmp_path):
    src = F.plain(tmp_path, 3)
    ops.delete_pages(src, tmp_path / "out.pdf", None, pages=[0, 1, 99])
    with pikepdf.open(tmp_path / "out.pdf") as pdf:
        assert len(pdf.pages) == 1


def test_split_takes_back_its_files_when_cancelled(tmp_path):
    from pdf_toolkit.core import page_ops
    from pdf_toolkit.gui.session import Cancelled

    calls = []

    def reporter(done, total):
        calls.append(done)
        if len(calls) == 4:
            raise Cancelled("stop")

    folder = tmp_path / "parts"
    with pytest.raises(Cancelled):
        page_ops.split_pdf(
            reporter,
            src_path=F.plain(tmp_path, 20),
            out_dir=folder,
            starts=range(2, 21),
        )
    assert list(folder.iterdir()) == []


def test_split_says_a_superscript_is_not_a_page_number():
    from pdf_toolkit.core.page_ops import parse_split_points

    with pytest.raises(ValueError, match="is not a page number"):
        parse_split_points("4, ²", 12)
    assert parse_split_points("४, ९", 12) == [4, 9]  # Hindi digits still work


def test_pdf_to_images_survives_a_page_with_a_broken_box(tmp_path):
    path = F.plain(tmp_path, 3)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.pages[2].obj.CropBox = [612, 792, 1000, 1000]  # like a real file
        pdf.save(path)
    images = ops.pdf_to_images(None, path, tmp_path / "images", dpi=36)
    assert len(images) == 3


# ── R2-23  Compress did nothing for photos with a profile or in a form ───


@pytest.mark.parametrize("kind", ["photo_with_profile", "photo_in_form"])
def test_compress_shrinks_photos_with_a_profile_or_inside_a_form(tmp_path, kind):
    import warnings

    from PIL import ImageChops, ImageStat

    src = getattr(F, kind)(tmp_path)
    out = tmp_path / "small.pdf"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        ops.compress_pdf(src, out, None, quality=40)
    assert out.stat().st_size < src.stat().st_size * 0.5  # it was 0% smaller
    assert not [w for w in caught if "Page.images" in str(w.message)]  # deprecated API

    def look(path):
        doc = pdfium.PdfDocument(str(path))
        try:
            return doc[0].render(scale=0.25).to_pil().convert("RGB")
        finally:
            doc.close()

    difference = ImageStat.Stat(ImageChops.difference(look(src), look(out))).mean
    assert max(difference) < 8  # the colours stay the same
