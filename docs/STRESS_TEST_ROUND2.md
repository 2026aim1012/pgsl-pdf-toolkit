# Stress test, round 2 (before the beta): results and manual checklist

Date: 29 Nov 2026 · Branch: `fix/beta-stress-findings` (from `fix/stress-findings`,
which is now in `main`, v0.3.0) · Round 1: [STRESS_TEST.md](STRESS_TEST.md) ·
Round 3 (0.3.1, what happened to the open points below):
[STRESS_TEST_ROUND3.md](STRESS_TEST_ROUND3.md)

## Summary

- **28 problems fixed**, each with a regression test that fails without the fix. Four of
  them could crash the app or lose the user's work.
- **18 open points reported, not fixed.** They need a team decision or bigger work, for
  example OCR cannot read Hindi or Punjabi.
- **664 real-world PDFs** went through every tool: no crash, no hang, and no tool ever
  reported success with a broken result. Generic "Something went wrong" messages went
  from 52 to 0.
- Tests: 391 pass, 1 skipped (no Punjabi font on the test machine, as in round 1).
  `ruff check` and `ruff format --check` are clean. The suite takes about 40 s.

Severity: **Critical** = crash or lost work · **High** = wrong result or a trap most users
would hit · **Medium** = wrong or confusing in some cases · **Low** = cosmetic or rare.

## How it was tested

- **Machine:** WSL2 (Ubuntu) on Windows, 12 cores, 7.4 GB RAM.
  - The Windows drive had 43 GB free, and WSL's virtual disk grows but never shrinks. So
    test files were kept under 1 GB at any time and deleted afterwards.
- **Memory limit:** every run had a hard cap of 2–3 GB and no swap
  (`systemd-run --user --scope -p MemoryMax=…`). A runaway test was killed instead of
  freezing the computer; R2-13 was measured exactly this way.
