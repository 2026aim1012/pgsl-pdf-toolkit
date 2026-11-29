"""Builders for awkward PDFs and images used by the stress tests.

Every builder writes into the folder it is given and returns the path, so the
tests can run anywhere (pytest's tmp_path, or a scratch folder).
"""

from __future__ import annotations

from pathlib import Path

import pikepdf
from PIL import Image

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def _text_page(
    pdf: pikepdf.Pdf, width: float, height: float, label: str
) -> pikepdf.Page:
    """A page that draws `label` in Helvetica, so text tools have something to read."""
    font = pdf.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Font,
            Subtype=pikepdf.Name.Type1,
            BaseFont=pikepdf.Name.Helvetica,
        )
    )
    page = pikepdf.Page(
        pikepdf.Dictionary(
            Type=pikepdf.Name.Page,
            MediaBox=[0, 0, width, height],
            Resources=pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font)),
        )
    )
    page.obj.Contents = pdf.make_stream(
        f"BT /F1 24 Tf 20 {height / 2:.0f} Td ({label}) Tj ET".encode()
    )
    return page


def plain(folder: Path, pages: int = 10, name: str = "plain.pdf") -> Path:
    """`pages` Letter pages, each reading "Page N"."""
    pdf = pikepdf.new()
    for i in range(pages):
        pdf.pages.append(_text_page(pdf, 612, 792, f"Page {i + 1}"))
    path = folder / name
    pdf.save(path)
    return path


def mixed(folder: Path) -> Path:
    """Pages of different sizes and rotations, one with an offset MediaBox."""
    pdf = pikepdf.new()
    specs = [
        (595, 842, 0),  # A4 portrait
        (842, 595, 0),  # A4 landscape
        (612, 792, 90),  # rotated 90
        (612, 792, 180),
        (612, 792, 270),
        (50, 50, 0),  # tiny
        (3000, 3000, 0),  # very large
    ]
    for i, (w, h, rot) in enumerate(specs):
        page = _text_page(pdf, w, h, f"Mixed {i + 1}")
        if rot:
            page.obj.Rotate = rot
        pdf.pages.append(page)
    # A page whose MediaBox does not start at 0,0
    page = _text_page(pdf, 612, 792, "Offset box")
    page.obj.MediaBox = [100, 100, 712, 892]
    pdf.pages.append(page)
    path = folder / "mixed.pdf"
    pdf.save(path)
    return path


def with_bookmarks(folder: Path, pages: int = 6) -> Path:
    """A PDF with one bookmark per page."""
    path = plain(folder, pages, "bookmarks.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        with pdf.open_outline() as outline:
            for i in range(pages):
                outline.root.append(pikepdf.OutlineItem(f"Chapter {i + 1}", i))
        pdf.save(path)
    return path


def with_form_and_link(folder: Path) -> Path:
    """A 3-page PDF with a fillable text field and a link annotation."""
    path = plain(folder, 3, "form.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        field = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Annot,
                Subtype=pikepdf.Name.Widget,
                FT=pikepdf.Name.Tx,
                T=pikepdf.String("name"),
                V=pikepdf.String("Harsh"),
                Rect=[100, 100, 300, 130],
                P=pdf.pages[0].obj,
            )
        )
        link = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Annot,
                Subtype=pikepdf.Name.Link,
                Rect=[100, 200, 300, 230],
                A=pikepdf.Dictionary(
                    S=pikepdf.Name.URI, URI=pikepdf.String("https://example.com")
                ),
            )
        )
        pdf.pages[0].obj.Annots = pdf.make_indirect([field, link])
        pdf.Root.AcroForm = pdf.make_indirect(pikepdf.Dictionary(Fields=[field]))
        pdf.save(path)
    return path


