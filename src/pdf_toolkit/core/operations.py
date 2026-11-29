"""
operations.py: Built-in PDF operations for PGSL PDF Toolkit.

Follows the team backend contract:
- Modifying operations:
    op(src: Path | str, out: Path | str, reporter: Reporter | None, **opts) -> None
- Read-only operations:
    fn(reporter: Reporter | None, src_path: Path | str | None = None, **kwargs) -> Any
"""

from __future__ import annotations

import functools
import io
import math
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pikepdf
from PIL import Image, ImageDraw, ImageFont

from pdf_toolkit.core.compressor import compress as _compress
from pdf_toolkit.core.converter import (
    images_to_pdf as _converter_images_to_pdf,
)
from pdf_toolkit.core.converter import (
    pdf_to_images as _converter_pdf_to_images,
)
from pdf_toolkit.core.page_ops import (
    copy_pages,
    insert_pages,
    reorder_pages,
    split_pdf,
)
from pdf_toolkit.core.pdfium_lock import PDFIUM_LOCK, render_to_pil

if TYPE_CHECKING:
    from pdf_toolkit.core.registry import OperationsRegistry

Reporter = Callable[..., Any]


def _report(reporter: Reporter | None, done: int, total: int, msg: str = "") -> None:
    """Send progress update if reporter is supplied."""
    if reporter is not None:
        reporter(done, total, msg)


def _check_cancelled(reporter: Reporter | None) -> None:
    """Raise Cancelled if user requested cancellation."""
    if reporter is not None:
        check = getattr(reporter, "check_cancelled", None)
        if callable(check):
            check()
        elif getattr(reporter, "is_cancelled", False):
            from pdf_toolkit.gui.session import Cancelled

            raise Cancelled("Operation cancelled by user")


def _is_reporter(obj: Any) -> bool:
    """True for the Session's progress reporter (it can also be cancelled)."""
    return callable(obj) and callable(getattr(obj, "check_cancelled", None))


class _NullReporter:
    """Safe no-op reporter passed to core converter functions when reporter is None."""

    def __call__(self, done: int, total: int, msg: str = "") -> None:
        pass

    def set_message(self, msg: str) -> None:
        pass

    def check_cancelled(self) -> None:
        pass


# ── Modifying Operations ─────────────────────────────────────────────


def rotate_pages(
    src: Path | str,
    out: Path | str,
    reporter: Reporter | None = None,
    angle: int = 90,
    pages: Sequence[int] | None = None,
    **kwargs: Any,
) -> None:
    """Rotate selected (or all) pages by angle degrees clockwise."""
    src_path = Path(src)
    out_path = Path(out)
    if not src_path.is_file():
        raise FileNotFoundError(f"Source file not found: {src_path}")
    if int(angle) % 90:
        # A PDF page can only be turned in quarter turns; 45 wrote an
        # invalid /Rotate value that viewers ignore or reject.
        raise ValueError("Pages can only be turned by 90, 180 or 270 degrees.")

    _report(reporter, 0, 100, f"Rotating pages by {angle}°...")
    _check_cancelled(reporter)

    with pikepdf.open(src_path) as pdf:
        total = len(pdf.pages)
        target = set(pages) if pages is not None else set(range(total))
        for idx, page in enumerate(pdf.pages):
            _check_cancelled(reporter)
            if idx in target:
                cur = int(page.get("/Rotate", 0))
                page.Rotate = (cur + angle) % 360
            _report(reporter, idx + 1, total, f"Rotated page {idx + 1}/{total}")

        _check_cancelled(reporter)
        pdf.save(out_path)

    _report(reporter, 100, 100, "Rotation complete")


def reverse_pages(
    src: Path | str,
    out: Path | str,
    reporter: Reporter | None = None,
    **kwargs: Any,
) -> None:
    """Reverse the page order of the document."""
    src_path = Path(src)
    out_path = Path(out)
    if not src_path.is_file():
        raise FileNotFoundError(f"Source file not found: {src_path}")

    _report(reporter, 0, 100, "Reversing page order...")
    _check_cancelled(reporter)

    with pikepdf.open(src_path) as pdf:
        _check_cancelled(reporter)
        pdf.pages.reverse()
        _check_cancelled(reporter)
        pdf.save(out_path)

    _report(reporter, 100, 100, "Pages reversed")


