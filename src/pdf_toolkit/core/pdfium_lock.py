"""
pdfium_lock.py
--------------
PDFium (the library behind pypdfium2, used for the page previews, PDF ->
Images, Export Text and OCR) is not thread-safe. If two threads use it at the
same time, even on two different documents, the whole app can crash (a
segmentation fault, so no error message and unsaved work is lost).

That happened when the user flipped pages or scrolled the thumbnails while
PDF -> Images, Export Text or OCR ran in the background: the preview renders
on the main thread, the task on the worker thread.

So every use of pypdfium2 must hold PDFIUM_LOCK:

    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(path)
        ...

Background tasks take it for one page at a time, so the preview never waits
longer than one page takes to render.
"""

from __future__ import annotations

import threading
from typing import Any

# Re-entrant: a function that holds it may call another one that takes it.
PDFIUM_LOCK = threading.RLock()


def render_to_pil(page: Any, scale: float) -> Any:
    """Render a pypdfium2 page into a Pillow image that owns its pixels.

    Call it while holding PDFIUM_LOCK. The PDFium bitmap is freed before
    returning, so the image can then be used (saved, OCR'd) without the lock.
    """
    bitmap = page.render(scale=scale)
    try:
        image = bitmap.to_pil()
        if image.mode in ("RGBA", "RGBX", "L"):  # these share the bitmap's memory
            image = image.copy()
        return image
    finally:
        bitmap.close()
