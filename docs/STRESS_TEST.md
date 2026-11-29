# Stress test: results and manual checklist

Date: 29 Nov 2026 · Branch: `fix/stress-findings` (from `feat/split-pdf`)

Round 2, before the beta: [STRESS_TEST_ROUND2.md](STRESS_TEST_ROUND2.md).

## How it was tested

- **Every tool against awkward files.** 148 runs covered 13 tools. The awkward files were:
  - mixed page sizes and rotations, a 50 × 50 pt page and a 3000 × 3000 pt poster page
  - 300 pages
  - bookmarks, form fields and links
  - password-locked, edit-restricted, half-downloaded, not-a-PDF and empty files
  - Hindi/Unicode file names, Hindi and Punjabi PDFs, scanned PDFs, transparent images
- **The Session** (open, edit, undo, save, cancel, clean-up) was tested with 15 edits in a row, failed tasks, a Save that breaks half-way, and bad files.
- **Automated tests.** Everything above is now repeatable:
  - `tests/stress/` holds 131 tests.
  - `pdf_factory.py` builds the odd files fresh on each run, so no big files are stored in the repo.

Run them: `uv run pytest tests/stress -q` (about 10 seconds).

## Bugs found and fixed

| # | Problem | Fix |
|---|---|---|
| 1 | **Save could destroy the user's file.** If Save failed half-way (disk full, USB pulled), the original PDF was left cut in half. | Save writes a hidden `.saving` file first, then swaps it in. A failed save leaves the original untouched. |
| 2 | **Watermark very slow:** 300 pages took 107 s. A poster-size page needed ~600 MB of memory. | The watermark is drawn once per page size and shared, at a capped resolution. 300 pages now take 0.3 s, and the file is much smaller. |
| 3 | **Punjabi watermark printed empty boxes.** No Gurmukhi font was looked for. | Punjabi and "wide" fonts were added for Windows, macOS and Linux. Each font's letter table is checked, and if no font can draw the text, the user is told which letters to change. |
| 4 | **Watermark text with a line break crashed.** | Line breaks, tabs and repeated spaces become single spaces. |
| 5 | **Compressing a repaired (half-downloaded) PDF gave an unreadable file.** | The missing trailer entry is fixed before saving, and the result is checked. If the check fails, the original is kept. |
| 6 | **Images → PDF failed for tiny images (1 × 1 icon) and very long screenshots.** | Pages are scaled to fit the PDF size limits (3–14400 pt). |
| 7 | **PDF → images at high DPI on a poster page needed gigabytes of memory.** | The longest image side is capped at 9000 px; normal pages are unaffected. |
| 8 | **Merge, Split and Insert dropped fill-in form fields** (boxes became dead). | Pages are copied with pikepdf's `add_pages_from`, which keeps the form fields. |
| 9 | **Helpful messages were hidden.** "Cannot delete all pages", "At least 2 files required to merge" etc. showed as "The task could not be completed". | Short plain sentences from our own checks are shown as they are. "Data format error" and similar now say the file is damaged. |

## Checked and fine (no change needed)

- **Locked, not-a-PDF and empty files** are refused by every tool. The open document stays open.
- **Deleting all pages, merging fewer than 2 files, empty watermark text and out-of-range positions** are all refused with a message.
- **Undo** keeps 10 steps; older temp files are deleted, so they do not pile up. Extra Undo does nothing. Undo after Save marks the file unsaved again.
- **A failed or cancelled task** leaves the document and Undo history exactly as before.
- **Compress** never makes a file bigger and keeps image transparency.
- **The watermark** stays upright on rotated pages, and re-applying it replaces the old one instead of stacking.
- **Split** handles 300 parts from 300 pages, Hindi file names and never overwrites existing files.
- **Clean-up** on exit removes the temp folder.

## Left as is (low priority)

- `delete_pages` / `rotate_pages` silently ignore page numbers that do not exist, such as -1 or 999. The GUI never sends these.
- OCR was not stress tested here (RapidOCR was not installed in the test machine).

## Manual checklist (run the app: `uv run pdf-toolkit`)

Do these on Mac **and** Windows; tick each one.

**Opening**
- [ ] Open a password-locked PDF → clear "password-protected" message, the app keeps working.
- [ ] Open a .txt file renamed to .pdf → "damaged or not a valid PDF".
- [ ] Open a PDF with a Hindi name (e.g. `रिपोर्ट.pdf`) → opens and saves normally.
- [ ] Open a 300+ page PDF → thumbnails load while scrolling, the app does not freeze.

**Editing and Undo**
- [ ] Rotate 12 times, then press Undo until it stops → 10 Undos work, no error.
- [ ] Delete all pages (select all → Delete) → message "Cannot delete all pages from the document."
- [ ] Start Compress on a big file, press Cancel → document unchanged, status says Cancelled.
- [ ] While a task runs, try another tool → its button is disabled or it says "Please wait for the current task to finish."

**Watermark**
- [ ] `CONFIDENTIAL` on a 300-page PDF → finishes in a few seconds.
- [ ] Hindi `गोपनीय` and Punjabi `ਗੁਪਤ` → real letters, not boxes.
- [ ] Paste text with a line break → becomes one line, no crash.
- [ ] Apply twice with different text → only the new text shows.

**Files tools**
- [ ] Merge a PDF with a fill-in form + another PDF → form boxes still clickable/fillable in Preview/Acrobat.
- [ ] Merge with only one file chosen → "At least 2 files required to merge."
- [ ] Split a 12-page PDF at `4, 9` → 3 files; split again into the same folder → new names with "(2)".
- [ ] Images → PDF with a tiny icon and a very long screenshot → PDF is made.
- [ ] PDF → images at 600 DPI → images are made, the app stays responsive.

**Saving**
- [ ] Save As into a new folder with a Hindi name → saved.
- [ ] Save to a USB stick, then save again → works; no `.saving` file left behind.
- [ ] Close with unsaved changes → Save / Discard / Cancel dialog appears.
