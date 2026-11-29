# Stress test, round 3 (0.3.1): results, platform matrix and manual checklist

Date: 29-30 Nov 2026 · Branch: `fix/beta-stress-findings` (main, v0.3.0, merged in
first: `cc1b5ac`) · Version: 0.3.1 · Earlier rounds: [round 1](STRESS_TEST.md),
[round 2](STRESS_TEST_ROUND2.md) · Benchmark guide: [DEVICE_CAPACITY.md](DEVICE_CAPACITY.md)

## Summary

- **The scrolling bug is fixed** (R3-01). On Windows and Linux, the wheel over a number
  box, drop-down list or slider in the Toolkit changed that control and stopped the
  panel from scrolling. Now the wheel always scrolls the panel. Checked with real
  operating-system wheel input on X11 (XTest) and Windows (`WM_MOUSEWHEEL`): 16/16
  checks pass on both; with the fix undone (X11), 15/16 fail exactly as in the screen
  recording.
- **The released 0.3.0 Linux app does not start on Ubuntu 24.04 or 22.04** (R3-04,
  R3-05). Downloaded from the GitHub release and tried: it needs glibc 2.43, because
  GitHub's `ubuntu-latest` has moved past 24.04 and PyInstaller copies the build
  machine's libraries. Our bundled `libxcb-cursor`, meant for systems like 22.04,
  needed glibc 2.38 itself. Now built on Ubuntu 22.04, checked by `check_build.py
  --max-glibc 2.35`, and shown to run on 22.04 and 24.04.
- **11 problems fixed in all** (R3-01 to R3-11), each with evidence that it failed
  before the fix (a test, a check on the old build, or a run on Windows): besides the
  two above, undo
  copies could fill the disk (R3-02), a crash left copies of documents in the temp
  folder (R3-03), PDF -> Images left half a set of pictures when cancelled (R3-07),
  page numbering in place failed on Windows (R3-06), a raw PDFium error reached users
  (R3-11), and test-suite problems (R3-08 to R3-10).
- **New: a device capacity benchmark** that runs the built app and reports the largest
  workload of each kind this computer finishes reliably. Run here in WSL (quick and
  full) and on Windows itself (quick).
- **Tests:** Linux 459 passed, 1 skipped (398 passed, 1 skipped right after the merge),
  about 51 s; `ruff check` and `ruff format --check` clean. The wheel tests also on WSLg's
  real X11 (35 passed) and Wayland (34 passed, 1 skipped) platforms. The whole suite ran
  on native Windows 11 for the first time: 3 Windows-only failures found and fixed, now
  456 passed, 4 skipped (POSIX permissions, symbolic links without admin rights).
- **664 real-world PDFs** again through every tool: 0 crashes or hangs, 7,263 tool runs,
  0 broken results, 0 generic "Something went wrong" messages (as in round 2); one raw
  PDFium message now gets the damaged-file message (R3-11).
- **Not verified here:** macOS (no Mac available), a native Linux PC (all Linux runs
  were in WSL2), physical touchpads, screen readers. See the matrix and checklist.

Severity: **Critical** = crash, lost work or the app does not start · **High** = wrong
result or a trap most users hit · **Medium** = wrong or confusing in some cases ·
**Low** = cosmetic, rare or developer-only.

## Environment

