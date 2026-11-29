"""The developer-only benchmark worker and the device capacity runner.

The worker ships inside the app, so it must refuse anything but its own
jobs: unknown operations, files outside the runner's work folder, folders
the runner did not make. Each test runs it as a separate program, as the
runner does.

Run with:  uv run pytest tests/unit/test_benchmark.py -v
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pikepdf
import pytest

from pdf_toolkit.devtools.benchmark import FLAG, MARKER, OPERATIONS

ROOT = Path(__file__).resolve().parents[2]


def make_pdf(path: Path, pages: int) -> Path:
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page()
    pdf.save(path)
    return path


def work_folder(tmp_path: Path, marked: bool = True) -> Path:
    work = tmp_path / "work"
    (work / "jobs").mkdir(parents=True)
    (work / "in").mkdir()
    if marked:
        (work / MARKER).write_text("test\n")
    return work


def write_job(work: Path, **job) -> Path:
    path = work / "jobs" / "job.json"
    path.write_text(json.dumps({"schema": 1, **job}), encoding="utf-8")
    return path


def run_worker(job: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "PGSL_BENCHMARK_QPA": "offscreen"}
    return subprocess.run(
        [sys.executable, "-m", "pdf_toolkit.devtools.benchmark", str(job)],
        capture_output=True,
        text=True,
        timeout=180,
        env=env,
        check=False,
    )


def test_a_job_runs_and_its_result_is_checked(tmp_path):
    work = work_folder(tmp_path)
    make_pdf(work / "in" / "doc.pdf", 7)
    job = write_job(
        work,
        operation="rotate",
        inputs=["in/doc.pdf"],
        expect_pages=7,
        output="out/rotate",
        result="results/rotate.json",
    )

    done = run_worker(job)

    assert done.returncode == 0, done.stderr
    result = json.loads((work / "results" / "rotate.json").read_text())
    assert result["ok"] is True
    assert result["validation"]["pages"] == 7
    assert result["frozen"] is False  # from source, and it says so
    assert result["wall_s"] > 0
    assert result["peak_rss_bytes"] > 0
    with pikepdf.open(work / "out" / "rotate" / "result.pdf") as pdf:
        assert all(int(page.get("/Rotate", 0)) == 90 for page in pdf.pages)


def test_a_wrong_result_is_reported(tmp_path):
    work = work_folder(tmp_path)
    make_pdf(work / "in" / "doc.pdf", 4)
    job = write_job(work, operation="rotate", inputs=["in/doc.pdf"], expect_pages=5)

    done = run_worker(job)

    assert done.returncode == 1
    result = json.loads((work / "results" / "job.json").read_text())
    assert result["ok"] is False
    assert "4 pages, expected 5" in result["validation"]["problems"]


@pytest.mark.parametrize(
    ("marked", "job", "why"),
    [
        (False, {"operation": "rotate", "inputs": ["in/doc.pdf"]}, "work folder"),
        (True, {"operation": "rm -rf", "inputs": []}, "unknown operation"),
        (True, {"operation": "rotate", "inputs": ["../outside.pdf"]}, "outside"),
        (
            True,
            {"operation": "rotate", "inputs": ["in/doc.pdf"], "output": "/tmp/x"},
            "outside",
        ),
        (True, {"operation": "rotate", "result": "../../r.json"}, "outside"),
    ],
)
def test_the_worker_refuses_jobs_it_must_not_run(tmp_path, marked, job, why):
    work = work_folder(tmp_path, marked=marked)
    make_pdf(work / "in" / "doc.pdf", 2)
    (tmp_path / "outside.pdf").write_bytes((work / "in" / "doc.pdf").read_bytes())

    done = run_worker(write_job(work, **job))

    assert done.returncode == 2
    assert why in done.stderr
    assert not (work / "results").exists()
    assert not (work / "out").exists()


def test_the_worker_knows_only_its_own_operations():
    assert "info" in OPERATIONS
    assert all(name.replace("_", "").isalpha() for name in OPERATIONS)


def test_the_app_starts_the_worker_only_with_its_flag(tmp_path, monkeypatch):
    """`<app> --pgsl-benchmark-worker JOB` runs the job and exits; no window."""
    from PySide6.QtWidgets import QApplication

    from pdf_toolkit import main as app_main

    work = work_folder(tmp_path)
    make_pdf(work / "in" / "doc.pdf", 3)
    job = write_job(work, operation="open", inputs=["in/doc.pdf"], expect_pages=3)
    before = len(QApplication.topLevelWidgets())
    settings = os.environ["PGSL_SETTINGS_FILE"]
    monkeypatch.setattr(sys, "argv", ["pgsl-pdf-toolkit", FLAG, str(job)])
    try:
        with pytest.raises(SystemExit) as stop:
            app_main.main()
    finally:
        # The worker points the settings at its work folder; put them back
        os.environ["PGSL_SETTINGS_FILE"] = settings
        os.environ["QT_QPA_PLATFORM"] = "offscreen"

    assert stop.value.code == 0
    assert len(QApplication.topLevelWidgets()) == before  # no window opened
    assert json.loads((work / "results" / "job.json").read_text())["ok"] is True


def test_the_capacity_runner_measures_and_reports(tmp_path):
    """A small run of scripts/device_capacity.py from source, end to end."""
    out = tmp_path / "results"
    done = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "device_capacity.py"),
            "--app",
            "source",
            "--only",
            "open,page_ops",
            "--max-pages",
            "200",
            "--out",
            str(out),
        ],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    environment = json.loads((out / "environment.json").read_text())
    assert environment["app"]["app_kind"] == "source"
    assert environment["computer"]["cpus_logical"] >= 1
    records = [json.loads(line) for line in (out / "results.jsonl").open()]
    assert {r["operation"] for r in records} == {
        "open",
        "rotate",
        "reverse",
        "reorder",
        "delete",
    }
    assert all(r["status"] == "ok" for r in records)
    assert all(r["peak_tree_rss_mb"] > 0 for r in records)
    summary = (out / "summary.md").read_text()
    assert "Highest workload that finished reliably" in summary
    assert (out / "results.csv").read_text().count("\n") == len(records) + 1
    assert not (out / "work").exists()  # generated files are removed


def test_the_runner_refuses_a_missing_app(tmp_path):
    done = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "device_capacity.py"),
            "--app",
            str(tmp_path / "no-such-app"),
            "--out",
            str(tmp_path / "r"),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode != 0
    assert "No built app" in done.stderr
