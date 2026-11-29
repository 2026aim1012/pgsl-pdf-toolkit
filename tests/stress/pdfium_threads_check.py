"""Run by test_stress_round2.py in a separate process, because without the
PDFium lock this crashes the whole Python process (segfault / abort).

    python pdfium_threads_check.py <folder> <seconds>

Does what the app does when the user keeps flipping pages while PDF -> Images
or Export Text runs: a background thread converts / reads one PDF while the
main thread renders pages of another (the preview). Exits 0 if nothing broke.
"""

from __future__ import annotations

import faulthandler
import os
import sys
import threading
import time
from pathlib import Path

faulthandler.enable()
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pdf_factory as F
import pypdfium2 as pdfium
from PySide6.QtWidgets import QApplication

from pdf_toolkit.core.converter import pdf_to_images
from pdf_toolkit.core.operations import export_text
from pdf_toolkit.core.pdfium_lock import PDFIUM_LOCK
from pdf_toolkit.gui.preview import render_page


class _Quiet:
    def __call__(self, *args):
        pass

    def set_message(self, msg):
        pass

    def check_cancelled(self):
        pass


def main() -> int:
    folder, seconds = Path(sys.argv[1]), float(sys.argv[2])
    folder.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])  # noqa: F841 - pixmaps need it
    job_pdf = F.plain(folder, 30, "job.pdf")
    shown_pdf = F.plain(folder, 30, "shown.pdf")
    stop = time.monotonic() + seconds
    errors: list[str] = []

    def background() -> None:  # the Session's worker thread
        try:
            while time.monotonic() < stop:
                export_text(_Quiet(), src_path=job_pdf)
                pdf_to_images(_Quiet(), job_pdf, folder / "images", dpi=72)
        except Exception as e:  # noqa: BLE001
            errors.append(repr(e))

    worker = threading.Thread(target=background)
    worker.start()
    with PDFIUM_LOCK:
        preview = pdfium.PdfDocument(shown_pdf.read_bytes())
    renders = 0
    while time.monotonic() < stop:  # the GUI thread: preview and thumbnails
        for index in range(30):
            render_page(preview, index, 300, 400)
            renders += 1
    worker.join()
    with PDFIUM_LOCK:
        preview.close()
    print(f"{renders} preview renders while the worker ran; errors: {errors}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