def delete_pages(
    src: Path | str,
    out: Path | str,
    reporter: Reporter | None = None,
    pages: Sequence[int] | None = None,
    **kwargs: Any,
) -> None:
    """Delete selected 0-based pages from the document."""
    src_path = Path(src)
    out_path = Path(out)
    if not src_path.is_file():
        raise FileNotFoundError(f"Source file not found: {src_path}")

    target_pages = sorted(set(pages or []))
    if not target_pages:
        raise ValueError("No pages specified for deletion.")

    _report(reporter, 0, 100, f"Deleting {len(target_pages)} page(s)...")
    _check_cancelled(reporter)

    with pikepdf.open(src_path) as pdf:
        # Count only pages that exist: [0, 1, 99] on a 3-page PDF was
        # refused as "all pages", although it deletes two.
        existing = [i for i in target_pages if 0 <= i < len(pdf.pages)]
        if not existing:
            raise ValueError("No pages specified for deletion.")
        if len(existing) >= len(pdf.pages):
            raise ValueError("Cannot delete all pages from the document.")

        for idx in sorted(target_pages, reverse=True):
            _check_cancelled(reporter)
            if 0 <= idx < len(pdf.pages):
                del pdf.pages[idx]

        _check_cancelled(reporter)
        pdf.save(out_path)

    _report(reporter, 100, 100, "Pages deleted")


def merge_pdfs(
    src: Path | str | None,
    out: Path | str,
    reporter: Reporter | None = None,
    files: Sequence[Path | str] | None = None,
    **kwargs: Any,
) -> None:
    """Merge two or more PDFs into a single output document."""
    out_path = Path(out)
    merge_files = [Path(f) for f in (files or [])]
    if len(merge_files) < 2:
        raise ValueError("At least 2 files required to merge.")

    for f in merge_files:
        if not f.is_file():
            raise FileNotFoundError(f"File to merge not found: {f}")

    _report(reporter, 0, len(merge_files), "Merging files...")
    _check_cancelled(reporter)

    merged = pikepdf.new()
    for idx, f in enumerate(merge_files):
        _check_cancelled(reporter)
        with pikepdf.open(f) as p:
            copy_pages(merged, p)
        _report(reporter, idx + 1, len(merge_files), f"Merged {f.name}")

    _check_cancelled(reporter)
    merged.save(out_path)
    _report(reporter, len(merge_files), len(merge_files), "Merge complete")


