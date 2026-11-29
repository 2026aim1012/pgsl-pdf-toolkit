"""Stress test, round 2 (before the beta): regression tests for the bugs in
docs/STRESS_TEST_ROUND2.md. Each test names the finding it covers (R2-xx).

Run: uv run pytest tests/stress -q
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pdf_factory as F
import pikepdf
import pypdfium2 as pdfium

from pdf_toolkit.gui.app_settings import SETTINGS_FILE_VARIABLE, app_settings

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