- **Real-world files:** the 664 PDFs under 600 KB from the
  [pdf.js test suite](https://github.com/mozilla/pdf.js/tree/master/test/pdfs). Many are
  broken on purpose: fuzzed, encrypted, loops in the page tree, giant images.
  - Each file ran in its own child process with a time limit, so a crash or hang would
    be recorded instead of stopping the run.
  - Repeatable: `scripts/stress_corpus.py` (the PDFs are not in the repo).
- **Made-up files:**
  - a 5000-page PDF, and a folder of 20,000 PDFs;
  - 250-byte (Hindi) file names, private files (chmod 600), files opened through symbolic
    links, read-only folders;
  - inherited page settings, page boxes that are empty, inverted or 10⁹ points;
  - photos with colour profiles and photos inside forms, same-named images;
  - watermark text up to 4500 characters.
- **The real GUI**, run offscreen: MainWindow, Toolkit, Explorer and Preview were driven
  with `QTest`, with file windows and pop-ups replaced.
- **Threads:** the preview kept rendering while background tasks ran, both in a bare
  test and in the real app (30,000 page flips during a 300 DPI export).
- **OCR:** RapidOCR was installed this time (round 1 could not test it). It was tried on
  English, Hindi and Punjabi scans, a broken engine, Cancel, and an A0 poster page.

## Bugs found and fixed

| # | Sev. | Problem | Fix |
|---|---|---|---|
| R2-01 | Critical | **The app crashed (segfault, abort or deadlock) when a page was drawn while PDF → Images, Export Text or OCR ran.** PDFium is not thread-safe; the preview uses it on the main thread, the task on the worker thread. The bare pattern crashed 6 out of 6 runs in under a second; the real app crashed in 1 of 3 runs while flipping pages during an export. Unsaved work is lost. | One lock around every PDFium call (`core/pdfium_lock.py`); tasks take it one page at a time. After: 6/6 and 3/3 runs clean (about 17,000 overlapping renders per run, and 23,000–31,000 page flips during exports). |
| R2-02 | High | **Running the tests wiped the developer's real app settings.** `test_main_window` calls `QSettings("PGSL", "PDF Toolkit").clear()`: the registry on Windows, the preferences file on macOS, `~/.config/PGSL` on Linux. | All code uses `app_settings()`; the tests point it at a throwaway file (`PGSL_SETTINGS_FILE`). |
| R2-03 | Critical | **Save failed silently for long file names, and quitting then lost the changes.** The hidden `.<name>.saving` file was over the 255-byte limit (a 250-byte name = 82 Hindi letters is allowed), then the error handler failed too. On Quit → Save, the window still closed. | Short hidden name of its own; Save never raises; Quit stays open if saving fails for any reason. |
| R2-04 | Medium | Save turned a private file (600) into one everyone can read (644). Saving a file opened through a symbolic link replaced the link, and the real file never got the changes. | The file keeps its permissions; the real file behind a link is updated and the link stays. |
| R2-05 | Medium | Every opened document left a full copy in the temp folder until the app was closed (8 PDFs opened = 8 copies). | Old copies are deleted on open, close and save. |
| R2-06 | Critical | **Merge replaced the open PDF with the ticked files but kept its name.** Ctrl+S then overwrote that file with different content. | **Behaviour change:** Merge asks where to save a *new* PDF (like Split and Images → PDF), writes it safely and opens it. No document needs to be open. |
| R2-07 | High | PDF → Images named every image after the hidden working copy (`temp_001_page001.png`), so exports of different PDFs, made in different sessions, overwrote each other. | Named after the document (`report_page001.png`), never overwrites (`report_page001 (2).png`), 4 digits after page 999. |
| R2-08 | Medium | The Toolkit's Images → PDF showed no progress and ignored Cancel (the reporter was dropped). | Reporter passed through: progress and Cancel work. |
| R2-09 | Medium | Two transparent images with the same name (from two folders) gave two pages of the second image. | Temporary copies are numbered. |
| R2-10 | Medium | "Selected pages" with nothing selected ran the tool on no page, yet marked the PDF as changed. The watermark used the Page Scope box of the Pages group, which is hidden while the Stamp group is shown: set to "Current page" there, it marked one page only. | A warning says to select pages; the watermark has its own visible "Apply to" box. |
| R2-11 | Medium | "No text found" never appeared: the `--- Page N ---` headings made the text look non-empty. A scanned PDF showed a window of headings only. | Headings are ignored when checking for text. |
| R2-12 | Medium | Images → PDF onto the PDF that is open replaced it on disk while the app kept showing the old one; a later Save undid the conversion. | The open PDF is refused as the new file's name (Toolkit and Explorer). |
| R2-13 | High | **A pasted watermark could crash the app.** The text picture grows with the square of its length: 3000 letters needed 1.6 GB, 4500 letters over 2 GB (killed by the cap). The box allowed 32,767 letters. | Limit of 500 letters (about 20 MB) in the box and the engine, with a plain message. |
| R2-14 | Medium | OCR swallowed every error (engine missing, broken model) and returned Export Text's result instead, which is empty for a scan, so a failure looked like "no text". | A missing engine says "OCR is not available in this copy of the app."; other errors are reported. |
| R2-15 | Low | Explorer: the folder label under "Open folder…" always stayed empty. | Shows the folder. |
| R2-16 | Low | Explorer: every tick rescanned the whole list (57 ms per tick with 20,000 files, so "tick all" took minutes). | One tick updates one file; bulk ticks update once. |
| R2-17 | Low | Explorer hid .bmp, .tif and .webp files that the Toolkit's Images → PDF accepts. Its hint said "Ctrl + click to select several files", but Merge uses *ticked* files. | Same image types; the hint says to tick files; the Merge texts say "tick". |
| R2-18 | Medium | A long file name or message raised the window's minimum width from 796 to 2701 pixels, squeezing the panels and pushing the Cancel button out of view. | Status-bar text is cut short with "…", the full text in the tooltip. |
| R2-19 | Medium | Keyboard: Right and Page Up on the quality slider, and Page Up / Down in the number boxes, turned the PDF page instead. | The focused slider or number box keeps its keys. |
| R2-20 | Low | A window position saved on a monitor that is no longer connected opened the window off-screen. | Moved back onto the screen. |
| R2-21 | Medium | Wrong messages, because file names and paths decided them. A damaged "Password Policy.pdf" was called locked. A missing font or JBIG2 pictures said "File not found… moved or deleted". A folder error said "the file could not be changed". Real damaged files said "Something went wrong" (52 times in the corpus). | Names and paths are ignored; damaged-file errors from the corpus get the damaged message (0 generic messages left). |
| R2-22 | Low | Engine guards: rotate by 45 wrote an invalid `/Rotate`; delete `[0, 1, 99]` on 3 pages was refused as "all pages"; Split showed "invalid literal for int()" for "²". | Quarter turns only; only existing pages count; "“²” is not a page number." (Hindi digits like ४ still work). |
| R2-23 | Medium | **Compress did nothing (0%) for photos with an ICC colour profile or inside a form XObject**, as Word, LibreOffice, cameras and scanners store them. It used pikepdf's deprecated `Page.images` (76 warnings), which a future pikepdf would remove. | Both kinds are re-saved, the colour space is kept, and it uses `Page.get_images()`. On the corpus, 4 files now shrink more than before (one from 0% to 95% smaller). |
| R2-24 | Low | Preview: a page whose box is empty (a real corpus file) raised `ZeroDivisionError`. The previous page stayed on screen, and every later thumbnail stayed blank. PDF → Images failed on it ("Crop exceeds page dimensions"). | A blank page is shown and saved. |
| R2-25 | Low | A cancelled or failed Split left the parts it had already written. | They are deleted. |
| R2-26 | Low | Split and PDF → Images failed for long document names. | Names are shortened to fit. |
| R2-27 | Low | File windows (Insert, Images → PDF, Split, PDF → Images, Save text) opened in the app's own folder. The DPI box stepped 150, 174, 198… Images were opened without being closed (ResourceWarning). | They open in the Explorer folder; the DPI box steps through 72, 96, 150, 200, 300, 400, 600; files are closed. |
| R2-28 | Low | Docs: README title `# pgsl-pdf-toolkit# PGSL PDF Toolkit`; "click a PDF to open it" (it takes a double-click). Image formats and OCR languages were wrong. About said "watermarks and page numbers in English and Hindi"; F1 lacked Shift + ← / →. | README, About and F1 now match the app. |

**Behaviour changes for the reviewers:** Merge makes a new file (R2-06). The watermark
has its own "Apply to" box (R2-10). Watermark text is limited to 500 letters (R2-13).
OCR failures are shown instead of an empty result (R2-14). Rotate refuses angles that are
not quarter turns, but the GUI never sends those.

## Found, not fixed (needs a decision or more work)

| # | Sev. | Problem | Suggestion |
|---|---|---|---|
| N-01 | High | **OCR cannot read Hindi or Punjabi.** RapidOCR ships Chinese/English models only: 2 of 40 words were found, the rest came out as Latin letters ("RiT ga Rq hhll"). The README promised Hindi and Punjabi. The OCR hint and README now say "English". | Add a Devanagari recognition model (PaddleOCR has one; RapidOCR accepts other models) or Tesseract `hin`/`pan`. |
| N-02 | Medium | OCR on English runs words together ("IndianInstituteofTechnologyRopar") and mixes up l / I ("TooIkit"). | Try RapidOCR's English recognition model. |
| N-03 | Medium | **Edit-restricted PDFs** (owner password, no user password) are edited without a word, and the result has no protection at all: not encrypted, every permission allowed. | Decide: refuse, warn, or keep the same restrictions when saving. |
| N-04 | Medium | 10 of 653 corpus PDFs (1.5%) open in the preview but no tool can change them (qpdf is stricter than PDFium). The message is now right, but only appears after trying a tool. | Check with pikepdf when opening and say "view only" at once. |
| N-05 | Medium | Undo history uses about 12× the PDF's size in the temp folder (a 28 MB PDF used 332 MB after 12 edits; a 500 MB scan would use about 6 GB). On many Linux systems `/tmp` is memory. Free space is never checked. | Limit Undo by total size, or check free space before a task. |
| N-06 | Low | Quitting while a task runs freezes the window until it ends (`worker.wait()`). Some steps cannot be cancelled: `img2pdf.convert`, one page of OCR, pikepdf's save. | Say "Finishing the task…" and wait with a time limit. |
| N-07 | Low | A crash leaves a full copy of the open document in a `pgsl_*` temp folder, never cleaned. | Delete stale `pgsl_*` folders at start. |
| N-08 | Low | The watermark on a page turned 90° is about 40% smaller than on an upright page (48% vs 79% of the width). | Build the picture for the displayed (turned) page size. |
| N-09 | Low | Hindi watermark text needs Pillow's raqm + fribidi; without them the letters are drawn unjoined (checked: the drawings differ for प्रतिलिपि, गोपनीय, किताब). Installed here, unknown in the built apps. | `check_build.py` could check `PIL.features.check("raqm")` inside the build; see the checklist. |
| N-10 | Low | Merge and Insert errors don't say which file caused them (only under "technical details"). | Name the file in the message. |
| N-11 | Low | The Delete key does nothing on selected thumbnails (round 1's checklist says "select all → Delete"); only the button works. | Add the key (through the Session). |
| N-12 | Low | Wording: 32 messages use "..." and 9 use "…", sometimes the same one ("Converting images to PDF…" vs "..."). British and American spellings are mixed ("Bottom centre", "Recognise" vs "Optimizing"). Button case is mixed ("Choose PDF to insert" vs "Insert Pages"). | One style guide pass. |
| N-13 | Low | A PDF whose XMP metadata is broken cannot be saved by any tool (pikepdf `fix_metadata_version`); seen once in the corpus (a fuzzed file). | `fix_metadata_version=False`, or retry without it. |
| N-14 | Low | The "Images saved" window builds one widget per file: 2000 pages freeze the app for 1.6 s. | Show the first 50 files and "and N more". |
| N-15 | Low | Page numbers have no Gurmukhi numerals (੧ ੨ ੩), although Punjabi is a target language. | Add a "Gurmukhi" choice. |
| N-16 | Low | The current page always counts as "selected" (its thumbnail is highlighted), so "Selected pages" means the current page until you Ctrl + click. | Explain it in the scope tooltip, or keep "current" and "selected" apart. |
| N-17 | Low (dev) | Round-1 GUI tests leave their windows alive (dark-mode test takes 5 s). The tests use a deprecated `QMouseEvent` constructor and `Image.getdata`, which Pillow 14 removes (Oct 2027). | Delete windows after each test; update the calls. |
| N-18 | — | Not tested here: Windows' 260-character path limit, network drives, real screen readers, the PyInstaller builds. | See the checklist. |

## Checked and fine (no change needed)

- **664 real-world PDFs:** 7,263 tool runs. No crash, no hang, no result that does not
  open or has the wrong page count. Merged pages render pixel-identical to the source.
- **5000 pages:**
  - opens in 0.1 s;
  - rotate 1.6 s, reverse 6.7 s, page numbers 5.5 s, watermark 3.4 s;
  - thumbnails are drawn only when visible (15 ms per pass).
- **20,000 files in a folder:** the Explorer lists them in 0.7 s.
- **Page numbers on pages turned 90/180/270°** land bottom-centre as displayed.
- **Inherited page settings** (`/Rotate`, `/MediaBox`, `/Resources` on the page tree) are
  kept by every tool.
- **Odd page boxes** (`0 0 0 0`, inverted, 10⁹ points) do not break the preview or the
  tools.
- **OCR** stops 0.6 s after Cancel; an A0 poster page takes 2.5 s and 677 MB.
- **Insert a PDF into itself** works.
- **Split** accepts Hindi, Arabic and full-width digits ("४, ९").

## Manual checklist (run the app: `uv run pdf-toolkit`)

Do these on Mac **and** Windows, in the built app as well as from source; tick each one.

**Crash and lost work (R2-01, R2-03, R2-06)**
- [ ] Open a 100+ page PDF, start PDF → Images at 300 DPI, then hold → (or scroll the
  thumbnails) until it ends → no crash.
- [ ] A file whose name is about 85 Hindi letters → edit → Ctrl+S → saved. Edit again →
  quit → Save → the window closes only after saving.
- [ ] Open a.pdf, tick b.pdf and c.pdf, Merge → asks for a new name; a.pdf is unchanged.

**Files and names (R2-07, R2-12)**
- [ ] PDF → Images twice into one folder → `report_page001.png`, then
  `report_page001 (2).png`.
- [ ] Images → PDF, choosing the open PDF's name → "Choose another name".

**Tasks (R2-08, R2-13, R2-23)**
- [ ] Images → PDF with 50 photos → the progress bar moves; Esc cancels it.
- [ ] Paste a long paragraph into the watermark box → it stops at 500 letters.
- [ ] Compress a Word or LibreOffice export with photos → smaller.

**Watermark and text (R2-10, R2-11, N-09)**
- [ ] Watermark with "Apply to: Current page" → only that page.
- [ ] Watermark `प्रतिलिपि` in the built app → the letters are joined (matra before
  त, like in a word processor).
- [ ] Export Text on a scanned PDF → "No text found … try OCR".

**Keyboard and screen (R2-18, R2-19, R2-20)**
- [ ] Focus the quality slider: ← → Page Up / Down move it; the page does not change.
- [ ] Quit with the window on a second monitor, unplug it, start again → the window is on
  the main screen.
- [ ] Narrator / VoiceOver reads "Pages to watermark" for the new box.

**Settings (R2-02)**
- [ ] Note your dark mode and window size, run `uv run pytest`, start the app → both are
  as before.

## Run it again

```bash
uv run pytest tests/stress -q                                     # 179 tests, ~20 s
uv run python scripts/stress_corpus.py <folder of PDFs> <work folder>
```

`tests/stress/test_stress_round2.py` names the finding each test covers (R2-xx). The
PDFium crash test runs in a child process, so a crash fails the test instead of killing
pytest.