# Fonts for the watermark text. Each script needs a font that has its
# letters, so we try fonts in this order and keep the first that can draw
# every letter of the text:
#   1. fonts for the script of the text (Hindi, Punjabi),
#   2. bold English fonts (Windows, macOS, Linux),
#   3. big "covers almost everything" fonts, for mixed text,
#   4. Pillow's own font (English only).
_RESOURCES = Path(__file__).resolve().parent.parent / "resources"
_DEVANAGARI_FONT = _RESOURCES / "NotoSansDevanagari-Regular.ttf"
_GURMUKHI_FONTS = [
    Path("C:/Windows/Fonts/raavi.ttf"),
    Path("C:/Windows/Fonts/raavib.ttf"),
    Path("/System/Library/Fonts/Supplemental/Gurmukhi MN.ttc"),
    Path("/System/Library/Fonts/Supplemental/Gurmukhi Sangam MN.ttc"),
    Path("/System/Library/Fonts/Supplemental/Gurmukhi.ttf"),
    Path("/usr/share/fonts/truetype/noto/NotoSansGurmukhi-Bold.ttf"),
    Path("/usr/share/fonts/truetype/noto/NotoSansGurmukhi-Regular.ttf"),
    Path("/usr/share/fonts/truetype/lohit-punjabi/Lohit-Gurmukhi.ttf"),
]
_WATERMARK_FONTS = [
    Path("C:/Windows/Fonts/arialbd.ttf"),
    Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    Path("/Library/Fonts/Arial Bold.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
]
_WIDE_FONTS = [
    Path("C:/Windows/Fonts/NirmalaB.ttf"),
    Path("C:/Windows/Fonts/Nirmala.ttf"),
    Path("C:/Windows/Fonts/Nirmala.ttc"),
    Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
    Path("/Library/Fonts/Arial Unicode.ttf"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
]


def _has_devanagari(text: str) -> bool:
    """True if the text contains Hindi (Devanagari) letters."""
    return any("\u0900" <= ch <= "\u097f" for ch in text)


def _has_gurmukhi(text: str) -> bool:
    """True if the text contains Punjabi (Gurmukhi) letters."""
    return any("\u0a00" <= ch <= "\u0a7f" for ch in text)


# Longest watermark text. Up to 500 letters the picture needs ~20 MB, but then
# it grows with the square of the length: 2000 letters needed 600 MB, 3000
# letters 1.6 GB and 4500 more than 2 GB, enough to crash the app on a normal
# laptop when a paragraph was pasted. (Long text is cut off at the page edges
# anyway.)
MAX_WATERMARK_CHARS = 500


def clean_watermark_text(text: str) -> str:
    """Watermarks are one line: turn line breaks, tabs and repeated spaces
    into single spaces (a line break used to crash the watermark)."""
    return " ".join(str(text or "").split())


@functools.lru_cache(maxsize=32)
def _font_letters(path: str) -> frozenset[int] | None:
    """Every character the font file has a shape for, or None if we cannot
    tell (fontTools comes with fpdf2, so it is normally there)."""
    try:
        from fontTools.ttLib import TTFont

        with TTFont(path, fontNumber=0, lazy=True) as font:
            return frozenset(font.getBestCmap() or {})
    except Exception:  # noqa: BLE001
        return None


def _missing_letters(path: Path | None, text: str) -> list[str]:
    """Letters of `text` the font at `path` cannot draw (they would come out
    as empty boxes). path None = Pillow's own font, which only has English
    letters."""
    letters = [ch for ch in dict.fromkeys(text) if not ch.isspace()]
    if path is None:
        return [ch for ch in letters if not " " <= ch <= "~"]
    known = _font_letters(str(path))
    if known is None:
        return []
    # Joining marks (zero-width joiner and similar) are not drawn on their own.
    return [ch for ch in letters if ord(ch) not in known and ch not in "\u200c\u200d"]


def _watermark_font(
    text: str, size: int
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Return a font of `size` pixels that can draw every letter of `text`.

    Raises ValueError (shown to the user) if no font on this computer can.
    """
    candidates: list[Path] = []
    if _has_devanagari(text):
        candidates.append(_DEVANAGARI_FONT)
    if _has_gurmukhi(text):
        candidates += _GURMUKHI_FONTS
    candidates += _WATERMARK_FONTS + _WIDE_FONTS

    fewest_missing: list[str] | None = None
    for path in [*candidates, None]:
        if path is not None and not path.is_file():
            continue
        missing = _missing_letters(path, text)
        if missing:
            if fewest_missing is None or len(missing) < len(fewest_missing):
                fewest_missing = missing
            continue
        if path is None:
            # Pillow's built-in font, at the requested size. Without a size
            # it is only 10 pixels, which was almost invisible on Macs.
            return ImageFont.load_default(size=size)
        try:
            return ImageFont.truetype(str(path), size)
        except OSError:
            continue
    letters = " ".join(fewest_missing or [])
    raise ValueError(
        f"No font on this computer can draw these letters: {letters}. "
        "Remove them or use different text."
    )


# Largest side, in pixels, of a watermark picture. A 2400-pixel picture is
# sharp on any normal page; a poster-size page no longer needs gigabytes.
_WATERMARK_MAX_PX = 2400


def _create_watermark_buffer(
    width_pt: float,
    height_pt: float,
    text: str,
    opacity: float = 0.3,
    rotation: float = 45.0,
) -> io.BytesIO:
    """Create a transparent 1-page PDF, the size of the page, with the text
    turned by `rotation` degrees in its centre."""
    scale = min(2.0, _WATERMARK_MAX_PX / max(width_pt, height_pt, 1.0))
    w_px = max(50, int(width_pt * scale))
    h_px = max(50, int(height_pt * scale))

    alpha = int(max(0.01, min(1.0, opacity)) * 255)
    font_size = max(14, int(min(w_px, h_px) / 8))
    font = _watermark_font(text, font_size)

    # Shrink the font if the text, turned by `rotation`, would run off the
    # page. Leaves a margin of 10% on each side.
    angle = math.radians(rotation)
    cos_a, sin_a = abs(math.cos(angle)), abs(math.sin(angle))
    limits = [0.8 * w_px / cos_a if cos_a > 1e-6 else math.inf]
    limits.append(0.8 * h_px / sin_a if sin_a > 1e-6 else math.inf)
    max_width = min(limits)
    text_width = font.getlength(text)
    if text_width > max_width:
        smaller = max(10, int(font_size * max_width / text_width))
        font = _watermark_font(text, smaller)

    # Draw the text on a small picture just big enough for it, turn that,
    # and put it in the middle of a page-size picture. (The old code drew on
    # a picture twice the page size, which was slow and used a lot of memory.)
    left, top, right, bottom = font.getbbox(text, anchor="mm")
    pad = 4
    text_im = Image.new(
        "RGBA", (int(right - left) + 2 * pad, int(bottom - top) + 2 * pad), (0, 0, 0, 0)
    )
    ImageDraw.Draw(text_im).text(
        (pad - left, pad - top),
        text,
        fill=(100, 100, 100, alpha),
        font=font,
        anchor="mm",
    )
    turned = text_im.rotate(rotation, resample=Image.Resampling.BICUBIC, expand=True)

    page_im = Image.new("RGBA", (w_px, h_px), (0, 0, 0, 0))
    page_im.paste(turned, ((w_px - turned.width) // 2, (h_px - turned.height) // 2))

    buf = io.BytesIO()
    page_im.save(buf, format="PDF", resolution=72.0 * scale)
    buf.seek(0)
    return buf


# Marks the watermarks this app adds, so applying one again can find and
# replace the old one instead of stacking a second copy on top of it.
_WATERMARK_MARK = pikepdf.Name("/PGSLWatermark")


def _find_our_watermark(page: pikepdf.Page) -> pikepdf.Name | None:
    """Name of the watermark this app put on `page` earlier, or None."""
    resources = page.obj.get("/Resources")
    xobjects = resources.get("/XObject") if resources is not None else None
    if xobjects is None:
        return None
    for name, xobject in xobjects.items():
        if xobject.get(_WATERMARK_MARK, False):
            return pikepdf.Name(name)
    return None


def _put_watermark_on_page(page: pikepdf.Page, form: pikepdf.Object) -> None:
    """Draw the watermark `form` over `page`. If this app already watermarked
    the page, the old watermark is swapped for the new one, so applying a
    watermark twice never leaves two overlapping copies."""
    old_name = _find_our_watermark(page)
    if old_name is None:
        page.add_overlay(form)
    else:
        # The page already draws old_name over itself, sized to the page;
        # the new watermark has the same size, so it just takes its place.
        page.obj.Resources.XObject[old_name] = form


def apply_watermark(
    src: Path | str,
    out: Path | str,
    reporter: Reporter | None = None,
    text: str = "",
    opacity: float = 0.3,
    rotation: float = 45.0,
    pages: Sequence[int] | None = None,
    **kwargs: Any,
) -> None:
    """Apply a text watermark overlay to selected (or all) pages."""
    src_path = Path(src)
    out_path = Path(out)
    if not src_path.is_file():
        raise FileNotFoundError(f"Source file not found: {src_path}")
    text = clean_watermark_text(text)
    if not text:
        raise ValueError("Watermark text cannot be empty.")
    if len(text) > MAX_WATERMARK_CHARS:
        raise ValueError(
            f"Watermark text can be at most {MAX_WATERMARK_CHARS} characters long."
        )

    _report(reporter, 0, 100, "Applying watermark...")
    _check_cancelled(reporter)

    with pikepdf.open(src_path) as pdf:
        total = len(pdf.pages)
        target = set(pages) if pages is not None else set(range(total))
        # Most PDFs use one or two page sizes, so the watermark is drawn once
        # per size and shared by all pages of that size. (Drawing it for
        # every page took ~100 s for 300 pages.)
        by_size: dict[tuple[float, float], pikepdf.Object] = {}

        for idx, page in enumerate(pdf.pages):
            _check_cancelled(reporter)
            if idx in target:
                box = page.mediabox
                w_pt = float(box[2] - box[0])
                h_pt = float(box[3] - box[1])
                size = (round(w_pt, 1), round(h_pt, 1))
                if size not in by_size:
                    wm_buf = _create_watermark_buffer(
                        width_pt=w_pt,
                        height_pt=h_pt,
                        text=text,
                        opacity=opacity,
                        rotation=rotation,
                    )
                    with pikepdf.open(wm_buf) as wm_pdf:
                        form = pdf.copy_foreign(wm_pdf.pages[0].as_form_xobject())
                    form[_WATERMARK_MARK] = True
                    by_size[size] = form
                _put_watermark_on_page(page, by_size[size])

            _report(reporter, idx + 1, total, f"Watermarked page {idx + 1}/{total}")

        _check_cancelled(reporter)
        pdf.save(out_path)

    _report(reporter, 100, 100, "Watermark applied")


def compress_pdf(
    src_path: Path | str,
    out_path: Path | str,
    reporter: Reporter | None = None,
    quality: int = 70,
    **kwargs: Any,
) -> None:
    """
    Compress a PDF (FR-03). The work is done by core/compressor.py.

    Photos are re-saved as JPEG at `quality` (1-100; 100 = keep them as
    they are), then the PDF structure is optimised. The output is never
    larger than the input.
    """
    _compress(src_path, out_path, reporter, quality=quality, **kwargs)


def images_to_pdf(
    src: Any = None,
    out: Any = None,
    reporter: Any = None,
    *,
    images: Sequence[Path | str] | None = None,
    files: Sequence[Path | str] | None = None,
    **kwargs: Any,
) -> Path:
    """
    Convert a sequence of images into a PDF document.

    Conforms to modifying contract: op(src, out, reporter, **opts) -> Path
    Also accepts direct call convention: op(reporter, images, out_path).
    """
    if isinstance(out, (list, tuple)):
        actual_reporter = src
        actual_images = out
        actual_out = reporter or kwargs.get("out_path") or kwargs.get("out")
    elif isinstance(src, (list, tuple)):
        actual_images = src
        actual_out = out or kwargs.get("out_path") or kwargs.get("out")
        actual_reporter = reporter or kwargs.get("reporter")
    else:
        actual_out = out or kwargs.get("out") or kwargs.get("out_path")
        # Session.run(op, images=..., out_path=...) calls op(reporter, ...),
        # so the reporter arrives as `src`. It was dropped here, so the
        # Toolkit's Images -> PDF showed no progress and ignored Cancel.
        actual_reporter = (
            reporter or kwargs.get("reporter") or (src if _is_reporter(src) else None)
        )
        actual_images = images or files or kwargs.get("picked_files")

    if actual_out is None:
        raise ValueError("Output path must be specified.")
    if not actual_images:
        raise ValueError("No images selected")

    rep = actual_reporter if actual_reporter is not None else _NullReporter()
    return _converter_images_to_pdf(rep, actual_images, actual_out)


# ── Read-only Operations ─────────────────────────────────────────────


def export_text(
    reporter: Reporter | None = None,
    src_path: Path | str | None = None,
    **kwargs: Any,
) -> str:
    """Extract plain text from all pages of the document."""
    import pypdfium2 as pdfium

    if not src_path or not Path(src_path).is_file():
        return "(No document open to extract text from.)"

    src = Path(src_path)
    _report(reporter, 0, 100, "Extracting text...")
    _check_cancelled(reporter)

    # One page at a time under the PDFium lock (see core/pdfium_lock.py)
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(src))
        total = len(doc)
    texts: list[str] = []
    try:
        for i in range(total):
            _check_cancelled(reporter)
            with PDFIUM_LOCK:
                page = doc[i]
                textpage = page.get_textpage()
                page_text = textpage.get_text_range()
                textpage.close()
                page.close()
            texts.append(f"--- Page {i + 1} ---\n{page_text}")
            _report(reporter, i + 1, total, f"Extracted page {i + 1}/{total}")
    finally:
        with PDFIUM_LOCK:
            doc.close()
    return "\n\n".join(texts)


def ocr_document(
    reporter: Reporter | None = None,
    src_path: Path | str | None = None,
    **kwargs: Any,
) -> str:
    """Run OCR text recognition with RapidOCR (English and Chinese models;
    it cannot read Hindi or Punjabi)."""
    if not src_path or not Path(src_path).is_file():
        return "(No document open for OCR.)"

    src = Path(src_path)
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError:
        # Said plainly. Before, any OCR problem (engine missing, model file
        # broken) was hidden by quietly returning Export Text's result
        # instead, which is empty for a scan, so it looked like "no text".
        raise RuntimeError("OCR is not available in this copy of the app.") from None
    import pypdfium2 as pdfium

    engine = RapidOCR()
    # PDFium only under its lock, one page at a time; the OCR itself runs
    # without it (see core/pdfium_lock.py)
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(src))
        total = len(doc)
    results: list[str] = []
    try:
        _report(reporter, 0, total, "Initializing OCR engine...")
        _check_cancelled(reporter)

        for i in range(total):
            _check_cancelled(reporter)
            with PDFIUM_LOCK:
                page = doc[i]
                try:
                    pil_image = render_to_pil(page, 2.0)
                finally:
                    page.close()
            ocr_res, _ = engine(pil_image)
            lines = [line[1] for line in ocr_res] if ocr_res else []
            results.append(f"--- Page {i + 1} ---\n" + "\n".join(lines))
            _report(reporter, i + 1, total, f"OCR on page {i + 1}/{total}")
    finally:
        with PDFIUM_LOCK:
            doc.close()
    return "\n\n".join(results)


def pdf_to_images(
    reporter: Reporter | None = None,
    pdf: Path | str | None = None,
    out_dir: Path | str | None = None,
    dpi: int = 150,
    *,
    src_path: Path | str | None = None,
    **kwargs: Any,
) -> list[Path]:
    """
    Convert PDF pages into individual image files (PNG).

    Conforms to read-only contract: fn(reporter=None, src_path=..., out_dir=..., dpi=150) -> list[Path]
    Also accepts direct call convention: fn(reporter, pdf, out_dir, dpi=150).
    """
    target_pdf = pdf if pdf is not None else (src_path or kwargs.get("src"))
    if not target_pdf:
        raise ValueError("No PDF document specified.")

    target_out_dir = out_dir if out_dir is not None else kwargs.get("out_dir")
    if not target_out_dir:
        raise ValueError("out_dir must be specified.")

    target_dpi = dpi if dpi is not None else kwargs.get("dpi", 150)
    rep = reporter if reporter is not None else _NullReporter()

    return _converter_pdf_to_images(
        rep, target_pdf, target_out_dir, dpi=target_dpi, stem=kwargs.get("stem")
    )


# ── Registration Helper ──────────────────────────────────────────────


def register_default_operations(registry: OperationsRegistry) -> None:
    """Register all standard PDF Toolkit operations into the given registry."""
    registry.register(
        "rotate",
        rotate_pages,
        kind="modifying",
        display_name="Rotate Pages",
        description="Rotate selected pages by specified degrees (e.g. 90, 180, 270).",
    )
    registry.register(
        "reverse",
        reverse_pages,
        kind="modifying",
        display_name="Reverse Order",
        description="Reverse page sequence across the entire document.",
    )
    registry.register(
        "delete",
        delete_pages,
        kind="modifying",
        display_name="Delete Pages",
        description="Delete specified pages from the document.",
    )
    registry.register(
        "merge",
        merge_pdfs,
        kind="modifying",
        display_name="Merge PDFs",
        description="Merge two or more PDF files into a single document.",
    )
    registry.register(
        "watermark",
        apply_watermark,
        kind="modifying",
        display_name="Watermark",
        description="Apply custom text watermark with configurable opacity and rotation.",
    )
    registry.register(
        "reorder",
        reorder_pages,
        kind="modifying",
        display_name="Reorder Pages",
        description="Reorder pages according to a specified sequence.",
    )
    registry.register(
        "insert",
        insert_pages,
        kind="modifying",
        display_name="Insert Pages",
        description="Insert pages from another PDF file into the document.",
    )
    registry.register(
        "compress",
        compress_pdf,
        kind="modifying",
        display_name="Compress PDF",
        description="Shrink the PDF: re-save photos at the chosen quality and optimise its structure.",
    )
    registry.register(
        "export_text",
        export_text,
        kind="read_only",
        display_name="Export Text",
        description="Extract raw textual contents from all document pages.",
    )
    registry.register(
        "ocr",
        ocr_document,
        kind="read_only",
        display_name="Run OCR",
        description="Perform optical character recognition to extract text from scanned pages.",
    )
    registry.register(
        "images_to_pdf",
        images_to_pdf,
        kind="modifying",
        display_name="Images to PDF",
        description="Convert multiple image files into a single PDF document.",
    )
    registry.register(
        "image_to_pdf",
        images_to_pdf,
        kind="modifying",
        display_name="Images to PDF",
        description="Convert multiple image files into a single PDF document.",
    )
    registry.register(
        "pdf_to_images",
        pdf_to_images,
        kind="read_only",
        display_name="PDF to Images",
        description="Convert PDF pages into individual image files (PNG).",
    )
    registry.register(
        "split",
        split_pdf,
        kind="read_only",  # writes new files; the open PDF is not changed
        display_name="Split PDF",
        description="Split the PDF into separate files at the chosen pages.",
    )