| | |
| --- | --- |
| PC | AMD Ryzen 5 5600H (6 cores, 12 threads), 16 GB RAM, Windows 11 Home 10.0.26200 |
| WSL | WSL2, kernel 6.18.58.1-microsoft-standard-WSL2, Ubuntu 24.04.4 (glibc 2.39), WSLg 1.0.79 (X.Org 11.0 XWayland and Wayland); WSL sees 7.4 GB RAM, 2 GB swap, no `.wslconfig` limits |
| Ubuntu 22.04 | The official `ubuntu-base-22.04` root filesystem (SHA-256 checked), glibc 2.35, run in a user namespace on the same WSL2 kernel, with Qt's runtime libraries from the Ubuntu 22.04 archive |
| Python | 3.12.3 (dev venv, pyenv), 3.12.15 (uv-managed, Ubuntu 22.04 build), 3.12.14 (uv-managed, Windows) |
| Libraries | PySide6/Qt 6.11.2, pikepdf 10.16.0 / qpdf 12.4.2, pypdfium2 5.14.0 / PDFium 156.0.8076.0, Pillow 12.3.0 (raqm and fribidi), onnxruntime 1.30.0, RapidOCR 1.4.4 |
| Tools | uv 0.12.23 (WSL) / 0.12.19 (Windows), PyInstaller 6.22.3, pytest 9.1.1, ruff 0.16.10, psutil 7.2.2 (dev only) |

## How it was tested

- **Git first:** a backup branch (`backup/beta-stress-findings-pre-merge-458a709`),
  `git fetch --all --prune --tags`, then `origin/main` (v0.3.0, 5 new commits:
  installers, Mac sheets, the full-screen jump fix) merged into this branch with an
  explicit merge commit. One conflict (two imports on the same line); both kept. 398
  tests passed after the merge.
- **The screen recording** (24 s, Windows) was read frame by frame: the Insert position
  ran from 18 to 24, Before/After page flipped, the rotation turned to 270°, "Apply to"
  went Selected -> Entire -> Current, and each control took the keyboard focus.
- **Automated GUI tests** through the real main window, with wheel events entering Qt
  the way the system sends them (`QTest.wheelEvent` on the window: Qt finds the widget
  under the pointer and the event counts as spontaneous, which is what lets the wheel
  move the focus). Run offscreen, and on the real X11 and Wayland platforms of WSLg
  (`PGSL_TEST_QPA=xcb` / `wayland`), and on Windows.
- **Real wheel input:** `scripts/native_wheel_check.py` opens the real window on the
  screen and makes the operating system send wheel clicks over every control: X11 XTest
  (WSLg) and Windows `WM_MOUSEWHEEL` messages. With `--without-fix` it shows the bug.
