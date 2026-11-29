# Device capacity benchmark

How much work can a computer do with PGSL PDF Toolkit? The benchmark runs the
**built app** (or, if asked, the source tree) on generated PDFs of growing
size, measures each task, checks each result, and reports the biggest
workload of each kind that finished reliably on that computer.

The numbers it reports are the **measured safe limits under its safety
settings**, not the absolute maximum the hardware could reach: it stops
growing a workload before the computer gets into trouble.

## Quick start

Build the app first (see [BUILDING.md](BUILDING.md)), then from the project
folder:

| Where | Quick run (a few minutes) | Complete run (up to 2 hours) |
| --- | --- | --- |
| Linux, or inside WSL | `scripts/run_capacity.sh` | `scripts/run_capacity.sh --profile full` |
| macOS | `scripts/run_capacity.sh` | `scripts/run_capacity.sh --profile full` |
| Windows (PowerShell, not WSL) | `powershell -ExecutionPolicy Bypass -File scripts\run_capacity_windows.ps1` | `... -File scripts\run_capacity_windows.ps1 -Mode full` |

The wrappers find the app in `dist/` (macOS: `dist/PGSL PDF Toolkit.app`) and
start `scripts/device_capacity.py`. You need [uv](https://docs.astral.sh/uv/)
and the project's development dependencies (`uv sync`); the benchmark itself
uses `psutil`, which is a development dependency only and is not in the app.

Another app (for example the installed one), or the source tree:

```bash
uv run python scripts/device_capacity.py --app "/path/to/pgsl-pdf-toolkit"
uv run python scripts/device_capacity.py --app source
```

```powershell
uv run python scripts\device_capacity.py --app "$env:LOCALAPPDATA\Programs\PGSL PDF Toolkit\pgsl-pdf-toolkit.exe"
```

`--app` accepts the program, the folder it is in, or the macOS `.app`.

## Comparing WSL and Windows on the same PC

Run the same profile twice:

1. In WSL: `scripts/run_capacity.sh` (uses the Linux build in `dist/`).
2. In Windows PowerShell, in a copy of the project on a Windows drive (for
   example `C:\src\pgsl-pdf-toolkit`), after building the Windows app there
   (`uv sync`, then `uv run pyinstaller pdf-toolkit.spec --noconfirm`):
   `powershell -ExecutionPolicy Bypass -File scripts\run_capacity_windows.ps1`

Each run writes its own folder in `capacity-results/`, named with the date,
the system and `-wsl` for WSL. Compare the two `summary.md` files.

Keep in mind what WSL is: a Linux virtual machine with its own share of the
PC. The WSL report shows both what Linux sees (by default about half the RAM)
and the Windows PC itself (seen through WSL's interop), plus any limits in
`%UserProfile%\.wslconfig`. A WSL memory figure is not the PC's installed RAM.
Do not run the Windows benchmark on a project folder inside WSL
(`\\wsl$\...`): build and run it from a Windows drive. The Windows build
cannot be benchmarked from inside WSL; the script refuses an `.exe` there.

## Profiles and options

| Option | What it does |
| --- | --- |
| `--profile quick` | Small workloads, every task once (default; a few minutes) |
| `--profile full` | Up to 30,000-page documents, 600 DPI pictures, 60 camera photos, 40 OCR pages; each step twice |
| `--only compress,ocr,gui` | Only these workloads: `open`, `page_ops`, `stamp`, `files`, `export_text`, `render`, `compress_scans`, `compress_photos`, `pdf_to_images`, `images_to_pdf`, `ocr`, `gui`, `gui_busy`, `session`, `concurrency` |
| `--repeat 3` | Run each step 3 times (a step counts as done only if every run passed) |
| `--max-pages 2000` | Leave out steps bigger than this |
| `--timeout 600` | Seconds one task may take (quick 180, full 900) |
| `--max-runtime 60` | Minutes for the whole run; no new step starts after that (quick 15, full 120) |
| `--workers 8` | Most app processes at once in the concurrency test (quick 4, full 8; never more than the CPU threads) |
| `--memory-budget-pct 60` | A task may use this share of the RAM that was free at the start |
| `--min-free-ram-pct 12` | Stop a task as soon as the computer's free RAM falls below this |
| `--min-free-disk-gb 3` | Never let the disk with the results go below this |
| `--gui native` | Show the window tests on the screen (default: off screen) |
| `--out DIR` | Where the results go (default `capacity-results/<date>-<system>-<profile>`) |
| `--resume DIR` | Continue an interrupted run in DIR; finished steps are not run again |
| `--keep-files` | Keep the generated PDFs and the tasks' outputs |

Repeat one workload: `--only compress_photos --repeat 3`. Continue after
Ctrl+C or a time limit: `--resume capacity-results/<folder>`.

On Linux, `PGSL_CAP=6G scripts/run_capacity.sh --profile full` also runs the
whole benchmark under a hard memory cap (systemd), on top of its own checks.

## What it does

1. **Asks the app what it is.** The app is started with
   `--pgsl-benchmark-worker` and its `info` task reports its version, whether
   it is a built app (and its build information: commit, PyInstaller,
   Python), the Qt, PDFium and qpdf versions, the OCR models and fonts it
   contains. A program that is not a built app is refused for `--app <path>`,
   and `--app source` results always say "source".
2. **Makes test documents** (same every time, seeded): text pages, pages
   scanned at 150 DPI, camera photos (4000 x 3000), mixed page sizes with
   turned pages, clean English pages for OCR with the words on them known,
   and JPEG/PNG photos. Nothing of yours is used or touched.
3. **Runs each task in its own app process**, with growing size: open, draw
   pages, the page tools, stamp tools, merge/split/insert, export text,
   compress, PDF -> Images at 72-600 DPI, Images -> PDF, OCR, the real main
   window (open, page turns, thumbnails), the window while a task runs in the
   background, and edits/undo/save through the Session. Every result is
   checked: it opens in qpdf and PDFium, has the right number of pages and
   sensible page sizes, pictures can be read, OCR reads back the words.
4. **Several at once**: the same task in 1, 2, 4... app processes together.
   The app itself runs one task at a time per window; this shows how many
   copies the computer can keep busy.
5. **Stops growing a workload** when a step fails, times out, runs the
   computer low on memory, or when the next step is estimated (from the one
   before) to pass the time limit or the memory budget.

## Results

Each run writes a folder in `capacity-results/` (ignored by git):

| File | What is in it |
| --- | --- |
| `summary.md` | The report to read: largest workload per task, several at once, window responsiveness, problems |
| `summary.json` | The same, for programs |
| `results.jsonl` | One line per step with every measurement and the result check |
| `results.csv` | The same, for a spreadsheet |
| `environment.json` | The computer and the app (versions, build) |

Paths under your home folder are written as `~`, so the files can be shared.

## What the numbers mean

| Measurement | Meaning |
| --- | --- |
| Largest done | The biggest step of that task that finished, with a checked result, every time it ran |
| Next step | Why it stopped there: `end of ladder` (all steps passed), `skipped_limit` (estimated to pass a limit), `timeout`, `failed`, `stopped_low_memory`, `stopped_memory_budget` |
| Time (`wall_s`) | Seconds from starting the app process to its end, including starting the app |
| `startup_s` | The part of that time the app needed to start (import Python, Qt...) |
| `units_per_s` | Pages (or pictures) per second of the task itself, start-up left out |
| Peak memory | Highest memory in use (resident set) by the app process and any processes it started; the larger of 0.1 s samples and the process's own record |
| Cores busy | CPU time divided by elapsed time: 1.0 = one core fully busy; OCR uses several |
| CPU % of all cores | The same as a share of all CPU threads of the computer |
| `min_available_mb` | The least free RAM the computer had during the step |
| Documents / minute, Scaling | Several at once: throughput, and how close to "N times as fast with N processes" it got (1.0 = perfect) |
| Page turn, thumbnail pass | Milliseconds to show another page, and to draw the thumbnails that came into view, in the real main window |
| Longest freeze | While PDF -> Images runs in the background and pages are turned every 30 ms: the longest time the window could not react (a timer that should fire every 5 ms) |
| OCR `word_score` | Share of the known words on the page that OCR read back |

## Safety

- One task per app process, with a time limit per task and for the whole run.
- At most `--workers` processes at once, never more than the CPU threads.
- Memory is checked every 0.1 s; a task is stopped at once when the computer's
  free RAM falls below `--min-free-ram-pct`, or when the task uses more than
  its memory budget. Steps estimated to pass the budget are not started.
- The disk must keep `--min-free-disk-gb` free; outputs are deleted after each
  step, and the generated documents at the end.
- A throwaway settings file: your app settings (window size, dark mode) are
  never read or changed.
- Ctrl+C stops the running task and still writes the report.

## How the worker in the app is kept safe

The benchmark needs the built app to run tasks without its window. That is
`pdf_toolkit/devtools/benchmark.py`, started only by
`<app> --pgsl-benchmark-worker <job file>`. It:

- runs only the named operations listed in it (no other code);
- reads and writes only inside the work folder the runner made, and only if
  that folder holds the runner's marker file (`.pgsl-benchmark`);
- uses the same code the app uses (core engines, the Session and its
  background thread, the real main window), so what it measures is the app.

People using the app never start it this way. Tests:
`tests/unit/test_benchmark.py`.
