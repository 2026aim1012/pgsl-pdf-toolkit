"""Split one PDF into several files at the pages the user types.

Run with:  uv run pytest tests/unit/test_split.py -v
"""

from pathlib import Path

import pikepdf
import pytest

from pdf_toolkit.core.page_ops import parse_split_points, split_pdf, split_ranges
from pdf_toolkit.core.registry import get_default_registry


def make_pdf(path: Path, pages: int) -> Path:
    """A PDF whose page i is (200 + i) points wide, so pages can be told apart."""
    pdf = pikepdf.new()
    for i in range(pages):
        pdf.add_blank_page(page_size=(200 + i, 300))
    pdf.save(path)
    return path


def widths(path: Path) -> list[int]:
    """Which original pages a file holds (0-based), read from the page widths."""
    with pikepdf.open(path) as pdf:
        return [int(page.mediabox[2]) - 200 for page in pdf.pages]


# ----- what the user types -----


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("4, 9", [4, 9]),
        ("9 4", [4, 9]),  # any order
        ("4;9", [4, 9]),
        ("4,,9 ; 4", [4, 9]),  # repeats and extra separators are fine
        ("1, 5", [5]),  # page 1 always starts the first file
        ("12", [12]),  # last page on its own
    ],
)
def test_parse_split_points(typed, expected):
    assert parse_split_points(typed, 12) == expected


@pytest.mark.parametrize(
    ("typed", "message"),
    [
        ("", "Type the pages"),
        ("abc", "not a page number"),
        ("4, x", "not a page number"),
        ("13", "There is no page 13"),
        ("0", "There is no page 0"),
        ("1", "Page 1 is always the start"),
    ],
)
def test_bad_input_says_what_is_wrong(typed, message):
    with pytest.raises(ValueError, match=message):
        parse_split_points(typed, 12)


def test_one_page_pdf_cannot_be_split():
    with pytest.raises(ValueError, match="at least 2 pages"):
        parse_split_points("1", 1)


def test_split_ranges():
    assert split_ranges(12, [4, 9]) == [(1, 3), (4, 8), (9, 12)]
    assert split_ranges(12, [12]) == [(1, 11), (12, 12)]
    assert split_ranges(3, [2, 3]) == [(1, 1), (2, 2), (3, 3)]


# ----- the files it writes -----


def test_split_writes_one_file_per_part(tmp_path):
    src = make_pdf(tmp_path / "report.pdf", 12)
    calls = []

    files = split_pdf(
        lambda done, total: calls.append((done, total)),
        src_path=src,
        out_dir=tmp_path / "parts",
        starts=[4, 9],
    )

    assert [f.name for f in files] == [
        "report_part1_pages1-3.pdf",
        "report_part2_pages4-8.pdf",
        "report_part3_pages9-12.pdf",
    ]
    assert [widths(f) for f in files] == [
        [0, 1, 2],
        [3, 4, 5, 6, 7],
        [8, 9, 10, 11],
    ]
    assert calls[-1] == (3, 3)  # progress reached the end


def test_single_page_part_is_named_page_n(tmp_path):
    src = make_pdf(tmp_path / "doc.pdf", 5)

    files = split_pdf(None, src_path=src, out_dir=tmp_path, starts=[5])

    assert files[-1].name == "doc_part2_page5.pdf"


def test_original_is_not_changed(tmp_path):
    src = make_pdf(tmp_path / "doc.pdf", 6)
    before = src.read_bytes()

    split_pdf(None, src_path=src, out_dir=tmp_path / "out", starts=[3])

    assert src.read_bytes() == before


def test_splitting_twice_never_overwrites(tmp_path):
    src = make_pdf(tmp_path / "doc.pdf", 6)
    first = split_pdf(None, src_path=src, out_dir=tmp_path / "out", starts=[3])

    second = split_pdf(None, src_path=src, out_dir=tmp_path / "out", starts=[3])

    assert second[0].name == "doc_part1_pages1-2 (2).pdf"
    assert all(f.exists() for f in first + second)


def test_stem_names_the_files(tmp_path):
    """The Session splits a temp copy, so the Toolkit passes the real name."""
    src = make_pdf(tmp_path / "tmp1234.pdf", 4)

    files = split_pdf(None, src_path=src, out_dir=tmp_path, starts=[2], stem="Invoice")

    assert files[0].name == "Invoice_part1_page1.pdf"


def test_bad_starts_are_refused(tmp_path):
    src = make_pdf(tmp_path / "doc.pdf", 4)
    with pytest.raises(ValueError):
        split_pdf(None, src_path=src, out_dir=tmp_path, starts=[9])
    with pytest.raises(ValueError):
        split_pdf(None, src_path=src, out_dir=tmp_path, starts=[])


# ----- how the Toolkit reaches it -----


def test_registered_as_read_only_and_given_the_open_pdf(tmp_path):
    registry = get_default_registry()
    assert registry.get_info("split").kind == "read_only"

    src = make_pdf(tmp_path / "open.pdf", 4)

    class FakeSession:
        current = src

    split = registry.bind_session(FakeSession())["split"]
    # This is exactly how Session.run calls it: reporter first, then options
    files = split(None, out_dir=tmp_path / "parts", starts=[3], stem="open")

    assert [f.name for f in files] == [
        "open_part1_pages1-2.pdf",
        "open_part2_pages3-4.pdf",
    ]