- **Builds:** the documented `uv run pyinstaller pdf-toolkit.spec` + `check_build.py
  --run` on Ubuntu 24.04 (WSL), inside Ubuntu 22.04 (as GitHub's runner will now do),
  and natively on Windows 11 (through WSL's interop, in a Windows temp folder).
- **Clean Linux:** the 22.04 build was run inside the Ubuntu 22.04 root filesystem: the
  build check, the capacity benchmark, and the real window on the X display with
  `libxcb-cursor0` removed from the system (A/B with the old and new bundled copy).
- **Capacity benchmark:** quick on the built app in WSL and on Windows (from a folder
  with spaces and non-ASCII letters), full in WSL; see below.
- **Real-world PDFs:** the 664 pdf.js test files from round 2 (all 664 checked against
  their git blob SHA-1 first), every tool, each file in its own process with a time limit.
- **Safety:** memory caps (`systemd-run`, 6 GB, no swap, for the full benchmark; the
  benchmark's own memory checks), disk use watched (WSL disk grew by about 4 GB during
  the round, temporary build folders deleted at the end).

## Bugs found and fixed

| # | Sev. | Problem | Fix |
| --- | --- | --- | --- |
| R3-01 | High | **The wheel over a Toolkit control changed it instead of scrolling** (Windows, Linux). Qt gives each wheel step to the widget under the pointer. QSpinBox and QComboBox take every step (a spin box even at its limit), QSlider while it can move, and spin and combo boxes take the keyboard focus from the wheel (`Qt.WheelFocus`). A mouse wheel on Windows and X11 has no scroll phases, so every step goes to whatever slid under the pointer: "Apply to", the rotation, the insert position changed while the user scrolled. macOS hid it: its style turns combo-box wheel scrolling off, and trackpad swipes have phases that keep a swipe on the widget where it began. | `widgets/wheel_guard.py`: every value control inside the Toolkit's scroll area ignores wheel events (Qt then hands the unchanged event to the scroll area, with its fine steps, pixel deltas, phases and `inverted()`), and gets `Qt.StrongFocus` instead of `Qt.WheelFocus`. Arrows, typing, keys and open lists work as before. 35 tests (`test_toolkit_wheel.py`), 25 fail without the fix; real input 16/16. |
| R3-02 | Medium | **Undo copies could fill the disk** (round 2: N-05). Up to 10 full copies of the PDF in the temp folder (a 500 MB scan: about 6 GB), free space never checked; on many Linux systems the temp folder is in memory. | Before each edit: if the new version plus a 200 MB reserve do not fit, the oldest undo steps are deleted one by one, but only if that can free enough; otherwise the task is refused with "No space left..." (shown as "Not enough disk space") and every undo step is kept. |
| R3-03 | Medium | **A crash left full copies of the open documents in the temp folder** (round 2: N-07), never deleted (nothing cleans `%TEMP%` on Windows). Private, and possibly large. | Each session holds a `QLockFile` in its folder; at start the app deletes only folders whose lock is stale (the program that made it is gone). Tested by killing a real session process. |
| R3-04 | Critical (Linux) | **The released 0.3.0 Linux app does not start on Ubuntu 24.04 or 22.04.** A Linux build needs a glibc as new as the build machine's, and PyInstaller copies system libraries of the build machine into the app. GitHub built it on `ubuntu-latest`, which has moved past 24.04: the release's bundled `libglib` is Ubuntu's glib 2.88 (built for `amd64v3`) and needs glibc 2.43. Tried here with the downloaded release: Ubuntu 24.04 "GLIBC_2.43 not found", Ubuntu 22.04 "GLIBC_2.38 not found" (libstdc++). A build on Ubuntu 24.04 still needs 2.38 (40 files), so 22.04, Mint 21, Debian 12 and RHEL 9 are out too (by their glibc version; not run). | `build.yml` builds Linux on Ubuntu 22.04 (PySide6 6.11 itself needs 2.34). `check_build.py` now prints the glibc a build needs and which files need it; `--max-glibc 2.35` fails the GitHub job if it ever creeps up again. Verified by building inside Ubuntu 22.04: needs 2.35; runs on 22.04 and 24.04. |
| R3-05 | Critical (Linux) | **Our bundled `libxcb-cursor.so.0` needed glibc 2.38 itself** (`__isoc23_strtol`). It exists for systems that lack `libxcb-cursor0` (Qt 6.5+ cannot open windows on X11 without it), such as a default Ubuntu 22.04, and could not load exactly there. On 22.04 with a real X display and no `libxcb-cursor0`: "xcb-cursor0 or libxcb-cursor0 is needed... This application failed to start" (exit 134). | Replaced by Ubuntu 22.04's build (`libxcb-cursor0` 0.1.1-4ubuntu1, MIT): same name, same three functions, needs glibc 2.8. With it the window opens on that system. Provenance in `resources/lib/README.md`. |
| R3-06 | Low | Page numbers written over the input file (output = input) failed on Windows: "Access is denied". The file was replaced while pikepdf still had it open, which Windows refuses. The app never does this (the Session writes a new file); the engine API did. | Replaced after closing. Found by running the whole suite on Windows. |
| R3-07 | Medium | **PDF -> Images left half a set of pictures** (the last maybe half written) when cancelled or when the disk filled up. Split already took its parts back (R2-25). | Same for PDF -> Images; pictures that were there before are never touched. 3 tests, all fail without the fix. |
| R3-08 | Low (dev) | The test suite took 135 s instead of 45 s: ~100 hidden windows and menus left by earlier tests were restyled by every new main window (round 2: N-17). | An autouse fixture deletes the windows each test leaves and restores the style sheet: the 433 tests of that moment then ran in 26 s. |
| R3-09 | Low (dev) | Deprecated calls in the tests: a `QMouseEvent` form (Qt 6) and `Image.getdata` (removed in Pillow 14, Oct 2027) (round 2: N-17). | Replaced; the suite runs without our own deprecation warnings. |
| R3-10 | Low (dev) | `test_registry` compared a `Path` with a POSIX string, so it failed on Windows. | The expected text is built with `Path` too. |
| R3-11 | Low | Export Text and PDF -> Images on a damaged file (corpus: `Pages-tree-refs.pdf`) showed PDFium's own words: "Can't do that: Failed to load page." | The damaged-file message, like the other damaged-file errors; test. |

**Behaviour changes for the reviewers:** the wheel no longer changes Toolkit values or
gives them focus (R3-01; change values by clicking, typing or the keyboard). An edit can
now be refused when the disk is nearly full, and old undo steps can be dropped to make
room (R3-02). PDF -> Images deletes its own pictures when cancelled (R3-07). The
`pgsl_*` temp folders of crashed sessions are deleted at start (R3-03). The Linux
release is built on Ubuntu 22.04 (R3-04).

## Round 2's open points, now

| # | Round 2 | Now | Status |
| --- | --- | --- | --- |
| N-01 | OCR cannot read Hindi or Punjabi | Unchanged; the app says "English" | Confirmed issue; needs a decision and new models (not done) |
| N-02 | OCR runs English words together, mixes l / I | Unchanged (the benchmark's clean pages read back 100% of words, as substrings) | Low-priority improvement |
| N-03 | Edit-restricted PDFs lose their protection | Unchanged | Design decision requiring consideration |
| N-04 | 1.5% of damaged PDFs open but no tool can change them; said only after trying | Unchanged | Low-priority improvement |
| N-05 | Undo copies about 12x the PDF, no free-space check | **Fixed (R3-02)** | Genuine risk, fixed |
| N-06 | Quitting during a task waits for it | Unchanged | Low-priority improvement |
| N-07 | A crash leaves document copies in temp | **Fixed (R3-03)** | Genuine risk, fixed |
| N-08 | Watermark smaller on turned pages | Unchanged | Low-priority improvement |
| N-09 | Hindi watermark needs raqm + fribidi; unknown in built apps | The Linux (24.04 and 22.04) and Windows builds report raqm and fribidi available (benchmark `info`) | Partially verified: macOS not checked |
| N-10 | Merge/Insert errors don't name the file | Unchanged | Low-priority improvement |
| N-11 | Delete key does nothing on thumbnails | Unchanged | Low-priority improvement |
| N-12 | Wording: "..." vs "…", spellings, button case | Unchanged | Low-priority improvement |
| N-13 | Broken XMP metadata blocks saving | Still seen on one fuzzed corpus file (`PDFBOX-3148-2-fuzzed.pdf`): the page tools say "This PDF can't be read" | Confirmed issue (rare); not fixed |
| N-14 | "Images saved" builds one widget per file | Unchanged | Low-priority improvement |
| N-15 | No Gurmukhi page numbers | Unchanged | Design decision (feature) |
| N-16 | The current page counts as "selected" | Unchanged | Design decision |
| N-17 | Tests leave windows alive; deprecated calls | **Fixed (R3-08, R3-09)** | Fixed |
| N-18 | Not tested: Windows 260-character paths, network drives, screen readers, built apps | Built apps now tested (Linux, Windows); paths with spaces and non-ASCII letters on Windows tested | Partially verified: long paths, network drives, screen readers not run |

## Found, not fixed

| # | Sev. | Problem | Suggestion |
| --- | --- | --- | --- |
| R3-N1 | Low | **The page-structure tools slow down sharply on huge documents.** Merge, Insert, Split, Reverse, Reorder and Delete move pages one at a time through qpdf's page list; three times the pages take 7-9 times as long. Built app, WSL: at 2,000 pages all take 2 s or less; at 10,000 pages 5-36 s; at 30,000 pages Delete 36 s, Split 45 s, Reorder 77 s, Insert 92 s, Reverse 227 s, Merge (60,000 pages out) 315 s. The window stays usable (they run in the background), but Reverse shows no progress. | Build the new page list in one step instead of page by page, with tests that bookmarks, links and form fields still work. Documents of normal size are not affected. |
| R3-N2 | Low | The preview's page-number box still takes the wheel (and the focus) when hovered. It is not in a scrolling panel, so nothing is trapped; turning pages with the wheel there may even be wanted. | Decide whether it should behave like the Toolkit. |
| R3-N3 | Low | On Wayland a drop-down list opens only in answer to real input ("Failed to create grabbing popup"), so its automated test is skipped there. The app uses X11 (XWayland) by default on such desktops (`platform_compat.py`), which avoids this for users. | None needed now; keep the X11 default. |
| R3-N4 | Low | Page numbers on 20,000 pages use 730 MB (the overlay for all pages is made in memory first); Export Text keeps the whole text in memory (538 MB at 30,000 pages). Fine on this PC; a 4 GB computer would feel it around 50,000-100,000 pages. | Make the overlay in chunks if such documents matter. |

## Device capacity on this PC

All runs used a **built app** on this PC (the result folders are in `capacity-results/`
and a scratch folder on this computer; they are not committed).

| Run | App | Profile | Steps | Result |
| --- | --- | --- | --- | --- |
| WSL2 (Ubuntu 24.04) | the 22.04 build (0.3.1), made inside Ubuntu 22.04 as GitHub will build it | full, each step twice, under a 6 GB hard memory cap | 158 | all passed, results checked; 49 min |
| WSL2 | local Ubuntu 24.04 build, made before the version bump (it says 0.3.0) | quick | 42 | all passed |
| Windows 11 | Windows build (0.3.1), run from a folder with spaces and non-ASCII letters | quick | 42 | all passed |
| Ubuntu 22.04 root filesystem | the 22.04 build (0.3.1) | quick, 13 workloads | 34 | all passed |
| WSL2 (Ubuntu 24.04) | the 22.04 build (0.3.1), runs on a newer Linux | quick, 5 workloads | 8 | all passed |

**No safety limit was reached.** Every task finished the largest step of its ladder, so
the real limits of this PC are higher than these numbers. During the full run the
computer never had less than 4.2 GB of its 7.6 GB free (WSL's share; the PC has 16 GB),
and the largest single task used 730 MB.

Largest workload finished reliably (WSL, full; time includes starting the app):

| Task | Largest step | Time | Peak memory | Notes |
| --- | --- | --- | --- | --- |
| Open (count pages + qpdf) | 30,000 pages | 1.4 s | 141 MB | linear |
| Rotate | 30,000 pages | 3.5 s | 197 MB | linear |
| Watermark | 20,000 pages | 2.5 s | 224 MB | linear |
| Page numbers | 20,000 pages | 20.5 s | 730 MB | the overlay is built in memory |
| Export Text | 30,000 pages | 23-26 s | 538 MB | the whole text is kept in memory |
| Delete every other page | 30,000 pages | 36 s | 186 MB | grows faster than linear |
| Split into 4 | 30,000 pages | 45 s | 248 MB | grows faster than linear |
| Reorder | 30,000 pages | 71-77 s | 193 MB | grows faster than linear |
| Insert 3,000 pages | 30,000 pages | 92 s | 222 MB | grows faster than linear |
| Reverse | 30,000 pages | 227-237 s | 260 MB | grows faster than linear (R3-N1) |
| Merge two 30,000-page PDFs | 60,000 pages out | 315-329 s | 480 MB | grows faster than linear (R3-N1) |
| Compress scans (150 DPI) | 500 pages | 6.2 s | 161 MB | 21% smaller |
| Compress camera photos (4000 x 3000) | 60 pages | 7.8 s | 178 MB | 92.5% smaller |
| PDF -> Images | 50 pages at 600 DPI; 200 at 150 DPI | 41 s; 25 s | 466 MB; 143 MB | linear in pixels |
| Images -> PDF | 600 photos | 2.7 s | 492 MB | |
| OCR (English) | 40 pages | 89-92 s | 637 MB | about 2.3 s a page, 11 cores busy; every word read back |
| Draw pages (preview) | 200 mixed pages | 1.7 s | 108 MB | |
| Edits + undo + Save As (Session) | 2,000 pages, 10 edits | 2.1 s | 87 MB | |
| Main window: open, 200 page turns, thumbnails | 5,000 pages | 2.0 s | 242 MB | see below |

**The window stays responsive.** In the real main window (offscreen) with a 5,000-page
PDF: opening and drawing the first page took 0.17 s, a page turn 2.5 ms (median; at
most 14 ms), drawing the thumbnails that scroll into view at most 23 ms. With PDF ->
Images of 100 pages running in the background and a page turn every 30 ms, the longest
time the window could not react was 42 ms (no freeze over 100 ms). The PDFium lock
(round 2) makes a page turn wait for at most one page of the background task.

**Memory over time.** 120 rounds of Rotate + Watermark + two Undos in one session
(60 pages): the memory floor stayed at 82-84 MB from start to end, so nothing leaks.
Single readings sometimes jumped by about 56 MB (the size of the watermark picture)
and came back down later: the memory allocator keeps a large freed block for a while.
The round-3 memory test compares the floors, not single readings (a first version
compared single readings and failed once in four full runs).

**Several app processes at once** (the app runs one task at a time per window):

| Task | 1 | 2 | 4 | 8 processes |
| --- | --- | --- | --- | --- |
| Compress 40 scanned pages: documents per minute | 85 | 160 | 260 | 412 |
| ... scaling (1.0 = perfect) | 1.0 | 0.95 | 0.77 | 0.61 |
| Watermark 2,000 pages: documents per minute | 80 | 140 | 258 | 387 |
| ... peak memory of all processes | 180 MB | 360 MB | 720 MB | 1,440 MB |

So this PC (6 cores, 12 threads) runs about 4 app processes at near full speed each;
8 still add throughput, but less (shared cores and memory bandwidth).

**WSL versus Windows on the same PC** (same code: the 22.04 Linux build in WSL, from
the full run; the Windows build on Windows, from its quick run; only sizes both ran;
the two runs did not overlap; time includes starting the app):

| Task | Size | WSL | Windows |
| --- | --- | --- | --- |
| Open | 2,000 pages | 0.30 s, 76 MB | 0.51 s, 61 MB |
| Rotate | 2,000 pages | 0.49 s, 81 MB | 0.73 s, 66 MB |
| Merge | 2 x 2,000 pages | 2.05 s, 101 MB | 2.00 s, 84 MB |
| Page numbers | 1,000 pages | 1.02 s, 139 MB | 1.29 s, 121 MB |
| Compress | 40 scanned pages | 0.71 s, 88 MB | 0.84 s, 71 MB |
| PDF -> Images | 10 pages at 150 DPI | 1.48 s, 101 MB | 1.08 s, 84 MB |
| OCR | 1 page | 3.90 s, 509 MB | 4.26 s, 408 MB |
| Main window, 100 pages | open, turns, thumbnails | 1.16 s, 119 MB | 1.52 s, 100 MB |
| Window with a task running | 20 pages | 2.85 s, 154 MB | 2.02 s, 126 MB |

Starting the app takes about 0.1-0.2 s longer on Windows, so small tasks are slower
there; PNG-heavy work (PDF -> Images) is faster on Windows; OCR is a little slower on
Windows, where the OCR engine kept about 5 cores busy instead of 10. Windows reports
about 15% less memory for the same work (it counts a process's memory differently).
Both are fine for everyday documents.

Notes on the measurements: memory is the larger of 0.1 s samples of the whole process
tree and the process's own high-water mark; CPU is sampled every 0.1 s. The 664-PDF
corpus run and two test-suite runs overlapped with about 5 minutes of the full run,
during single-core page-tool steps (Reverse, Reorder, Delete at 30,000 pages); those
times may be a few percent high.

## Cross-platform acceptance matrix

**Automated** = run by a test or script here, without a person; **manual** = a person
using the app. Nothing in this round was tested manually by a person. "Linux (WSL)"
is WSL2 on this PC (WSLg's X11 and Wayland, Ubuntu 24.04, plus the Ubuntu 22.04 root
filesystem); it does **not** count as a native Linux PC. "Windows" is Windows 11 itself
(Windows Python and Qt's Windows platform), driven from WSL.

Evidence: **A** automated GUI tests, offscreen · **X** the same on WSLg's real X11
and Wayland platforms · **R** real operating-system wheel input
(`native_wheel_check.py`: X11 XTest, Windows `WM_MOUSEWHEEL`) · **W** the whole test
suite on Windows 11 (448 passed, 4 skipped) · **B** the built app: `check_build.py
--run` on the real display, and capacity-benchmark tasks with checked results · **J**
the Ubuntu 22.04 build run inside Ubuntu 22.04 · **C** the 664-PDF corpus.

| | Linux (WSL2) | Native Linux PC | Windows 11 | macOS |
| --- | --- | --- | --- | --- |
| Toolkit scrolling over number boxes | PASS (A, X, R) | NOT RUN | PASS (W, R) | NOT RUN |
| ... over drop-down lists | PASS (A, X, R) | NOT RUN | PASS (W, R) | NOT RUN |
| ... over text fields | PASS (A, X, R) | NOT RUN | PASS (W, R) | NOT RUN |
| Normal mouse-wheel scrolling | PASS (R: XTest wheel buttons) | NOT RUN | PASS (R: 120-unit wheel messages) | NOT RUN |
| Trackpad scrolling | PARTIALLY VERIFIED (A, X: phased swipes with pixel deltas, 1/8 steps, inverted events made inside Qt; no physical touchpad) | NOT RUN | PARTIALLY VERIFIED (W: the same tests) | NOT RUN |
| Keyboard editing | PASS (A, X) | NOT RUN | PASS (W) | NOT RUN |
| Spin-box arrow buttons | PASS (A, X) | NOT RUN | PASS (W) | NOT RUN |
| Open drop-down list | PASS (A; X on X11; skipped on Wayland, see R3-N3) | NOT RUN | PASS (W) | NOT RUN |
| Page navigation | PASS (A, B) | NOT RUN | PASS (W, B) | NOT RUN |
| PDF preview | PASS (A, B, C) | NOT RUN | PASS (W, B) | NOT RUN |
| Thumbnails | PASS (A, B) | NOT RUN | PASS (W, B) | NOT RUN |
| Background PDF processing | PASS (A, B, C) | NOT RUN | PASS (W, B) | NOT RUN |
| OCR (English) | PASS (B, J) | NOT RUN | PASS (B) | NOT RUN |
| OCR (Hindi, Punjabi) | FAIL (known, N-01) | FAIL (known) | FAIL (known) | FAIL (known) |
| Text export | PASS (A, B, C) | NOT RUN | PASS (W, B) | NOT RUN |
| Compression | PASS (A, B, C) | NOT RUN | PASS (W, B) | NOT RUN |
| Merge and split | PASS (A, B, C) | NOT RUN | PASS (W, B) | NOT RUN |
| Save and Save As | PASS (A) | NOT RUN | PASS (W) | NOT RUN |
| Undo | PASS (A, B) | NOT RUN | PASS (W, B) | NOT RUN |
| Cancellation | PASS (A) | NOT RUN | PASS (W) | NOT RUN |
| Dark/light mode | PARTIALLY VERIFIED (A: switching works; how it looks not judged) | NOT RUN | PARTIALLY VERIFIED (W) | NOT RUN |
| Window resizing | PASS (A: rapid-use stress test) | NOT RUN | PASS (W) | NOT RUN |
| File dialogs | PARTIALLY VERIFIED (A: dialogs replaced in tests; the system's own dialogs not opened) | NOT RUN | PARTIALLY VERIFIED (W: same) | NOT RUN |
| Built app starts | PASS (B: 24.04 real X display; J: 22.04 offscreen and real X display) | NOT RUN | PASS (B: real desktop, 10 s) | NOT RUN |
| Built app processes PDFs | PASS (B, J: every benchmark task, results checked) | NOT RUN | PASS (B: 42 quick-benchmark steps, results checked) | NOT RUN |

macOS: no Mac was available. Native Linux PC: every Linux result above comes from WSL2
on Windows (WSLg's display, and a 22.04 root filesystem on the same kernel), not from a
Linux installed on a PC with its own desktop.

## Manual checklist (people with the real devices)

Tick each on a real computer, with the **built app** (from the GitHub build for the PR,
or `dist/` after `uv run pyinstaller pdf-toolkit.spec --noconfirm`), with a mouse
**and** a touchpad where there is one. Open a PDF of 20+ pages and use the Pages group
(it is the longest).

**Scrolling the Toolkit (R3-01), on Windows, Linux and macOS**
- [ ] Hover over "Apply to", the rotation angle, Before/After page and the page number
  of Insert; turn the wheel both ways: the panel scrolls; nothing changes; no blue focus
  frame appears.
- [ ] Keep the pointer still and scroll from the top to the bottom and back: it never
  sticks on a control.
- [ ] Compress: the quality slider; Convert: the DPI box; Stamp: every box and list:
  the same.
- [ ] Click into the insert page number, type 5, then scroll on: the panel scrolls and
  the 5 stays.
- [ ] The arrows of a number box, the Up/Down keys, typing: they still change the value.
- [ ] Click a drop-down list open, scroll inside it, pick with the keyboard: works.
- [ ] Two-finger touchpad scrolling, with natural scrolling on and off; on Windows a
  precision touchpad; on macOS the trackpad and a Magic Mouse; a free-spinning
  high-resolution wheel if you have one.

**Linux (R3-04, R3-05)**
- [ ] On Ubuntu 22.04 or Linux Mint 21 (ideally a fresh install, without
  `libxcb-cursor0`): unpack the GitHub Linux build, start it: the window opens.
- [ ] On Ubuntu 24.04 (GNOME on Wayland) and on a KDE or X11 session: the same.
- [ ] `ldd --version` on the tester's machine is 2.35 or newer.

**Disk and temp (R3-02, R3-03, R3-07)**
- [ ] Kill the app (Task Manager / `kill -9`) with a PDF open; start it again: the
  `pgsl_*` folder in the temp folder is gone.
- [ ] PDF -> Images on a 100-page PDF, Cancel half-way: no pictures left in the folder.

**From round 2, still open for a person**
- [ ] Watermark `प्रतिलिपि` in the built app on macOS: the letters are joined.
- [ ] Narrator / VoiceOver / Orca read the Toolkit controls.
- [ ] A network drive and a path longer than 260 characters on Windows.

**Capacity on your own computer**
- [ ] `scripts/run_capacity.sh` (Linux, WSL, macOS) or
  `scripts\run_capacity_windows.ps1` (Windows); send `summary.md`.

## Run it again

```bash
uv run ruff check . && uv run ruff format --check .
uv run pytest tests/                                   # offscreen
PGSL_TEST_QPA=xcb uv run pytest tests/unit/test_toolkit_wheel.py   # real X11 windows
uv run python scripts/native_wheel_check.py            # real wheel input (X11, Windows)
uv run python scripts/native_wheel_check.py --without-fix   # shows the old bug
uv run pyinstaller pdf-toolkit.spec --noconfirm
uv run python packaging/check_build.py --run --max-glibc 2.35   # Linux
scripts/run_capacity.sh                                # capacity, quick (see DEVICE_CAPACITY.md)
uv run python scripts/stress_corpus.py <folder of PDFs> <work folder>
```