def encrypted(folder: Path, user_password: str = "secret") -> Path:
    """Needs a password to open at all."""
    path = plain(folder, 3, "locked.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.save(path, encryption=pikepdf.Encryption(user=user_password, owner="owner"))
    return path


def owner_locked(folder: Path) -> Path:
    """Opens without a password, but has an owner password and restrictions."""
    path = plain(folder, 3, "restricted.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.save(
            path,
            encryption=pikepdf.Encryption(
                user="",
                owner="owner",
                allow=pikepdf.Permissions(extract=False, modify_other=False),
            ),
        )
    return path


def truncated(folder: Path) -> Path:
    """A real PDF cut in half (a broken download)."""
    good = plain(folder, 5, "good_for_cut.pdf")
    data = good.read_bytes()
    path = folder / "truncated.pdf"
    path.write_bytes(data[: len(data) // 2])
    return path


def not_a_pdf(folder: Path) -> Path:
    path = folder / "notes.pdf"
    path.write_text("This is a text file with a .pdf name.\n")
    return path


def empty_file(folder: Path) -> Path:
    path = folder / "empty.pdf"
    path.write_bytes(b"")
    return path


def unicode_named(folder: Path) -> Path:
    """Hindi, accents, CJK and spaces in the file name."""
    return plain(folder, 4, "रिपोर्ट – résumé 文件 (final).pdf")


def photo_pdf(folder: Path, transparent: bool = False) -> Path:
    """One page holding a 600x400 photo-like image (optionally with transparency)."""
    image = Image.effect_noise((600, 400), 60).convert("RGB")
    image = Image.merge(
        "RGB",
        (
            image.getchannel(0),
            Image.linear_gradient("L").resize((600, 400)),
            image.getchannel(0),
        ),
    )
    if transparent:
        image.putalpha(Image.radial_gradient("L").resize((600, 400)))
    src = folder / ("photo_rgba.png" if transparent else "photo.png")
    image.save(src)
    # Pillow writes the PDF; transparency is stored as a soft mask
    path = folder / ("photo_transparent.pdf" if transparent else "photo.pdf")
    if transparent:
        _png_to_pdf_with_smask(src, path)
    else:
        image.save(path, "PDF", resolution=72)
    return path


def _png_to_pdf_with_smask(png: Path, out: Path) -> None:
    import zlib

    image = Image.open(png).convert("RGBA")
    rgb, alpha = image.convert("RGB"), image.getchannel("A")
    pdf = pikepdf.new()
    smask = pikepdf.Stream(pdf, zlib.compress(alpha.tobytes()))
    smask.stream_dict.update(
        pikepdf.Dictionary(
            Type=pikepdf.Name.XObject,
            Subtype=pikepdf.Name.Image,
            Width=image.width,
            Height=image.height,
            ColorSpace=pikepdf.Name.DeviceGray,
            BitsPerComponent=8,
            Filter=pikepdf.Name.FlateDecode,
        )
    )
    img = pikepdf.Stream(pdf, zlib.compress(rgb.tobytes()))
    img.stream_dict.update(
        pikepdf.Dictionary(
            Type=pikepdf.Name.XObject,
            Subtype=pikepdf.Name.Image,
            Width=image.width,
            Height=image.height,
            ColorSpace=pikepdf.Name.DeviceRGB,
            BitsPerComponent=8,
            Filter=pikepdf.Name.FlateDecode,
            SMask=smask,
        )
    )
    page = pikepdf.Page(
        pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 600, 400])
    )
    page.obj.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=img))
    page.obj.Contents = pdf.make_stream(b"q 600 0 0 400 0 0 cm /Im0 Do Q")
    pdf.pages.append(page)
    pdf.save(out)


