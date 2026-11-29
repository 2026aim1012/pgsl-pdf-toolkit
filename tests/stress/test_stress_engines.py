"""Stress tests: every PDF tool against awkward files and edge-case input.

The files come from pdf_factory.py (built fresh in a temp folder for each
run), so nothing big is stored in the repo. Run just these with:

    uv run pytest tests/stress -q
"""

from __future__ import annotations

import time
import warnings
from pathlib import Path

import pdf_factory as F
import pikepdf
import pytest
from PIL import Image

from pdf_toolkit.core import converter, page_ops
from pdf_toolkit.core import operations as ops
from pdf_toolkit.core.compressor import compress


def pages(path: Path) -> int:
    with pikepdf.open(path) as pdf:
        return len(pdf.pages)


@pytest.fixture(scope="module")
def files(tmp_path_factory) -> dict[str, Path]:
    folder = tmp_path_factory.mktemp("stress_inputs")
    return {
        "plain": F.plain(folder),
        "one": F.plain(folder, 1, "one.pdf"),
        "big300": F.plain(folder, 300, "big300.pdf"),
        "mixed": F.mixed(folder),
        "bookmarks": F.with_bookmarks(folder),
        "form": F.with_form_and_link(folder),
        "locked": F.encrypted(folder),
        "restricted": F.owner_locked(folder),
        "truncated": F.truncated(folder),
        "notpdf": F.not_a_pdf(folder),
        "empty": F.empty_file(folder),
        "unicode": F.unicode_named(folder),
        "photo": F.photo_pdf(folder),
        "photo_alpha": F.photo_pdf(folder, True),
    }


# Every tool that changes a PDF, as (name, call). `call(src, out)` runs it.
MODIFYING = {
    "rotate": lambda s, o: ops.rotate_pages(s, o, None, angle=90),
    "reverse": lambda s, o: ops.reverse_pages(s, o, None),
    "delete first": lambda s, o: ops.delete_pages(s, o, None, pages=[0]),
    "watermark": lambda s, o: ops.apply_watermark(s, o, None, text="DRAFT"),
    "compress": lambda s, o: compress(s, o, None, quality=60),
    "insert itself": lambda s, o: page_ops.insert_pages(
        s, o, None, insert_path=s, at=1
    ),
}
PAGES_AFTER = {"delete first": -1}


# ── Files that are odd but fine: every tool must work ──────────────


@pytest.mark.parametrize("tool", MODIFYING)
@pytest.mark.parametrize(
    "kind", ["mixed", "bookmarks", "form", "restricted", "truncated", "unicode"]
)
def test_every_tool_works_on_odd_but_valid_files(files, tmp_path, tool, kind):
    src = files[kind]
    before = src.read_bytes()
    out = tmp_path / "out.pdf"

    MODIFYING[tool](src, out)

    extra = pages(src) if tool == "insert itself" else 0
    assert pages(out) == pages(src) + PAGES_AFTER.get(tool, 0) + extra
    assert src.read_bytes() == before, "the input file must never change"


# ── Files that cannot be used: every tool must refuse, cleanly ─────


@pytest.mark.parametrize("tool", MODIFYING)
@pytest.mark.parametrize("kind", ["locked", "notpdf", "empty"])
def test_every_tool_refuses_unusable_files(files, tmp_path, tool, kind):
    with pytest.raises(Exception):  # noqa: B017 - any clear error is fine
        MODIFYING[tool](files[kind], tmp_path / "out.pdf")


@pytest.mark.parametrize("kind", ["locked", "notpdf", "empty"])
def test_read_only_tools_refuse_unusable_files(files, tmp_path, kind):
    with pytest.raises(Exception):  # noqa: B017
        ops.pdf_to_images(None, pdf=files[kind], out_dir=tmp_path, dpi=72)
    with pytest.raises(Exception):  # noqa: B017
        page_ops.split_pdf(None, src_path=files[kind], out_dir=tmp_path, starts=[2])
    with pytest.raises(Exception):  # noqa: B017
        ops.merge_pdfs(
            None, tmp_path / "m.pdf", None, files=[files["plain"], files[kind]]
        )


# ── Rotate / delete limits ────────────────────────────────────────


@pytest.mark.parametrize("angle", [90, 180, 270, -90, 360, 450])
def test_rotate_any_right_angle(files, tmp_path, angle):
    out = tmp_path / "r.pdf"
    ops.rotate_pages(files["plain"], out, None, angle=angle)
    with pikepdf.open(out) as pdf:
        assert int(pdf.pages[0].obj.get("/Rotate", 0)) % 90 == 0


@pytest.mark.parametrize("chosen", [list(range(10)), []])
def test_delete_refuses_all_or_nothing(files, tmp_path, chosen):
    with pytest.raises(ValueError):
        ops.delete_pages(files["plain"], tmp_path / "d.pdf", None, pages=chosen)


