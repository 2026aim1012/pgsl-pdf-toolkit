"""
benchmark.py
------------
Developer-only worker for the device capacity benchmark
(scripts/device_capacity.py). The app never runs this by itself: only when it
is started with the flag below, by the benchmark runner.

    <built app> --pgsl-benchmark-worker <work folder>/jobs/<name>.json
    python -m pdf_toolkit.devtools.benchmark <work folder>/jobs/<name>.json

Each job names ONE operation from OPERATIONS. The worker runs it with the same
code the app uses (the core engines, the Session with its background thread,
the real main window), checks the result (it opens, has the right number of
pages, pictures can be read...) and writes a result file the runner reads.
In the built app this measures the app exactly as people get it: the same
bundled Python, Qt, PDFium, qpdf and OCR models.

Safety, because it ships inside the app:
- Only the operations in OPERATIONS can run; nothing else can be started.
- It reads and writes only inside the job's work folder, and only when that
  folder holds the MARKER file the runner creates. It cannot be pointed at
  anyone's documents.
- It uses a throwaway settings file inside the work folder, so the app's
  real settings (window size, dark mode...) are never touched.
"""

from __future__ import annotations

import json
import os
import platform
import statistics
import sys
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

FLAG = "--pgsl-benchmark-worker"
MARKER = ".pgsl-benchmark"  # put in the work folder by the runner
SCHEMA = 1


class JobRefused(Exception):
    """The job file is not one the worker may run."""


# ── measuring ─────────────────────────────────────────────────────────────


def peak_memory_bytes() -> int | None:
    """Highest memory use of this process so far (resident set), in bytes."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        current = ctypes.windll.kernel32.GetCurrentProcess
        current.restype = wintypes.HANDLE  # without these, ctypes passes the
        get_info = ctypes.windll.psapi.GetProcessMemoryInfo  # 64-bit handle
        get_info.argtypes = [  # as a 32-bit int and the call fails
            wintypes.HANDLE,
            ctypes.POINTER(Counters),
            wintypes.DWORD,
        ]
        get_info.restype = wintypes.BOOL
        if get_info(current(), ctypes.byref(counters), counters.cb):
            return int(counters.PeakWorkingSetSize)
        return None
    if sys.platform.startswith("linux"):
        # Not ru_maxrss: on Linux it keeps the parent's size across fork and
        # exec, so every worker would report at least the runner's memory
        try:
            for line in Path("/proc/self/status").read_text().splitlines():
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) * 1024  # kB
        except (OSError, ValueError, IndexError):
            return None
        return None
    try:
        import resource
    except ImportError:
        return None
    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)  # macOS: bytes


def stats_ms(seconds: list[float]) -> dict[str, float]:
    """Median, 95th percentile and maximum of durations, in milliseconds."""
    if not seconds:
        return {}
    ms = sorted(s * 1000 for s in seconds)
    p95 = ms[min(len(ms) - 1, round(0.95 * (len(ms) - 1)))]
    return {
        "count": len(ms),
        "median_ms": round(statistics.median(ms), 2),
        "p95_ms": round(p95, 2),
        "max_ms": round(ms[-1], 2),
    }


class CountingReporter:
    """A progress reporter like the Session's: counts updates, never cancels."""

    def __init__(self) -> None:
        self.updates = 0

    def __call__(self, done: int, total: int, msg: str = "") -> None:
        self.updates += 1

    def set_message(self, msg: str) -> None:
        pass

    def check_cancelled(self) -> None:
        pass

    is_cancelled = False


# ── checking results ──────────────────────────────────────────────────────


