"""Image <-> PDF conversion (FR-04, FR-05)."""

import os
import tempfile
from pathlib import Path

import img2pdf
import pypdfium2 as pdfium
from PIL import Image

from pdf_toolkit.core.page_ops import fit_file_name, free_path
from pdf_toolkit.core.pdfium_lock import PDFIUM_LOCK, render_to_pil


def _progress(reporter, done, total, msg=""):
    reporter(done, total, msg)


def _flatten(path, tmpdir, index=0):
    """PNGs with transparency make img2pdf fail; flatten them onto white.

    The flattened copy is named after the image's place in the list: named
    after the image alone, two images called logo.png (from two folders)
    overwrote each other, and both pages showed the second one.
    """
    with Image.open(path) as img:  # closes the file (it was left open)
        if img.mode not in ("RGBA", "LA", "P"):
            return str(path)
        img = img.convert("RGBA")
    bg = Image.new("RGB", img.size, "white")
    bg.paste(img, mask=img.split()[-1])
    out = Path(tmpdir) / f"{index:05d}_flat.jpg"
    bg.save(out, quality=95)
    return str(out)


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
    # A hidden file with a short name of its own: "<name>.pdf.part" was too
    # long for a name near the 255-byte limit.
    handle, temp_name = tempfile.mkstemp(
        prefix=".pgsl-", suffix=".pdf.part", dir=out_path.parent
    )
    os.close(handle)
    part = Path(temp_name)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            for i, p in enumerate(images):
                _progress(reporter, i, len(images), f"Reading {p.name}")
                files.append(_flatten(p, tmp, i))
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


def pdf_to_images(reporter, pdf, out_dir, dpi=150, stem=None) -> list[Path]:
    """Save every page of `pdf` as a PNG in `out_dir`: <stem>_page001.png...

    stem: first part of the names (the document's name; the app passes it,
    because `pdf` is a working copy with a meaningless name). Existing files
    are never overwritten: "report_page001 (2).png" is used instead.
    """
    pdf, out_dir = Path(pdf), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    name = stem or pdf.stem
    # PDFium is used one page at a time under the lock, so the preview can
    # still draw pages in between (see core/pdfium_lock.py).
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(pdf))
        total = len(doc)
    results: list[Path] = []
    try:
        digits = max(3, len(str(total)))  # page0999 sorts before page1000
        for i in range(total):
            _progress(reporter, i, total, f"Saving page {i + 1}/{total}")
            with PDFIUM_LOCK:
                page = doc[i]
                try:
                    # Poster-size pages at high DPI would need gigabytes of
                    # memory (a 3000 pt page at 600 DPI is 25000 x 25000
                    # pixels), so the longest side is capped. Normal pages are
                    # never affected.
                    width_pt, height_pt = page.get_size()
                    if width_pt <= 0 or height_pt <= 0:
                        # A broken page box (a real file had one) made the
                        # whole export fail with "Crop exceeds page
                        # dimensions". Save a blank Letter page instead, as
                        # the preview shows it.
                        side = min(dpi, MAX_IMAGE_SIDE_PX / 11)
                        img = Image.new(
                            "RGB", (round(8.5 * side), round(11 * side)), "white"
                        )
                    else:
                        longest_pt = max(width_pt, height_pt)
                        scale = min(dpi / 72, MAX_IMAGE_SIDE_PX / longest_pt)
                        img = render_to_pil(page, scale)
                finally:
                    page.close()
            out = free_path(
                out_dir / fit_file_name(name, f"_page{i + 1:0{digits}d}.png")
            )
            results.append(out)  # before saving: a half-written file goes too
            img.save(out)
        return results
    except BaseException:
        # Cancelled or failed (disk full...): take back the pictures this run
        # saved, so no half set is left in the folder, as Split does. Files
        # that were there before are never touched (free_path chose new names).
        for path in results:
            path.unlink(missing_ok=True)
        raise
    finally:
        with PDFIUM_LOCK:
            doc.close()