def test_delete_the_only_page_is_refused(files, tmp_path):
    with pytest.raises(ValueError, match="Cannot delete all pages"):
        ops.delete_pages(files["one"], tmp_path / "d.pdf", None, pages=[0])


# ── Big files ─────────────────────────────────────────────────────


def test_300_pages_reverse_reorder_merge(files, tmp_path):
    big = files["big300"]
    ops.reverse_pages(big, tmp_path / "rev.pdf", None)
    page_ops.reorder_pages(
        big, tmp_path / "ord.pdf", None, order=list(reversed(range(300)))
    )
    ops.merge_pdfs(None, tmp_path / "m.pdf", None, files=[big, big, big])
    assert pages(tmp_path / "m.pdf") == 900


def test_split_300_pages_into_300_files(files, tmp_path):
    made = page_ops.split_pdf(
        None, src_path=files["big300"], out_dir=tmp_path, starts=range(2, 301)
    )
    assert len(made) == 300
    assert all(pages(p) == 1 for p in made[:5])


# ── Form fields survive merge, split and insert ───────────────────


def _has_working_form(path: Path) -> bool:
    with pikepdf.open(path) as pdf:
        form = pdf.Root.get("/AcroForm")
        return form is not None and len(form.get("/Fields", [])) > 0


@pytest.mark.skipif(
    not hasattr(pikepdf.Pdf, "add_pages_from"), reason="needs pikepdf 10.14+"
)
def test_form_fields_survive_merge_split_insert(files, tmp_path):
    form, plain = files["form"], files["plain"]
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # pikepdf warns when it drops fields

        ops.merge_pdfs(None, tmp_path / "m.pdf", None, files=[plain, form])
        assert _has_working_form(tmp_path / "m.pdf")

        page_ops.insert_pages(plain, tmp_path / "i.pdf", None, insert_path=form, at=3)
        assert _has_working_form(tmp_path / "i.pdf")

        parts = page_ops.split_pdf(None, src_path=form, out_dir=tmp_path, starts=[2])
        assert _has_working_form(parts[0])  # the field is on page 1


def test_insert_puts_pages_in_the_right_place(files, tmp_path):
    # mixed.pdf page 6 is 50 x 50 points: easy to spot
    out = tmp_path / "i.pdf"
    page_ops.insert_pages(
        files["plain"], out, None, insert_path=files["mixed"], at=4, pages=[5]
    )
    with pikepdf.open(out) as pdf:
        widths = [round(float(p.mediabox[2] - p.mediabox[0])) for p in pdf.pages]
    assert len(widths) == 11
    assert widths[4] == 50 and widths.count(50) == 1


# ── Watermark ─────────────────────────────────────────────────────


def test_watermark_300_pages_is_quick_and_shares_one_picture(files, tmp_path):
    out = tmp_path / "wm.pdf"
    start = time.perf_counter()
    ops.apply_watermark(files["big300"], out, None, text="CONFIDENTIAL")
    took = time.perf_counter() - start

    assert took < 20, f"took {took:.1f} s (was ~100 s before the fix)"
    with pikepdf.open(out) as pdf:
        forms = {
            x.objgen
            for page in pdf.pages
            for _, x in page.Resources.XObject.items()
            if x.get("/PGSLWatermark", False)
        }
    assert len(forms) == 1, "all same-size pages should share one watermark"
    # and the file stays small: not 300 copies of a page-size picture
    assert out.stat().st_size < 3 * 1024 * 1024


def test_watermark_on_poster_size_page(tmp_path):
    poster = pikepdf.new()
    poster.add_blank_page(page_size=(3000, 3000))
    poster.save(tmp_path / "poster.pdf")
    ops.apply_watermark(
        tmp_path / "poster.pdf", tmp_path / "out.pdf", None, text="DRAFT"
    )
    assert pages(tmp_path / "out.pdf") == 1


@pytest.mark.parametrize(
    "text", ["multi\nline", "tab\tand   spaces", "  padded  ", "A" * 300]
)
def test_watermark_awkward_text(files, tmp_path, text):
    ops.apply_watermark(files["plain"], tmp_path / "wm.pdf", None, text=text)
    assert pages(tmp_path / "wm.pdf") == 10


def test_watermark_text_is_made_one_line():
    assert ops.clean_watermark_text("  TOP\nSECRET\t\tdraft ") == "TOP SECRET draft"


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_watermark_empty_text_is_refused(files, tmp_path, text):
    with pytest.raises(ValueError, match="cannot be empty"):
        ops.apply_watermark(files["plain"], tmp_path / "wm.pdf", None, text=text)


def test_watermark_says_which_letters_no_font_can_draw(monkeypatch):
    """Instead of printing empty boxes, the user is told what to change."""
    for name in ("_WATERMARK_FONTS", "_WIDE_FONTS", "_GURMUKHI_FONTS"):
        monkeypatch.setattr(ops, name, [])
    with pytest.raises(ValueError, match="No font on this computer.*ਗ"):
        ops._watermark_font("ਗੁਪਤ", 40)


