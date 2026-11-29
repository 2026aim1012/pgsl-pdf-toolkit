"""Device capacity benchmark: how much work can this computer do with the app?

    uv run python scripts/device_capacity.py --app dist/pgsl-pdf-toolkit --profile quick
    uv run python scripts/device_capacity.py --app dist/pgsl-pdf-toolkit --profile full
    uv run python scripts/device_capacity.py --app source --only compress,gui

It runs the BUILT app (or, with --app source, this source tree; the results
then say "source") on generated PDFs of growing size, one measured task at a
time, and reports the biggest workload of each kind that finished reliably on
this computer within the safety limits. See docs/DEVICE_CAPACITY.md.

How it works:
- Every task runs in its own process: the app started with
  --pgsl-benchmark-worker (pdf_toolkit/devtools/benchmark.py), which uses the
  same code, libraries and OCR models as the app itself and checks each
  result (it opens, right page count, pictures readable...).
- While a task runs, this script samples the memory and CPU of the whole
  process tree every 0.1 s, and the free memory of the computer.
- Workloads grow step by step (e.g. 200, 2000, 10000 pages). Before a step,
  it estimates time and memory from the step before and skips the step if it
  would pass a limit. A step that fails, times out or runs the computer low
  on memory ends that ladder.

Safety: a time limit per task and for the whole run, a ceiling on parallel
workers, memory-pressure monitoring (the task is stopped when the computer's
free memory drops below a threshold), a minimum of free disk space, no use of
your documents (only generated files in the results folder, deleted at the
end), and a throwaway settings file. Ctrl+C stops cleanly.

The result is the measured SAFE operating limit under these limits, not the
absolute maximum the hardware could reach.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import datetime as dt
import json
import os
import platform
import random
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import psutil
except ImportError:  # pragma: no cover - explained to the user
    sys.exit("psutil is missing. Run: uv sync   (it is in the dev dependencies)")

ROOT = Path(__file__).resolve().parent.parent
MARKER = ".pgsl-benchmark"
FLAG = "--pgsl-benchmark-worker"
MB = 1024 * 1024

# ── workloads ─────────────────────────────────────────────────────────────
# family: (operations, kind of document, ladder per profile). A ladder entry
# is a page (or picture) count, or (count, {options}). "units" grow with the
# work, to estimate the next step from the last one.

LADDERS: dict[str, dict[str, Any]] = {
    "open": {
        "ops": ["open"],
        "doc": "text",
        "quick": [100, 2000],
        "full": [100, 2000, 10000, 30000],
    },
    "page_ops": {
        "ops": ["rotate", "reverse", "reorder", "delete"],
        "doc": "text",
        "quick": [200, 2000],
        "full": [200, 2000, 10000, 30000],
    },
    "stamp": {
        "ops": ["watermark", "page_numbers"],
        "doc": "text",
        "quick": [100, 1000],
        "full": [100, 1000, 5000, 20000],
    },
    "files": {
        "ops": ["merge", "split", "insert"],
        "doc": "text",
        "quick": [200, 2000],
        "full": [200, 2000, 10000, 30000],
    },
    "export_text": {
        "ops": ["export_text"],
        "doc": "text",
        "quick": [200, 2000],
        "full": [200, 2000, 10000, 30000],
    },
    "render": {
        "ops": ["render"],
        "doc": "mixed",
        "quick": [20],
        "full": [20, 200],
    },
    "compress_scans": {
        "ops": ["compress"],
        "doc": "scan",
        "quick": [10, 40],
        "full": [10, 50, 200, 500],
    },
    "compress_photos": {
        "ops": ["compress"],
        "doc": "photo",
        "quick": [2, 8],
        "full": [2, 10, 30, 60],
    },
    "pdf_to_images": {
        "ops": ["pdf_to_images"],
        "doc": "scan",
        "quick": [(10, {"dpi": 72}), (10, {"dpi": 150})],
        "full": [
            (10, {"dpi": 72}),
            (10, {"dpi": 150}),
            (50, {"dpi": 150}),
            (50, {"dpi": 300}),
            (200, {"dpi": 150}),
            (50, {"dpi": 600}),
        ],
    },
    "images_to_pdf": {
        "ops": ["images_to_pdf"],
        "doc": "images",
        "quick": [10, 40],
        "full": [10, 100, 300, 600],
    },
    "ocr": {
        "ops": ["ocr"],
        "doc": "ocr",
        "quick": [1, 2],
        "full": [1, 5, 15, 40],
    },
    "gui": {
        "ops": ["gui_navigate"],
        "doc": "mixed",
        "quick": [100],
        "full": [100, 1000, 5000],
    },
    "gui_busy": {
        "ops": ["gui_busy"],
        "doc": "scan",
        "quick": [20],
        "full": [20, 100],
    },
    "session": {
        "ops": ["session_edits"],
        "doc": "text",
        "quick": [(100, {"edits": 5})],
        "full": [(100, {"edits": 10}), (2000, {"edits": 10})],
    },
}

# Several app processes at once, each on its own copy of the work
CONCURRENCY = {
    "quick": [("compress", "scan", 20, {}), ("watermark", "text", 500, {})],
    "full": [("compress", "scan", 40, {}), ("watermark", "text", 2000, {})],
}

PROFILE_DEFAULTS = {
    "quick": {"max_runtime": 15, "timeout": 180, "repeat": 1, "workers": 4},
    "full": {"max_runtime": 120, "timeout": 900, "repeat": 2, "workers": 8},
}


# ── generated documents ───────────────────────────────────────────────────

WORDS = (  # noqa: SIM905 - reads better as one block of text
    "the of and to in is was for on that with as by at from this be are or "
    "an have not which one had were all but been more their has would will "
    "document institute technology report students course project chapter "
    "section figure table results method analysis system network memory "
    "processor library software testing release version window toolkit "
    "preview thumbnail compress merge split rotate watermark numbers"
).split()
OCR_WORDS = (  # noqa: SIM905
    "Institute Technology Students Library Chapter Results Methods Analysis "
    "Systems Network Memory Software Testing Release Window Preview Compress "
    "Merge Rotate Watermark Numbers Report Section Figure Course Project "
    "Morning Evening Journey Garden Mountain River Teacher Lesson Science"
).split()


def words_file(pdf: Path) -> Path:
    """Where the words on a generated OCR page are kept, to score OCR."""
    return pdf.with_suffix(".words.json")


class Documents:
    """Makes (once) and returns the generated input files."""

    def __init__(self, work: Path, check_disk) -> None:
        self.work = work
        self.inputs = work / "in"
        self.inputs.mkdir(parents=True, exist_ok=True)
        self.check_disk = check_disk

    def get(self, kind: str, size: int) -> list[Path]:
        if kind == "images":
            return self._images(size)
        path = self.inputs / f"{kind}-{size}.pdf"
        if not path.exists():
            self.check_disk(estimate_bytes(kind, size))
            make = getattr(self, f"_make_{kind}")
            started = time.perf_counter()
            make(path, size)
            log(
                f"  made {path.name} ({path.stat().st_size / MB:.1f} MB, "
                f"{time.perf_counter() - started:.1f} s)"
            )
        return [path]

    def _images(self, count: int) -> list[Path]:
        from PIL import Image

        folder = self.inputs / "images"
        folder.mkdir(exist_ok=True)
        paths = []
        for number in range(count):
            png = number % 5 == 4
            path = folder / f"photo-{number:04}.{'png' if png else 'jpg'}"
            if not path.exists():
                self.check_disk(2 * MB)
                image = photo(random.Random(number), 2000, 1500)
                if png:
                    image.resize((800, 600)).save(path)
                else:
                    image.save(path, quality=85)
                    Image.open(path).verify()
            paths.append(path)
        return paths

    def _make_text(self, path: Path, pages: int) -> None:
        """Pages of plain text (Helvetica), about 3 KB of words per page."""
        import pikepdf

        rng = random.Random(pages)
        pdf = pikepdf.new()
        font = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.Font,
                Subtype=pikepdf.Name.Type1,
                BaseFont=pikepdf.Name.Helvetica,
                Encoding=pikepdf.Name.WinAnsiEncoding,
            )
        )
        resources = pdf.make_indirect(
            pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
        )
        for number in range(1, pages + 1):
            lines = [f"Page {number}"] + [
                " ".join(rng.choice(WORDS) for _ in range(12)) for _ in range(40)
            ]
            text = " T* ".join(f"({line}) Tj" for line in lines)
            stream = f"BT /F1 11 Tf 14 TL 60 750 Td {text} ET".encode()
            page = pikepdf.Dictionary(
                Type=pikepdf.Name.Page,
                MediaBox=[0, 0, 612, 792],
                Resources=resources,
                Contents=pdf.make_stream(stream),
            )
            pdf.pages.append(pikepdf.Page(page))
        pdf.save(path, compress_streams=True)

    def _make_scan(self, path: Path, pages: int) -> None:
        """A4 pages scanned at 150 DPI: grey JPEG pictures of text lines."""
        from PIL import Image, ImageDraw, ImageFont

        rng = random.Random(1000 + pages)
        font = ImageFont.load_default(size=22)
        pictures = []
        for _number in range(pages):
            image = Image.new("L", (1240, 1754), 248)
            draw = ImageDraw.Draw(image)
            for line in range(38):
                words = " ".join(rng.choice(WORDS) for _ in range(9))
                draw.text(
                    (90, 90 + line * 42), words, fill=rng.randint(10, 60), font=font
                )
            noise = Image.effect_noise((1240, 1754), 18).point(lambda v: v // 6)
            image = Image.blend(image, noise.convert("L"), 0.08)
            pictures.append(image)
        jpeg_pdf(path, pictures, (595, 842), gray=True, quality=75)

    def _make_photo(self, path: Path, pages: int) -> None:
        """Pages with one big photo each (4000 x 3000), like a camera's."""
        pictures = (photo(random.Random(5000 + n), 4000, 3000) for n in range(pages))
        jpeg_pdf(path, pictures, (842, 632), gray=False, quality=92)

    def _make_mixed(self, path: Path, pages: int) -> None:
        """Different page sizes, some turned, with text and pictures."""
        import pikepdf

        text = self.inputs / f"_text-{pages}.pdf"
        self._make_text(text, pages)
        scan_count = max(1, pages // 10)
        scans = self.inputs / f"_scan-{scan_count}.pdf"
        self._make_scan(scans, scan_count)
        sizes = [(612, 792), (595, 842), (842, 1191), (420, 595), (792, 612)]
        with pikepdf.open(text) as pdf, pikepdf.open(scans) as other:
            for index, page in enumerate(pdf.pages):
                width, height = sizes[index % len(sizes)]
                page.mediabox = pikepdf.Array([0, 0, width, height])
                if index % 7 == 3:
                    page.rotate(90, relative=False)
            for index, page in enumerate(other.pages):
                pdf.pages.insert(min(len(pdf.pages), index * 10 + 5), page)
            del pdf.pages[pages:]
            pdf.save(path)
        text.unlink()
        scans.unlink()

    def _make_ocr(self, path: Path, pages: int) -> None:
        """Clean A4 pages at 200 DPI with known English words, to score OCR."""
        from PIL import Image, ImageDraw, ImageFont

        rng = random.Random(77 + pages)
        font = ImageFont.load_default(size=40)
        pictures, words_used = [], []
        for _page in range(pages):
            image = Image.new("L", (1654, 2339), 255)
            draw = ImageDraw.Draw(image)
            for line in range(24):
                words = [rng.choice(OCR_WORDS) for _ in range(5)]
                words_used.extend(words)
                draw.text((150, 160 + line * 84), " ".join(words), fill=0, font=font)
            pictures.append(image)
        jpeg_pdf(path, pictures, (595, 842), gray=True, quality=90)
        words_file(path).write_text(
            json.dumps(sorted(set(words_used))), encoding="utf-8"
        )


def photo(rng: random.Random, width: int, height: int):
    """A photo-like picture: smooth colour areas plus grain."""
    from PIL import Image

    small = Image.new("RGB", (8, 6))
    small.putdata([tuple(rng.randint(30, 230) for _ in range(3)) for _ in range(48)])
    image = small.resize((width, height), Image.Resampling.BICUBIC)
    grain = Image.effect_noise((width, height), 24).convert("RGB")
    return Image.blend(image, grain, 0.12)


def jpeg_pdf(path: Path, pictures, page_size, *, gray: bool, quality: int) -> None:
    """A PDF with one JPEG picture filling each page."""
    import io

    import pikepdf

    pdf = pikepdf.new()
    width_pt, height_pt = page_size
    for picture in pictures:
        buffer = io.BytesIO()
        picture.save(buffer, format="JPEG", quality=quality)
        image = pdf.make_stream(buffer.getvalue())
        image.Type = pikepdf.Name.XObject
        image.Subtype = pikepdf.Name.Image
        image.Width, image.Height = picture.size
        image.ColorSpace = pikepdf.Name.DeviceGray if gray else pikepdf.Name.DeviceRGB
        image.BitsPerComponent = 8
        image.Filter = pikepdf.Name.DCTDecode
        content = f"q {width_pt} 0 0 {height_pt} 0 0 cm /Im0 Do Q".encode()
        page = pikepdf.Dictionary(
            Type=pikepdf.Name.Page,
            MediaBox=[0, 0, width_pt, height_pt],
            Resources=pikepdf.Dictionary(XObject=pikepdf.Dictionary(Im0=image)),
            Contents=pdf.make_stream(content),
        )
        pdf.pages.append(pikepdf.Page(page))
    pdf.save(path)


def estimate_bytes(kind: str, size: int) -> int:
    per_page = {
        "text": 4000,
        "scan": 260_000,
        "photo": 4 * MB,
        "mixed": 30_000,
        "ocr": 300_000,
    }
    return per_page.get(kind, MB) * size + 10 * MB


# ── measuring a running task ──────────────────────────────────────────────


@dataclass
class Sample:
    peak_rss: int = 0
    cpu_seconds: float = 0.0
    min_available: int = 2**62
    peak_used_pct: float = 0.0
    stopped: str = ""
    samples: int = 0
    _cpu_by_pid: dict[int, float] = field(default_factory=dict)


class Monitor(threading.Thread):
    """Samples a set of processes and their children every 0.1 s and stops
    them if the computer runs low on memory."""

    def __init__(
        self, processes: list[subprocess.Popen], min_available: int, rss_limit: int
    ) -> None:
        super().__init__(daemon=True)
        self.processes = processes
        self.min_available = min_available
        self.rss_limit = rss_limit
        self.result = Sample()
        self.done = threading.Event()

    def tree(self) -> list[psutil.Process]:
        found = []
        for popen in self.processes:
            with contextlib.suppress(psutil.Error):
                parent = psutil.Process(popen.pid)
                found.append(parent)
                found.extend(parent.children(recursive=True))
        return found

    def run(self) -> None:
        result = self.result
        while not self.done.is_set():
            rss = 0
            for process in self.tree():
                with contextlib.suppress(psutil.Error):
                    rss += process.memory_info().rss
                    times = process.cpu_times()
                    result._cpu_by_pid[process.pid] = times.user + times.system
            memory = psutil.virtual_memory()
            result.peak_rss = max(result.peak_rss, rss)
            result.cpu_seconds = sum(result._cpu_by_pid.values())
            result.min_available = min(result.min_available, memory.available)
            result.peak_used_pct = max(result.peak_used_pct, memory.percent)
            result.samples += 1
            if memory.available < self.min_available:
                result.stopped = "low_memory"
                self.kill()
                return
            if rss > self.rss_limit:
                result.stopped = "memory_budget"
                self.kill()
                return
            self.done.wait(0.1)

    def kill(self) -> None:
        for process in reversed(self.tree()):
            with contextlib.suppress(psutil.Error):
                process.kill()


# ── the run ───────────────────────────────────────────────────────────────


def log(text: str) -> None:
    print(text, flush=True)


def home_safe(value: Any) -> Any:
    """Paths with the home folder as "~", so results can be shared."""
    if isinstance(value, str):
        home = str(Path.home())
        return value.replace(home, "~") if home and home != "/" else value
    if isinstance(value, dict):
        return {k: home_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [home_safe(v) for v in value]
    return value


class Benchmark:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.started = time.monotonic()
        self.out = args.out
        self.work = self.out / "work"
        self.work.mkdir(parents=True, exist_ok=True)
        (self.work / MARKER).write_text("PGSL PDF Toolkit benchmark work folder\n")
        (self.work / "jobs").mkdir(exist_ok=True)
        self.results_file = self.out / "results.jsonl"
        self.done: dict[str, dict] = {}
        if self.results_file.exists():  # --resume
            for line in self.results_file.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    record = json.loads(line)
                    self.done[record["key"]] = record
        self.documents = Documents(self.work, self.check_disk)
        self.memory_total = psutil.virtual_memory().total
        self.available_at_start = psutil.virtual_memory().available
        self.min_available = max(
            int(self.memory_total * args.min_free_ram_pct / 100), 512 * MB
        )
        if self.available_at_start < 2 * self.min_available:
            # Already short of memory: still leave half of what is free
            self.min_available = self.available_at_start // 2
            log(
                f"Warning: only {self.available_at_start / MB:.0f} MB free at the start."
            )
        self.running: Monitor | None = None
        self.rss_limit = int(self.available_at_start * args.memory_budget_pct / 100)
        self.command, self.app_kind, self.app_path = resolve_app(args.app)
        self.job_number = 0
        self.stop_reason = ""

    # -- safety checks --

    def check_disk(self, needed: int) -> None:
        free = shutil.disk_usage(self.work).free
        if free - needed < self.args.min_free_disk_gb * 1024 * MB:
            raise DiskLimit(
                f"only {free / 1024 / MB:.1f} GB free; the limit is "
                f"{self.args.min_free_disk_gb} GB"
            )

    def time_left(self) -> bool:
        return time.monotonic() - self.started < self.args.max_runtime * 60

    # -- running jobs --

    def job_file(
        self,
        operation: str,
        inputs: list[Path],
        options: dict,
        expect_pages: int | None,
    ) -> tuple[Path, Path, Path]:
        self.job_number += 1
        name = f"{self.job_number:04}-{operation}"
        job = {
            "schema": 1,
            "operation": operation,
            "inputs": [str(p.relative_to(self.work)) for p in inputs],
            "options": options,
            "expect_pages": expect_pages,
            "output": f"out/{name}",
            "result": f"results/{name}.json",
        }
        path = self.work / "jobs" / f"{name}.json"
        path.write_text(json.dumps(job), encoding="utf-8")
        result = self.work / job["result"]
        result.unlink(missing_ok=True)  # never read an old run's answer
        return path, result, self.work / job["output"]

    def start(self, job: Path) -> subprocess.Popen:
        env = dict(os.environ)
        env["PGSL_SETTINGS_FILE"] = str(self.work / "settings.ini")
        env["PGSL_BENCHMARK_QPA"] = self.args.gui_platform
        env.pop("QT_QPA_PLATFORM", None)  # the worker decides from the above
        return subprocess.Popen(
            [*self.command, str(job)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=env,
        )

    def run_jobs(self, jobs: list[tuple[Path, Path, Path]]) -> dict[str, Any]:
        """Run the jobs at the same time; measure them together."""
        processes = [self.start(job) for job, _r, _o in jobs]
        monitor = Monitor(processes, self.min_available, self.rss_limit)
        self.running = monitor
        started = time.perf_counter()
        monitor.start()
        timed_out = False
        deadline = time.monotonic() + self.args.timeout
        errors = []
        for process in processes:
            remaining = max(0.1, deadline - time.monotonic())
            try:
                _out, err = process.communicate(timeout=remaining)
                if process.returncode not in (0, 1):
                    errors.append(err.decode(errors="replace")[-600:])
            except subprocess.TimeoutExpired:
                timed_out = True
                monitor.kill()
                process.kill()
                process.communicate()
        wall = time.perf_counter() - started
        monitor.done.set()
        monitor.join(5)
        self.running = None
        sample = monitor.result
        workers = []
        for (_job, result, _out), process in zip(jobs, processes, strict=True):
            data: dict[str, Any] = {"exit_code": process.returncode}
            if result.is_file():
                data.update(json.loads(result.read_text(encoding="utf-8")))
            workers.append(data)
        status = "ok"
        if sample.stopped:
            status = f"stopped_{sample.stopped}"
        elif timed_out:
            status = "timeout"
        elif any(w.get("exit_code") not in (0, 1) and "ok" not in w for w in workers):
            status = "crashed"
        elif not all(w.get("ok") for w in workers):
            status = "failed"
        cores = psutil.cpu_count() or 1
        # The workers measure their own CPU time and peak memory exactly; the
        # 0.1 s samples can miss a short peak, so the larger value counts
        cpu = max(sample.cpu_seconds, sum(w.get("cpu_s") or 0 for w in workers))
        own_peaks = sum(w.get("peak_rss_bytes") or 0 for w in workers)
        return {
            "status": status,
            "wall_s": round(wall, 3),
            "cpu_s": round(cpu, 2),
            "cpu_avg_pct_of_all_cores": round(100 * cpu / wall / cores, 1)
            if wall > 0
            else None,
            "cores_busy_avg": round(cpu / wall, 2) if wall > 0 else None,
            "peak_tree_rss_mb": round(max(sample.peak_rss, own_peaks) / MB, 1),
            "min_available_mb": round(sample.min_available / MB),
            "peak_system_used_pct": sample.peak_used_pct,
            "samples": sample.samples,
            "workers": workers,
            "stderr": errors,
        }

    def step(
        self,
        family: str,
        operation: str,
        kind: str,
        size: int,
        options: dict,
        workers: int = 1,
        repeat: int = 1,
        baseline: float | None = None,
    ) -> dict[str, Any]:
        key = f"{family}/{operation}/{kind}-{size}/{json.dumps(options, sort_keys=True)}/w{workers}/r{repeat}"
        if key in self.done:
            return self.done[key]
        inputs = self.documents.get(kind, size)
        expect = expected_pages(operation, kind, size, inputs)
        if operation == "insert":
            inputs = inputs + self.documents.get("text", max(1, size // 10))
            expect = size + max(1, size // 10)
        if operation == "merge":
            inputs = inputs + inputs
            expect = 2 * size
        options = dict(options)
        if operation == "ocr" and words_file(inputs[0]).is_file():
            options["expect_words"] = json.loads(words_file(inputs[0]).read_text())
        if operation == "export_text" and kind == "text":
            options["expect_words"] = ["Page 1", f"Page {size}"]
        input_bytes = sum(p.stat().st_size for p in inputs)
        self.check_disk(
            estimate_output(operation, kind, size, options, input_bytes) * workers
        )
        jobs = [
            self.job_file(operation, inputs, options, expect) for _ in range(workers)
        ]
        log(
            f"  {operation:<14} {kind}-{size:<6} {fmt_options(options):<12} "
            f"workers={workers} run {repeat} ..."
        )
        measured = self.run_jobs(jobs)
        output_bytes = sum(folder_bytes(out) for _j, _r, out in jobs)
        worker = measured["workers"][0]
        record = {
            "key": key,
            "family": family,
            "operation": operation,
            "doc": kind,
            "size": size,
            "options": {k: v for k, v in options.items() if k != "expect_words"},
            "workers": workers,
            "repeat": repeat,
            "app_kind": self.app_kind,
            "input_mb": round(input_bytes / MB, 2),
            "output_mb": round(output_bytes / MB, 2),
            "worker_wall_s": worker.get("wall_s"),
            "worker_peak_rss_mb": round((worker.get("peak_rss_bytes") or 0) / MB, 1),
            "validation": worker.get("validation"),
            "error": worker.get("error"),
            "metrics": {
                k: v
                for k, v in worker.items()
                if k
                not in {
                    "validation",
                    "error",
                    "traceback",
                    "schema",
                    "executable",
                    "pid",
                    "frozen",
                    "operation",
                    "ok",
                    "wall_s",
                    "cpu_s",
                    "peak_rss_bytes",
                    "exit_code",
                }
            },
            **{k: v for k, v in measured.items() if k != "workers"},
        }
        # Time the app needed to start before the task itself began
        if worker.get("wall_s") is not None:
            record["startup_s"] = round(measured["wall_s"] - worker["wall_s"], 3)
            if worker["wall_s"] > 0:
                record["units_per_s"] = round(size / worker["wall_s"], 2)
        if family == "concurrency":
            rate = 60 * workers / measured["wall_s"] if measured["wall_s"] else 0
            record["docs_per_minute"] = round(rate, 2)
            record["scaling"] = round(rate / baseline / workers, 2) if baseline else 1.0
        status = record["status"]
        log(
            f"      -> {status}  {measured['wall_s']:.2f} s, "
            f"peak {measured['peak_tree_rss_mb']:.0f} MB, "
            f"{measured['cores_busy_avg']} cores busy"
            + (f"  ({record['error']})" if record.get("error") else "")
        )
        if not self.args.keep_files:
            for _job, _result, out in jobs:
                shutil.rmtree(out, ignore_errors=True)
        with self.results_file.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(home_safe(record)) + "\n")
        self.done[key] = record
        return record

    def ladder(self, family: str) -> None:
        spec = LADDERS[family]
        entries = [
            e if isinstance(e, tuple) else (e, {}) for e in spec[self.args.profile]
        ]
        if self.args.max_pages:
            entries = [e for e in entries if e[0] <= self.args.max_pages]
        for operation in spec["ops"]:
            previous = None
            for size, options in entries:
                if not self.time_left():
                    self.stop_reason = "maximum run time reached"
                    return
                if previous is not None:
                    reason = self.projected_over(previous, size, options)
                    if reason:
                        self.skip(family, operation, spec["doc"], size, options, reason)
                        break
                last = None
                for repeat in range(1, self.args.repeat + 1):
                    last = self.step(
                        family, operation, spec["doc"], size, options, repeat=repeat
                    )
                    if last["status"] != "ok":
                        break
                if last is None or last["status"] != "ok":
                    break
                previous = last

    def projected_over(self, last: dict, size: int, options: dict) -> str:
        growth = units(size, options) / units(last["size"], last["options"])
        time_next = last["wall_s"] * growth
        rss_next = last["peak_tree_rss_mb"] * MB * max(1.0, growth**0.75)
        if time_next > self.args.timeout:
            return f"estimated {time_next:.0f} s, over the {self.args.timeout} s limit"
        if rss_next > self.rss_limit:
            return (
                f"estimated {rss_next / MB:.0f} MB, over the memory budget of "
                f"{self.rss_limit / MB:.0f} MB"
            )
        return ""

    def skip(self, family, operation, kind, size, options, reason) -> None:
        key = f"{family}/{operation}/{kind}-{size}/{json.dumps(options, sort_keys=True)}/w1/r1"
        record = {
            "key": key,
            "family": family,
            "operation": operation,
            "doc": kind,
            "size": size,
            "options": options,
            "workers": 1,
            "repeat": 1,
            "app_kind": self.app_kind,
            "status": "skipped_limit",
            "reason": reason,
        }
        log(f"  {operation:<14} {kind}-{size:<6} skipped: {reason}")
        with self.results_file.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record) + "\n")
        self.done[key] = record

    def concurrency(self) -> None:
        ceiling = max(1, min(self.args.workers, psutil.cpu_count() or 1))
        counts = [1]
        while counts[-1] * 2 <= ceiling:
            counts.append(counts[-1] * 2)
        if counts[-1] != ceiling:
            counts.append(ceiling)
        for operation, kind, size, options in CONCURRENCY[self.args.profile]:
            base = None
            for count in counts:
                if not self.time_left():
                    self.stop_reason = "maximum run time reached"
                    return
                record = self.step(
                    "concurrency",
                    operation,
                    kind,
                    size,
                    options,
                    workers=count,
                    baseline=base,
                )
                if record["status"] != "ok":
                    break
                if base is None:
                    base = record["docs_per_minute"]
                if record.get("scaling", 1.0) < 0.4:
                    break  # more workers only add memory, not speed


def resolve_app(app: str) -> tuple[list[str], str, str]:
    """The command that starts the worker, and what kind of app it is."""
    if app == "source":
        return (
            [sys.executable, "-m", "pdf_toolkit.devtools.benchmark"],
            "source",
            str(ROOT / "src"),
        )
    path = Path(app).expanduser().resolve()
    if path.suffix == ".app" and path.is_dir():
        path = path / "Contents" / "MacOS" / "pgsl-pdf-toolkit"
    elif path.is_dir():
        name = "pgsl-pdf-toolkit.exe" if sys.platform == "win32" else "pgsl-pdf-toolkit"
        path = path / name
    if sys.platform != "win32" and path.suffix.lower() == ".exe":
        raise SystemExit(
            "That is the Windows app. Run the Windows benchmark on Windows itself "
            "(PowerShell: scripts\\run_capacity_windows.ps1), not through WSL."
        )
    if not path.is_file():
        raise SystemExit(f"No built app at {path}. Build it first (docs/BUILDING.md).")
    return [str(path), FLAG], "built", str(path)


def units(size: int, options: dict) -> float:
    dpi = options.get("dpi")
    return size * ((dpi / 72) ** 2 if dpi else 1)


def expected_pages(
    operation: str, kind: str, size: int, inputs: list[Path]
) -> int | None:
    if kind == "images" or operation in ("info", "export_text", "ocr", "render"):
        return None
    if operation == "delete":
        return size // 2
    return size


def estimate_output(operation, kind, size, options, input_bytes) -> int:
    if operation in ("pdf_to_images", "gui_busy"):
        dpi = options.get("dpi", 150)
        return int(size * 8.3 * dpi * 11.7 * dpi * 0.6)
    if operation in ("merge", "insert"):
        return 3 * input_bytes
    return 2 * input_bytes + 20 * MB


def folder_bytes(folder: Path) -> int:
    """Size of the files in `folder`; links are not counted twice."""
    if not folder.exists():
        return 0
    return sum(
        p.stat().st_size
        for p in folder.rglob("*")
        if p.is_file() and not p.is_symlink()
    )


def fmt_options(options: dict) -> str:
    shown = {k: v for k, v in options.items() if k != "expect_words"}
    return ",".join(f"{k}={v}" for k, v in shown.items())


class DiskLimit(Exception):
    pass


# ── about this computer ───────────────────────────────────────────────────


def run_text(command: list[str], timeout: float = 20) -> str:
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, check=False
        )
        return done.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def cpu_model() -> str:
    if sys.platform.startswith("linux"):
        with contextlib.suppress(OSError):
            for line in Path("/proc/cpuinfo").read_text().splitlines():
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    if sys.platform == "darwin":
        return (
            run_text(["sysctl", "-n", "machdep.cpu.brand_string"])
            or platform.processor()
        )
    if sys.platform == "win32":
        with contextlib.suppress(OSError):
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            )
            return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
    return platform.processor()


def wsl_details() -> dict[str, Any] | None:
    release = platform.release().lower()
    if "microsoft" not in release and not os.environ.get("WSL_DISTRO_NAME"):
        return None
    details: dict[str, Any] = {
        "wsl_version": 2 if "wsl2" in release else 1,
        "distribution": os.environ.get("WSL_DISTRO_NAME", ""),
        "note": "memory and CPU above are what WSL gives this Linux, not the whole PC",
    }
    script = (
        "$c=Get-CimInstance Win32_ComputerSystem;$o=Get-CimInstance Win32_OperatingSystem;"
        "$p=Get-CimInstance Win32_Processor|Select-Object -First 1;"
        "[pscustomobject]@{os=$o.Caption;version=$o.Version;"
        "ram_total_mb=[math]::Round($c.TotalPhysicalMemory/1MB);"
        "ram_free_mb=[math]::Round($o.FreePhysicalMemory/1KB);"
        "cpu=$p.Name;cores=$p.NumberOfCores;logical=$p.NumberOfLogicalProcessors}"
        "|ConvertTo-Json -Compress"
    )
    text = run_text(["powershell.exe", "-NoProfile", "-Command", script], timeout=30)
    with contextlib.suppress(ValueError):
        details["windows_host"] = json.loads(text) if text else None
    profile = run_text(["cmd.exe", "/c", "echo %USERPROFILE%"]).strip()
    if profile:
        linux_path = run_text(["wslpath", profile])
        config = Path(linux_path) / ".wslconfig" if linux_path else None
        if config and config.is_file():
            limits = {}
            for line in config.read_text(errors="replace").splitlines():
                name, _, value = line.partition("=")
                if name.strip().lower() in ("memory", "processors", "swap"):
                    limits[name.strip().lower()] = value.strip()
            details["wslconfig_limits"] = limits or "none set"
        else:
            details["wslconfig_limits"] = "no .wslconfig (WSL defaults)"
    return details


def describe_computer(out: Path) -> dict[str, Any]:
    memory, swap = psutil.virtual_memory(), psutil.swap_memory()
    disk = shutil.disk_usage(out)
    info: dict[str, Any] = {
        "when": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "os": platform.system(),
        "os_release": platform.release(),
        "os_version": platform.version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_model": cpu_model(),
        "cpus_logical": psutil.cpu_count(logical=True),
        "cpus_physical": psutil.cpu_count(logical=False),
        "ram_total_mb": round(memory.total / MB),
        "ram_available_mb_at_start": round(memory.available / MB),
        "swap_total_mb": round(swap.total / MB),
        "swap_used_mb_at_start": round(swap.used / MB),
        "disk_free_gb": round(disk.free / 1024 / MB, 1),
        "runner_python": platform.python_version(),
        "psutil": psutil.__version__,
        "display": {
            k: os.environ.get(k, "")
            for k in (
                "DISPLAY",
                "WAYLAND_DISPLAY",
                "XDG_SESSION_TYPE",
                "QT_QPA_PLATFORM",
            )
        },
    }
    if sys.platform.startswith("linux"):
        with contextlib.suppress(OSError):
            for line in Path("/etc/os-release").read_text().splitlines():
                if line.startswith("PRETTY_NAME="):
                    info["distribution"] = line.split("=", 1)[1].strip('"')
    if sys.platform == "darwin":
        info["macos"] = platform.mac_ver()[0]
    if sys.platform == "win32":
        info["windows"] = (
            " ".join(platform.win32_ver()[:3]) + " " + platform.win32_edition()
        )
    wsl = wsl_details()
    if wsl:
        info["wsl"] = wsl
    return info


def app_details(bench: Benchmark) -> dict[str, Any]:
    """Ask the app itself what it is (versions, build, frozen or not)."""
    job, result, _out = bench.job_file("info", [], {}, None)
    process = bench.start(job)
    try:
        _o, err = process.communicate(timeout=120)
    except subprocess.TimeoutExpired:
        process.kill()
        raise SystemExit("The app did not answer within 120 s.") from None
    if not result.is_file():
        raise SystemExit(
            "The app did not run the benchmark worker. Is it a build of this "
            f"version (with --pgsl-benchmark-worker)?\n{err.decode(errors='replace')[-800:]}"
        )
    info = json.loads(result.read_text(encoding="utf-8"))
    if bench.app_kind == "built" and not info.get("frozen"):
        raise SystemExit("That program is not a built (PyInstaller) app.")
    if bench.app_kind == "source" and info.get("frozen"):
        raise SystemExit("--app source ran a built app; something is wrong.")
    path = Path(bench.app_path)
    folder = path.parent if bench.app_kind == "built" else path
    info["app_path"] = str(path)
    info["app_size_mb"] = (
        round(folder_bytes(folder) / MB) if bench.app_kind == "built" else None
    )
    info["app_kind"] = bench.app_kind
    return info


# ── the report ────────────────────────────────────────────────────────────


def write_reports(bench: Benchmark, environment: dict) -> None:
    records = list(bench.done.values())
    out = bench.out
    columns = [
        "family",
        "operation",
        "doc",
        "size",
        "options",
        "workers",
        "repeat",
        "status",
        "wall_s",
        "worker_wall_s",
        "cpu_s",
        "cores_busy_avg",
        "cpu_avg_pct_of_all_cores",
        "peak_tree_rss_mb",
        "worker_peak_rss_mb",
        "min_available_mb",
        "input_mb",
        "output_mb",
        "units_per_s",
        "docs_per_minute",
        "scaling",
        "reason",
        "error",
    ]
    with (out / "results.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for record in records:
            row = dict(record)
            row["options"] = fmt_options(record.get("options", {}))
            writer.writerow(row)

    best: dict[tuple, dict] = {}
    limits: dict[tuple, str] = {}
    for record in records:
        if record.get("family") == "concurrency":
            continue
        name = (record["family"], record["operation"], record["doc"])
        if record["status"] == "ok":
            current = best.get(name)
            if current is None or units(record["size"], record["options"]) >= units(
                current["size"], current["options"]
            ):
                best[name] = record
        else:
            why = record.get("reason") or record.get("error") or ""
            where = f"{record['size']} {fmt_options(record.get('options', {}))}"
            limits[name] = f"{record['status']} at {where} {why}".strip()

    summary = {
        "environment": environment,
        "stop_reason": bench.stop_reason,
        "limits": {
            "timeout_s": bench.args.timeout,
            "max_runtime_min": bench.args.max_runtime,
            "memory_budget_mb": round(bench.rss_limit / MB),
            "stop_below_available_mb": round(bench.min_available / MB),
            "min_free_disk_gb": bench.args.min_free_disk_gb,
            "worker_ceiling": bench.args.workers,
        },
        "highest_stable": [],
        "concurrency": [],
    }
    app, computer = environment["app"], environment["computer"]
    kind = app.get("app_kind")
    what = "built app, as people get it" if kind == "built" else "source tree"
    app_line = (
        f"- App: **{kind}** ({what}), version {app.get('app_version')}, "
        f"Python {app.get('python')}, Qt {app.get('qt')}"
    )
    computer_line = (
        f"- Computer: {computer.get('cpu_model')}, {computer.get('cpus_physical')} "
        f"cores / {computer.get('cpus_logical')} threads, "
        f"{computer.get('ram_total_mb')} MB RAM "
        f"({computer.get('ram_available_mb_at_start')} MB free at start), "
        f"{computer.get('platform')}"
    )
    limits_line = (
        f"- Limits: {bench.args.timeout} s per task, memory budget "
        f"{bench.rss_limit / MB:.0f} MB per task, stop when the computer has less "
        f"than {bench.min_available / MB:.0f} MB free, at least "
        f"{bench.args.min_free_disk_gb} GB disk left, at most "
        f"{bench.args.workers} workers."
    )
    lines = ["# Device capacity benchmark", "", f"- When: {computer['when']}"]
    lines += [app_line, computer_line]
    wsl = computer.get("wsl")
    if wsl:
        host = wsl.get("windows_host") or {}
        lines.append(
            f"- Inside WSL {wsl.get('wsl_version')} ({wsl.get('distribution')}). "
            f"The Windows PC itself: {str(host.get('cpu', '?')).strip()}, "
            f"{host.get('ram_total_mb', '?')} MB RAM; "
            f"WSL limits: {wsl.get('wslconfig_limits')}"
        )
    stopped = (
        f"- Stopped early: {bench.stop_reason}"
        if bench.stop_reason
        else "- Ran to the end."
    )
    lines += [
        limits_line,
        stopped,
        "",
        "## Highest workload that finished reliably",
        "",
        "| Task | Document | Largest done | Time | Peak memory | Cores busy | Next step |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, record in sorted(best.items()):
        family, operation, kind = name
        nxt = limits.get(name, "not tried (end of ladder)")
        size = f"{record['size']} {'pictures' if kind == 'images' else 'pages'}"
        if record.get("options"):
            size += f" ({fmt_options(record['options'])})"
        lines.append(
            f"| {operation} | {kind} | {size} | {record['wall_s']:.2f} s | "
            f"{record['peak_tree_rss_mb']:.0f} MB | {record.get('cores_busy_avg')} | {nxt} |"
        )
        summary["highest_stable"].append(
            {
                "family": family,
                "operation": operation,
                "doc": kind,
                "size": record["size"],
                "options": record.get("options"),
                "wall_s": record["wall_s"],
                "peak_tree_rss_mb": record["peak_tree_rss_mb"],
                "cores_busy_avg": record.get("cores_busy_avg"),
                "next": nxt,
            }
        )
    failed_only = [n for n in limits if n not in best]
    for name in failed_only:
        lines.append(f"| {name[1]} | {name[2]} | none | | | | {limits[name]} |")

    conc = [
        r for r in records if r.get("family") == "concurrency" and r["status"] == "ok"
    ]
    if conc:
        lines += [
            "",
            "## Several tasks at once (separate app processes)",
            "",
            (
                "The app itself runs one task at a time per window. This measures "
                "how many app processes this computer can keep busy together."
            ),
            "",
            "| Task | Workers | Time | Documents / minute | Scaling | Peak memory (all) |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for record in sorted(conc, key=lambda r: (r["operation"], r["workers"])):
            lines.append(
                f"| {record['operation']} {record['doc']}-{record['size']} | {record['workers']} | "
                f"{record['wall_s']:.2f} s | {record.get('docs_per_minute')} | "
                f"{record.get('scaling')} | {record['peak_tree_rss_mb']:.0f} MB |"
            )
            summary["concurrency"].append(
                {
                    k: record.get(k)
                    for k in (
                        "operation",
                        "doc",
                        "size",
                        "workers",
                        "wall_s",
                        "docs_per_minute",
                        "scaling",
                        "peak_tree_rss_mb",
                    )
                }
            )

    gui = [
        r
        for r in records
        if r.get("operation") in ("gui_navigate", "gui_busy") and r["status"] == "ok"
    ]
    if gui:
        lines += [
            "",
            "## Window responsiveness",
            "",
            "| Test | Pages | Result |",
            "| --- | --- | --- |",
        ]
        for record in gui:
            m = record.get("metrics", {})
            if record["operation"] == "gui_navigate":
                text = (
                    f"window {m.get('window_s')} s, open + first page "
                    f"{m.get('open_and_first_page_s')} s, page turn median "
                    f"{m.get('flip', {}).get('median_ms')} ms / max "
                    f"{m.get('flip', {}).get('max_ms')} ms, thumbnail pass max "
                    f"{m.get('thumbnail_pass', {}).get('max_ms')} ms ({m.get('platform')})"
                )
            else:
                text = (
                    f"PDF -> Images in the background took {m.get('task_s')} s; "
                    f"longest freeze of the window {m.get('ui_gap', {}).get('max_ms')} ms, "
                    f"{m.get('ui_stalls_over_100ms')} freezes over 100 ms; page turns "
                    f"during the task: p95 {m.get('flip_during_task', {}).get('p95_ms')} ms"
                )
            lines.append(f"| {record['operation']} | {record['size']} | {text} |")

    problems = [r for r in records if r["status"] not in ("ok", "skipped_limit")]
    lines += ["", "## Problems", ""]
    if problems:
        for record in problems:
            lines.append(
                f"- {record['operation']} {record['doc']}-{record['size']}: "
                f"{record['status']} {record.get('error') or ''} "
                f"{record.get('validation', {}) and record['validation'].get('problems', '')}"
            )
    else:
        lines.append("- None: every task that ran finished and its result was checked.")
    lines += [
        "",
        (
            "These are measured safe limits under the settings above, not the "
            "absolute maximum of the hardware. Details: results.jsonl, "
            "results.csv, environment.json."
        ),
    ]
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out / "summary.json").write_text(
        json.dumps(home_safe(summary), indent=1), encoding="utf-8"
    )


# ── main ──────────────────────────────────────────────────────────────────


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Measure how much work this computer can do with PGSL PDF Toolkit.",
        epilog="See docs/DEVICE_CAPACITY.md.",
    )
    parser.add_argument(
        "--app",
        required=True,
        help="the built app (its program, its folder or the macOS .app), "
        "or 'source' for this source tree",
    )
    parser.add_argument("--profile", choices=["quick", "full"], default="quick")
    parser.add_argument(
        "--only",
        default="",
        help="comma list of workloads: " + ",".join([*LADDERS, "concurrency"]),
    )
    parser.add_argument("--max-runtime", type=float, help="minutes for the whole run")
    parser.add_argument("--timeout", type=float, help="seconds per task")
    parser.add_argument("--repeat", type=int, help="runs of each step")
    parser.add_argument("--workers", type=int, help="most app processes at once")
    parser.add_argument(
        "--max-pages", type=int, default=0, help="leave out steps bigger than this"
    )
    parser.add_argument(
        "--memory-budget-pct",
        type=float,
        default=60,
        help="a task may use this %% of the RAM free at start (default 60)",
    )
    parser.add_argument(
        "--min-free-ram-pct",
        type=float,
        default=12,
        help="stop a task when free RAM falls below this %% (default 12)",
    )
    parser.add_argument("--min-free-disk-gb", type=float, default=3)
    parser.add_argument(
        "--gui",
        dest="gui_platform",
        default="offscreen",
        choices=["offscreen", "native"],
        help="draw the window tests off screen (default) or show them",
    )
    parser.add_argument("--out", type=Path, help="results folder")
    parser.add_argument(
        "--resume", type=Path, help="continue the run in this results folder"
    )
    parser.add_argument(
        "--keep-files",
        action="store_true",
        help="keep the generated PDFs and the outputs",
    )
    args = parser.parse_args(argv)
    for name, value in PROFILE_DEFAULTS[args.profile].items():
        if getattr(args, name) is None:
            setattr(args, name, value)
    if args.resume:
        args.out = args.resume
    elif args.out is None:
        tag = platform.system().lower()
        if "microsoft" in platform.release().lower():
            tag += "-wsl"
        stamp = dt.datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
        args.out = ROOT / "capacity-results" / f"{stamp}-{tag}-{args.profile}"
    args.out = args.out.resolve()
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    args.out.mkdir(parents=True, exist_ok=True)
    bench = Benchmark(args)
    log(f"Results: {args.out}")
    environment_file = args.out / "environment.json"
    environment = {
        "computer": describe_computer(args.out),
        "app": app_details(bench),
        "profile": args.profile,
        "arguments": {k: str(v) for k, v in vars(args).items()},
    }
    environment_file.write_text(
        json.dumps(home_safe(environment), indent=1), encoding="utf-8"
    )
    app = environment["app"]
    log(
        f"App: {app['app_kind']} {app.get('app_version')} at {home_safe(app['app_path'])}"
    )
    log(
        f"     Python {app.get('python')}, Qt {app.get('qt')}, PDFium {app.get('pdfium')}, "
        f"qpdf {app.get('qpdf')}, OCR models {len(app.get('ocr_models', []))}"
    )
    computer = environment["computer"]
    log(
        f"Computer: {computer['cpu_model']}, {computer['cpus_logical']} threads, "
        f"{computer['ram_total_mb']} MB RAM ({computer['ram_available_mb_at_start']} MB free), "
        f"{computer['disk_free_gb']} GB disk free"
    )
    wanted = [w for w in args.only.split(",") if w] or [*LADDERS, "concurrency"]
    unknown = [w for w in wanted if w not in LADDERS and w != "concurrency"]
    if unknown:
        log(f"Unknown workloads: {unknown}")
        return 2
    code = 0
    try:
        for family in wanted:
            if bench.stop_reason:
                break
            log(f"\n[{family}]")
            if family == "concurrency":
                bench.concurrency()
            else:
                bench.ladder(family)
    except DiskLimit as error:
        bench.stop_reason = f"disk space limit: {error}"
        code = 1
    except KeyboardInterrupt:
        bench.stop_reason = "stopped with Ctrl+C"
        code = 130
    finally:
        if bench.running is not None:  # a task was running: stop it
            bench.running.kill()
        write_reports(bench, environment)
        if not args.keep_files:
            shutil.rmtree(bench.work, ignore_errors=True)
    log(f"\nSummary: {args.out / 'summary.md'}")
    log((args.out / "summary.md").read_text(encoding="utf-8"))
    return code


if __name__ == "__main__":
    sys.exit(main())