def check_pdf(path: Path, expect_pages: int | None) -> dict[str, Any]:
    """Does the PDF open in qpdf and PDFium, with the right page count and
    sensible page sizes, and does its first page draw?"""
    import pikepdf
    import pypdfium2 as pdfium

    from pdf_toolkit.core.pdfium_lock import PDFIUM_LOCK, render_to_pil

    problems: list[str] = []
    report: dict[str, Any] = {"file": path.name}
    if not path.is_file() or path.stat().st_size == 0:
        return {**report, "ok": False, "problems": ["no output file, or it is empty"]}
    report["bytes"] = path.stat().st_size
    with pikepdf.open(path) as pdf:
        pages = len(pdf.pages)
        bad_boxes = 0
        for page in pdf.pages[:200]:  # enough to catch a broken tool
            box = [float(v) for v in page.mediabox]
            if abs(box[2] - box[0]) < 1 or abs(box[3] - box[1]) < 1:
                bad_boxes += 1
    report["pages"] = pages
    if expect_pages is not None and pages != expect_pages:
        problems.append(f"{pages} pages, expected {expect_pages}")
    if bad_boxes:
        problems.append(f"{bad_boxes} pages without a sensible size")
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(path))
        try:
            if len(doc) != pages:
                problems.append(f"PDFium sees {len(doc)} pages, qpdf {pages}")
            if len(doc):
                page = doc[0]
                try:
                    image = render_to_pil(page, 0.2)
                    if image.size[0] < 1 or image.size[1] < 1:
                        problems.append("first page draws as nothing")
                finally:
                    page.close()
        finally:
            doc.close()
    return {**report, "ok": not problems, "problems": problems}


def check_images(paths: list[Path], expect_count: int | None) -> dict[str, Any]:
    from PIL import Image

    problems: list[str] = []
    if expect_count is not None and len(paths) != expect_count:
        problems.append(f"{len(paths)} pictures, expected {expect_count}")
    unreadable = 0
    for path in paths:
        try:
            with Image.open(path) as image:
                image.verify()
        except Exception:  # noqa: BLE001 - counted as a broken picture
            unreadable += 1
    if unreadable:
        problems.append(f"{unreadable} pictures cannot be read")
    total = sum(p.stat().st_size for p in paths if p.is_file())
    return {
        "files": len(paths),
        "bytes": total,
        "ok": not problems,
        "problems": problems,
    }


# ── the operations ────────────────────────────────────────────────────────


class Job:
    """One job, its files resolved and checked to lie in the work folder."""

    def __init__(self, job_path: Path) -> None:
        job_path = Path(job_path).resolve()
        self.work = find_work_folder(job_path)
        data = json.loads(job_path.read_text(encoding="utf-8"))
        if data.get("schema") != SCHEMA:
            raise JobRefused("unknown job format")
        self.operation = str(data.get("operation", ""))
        if self.operation not in OPERATIONS:
            raise JobRefused(f"unknown operation {self.operation!r}")
        self.inputs = [self.inside(p) for p in data.get("inputs", [])]
        self.output = self.inside(data.get("output", f"out/{job_path.stem}"))
        self.result = self.inside(data.get("result", f"results/{job_path.stem}.json"))
        self.options: dict[str, Any] = dict(data.get("options", {}))
        self.expect_pages = data.get("expect_pages")

    def inside(self, relative: str) -> Path:
        path = (self.work / relative).resolve()
        if not path.is_relative_to(self.work):
            raise JobRefused(f"{relative!r} is outside the work folder")
        return path

    def pdf_out(self) -> Path:
        self.output.mkdir(parents=True, exist_ok=True)
        return self.output / "result.pdf"


def find_work_folder(job_path: Path) -> Path:
    """The folder with the runner's marker file, at most two levels up."""
    for folder in (job_path.parent, job_path.parent.parent):
        if (folder / MARKER).is_file():
            return folder
    raise JobRefused("the job is not in a benchmark work folder")


def run_pdf_tool(job: Job, tool: Callable[..., Any], **options: Any) -> dict:
    reporter = CountingReporter()
    out = job.pdf_out()
    tool(job.inputs[0], out, reporter, **options)
    return {
        "progress_updates": reporter.updates,
        "validation": check_pdf(out, job.expect_pages),
        "input_bytes": job.inputs[0].stat().st_size,
    }


def op_rotate(job: Job) -> dict:
    from pdf_toolkit.core import operations as ops

    return run_pdf_tool(job, ops.rotate_pages, angle=int(job.options.get("angle", 90)))


def op_reverse(job: Job) -> dict:
    from pdf_toolkit.core import operations as ops

    return run_pdf_tool(job, ops.reverse_pages)