def test_punjabi_watermark_gets_a_punjabi_font():
    found = [p for p in ops._GURMUKHI_FONTS + ops._WIDE_FONTS if p.is_file()]
    letters = [ops._font_letters(str(p)) or frozenset() for p in found]
    if not any(ord("ਗ") in known for known in letters):
        pytest.skip("no Punjabi font on this computer")
    font = ops._watermark_font("ਗੁਪਤ", 40)
    assert not ops._missing_letters(Path(font.path), "ਗੁਪਤ")


def test_rewatermark_mixed_sizes_replaces_not_stacks(files, tmp_path):
    once, twice = tmp_path / "1.pdf", tmp_path / "2.pdf"
    ops.apply_watermark(files["mixed"], once, None, text="ONE")
    ops.apply_watermark(once, twice, None, text="TWO")
    with pikepdf.open(twice) as pdf:
        for page in pdf.pages:
            ours = [
                x
                for _, x in page.Resources.XObject.items()
                if x.get("/PGSLWatermark", False)
            ]
            assert len(ours) == 1


# ── Compress ──────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["plain", "photo", "photo_alpha", "mixed", "form"])
@pytest.mark.parametrize("quality", [1, 50, 100])
def test_compress_never_makes_a_file_bigger(files, tmp_path, kind, quality):
    out = tmp_path / "c.pdf"
    compress(files[kind], out, None, quality=quality)
    assert out.stat().st_size <= files[kind].stat().st_size
    assert pages(out) == pages(files[kind])


def test_compress_keeps_transparency(files, tmp_path):
    out = tmp_path / "c.pdf"
    compress(files["photo_alpha"], out, None, quality=20)
    with pikepdf.open(out) as pdf:
        images = list(pdf.pages[0].Resources.XObject.values())
        assert any("/SMask" in img for img in images)


@pytest.mark.parametrize("quality", [0, 101])
def test_compress_rejects_bad_quality(files, tmp_path, quality):
    with pytest.raises(ValueError):
        compress(files["plain"], tmp_path / "c.pdf", None, quality=quality)


# ── PDF -> images, images -> PDF ──────────────────────────────────


def test_pdf_to_images_one_image_per_page_of_any_shape(files, tmp_path):
    made = ops.pdf_to_images(None, pdf=files["mixed"], out_dir=tmp_path, dpi=72)
    assert len(made) == pages(files["mixed"])


def test_pdf_to_images_caps_poster_pages(tmp_path, monkeypatch):
    """A 3000-point page at 600 DPI used to need gigabytes of memory."""
    monkeypatch.setattr(converter, "MAX_IMAGE_SIDE_PX", 800)
    poster = pikepdf.new()
    poster.add_blank_page(page_size=(3000, 1500))
    poster.save(tmp_path / "poster.pdf")

    made = ops.pdf_to_images(
        None, pdf=tmp_path / "poster.pdf", out_dir=tmp_path, dpi=600
    )

    with Image.open(made[0]) as img:
        assert max(img.size) <= 800
        assert img.size[0] == 2 * img.size[1]  # shape kept


@pytest.fixture(scope="module")
def pictures(tmp_path_factory) -> dict[str, Path]:
    return F.images(tmp_path_factory.mktemp("stress_images"))


@pytest.mark.parametrize(
    "kind", ["jpg", "png_alpha", "grey", "cmyk", "palette", "mono", "tiny", "webp"]
)
def test_images_to_pdf_handles_every_image_kind(pictures, tmp_path, kind):
    out = tmp_path / "img.pdf"
    ops.images_to_pdf(None, out, None, images=[pictures[kind]])
    assert pages(out) == 1


@pytest.mark.parametrize("size", [(1, 1), (20000, 300), (2, 900)])
def test_images_to_pdf_extreme_sizes(tmp_path, size):
    """Tiny icons and very long screenshots used to fail (PDF pages must be
    3 to 14400 points per side)."""
    picture = tmp_path / "odd.png"
    Image.new("RGB", size, "red").save(picture)
    out = tmp_path / "img.pdf"
    ops.images_to_pdf(None, out, None, images=[picture])
    with pikepdf.open(out) as pdf:
        box = pdf.pages[0].mediabox
        width, height = float(box[2] - box[0]), float(box[3] - box[1])
    assert 3 <= width <= 14400 and 3 <= height <= 14400


def test_images_to_pdf_broken_image_is_refused_without_leftovers(pictures, tmp_path):
    out = tmp_path / "img.pdf"
    with pytest.raises(Exception):  # noqa: B017
        ops.images_to_pdf(None, out, None, images=[pictures["jpg"], pictures["broken"]])
    assert not out.exists()
    assert not list(tmp_path.glob("*.part"))


# ── Text export ───────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["plain", "unicode", "restricted", "mixed"])
def test_export_text_returns_text(files, kind):
    assert isinstance(ops.export_text(None, src_path=files[kind]), str)


def test_export_text_reads_the_words(files):
    assert "Page 3" in ops.export_text(None, src_path=files["plain"])
