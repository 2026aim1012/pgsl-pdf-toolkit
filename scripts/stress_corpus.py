"""Run every tool of the app over a folder of real-world PDFs (stress test).

    uv run python scripts/stress_corpus.py <pdf folder> <work folder>

For each PDF it does what the app does when the file is opened (count the
pages with PDFium, draw the preview), then runs every tool on it and checks
that each result opens and has the right number of pages. It writes one line
of JSON per PDF to <work folder>/results.jsonl and prints a summary: crashes,
hangs, broken results, and the message a user would see for each failure.

Each PDF runs in a child process with a time limit, so a PDF that crashes or
hangs a library is recorded and the run goes on with the next one. Run it
with a memory limit if the files are not trusted, e.g. on Linux:

    systemd-run --user --scope -p MemoryMax=2G -p MemorySwapMax=0 \\
        uv run python scripts/stress_corpus.py pdfs work

Round 2 used the 664 PDFs under 600 KB from the pdf.js test suite
(https://github.com/mozilla/pdf.js/tree/master/test/pdfs), many of them
broken on purpose. Download them into an empty folder of their own; they
are not stored in this repository. See docs/STRESS_TEST_ROUND2.md.
"""

from __future__ import annotations

import collections
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

SECONDS_PER_PDF = 150  # no progress for this long = a hang


def drive(pdf_dir: Path, work: Path) -> None:
    """Start workers until every PDF has a result, then print a summary."""
    work.mkdir(parents=True, exist_ok=True)
    results = work / "results.jsonl"
    progress = work / "progress.txt"
    files = sorted(p for p in pdf_dir.iterdir() if p.suffix.lower() == ".pdf")
    done = set()
    if results.exists():
        done = {
            json.loads(line)["file"]
            for line in results.read_text().splitlines()
            if line
        }
    start = 0
    while True:
        while start < len(files) and files[start].name in done:
            start += 1
        if start >= len(files):
            break
        progress.write_text("")
        command = [
            sys.executable,
            __file__,
            "--worker",
            str(pdf_dir),
            str(work),
            str(start),
        ]
        with (work / "worker_stderr.txt").open("ab") as stderr:
            worker = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=stderr)
            last_text, last_change = "", time.monotonic()
            while worker.poll() is None:
                time.sleep(1)
                text = progress.read_text()
                if text != last_text:
                    last_text, last_change = text, time.monotonic()
                elif time.monotonic() - last_change > SECONDS_PER_PDF:
                    worker.kill()
                    worker.wait()
        if worker.returncode == 0:
            break
        lines = [line for line in progress.read_text().splitlines() if line]
        name, _, tool = (lines[-1] if lines else "|").partition("|")
        kind = (
            "hang" if worker.returncode == -9 else f"crash (exit {worker.returncode})"
        )
        with results.open("a") as out:
            out.write(json.dumps({"file": name, "fatal": kind, "tool": tool}) + "\n")
        print(f"  {kind} on {name} during {tool}; going on", flush=True)
        done.add(name)
        start = next((i for i, f in enumerate(files) if f.name == name), start) + 1
    summarise(results)


def summarise(results: Path) -> None:
    records = [json.loads(line) for line in results.read_text().splitlines() if line]
    fatal = [r for r in records if "fatal" in r]
    refused = [r for r in records if "open" in r]
    runs = ok = 0
    messages: collections.Counter[str] = collections.Counter()
    broken = []
    for record in records:
        for tool, entry in record.get("tools", {}).items():
            runs += 1
            ok += bool(entry.get("ok"))
            if not entry.get("ok"):
                messages[entry.get("friendly", "?")] += 1
            if entry.get("bad_output"):
                broken.append((record["file"], tool, entry["bad_output"]))
    print(
        f"{len(records)} PDFs: {len(fatal)} crashes or hangs, {len(refused)} refused when opened"
    )
    print(
        f"{runs} tool runs: {ok} worked, {runs - ok} refused, {len(broken)} broken results"
    )
    print("messages users see:", dict(messages))
    for item in fatal + broken:
        print("  PROBLEM:", item)