def images(folder: Path) -> dict[str, Path]:
    """Image files of every awkward kind, for Images -> PDF."""
    out: dict[str, Path] = {}
    Image.new("RGB", (800, 600), (200, 50, 50)).save(p := folder / "rgb.jpg")
    out["jpg"] = p
    Image.new("RGBA", (400, 400), (0, 0, 255, 120)).save(
        p := folder / "transparent.png"
    )
    out["png_alpha"] = p
    Image.new("L", (300, 300), 128).save(p := folder / "grey.png")
    out["grey"] = p
    Image.new("CMYK", (300, 300), (0, 100, 100, 0)).save(p := folder / "cmyk.jpg")
    out["cmyk"] = p
    Image.new("P", (200, 200)).save(p := folder / "palette.png")
    out["palette"] = p
    Image.new("1", (200, 200)).save(p := folder / "mono.png")
    out["mono"] = p
    Image.new("RGB", (1, 1)).save(p := folder / "tiny.png")
    out["tiny"] = p
    Image.new("RGB", (6000, 4000), (10, 120, 10)).save(
        p := folder / "huge.jpg", quality=50
    )
    out["huge"] = p
    Image.new("RGB", (300, 300)).save(p := folder / "photo.webp")
    out["webp"] = p
    (p := folder / "broken.png").write_bytes(b"\x89PNG not really")
    out["broken"] = p
    return out


def _photo_stream(pdf: pikepdf.Pdf, colorspace) -> pikepdf.Stream:
    """A 1200 x 900 photo-like picture, stored losslessly (Flate)."""
    import zlib

    noise = Image.effect_noise((1200, 900), 25).convert("L")
    ramp = Image.linear_gradient("L").resize((1200, 900))
    picture = Image.merge(
        "RGB", (noise, ramp, ramp.transpose(Image.Transpose.FLIP_LEFT_RIGHT))
    )
    stream = pikepdf.Stream(pdf, zlib.compress(picture.tobytes()))
    stream.stream_dict.update(
        pikepdf.Dictionary(
            Type=pikepdf.Name.XObject,
            Subtype=pikepdf.Name.Image,
            Width=1200,
            Height=900,
            ColorSpace=colorspace,
            BitsPerComponent=8,
            Filter=pikepdf.Name.FlateDecode,
        )
    )
    return stream


def photo_with_profile(folder: Path) -> Path:
    """A photo with an ICC colour profile, as cameras, scanners and Office
    save them ([/ICCBased ...] colour space)."""
    from PIL import ImageCms

    pdf = pikepdf.new()
    profile = pikepdf.Stream(
        pdf, ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    )
    profile.stream_dict.N = 3
    photo = _photo_stream(
        pdf, pikepdf.Array([pikepdf.Name.ICCBased, pdf.make_indirect(profile)])
    )
    page = pikepdf.Page(
        pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 612, 792])
    )
    page.obj.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=photo))
    page.obj.Contents = pdf.make_stream(b"q 500 0 0 375 50 200 cm /Im0 Do Q")
    pdf.pages.append(page)
    path = folder / "photo_profile.pdf"
    pdf.save(path)
    return path


def photo_in_form(folder: Path) -> Path:
    """A photo drawn through a form XObject, the way Word, LibreOffice and
    many scanners place pictures."""
    pdf = pikepdf.new()
    photo = _photo_stream(pdf, pikepdf.Name.DeviceRGB)
    form = pikepdf.Stream(pdf, b"q 500 0 0 375 0 0 cm /Im0 Do Q")
    form.stream_dict.update(
        pikepdf.Dictionary(
            Type=pikepdf.Name.XObject,
            Subtype=pikepdf.Name.Form,
            BBox=[0, 0, 612, 792],
            Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=photo)),
        )
    )
    page = pikepdf.Page(
        pikepdf.Dictionary(Type=pikepdf.Name.Page, MediaBox=[0, 0, 612, 792])
    )
    page.obj.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Fm0=form))
    page.obj.Contents = pdf.make_stream(b"q 1 0 0 1 50 200 cm /Fm0 Do Q")
    pdf.pages.append(page)
    path = folder / "photo_in_form.pdf"
    pdf.save(path)
    return path
