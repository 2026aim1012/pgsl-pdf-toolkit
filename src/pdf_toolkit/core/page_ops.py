"""
page_ops.py: page-level operations for FR-02 (reorder, insert and split pages).

Every operation follows the team's engine contract, so the Toolkit can run it
through ``session.apply(...)``:

    op(src, out, reporter, **options) -> None

    src       Path of the current working PDF (never modified)
    out       Path where the result must be written
    reporter  called as reporter(done, total) to move the progress bar;
              it raises Cancelled when the user presses Cancel.
              May be None (handy in tests).

Register them in the operations registry as:

    "reorder": reorder_pages,
    "insert":  insert_pages,

Split is different: it leaves the open PDF alone and writes NEW files, so it
is a read-only operation, run through ``session.run(...)``:

    split_pdf(reporter, src_path=..., out_dir=..., starts=[4, 9]) -> list[Path]
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from pathlib import Path

import pikepdf

Reporter = Callable[..., None]


def _report(reporter: Reporter | None, done: int, total: int) -> None:
    """Move the progress bar (and let Cancel stop us) if there is a reporter."""
    if reporter is not None:
        reporter(done, total)


def copy_pages(
    dest: pikepdf.Pdf, source: pikepdf.Pdf, pages: Sequence[int] | None = None
) -> None:
    """Add pages of `source` (0-based; None = all) to the end of `dest`.

    Uses pikepdf's add_pages_from when it exists (pikepdf 10.14+), because it
    also brings the fill-in form fields along. The plain pages.append() copy
    keeps the boxes visible but they stop working as form fields.
    """
    chosen = list(range(len(source.pages))) if pages is None else list(pages)
    if hasattr(dest, "add_pages_from"):
        dest.add_pages_from(source, chosen)
    else:  # older pikepdf
        for index in chosen:
            dest.pages.append(source.pages[index])


# ----------------------------------------------------------------------
#  Reorder
# ----------------------------------------------------------------------


def reorder_pages(
    src: Path, out: Path, reporter: Reporter | None = None, *, order: Sequence[int]
) -> None:
    """Write `src` to `out` with its pages in a new order.

    `order` lists the old page numbers (0-based) in their new order, and must
    use every page exactly once. Example for a 4-page PDF:

        order = [3, 0, 1, 2]   ->  old page 4 becomes the first page
    """
    order = list(order)

    with pikepdf.open(src) as pdf:
        count = len(pdf.pages)
        if sorted(order) != list(range(count)):
            raise ValueError(
                f"order must list every page from 0 to {count - 1} exactly once, "
                f"got {order}"
            )

        # Keep a handle on every page, take them all out, then put them back
        # in the new order. Moving the pages themselves (instead of copying
        # them) keeps bookmarks and links pointing at the right page.
        pages = list(pdf.pages)
        while len(pdf.pages) > 0:
            del pdf.pages[0]

        for done, old_index in enumerate(order, start=1):
            pdf.pages.append(pages[old_index])
            _report(reporter, done, count)

        pdf.save(out)


def move_pages_order(page_count: int, moving: Sequence[int], to: int) -> list[int]:
    """Build the `order` for reorder_pages when pages are dragged somewhere.

    `moving` = the pages being dragged (0-based, any order), `to` = the
    position in the ORIGINAL document they are dropped in front of
    (0 = before the first page, page_count = after the last page).
    The moved pages keep their relative order.

        move_pages_order(5, [3], 0)     -> [3, 0, 1, 2, 4]
        move_pages_order(5, [0, 1], 5)  -> [2, 3, 4, 0, 1]
    """
    if not 0 <= to <= page_count:
        raise ValueError(f"to must be between 0 and {page_count}, got {to}")
    moving_set = set(moving)
    if not moving_set or not all(0 <= p < page_count for p in moving_set):
        raise ValueError(f"moving must hold page numbers from 0 to {page_count - 1}")

    moved = sorted(moving_set)
    before = [p for p in range(to) if p not in moving_set]
    after = [p for p in range(to, page_count) if p not in moving_set]
    return before + moved + after


# ----------------------------------------------------------------------
#  Insert
# ----------------------------------------------------------------------


def insert_pages(
    src: Path,
    out: Path,
    reporter: Reporter | None = None,
    *,
    insert_path: Path,
    at: int,
    pages: Sequence[int] | None = None,
) -> None:
    """Write `src` to `out` with pages from another PDF inserted.

    insert_path  the PDF to take pages from (may be the same file as src)
    at           position for the first inserted page, 0-based:
                 0 = before page 1, len(src) = after the last page
    pages        which pages of insert_path to insert (0-based);
                 None = all of them, in order
    """
    with pikepdf.open(src) as pdf, pikepdf.open(insert_path) as other:
        count = len(pdf.pages)
        if not 0 <= at <= count:
            raise ValueError(f"at must be between 0 and {count}, got {at}")

        other_count = len(other.pages)
        chosen = list(range(other_count)) if pages is None else list(pages)
        if not chosen:
            raise ValueError("no pages chosen to insert")
        bad = [p for p in chosen if not 0 <= p < other_count]
        if bad:
            raise ValueError(
                f"{Path(insert_path).name} has {other_count} pages; "
                f"cannot insert page(s) {bad}"
            )

        # Copy the chosen pages (with what they use: fonts, images, form
        # fields) to the end, then move them to their place.
        copy_pages(pdf, other, chosen)
        pages = list(pdf.pages)
        new_order = pages[:at] + pages[count:] + pages[at:count]
        while len(pdf.pages) > 0:
            del pdf.pages[0]
        for done, page in enumerate(new_order, start=1):
            pdf.pages.append(page)
            _report(reporter, done, len(new_order))

        pdf.save(out)


# ----------------------------------------------------------------------
#  Split
# ----------------------------------------------------------------------
#
# The user types the pages where a NEW file should start, e.g. "4, 9".
# Each part runs up to the page before the next start, and the last part
# runs to the end. For a 12-page PDF, "4, 9" gives three files:
#
#     pages 1-3,  pages 4-8,  pages 9-12
#
# Page 1 always starts the first part, so typing it is allowed but changes
# nothing. Pages are counted from 1 here, the way people count them.


def parse_split_points(text: str, page_count: int) -> list[int]:
    """Turn what the user typed ("4, 9") into sorted start pages ([4, 9]).

    Numbers may be separated by commas, spaces or semicolons. Duplicates and
    a "1" are dropped. Raises ValueError with a message that can be shown
    to the user as it is.
    """
    if page_count < 2:
        raise ValueError("A PDF needs at least 2 pages to be split.")
    words = [w for w in re.split(r"[\s,;]+", text.strip()) if w]
    if not words:
        raise ValueError(
            f"Type the pages where each new file should start, e.g. 4, 9 "
            f"(any page from 2 to {page_count})."
        )
    starts: set[int] = set()
    for word in words:
        # isdecimal, not isdigit: "²" is a digit for Python but int() fails
        # on it, which showed "invalid literal for int() with base 10".
        # (Hindi and other decimal digits such as ४ still work.)
        if not word.isdecimal():
            raise ValueError(f"\u201c{word}\u201d is not a page number.")
        page = int(word)
        if page < 1 or page > page_count:
            raise ValueError(
                f"There is no page {page}: this PDF has {page_count} pages."
            )
        if page > 1:
            starts.add(page)
    if not starts:
        raise ValueError(
            f"Page 1 is always the start of the first file. Add at least one "
            f"page from 2 to {page_count} where a new file should start."
        )
    return sorted(starts)


def split_ranges(page_count: int, starts: Sequence[int]) -> list[tuple[int, int]]:
    """The (first, last) page of every part, counted from 1.

    split_ranges(12, [4, 9])  ->  [(1, 3), (4, 8), (9, 12)]
    """
    edges = [1, *sorted(set(starts)), page_count + 1]
    return [(edges[i], edges[i + 1] - 1) for i in range(len(edges) - 1)]


def _part_name(stem: str, number: int, first: int, last: int) -> str:
    """File name for one part, e.g. report_part2_pages4-8.pdf."""
    pages = f"page{first}" if first == last else f"pages{first}-{last}"
    return fit_file_name(stem, f"_part{number}_{pages}.pdf")


# File names may be at most 255 bytes on Linux and macOS (255 UTF-16 letters
# on Windows, which is never more). Keep some room for " (12)" from free_path.
_NAME_LIMIT = 240


def fit_file_name(stem: str, tail: str) -> str:
    """stem + tail, shortening the stem if needed so the name is allowed on
    every system. A PDF called with ~80 Hindi letters is fine, but adding
    "_part1_pages1-3.pdf" made a name too long, and Split failed."""
    while stem and len((stem + tail).encode("utf-8")) > _NAME_LIMIT:
        stem = stem[:-1]
    return (stem.rstrip() or "document") + tail


def free_path(path: Path) -> Path:
    """`path`, or `name (2).pdf`, `name (3).pdf`... if it already exists,
    so splitting twice never overwrites earlier files."""
    if not path.exists():
        return path
    n = 2
    while True:
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        if not candidate.exists():
            return candidate
        n += 1


def split_pdf(
    reporter: Reporter | None = None,
    *,
    src_path: Path | str | None = None,
    out_dir: Path | str | None = None,
    starts: Sequence[int] = (),
    stem: str | None = None,
    **_: object,
) -> list[Path]:
    """Split the PDF at `starts` (1-based start pages) into separate files.

    src_path  the PDF to split (the Session fills in the open one)
    out_dir   folder for the new files (created if missing)
    starts    pages where a new file starts, e.g. [4, 9]
    stem      first part of the new file names; defaults to the PDF's name

    Returns the new files, in page order. The PDF itself is never changed.
    """
    if src_path is None or out_dir is None:
        raise ValueError("Split needs a PDF and a folder to save the parts in.")
    src = Path(src_path)
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    name = stem or src.stem

    with pikepdf.open(src) as pdf:
        count = len(pdf.pages)
        # Re-check, in case the PDF changed since the user typed the pages
        parse_split_points(" ".join(str(p) for p in starts) or "1", count)
        ranges = split_ranges(count, starts)

        written: list[Path] = []
        try:
            for number, (first, last) in enumerate(ranges, start=1):
                part = pikepdf.new()
                copy_pages(part, pdf, range(first - 1, last))
                target = free_path(folder / _part_name(name, number, first, last))
                part.save(target)
                written.append(target)
                _report(reporter, number, len(ranges))
        except BaseException:
            # Cancelled or failed half-way (disk full...): take back the
            # parts already written, so no half set of files is left behind
            for path in written:
                path.unlink(missing_ok=True)
            raise
    return written