def worker(pdf_dir: Path, work: Path, start: int) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import pikepdf
    import pypdfium2 as pdfium
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from pdf_toolkit.core import operations as ops
    from pdf_toolkit.core import page_ops
    from pdf_toolkit.core.numbering import page_numbers
    from pdf_toolkit.core.pdfium_lock import PDFIUM_LOCK
    from pdf_toolkit.gui.preview import render_page
    from pdf_toolkit.gui.session import count_pages
    from pdf_toolkit.gui.toolkit import friendly_error

    results, progress = work / "results.jsonl", work / "progress.txt"
    files = sorted(p for p in pdf_dir.iterdir() if p.suffix.lower() == ".pdf")

    def pages_of(path: Path) -> int:
        with PDFIUM_LOCK:
            doc = pdfium.PdfDocument(str(path))
            try:
                return len(doc)
            finally:
                doc.close()

    def check(pdf: Path) -> dict:
        """Open `pdf` like the app does, then run every tool on it."""
        record: dict = {"file": pdf.name, "size": pdf.stat().st_size, "tools": {}}
        out = work / "out"
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)

        def run(tool, job, expect_pages=None, result=None):
            with progress.open("a") as log:
                log.write(f"{pdf.name}|{tool}\n")
            started = time.perf_counter()
            try:
                job()
                entry = {"ok": True}
                if result is not None:
                    try:
                        got = pages_of(result)
                        if expect_pages is not None and got != expect_pages:
                            entry["bad_output"] = (
                                f"{got} pages, expected {expect_pages}"
                            )
                    except Exception as e:  # noqa: BLE001
                        entry["bad_output"] = f"result does not open: {e}"[:200]
                    if tool == "compress":
                        entry["ratio"] = round(
                            result.stat().st_size / pdf.stat().st_size, 3
                        )
            except Exception as e:  # noqa: BLE001 - a refused file is a result
                entry = {
                    "ok": False,
                    "error": f"{type(e).__name__}: {e}"[:240],
                    "friendly": friendly_error(str(e))[0],
                    "where": traceback.extract_tb(e.__traceback__)[-1].name,
                }
            entry["seconds"] = round(time.perf_counter() - started, 2)
            record["tools"][tool] = entry

        def preview():
            with PDFIUM_LOCK:
                doc = pdfium.PdfDocument(pdf.read_bytes())
            try:
                render_page(doc, 0, 60, 80)
                render_page(doc, 0, 700, 900)
            finally:
                with PDFIUM_LOCK:
                    doc.close()

        def o(name: str) -> Path:
            return out / f"{name}.pdf"

        with progress.open("a") as log:
            log.write(f"{pdf.name}|open\n")
        try:
            n = count_pages(pdf)  # what Session.open does
        except Exception as e:  # noqa: BLE001
            record["open"] = friendly_error(f"Could not open {pdf.name}: {e}")[0]
            try:
                with pikepdf.open(pdf) as other:
                    record["pikepdf_pages"] = len(other.pages)
            except Exception as e2:  # noqa: BLE001
                record["pikepdf_error"] = type(e2).__name__
            return record

        order = list(range(n))[::-1]
        run("preview", preview)
        run(
            "rotate",
            lambda: ops.rotate_pages(pdf, o("rotate"), None, angle=90),
            n,
            o("rotate"),
        )
        run(
            "reverse",
            lambda: ops.reverse_pages(pdf, o("reverse"), None),
            n,
            o("reverse"),
        )
        run(
            "reorder",
            lambda: page_ops.reorder_pages(pdf, o("reorder"), None, order=order),
            n,
            o("reorder"),
        )
        if n > 1:
            run(
                "delete",
                lambda: ops.delete_pages(pdf, o("delete"), None, pages=[0]),
                n - 1,
                o("delete"),
            )
            run(
                "split",
                lambda: page_ops.split_pdf(
                    None, src_path=pdf, out_dir=out / "split", starts=[2]
                ),
            )
        run(
            "watermark",
            lambda: ops.apply_watermark(pdf, o("watermark"), None, text="CONFIDENTIAL"),
            n,
            o("watermark"),
        )
        run(
            "page_numbers",
            lambda: page_numbers(pdf, o("page_numbers"), None),
            n,
            o("page_numbers"),
        )
        run(
            "compress",
            lambda: ops.compress_pdf(pdf, o("compress"), None, quality=50),
            n,
            o("compress"),
        )
        run(
            "merge",
            lambda: ops.merge_pdfs(None, o("merge"), None, files=[pdf, pdf]),
            2 * n,
            o("merge"),
        )
        run(
            "insert",
            lambda: page_ops.insert_pages(
                pdf, o("insert"), None, insert_path=pdf, at=n
            ),
            2 * n,
            o("insert"),
        )
        run("export_text", lambda: ops.export_text(None, src_path=pdf))
        if n <= 60:
            run(
                "pdf_to_images",
                lambda: ops.pdf_to_images(None, pdf, out / "img", dpi=72),
            )
        return record

    for pdf in files[start:]:
        record = check(pdf)
        with results.open("a") as log:
            log.write(json.dumps(record) + "\n")
    shutil.rmtree(work / "out", ignore_errors=True)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--worker":
        worker(Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]))
    elif len(sys.argv) == 3:
        drive(Path(sys.argv[1]), Path(sys.argv[2]))
    else:
        sys.exit(__doc__)
