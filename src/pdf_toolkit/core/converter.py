"""Image <-> PDF conversion (FR-04, FR-05)."""

import os
import tempfile
from pathlib import Path

import img2pdf
import pypdfium2 as pdfium
from PIL import Image

from pdf_toolkit.core.pdfium_lock import PDFIUM_LOCK, render_to_pil


def _progress(reporter, done, total, msg=""):
    reporter(done, total, msg)


def _flatten(path, tmpdir):
    """PNGs with transparency make img2pdf fail; flatten them onto white."""
    img = Image.open(path)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, "white")
        bg.paste(img, mask=img.split()[-1])
        out = Path(tmpdir) / (Path(path).stem + "_flat.jpg")
        bg.save(out, quality=95)
        return str(out)
    return str(path)


# PDF pages must be between 3 and 14400 points on each side.
_MIN_PT, _MAX_PT = 3.0, 14400.0


def _page_size(width_px, height_px, dpi):
    """Page size for one image: its normal size, but scaled up if it is tiny
    (a 1 x 1 pixel icon) or down if it is huge (a very long screenshot),
    because PDF pages cannot be smaller than 3 or bigger than 14400 points.
    Before this, such images made the whole conversion fail."""
    width = width_px * 72 / dpi[0]
    height = height_px * 72 / dpi[1]
    scale = 1.0
    if max(width, height) > _MAX_PT:
        scale = _MAX_PT / max(width, height)
    if min(width, height) * scale < _MIN_PT:
        scale = min(_MIN_PT / min(width, height), _MAX_PT / max(width, height))
    width, height = width * scale, height * scale
    width = min(max(width, _MIN_PT), _MAX_PT)
    height = min(max(height, _MIN_PT), _MAX_PT)
    return width, height, width, height


def images_to_pdf(reporter, images, out_path) -> Path:
    images = [Path(p) for p in images]
    if not images:
        raise ValueError("No images selected")
    out_path = Path(out_path)
    part = out_path.with_suffix(".pdf.part")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            for i, p in enumerate(images):
                _progress(reporter, i, len(images), f"Reading {p.name}")
                files.append(_flatten(p, tmp))
            reporter.set_message("Writing PDF…")
            part.write_bytes(img2pdf.convert(files, layout_fun=_page_size))
            reporter.check_cancelled()
            os.replace(part, out_path)  # fearless save
    finally:
        part.unlink(missing_ok=True)  # no half-written file on cancel/error
    _progress(reporter, len(images), len(images), f"Created {out_path.name}")
    return out_path


# Longest side of a page image. A4 at 600 DPI is about 7000 pixels; 9000 stays
# under the size Pillow warns about.
MAX_IMAGE_SIDE_PX = 9_000


def pdf_to_images(reporter, pdf, out_dir, dpi=150) -> list[Path]:
    pdf, out_dir = Path(pdf), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # PDFium is used one page at a time under the lock, so the preview can
    # still draw pages in between (see core/pdfium_lock.py).
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(pdf))
        total = len(doc)
    try:
        results = []
        for i in range(total):
            _progress(reporter, i, total, f"Saving page {i + 1}/{total}")
            with PDFIUM_LOCK:
                page = doc[i]
                try:
                    # Poster-size pages at high DPI would need gigabytes of
                    # memory (a 3000 pt page at 600 DPI is 25000 x 25000
                    # pixels), so the longest side is capped. Normal pages are
                    # never affected.
                    longest_pt = max(page.get_size())
                    scale = min(dpi / 72, MAX_IMAGE_SIDE_PX / max(longest_pt, 1.0))
                    img = render_to_pil(page, scale)
                finally:
                    page.close()
            out = out_dir / f"{pdf.stem}_page{i + 1:03d}.png"
            img.save(out)
            results.append(out)
        return results
    finally:
        with PDFIUM_LOCK:
            doc.close()