def op_reorder(job: Job) -> dict:
    """Moves the last tenth of the pages to the front, like a drag."""
    from pdf_toolkit.core import page_ops
    from pdf_toolkit.gui.session import count_pages

    pages = count_pages(job.inputs[0])
    cut = pages - max(1, pages // 10)
    order = list(range(cut, pages)) + list(range(cut))
    return run_pdf_tool(job, page_ops.reorder_pages, order=order)


def op_delete(job: Job) -> dict:
    """Deletes every other page."""
    from pdf_toolkit.core import operations as ops
    from pdf_toolkit.gui.session import count_pages

    pages = count_pages(job.inputs[0])
    return run_pdf_tool(job, ops.delete_pages, pages=list(range(0, pages, 2)))


def op_watermark(job: Job) -> dict:
    from pdf_toolkit.core import operations as ops

    text = str(job.options.get("text", "CONFIDENTIAL"))
    return run_pdf_tool(job, ops.apply_watermark, text=text, opacity=0.3, rotation=45)


def op_page_numbers(job: Job) -> dict:
    from pdf_toolkit.core.numbering import page_numbers

    numerals = str(job.options.get("numerals", "latin"))
    return run_pdf_tool(job, page_numbers, numerals=numerals)


def op_compress(job: Job) -> dict:
    from pdf_toolkit.core import operations as ops

    result = run_pdf_tool(
        job, ops.compress_pdf, quality=int(job.options.get("quality", 50))
    )
    size_in = job.inputs[0].stat().st_size
    size_out = result["validation"].get("bytes", 0)
    result["size_ratio"] = round(size_out / size_in, 4) if size_in else None
    return result


def op_insert(job: Job) -> dict:
    from pdf_toolkit.core import page_ops
    from pdf_toolkit.gui.session import count_pages

    reporter = CountingReporter()
    out = job.pdf_out()
    at = count_pages(job.inputs[0]) // 2
    page_ops.insert_pages(
        job.inputs[0], out, reporter, insert_path=job.inputs[1], at=at
    )
    return {"validation": check_pdf(out, job.expect_pages)}


def op_merge(job: Job) -> dict:
    from pdf_toolkit.core import operations as ops

    reporter = CountingReporter()
    out = job.pdf_out()
    ops.merge_pdfs(None, out, reporter, files=job.inputs)
    return {"validation": check_pdf(out, job.expect_pages)}


def op_split(job: Job) -> dict:
    """Splits into four parts."""
    from pdf_toolkit.core import page_ops
    from pdf_toolkit.gui.session import count_pages

    pages = count_pages(job.inputs[0])
    # 1-based first pages of parts 2, 3 and 4, e.g. 100 pages: 26, 51, 76
    starts = sorted({pages * k // 4 + 1 for k in (1, 2, 3)} & set(range(2, pages + 1)))
    job.output.mkdir(parents=True, exist_ok=True)
    parts = page_ops.split_pdf(
        CountingReporter(), src_path=job.inputs[0], out_dir=job.output, starts=starts
    )
    checks = [check_pdf(Path(p), None) for p in parts]
    total = sum(c.get("pages", 0) for c in checks)
    problems = [p for c in checks for p in c["problems"]]
    if job.expect_pages is not None and total != job.expect_pages:
        problems.append(f"parts hold {total} pages, expected {job.expect_pages}")
    if len(parts) != len(starts) + 1:
        problems.append(f"{len(parts)} parts, expected {len(starts) + 1}")
    return {
        "validation": {
            "parts": len(parts),
            "pages": total,
            "ok": not problems,
            "problems": problems,
        }
    }


def op_pdf_to_images(job: Job) -> dict:
    from pdf_toolkit.core import operations as ops

    job.output.mkdir(parents=True, exist_ok=True)
    reporter = CountingReporter()
    images = ops.pdf_to_images(
        reporter, job.inputs[0], job.output, dpi=int(job.options.get("dpi", 150))
    )
    return {"validation": check_images([Path(p) for p in images], job.expect_pages)}


def op_images_to_pdf(job: Job) -> dict:
    from pdf_toolkit.core import operations as ops

    out = job.pdf_out()
    ops.images_to_pdf(None, out, CountingReporter(), images=job.inputs)
    input_bytes = sum(p.stat().st_size for p in job.inputs)
    return {"input_bytes": input_bytes, "validation": check_pdf(out, len(job.inputs))}


def op_export_text(job: Job) -> dict:
    from pdf_toolkit.core import operations as ops

    text = ops.export_text(CountingReporter(), src_path=job.inputs[0])
    words = [w for w in job.options.get("expect_words", []) if w]
    found = sum(1 for w in words if w in text)
    problems = []
    if words and found < len(words):
        problems.append(f"found {found} of {len(words)} known words")
    return {
        "characters": len(text),
        "validation": {"ok": not problems, "problems": problems, "words_found": found},
    }


def op_ocr(job: Job) -> dict:
    """OCR; the score is the share of the words on the page it read back."""
    from pdf_toolkit.core import operations as ops

    text = ops.ocr_document(CountingReporter(), src_path=job.inputs[0])
    words = [w.lower() for w in job.options.get("expect_words", []) if w]
    flat = " ".join(text.lower().split())
    found = sum(1 for w in words if w in flat)
    score = round(found / len(words), 3) if words else None
    problems = []
    if score is not None and score < float(job.options.get("min_score", 0.5)):
        problems.append(f"read back only {found} of {len(words)} words")
    return {
        "characters": len(text),
        "word_score": score,
        "validation": {"ok": not problems, "problems": problems},
    }


def op_open(job: Job) -> dict:
    """What opening a file costs: the page count (PDFium) and a qpdf open."""
    import pikepdf

    from pdf_toolkit.gui.session import count_pages

    started = time.perf_counter()
    pages = count_pages(job.inputs[0])
    count_s = time.perf_counter() - started
    started = time.perf_counter()
    with pikepdf.open(job.inputs[0]) as pdf:
        qpdf_pages = len(pdf.pages)
    problems = [] if pages == qpdf_pages else [f"{pages} vs {qpdf_pages} pages"]
    if job.expect_pages is not None and pages != job.expect_pages:
        problems.append(f"{pages} pages, expected {job.expect_pages}")
    return {
        "count_pages_s": round(count_s, 4),
        "qpdf_open_s": round(time.perf_counter() - started, 4),
        "validation": {"ok": not problems, "problems": problems, "pages": pages},
    }


def gui_app(job: Job):
    """The QApplication for jobs that draw. The runner chooses the platform
    (offscreen unless the benchmark was asked to show real windows)."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([sys.argv[0]])
    return app


def op_render(job: Job) -> dict:
    """Draw pages the way the big preview does (preview.render_page)."""
    import pypdfium2 as pdfium

    from pdf_toolkit.core.pdfium_lock import PDFIUM_LOCK
    from pdf_toolkit.gui.preview import render_page

    app = gui_app(job)
    width = int(job.options.get("width", 900))
    height = int(job.options.get("height", 1200))
    limit = int(job.options.get("max_pages", 10**9))
    with PDFIUM_LOCK:
        doc = pdfium.PdfDocument(str(job.inputs[0]))
    times: list[float] = []
    blank = 0
    try:
        for index in range(min(len(doc), limit)):
            started = time.perf_counter()
            pixmap = render_page(doc, index, width, height)
            times.append(time.perf_counter() - started)
            blank += pixmap.isNull()
            app.processEvents()
    finally:
        with PDFIUM_LOCK:
            doc.close()
    problems = [f"{blank} pages drew nothing"] if blank else []
    return {
        "box": [width, height],
        "page_ms": stats_ms(times),
        "pages_per_s": round(len(times) / sum(times), 2) if times else None,
        "platform": app.platformName(),
        "validation": {"ok": not problems, "problems": problems, "pages": len(times)},
    }


def open_main_window(job: Job):
    """The real main window, with the job's PDF open and the first page drawn."""
    from PySide6.QtWidgets import QApplication

    from pdf_toolkit.gui.main_window import MainWindow, ensure_application_fonts
    from pdf_toolkit.gui.session import Session

    app = gui_app(job)
    ensure_application_fonts()
    started = time.perf_counter()
    session = Session()
    window = MainWindow(session=session)
    window.resize(1280, 720)
    window.show()
    for _ in range(5):
        QApplication.processEvents()
    window_s = time.perf_counter() - started
    started = time.perf_counter()
    if not session.open(job.inputs[0]):
        raise RuntimeError("the main window could not open the PDF")
    QApplication.processEvents()
    open_s = time.perf_counter() - started
    drawn = window.preview_panel.page_label.pixmap()
    return (
        app,
        session,
        window,
        {
            "window_s": round(window_s, 3),
            "open_and_first_page_s": round(open_s, 3),
            "first_page_drawn": drawn is not None and not drawn.isNull(),
            "platform": app.platformName(),
        },
    )


def close_main_window(session, window) -> None:
    from PySide6.QtWidgets import QApplication

    session.close()
    window.close()
    session.cleanup()
    QApplication.processEvents()


def op_gui_navigate(job: Job) -> dict:
    """Open a PDF in the real window, flip through pages, scroll thumbnails."""
    app, session, window, metrics = open_main_window(job)
    try:
        preview = window.preview_panel
        pages = session.page_count
        flips = int(job.options.get("flips", 200))
        flip_times: list[float] = []
        for step in range(flips):
            target = (step * 7919) % pages  # jump around, like scrolling far
            started = time.perf_counter()
            session.set_page(target)
            app.processEvents()
            flip_times.append(time.perf_counter() - started)
        # Thumbnails: scroll the strip end to end in steps; each step draws
        # the newly visible pictures, as when a user drags the scroll bar
        bar = preview.thumbs.horizontalScrollBar()
        thumb_times: list[float] = []
        steps = int(job.options.get("thumb_steps", 40))
        for step in range(steps + 1):
            bar.setValue(bar.maximum() * step // max(1, steps))
            started = time.perf_counter()
            preview._draw_visible_thumbs()
            thumb_times.append(time.perf_counter() - started)
        metrics.update(
            {
                "pages": pages,
                "flip": stats_ms(flip_times),
                "thumbnail_pass": stats_ms(thumb_times),
                "validation": {
                    "ok": metrics["first_page_drawn"],
                    "problems": []
                    if metrics["first_page_drawn"]
                    else ["no page drawn"],
                },
            }
        )
    finally:
        close_main_window(session, window)
    return metrics


def op_gui_busy(job: Job) -> dict:
    """How the window responds while a long task runs in the background.

    PDF -> Images runs through the Session's background thread, as from the
    Toolkit, while the user keeps turning pages (every 30 ms). A timer that
    should fire every 5 ms measures how long the window was unable to react.
    """
    from PySide6.QtCore import QTimer

    from pdf_toolkit.core import operations as ops

    app, session, window, metrics = open_main_window(job)
    gaps: list[float] = []
    flip_times: list[float] = []
    try:
        job.output.mkdir(parents=True, exist_ok=True)
        last = [time.perf_counter()]

        def tick() -> None:
            now = time.perf_counter()
            gaps.append(now - last[0])
            last[0] = now

        def flip() -> None:
            started = time.perf_counter()
            session.set_page((session.page + 1) % max(1, session.page_count))
            flip_times.append(time.perf_counter() - started)

        probe, flipper = QTimer(), QTimer()
        probe.setInterval(5)
        probe.timeout.connect(tick)
        flipper.setInterval(30)
        flipper.timeout.connect(flip)
        failures: list[str] = []
        session.errorMessage.connect(failures.append)
        started = time.perf_counter()
        session.run(
            ops.pdf_to_images,
            None,
            "",
            job.inputs[0],
            job.output,
            int(job.options.get("dpi", 150)),
        )
        probe.start()
        flipper.start()
        limit = time.monotonic() + float(job.options.get("max_seconds", 1800))
        while session.busy and time.monotonic() < limit:
            app.processEvents()
            time.sleep(0.001)
        task_s = time.perf_counter() - started
        probe.stop()
        flipper.stop()
        validation = check_images(sorted(job.output.glob("*.png")), job.expect_pages)
        validation["problems"] += failures
        if session.busy:
            validation["problems"].append("the task did not finish in time")
        validation["ok"] = not validation["problems"]
        metrics.update(
            {
                "task_s": round(task_s, 3),
                "ui_gap": stats_ms(gaps),
                "ui_stalls_over_100ms": sum(1 for g in gaps if g > 0.1),
                "flip_during_task": stats_ms(flip_times),
                "validation": validation,
            }
        )
    finally:
        close_main_window(session, window)
    return metrics


def op_session_edits(job: Job) -> dict:
    """Edits, undo and save through the Session, as the app does them."""
    from PySide6.QtCore import QCoreApplication

    from pdf_toolkit.core import operations as ops
    from pdf_toolkit.gui.session import Session

    app = QCoreApplication.instance() or QCoreApplication([sys.argv[0]])
    session = Session()
    errors: list[str] = []
    session.errorMessage.connect(errors.append)

    def wait() -> None:
        limit = time.monotonic() + 1800
        while session.busy and time.monotonic() < limit:
            app.processEvents()
            time.sleep(0.001)
        app.processEvents()

    def temp_bytes() -> int:
        return sum(p.stat().st_size for p in session.temp_path.glob("*.pdf"))

    try:
        if not session.open(job.inputs[0]):
            raise RuntimeError("could not open the PDF")
        edits = int(job.options.get("edits", 5))
        edit_times, undo_times = [], []
        peak_temp = temp_bytes()
        for _ in range(edits):
            started = time.perf_counter()
            session.apply(ops.rotate_pages, angle=90)
            wait()
            edit_times.append(time.perf_counter() - started)
            peak_temp = max(peak_temp, temp_bytes())
        for _ in range(edits):
            started = time.perf_counter()
            session.undo()
            undo_times.append(time.perf_counter() - started)
        session.apply(ops.rotate_pages, angle=180)
        wait()
        out = job.pdf_out()
        started = time.perf_counter()
        saved = session.save_as(out)
        save_s = time.perf_counter() - started
        validation = check_pdf(out, job.expect_pages)
        if not saved:
            validation["problems"].append("Save As failed")
        validation["problems"].extend(errors)
        validation["ok"] = not validation["problems"]
        return {
            "edit": stats_ms(edit_times),
            "undo": stats_ms(undo_times),
            "save_as_s": round(save_s, 3),
            "undo_copies_peak_bytes": peak_temp,
            "validation": validation,
        }
    finally:
        session.close()
        session.cleanup()


def op_info(job: Job) -> dict:
    """What is inside this copy of the app: versions, build, fonts, OCR."""
    import pikepdf
    import PIL
    import pypdfium2 as pdfium
    import PySide6
    from PIL import features
    from PySide6.QtCore import QLibraryInfo, qVersion

    import pdf_toolkit

    info: dict[str, Any] = {
        "app_version": pdf_toolkit.__version__,
        "frozen": bool(getattr(sys, "frozen", False)),
        "executable": sys.executable,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "pyside6": PySide6.__version__,
        "qt": qVersion(),
        "pypdfium2": str(getattr(pdfium, "PYPDFIUM_INFO", "")),
        "pdfium": str(getattr(pdfium, "PDFIUM_INFO", "")),
        "pikepdf": pikepdf.__version__,
        "qpdf": getattr(pikepdf, "__libqpdf_version__", None),
        "pillow": PIL.__version__,
        "pillow_raqm": features.check("raqm"),  # Hindi/Punjabi letter shaping
        "pillow_fribidi": features.check("fribidi"),
        "qt_plugins": str(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath)),
    }
    plugins = Path(info["qt_plugins"]) / "platforms"
    info["qt_platform_plugins"] = (
        sorted(p.name for p in plugins.iterdir()) if plugins.is_dir() else []
    )
    try:
        import onnxruntime
        import rapidocr_onnxruntime

        models = Path(rapidocr_onnxruntime.__file__).parent / "models"
        info["onnxruntime"] = onnxruntime.__version__
        info["ocr_models"] = sorted(p.name for p in models.glob("*.onnx"))
    except ImportError as error:
        info["ocr_error"] = str(error)
    resources = Path(pdf_toolkit.__file__).parent / "resources"
    info["devanagari_font"] = (resources / "NotoSansDevanagari-Regular.ttf").is_file()
    build_info = Path(getattr(sys, "_MEIPASS", "")) / "pdf_toolkit" / "build_info.json"
    if info["frozen"] and build_info.is_file():
        info["build"] = json.loads(build_info.read_text(encoding="utf-8"))
    problems = []
    if not info.get("ocr_models"):
        problems.append("no OCR models")
    if not info["devanagari_font"]:
        problems.append("no Devanagari font")
    info["validation"] = {"ok": not problems, "problems": problems}
    return info


OPERATIONS: dict[str, Callable[[Job], dict]] = {
    "info": op_info,
    "open": op_open,
    "render": op_render,
    "rotate": op_rotate,
    "reverse": op_reverse,
    "reorder": op_reorder,
    "delete": op_delete,
    "watermark": op_watermark,
    "page_numbers": op_page_numbers,
    "compress": op_compress,
    "insert": op_insert,
    "merge": op_merge,
    "split": op_split,
    "pdf_to_images": op_pdf_to_images,
    "images_to_pdf": op_images_to_pdf,
    "export_text": op_export_text,
    "ocr": op_ocr,
    "gui_navigate": op_gui_navigate,
    "gui_busy": op_gui_busy,
    "session_edits": op_session_edits,
}


# ── running one job ───────────────────────────────────────────────────────


def run_job(job_path: Path) -> int:
    """Run the job; write its result file. Exit code 0 = done and checked,
    1 = the operation failed or its result is wrong, 2 = job refused."""
    try:
        job = Job(job_path)
    except (JobRefused, OSError, ValueError) as error:
        sys.stderr.write(f"benchmark worker: job refused: {error}\n")
        return 2
    # Never the real settings: a throwaway file in the work folder
    os.environ["PGSL_SETTINGS_FILE"] = str(job.work / "settings.ini")
    # No windows on the screen unless the runner asks for them ("native").
    # Set here, before any QApplication: importing pdf_toolkit already chose
    # xcb when a display exists (platform_compat.py).
    platform_name = os.environ.get("PGSL_BENCHMARK_QPA", "offscreen")
    if platform_name != "native":
        os.environ["QT_QPA_PLATFORM"] = platform_name

    record: dict[str, Any] = {
        "schema": SCHEMA,
        "operation": job.operation,
        "frozen": bool(getattr(sys, "frozen", False)),
        "executable": sys.executable,
        "pid": os.getpid(),
    }
    wall = time.perf_counter()
    cpu = time.process_time()
    try:
        record.update(OPERATIONS[job.operation](job))
        record["ok"] = bool(record.get("validation", {}).get("ok", True))
    except Exception as error:  # noqa: BLE001 - reported, not hidden
        record["ok"] = False
        record["error"] = f"{type(error).__name__}: {error}"[:500]
        record["traceback"] = traceback.format_exc()[-2000:]
    record["wall_s"] = round(time.perf_counter() - wall, 4)
    record["cpu_s"] = round(time.process_time() - cpu, 4)
    record["peak_rss_bytes"] = peak_memory_bytes()
    job.result.parent.mkdir(parents=True, exist_ok=True)
    job.result.write_text(json.dumps(record, indent=1, default=str), encoding="utf-8")
    return 0 if record["ok"] else 1


def run_from_command_line(args: list[str]) -> int:
    """Entry point for `<app> --pgsl-benchmark-worker JOB.json`."""
    # A windowed app (Windows, macOS) has no console: printing would fail
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))  # noqa: SIM115
    if len(args) != 1:
        sys.stderr.write(f"usage: <app> {FLAG} <work folder>/jobs/<name>.json\n")
        return 2
    return run_job(Path(args[0]))


if __name__ == "__main__":
    sys.exit(run_from_command_line(sys.argv[1:]))
