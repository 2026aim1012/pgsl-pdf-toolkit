# PGSL PDF Toolkit

An offline desktop app for everyday PDF work: merge, reorder, rotate,
compress, convert, number and watermark PDFs, without uploading anything to
the internet. It handles English, Hindi and Punjabi documents.

Built by Piyush, Chiranton, Johan and Harsh for the PGSL course at IIT Ropar.

## What it does

| Area | Tools |
| --- | --- |
| Pages | Rotate, delete, reverse, reorder (drag or keyboard), insert pages from another PDF |
| Files | Merge several PDFs, in a chosen order, into a new PDF; split one PDF into several files at chosen pages |
| Size | Compress with a quality slider; shows the size before and after |
| Convert | Images (JPG, PNG, BMP, TIFF, WebP) to PDF, PDF pages to images |
| Stamp | Page numbers in Latin or Devanagari numerals, text watermark (English, Hindi or Punjabi) |
| Text | Export text; OCR for scanned pages in English (it cannot read Hindi or Punjabi yet) |
| Safety | Undo, and your original file is never changed until you Save |

## Install

Download the app for your system from the
[Releases page](https://github.com/2026aim1012/pgsl-pdf-toolkit/releases).
No Python is needed.

Step-by-step help and a checklist for testers: [docs/INSTALL.md](docs/INSTALL.md).

### Windows

1. Download `PGSL-PDF-Toolkit-<version>-Windows-Setup.exe` and double-click it.
2. If Windows says **"Windows protected your PC"**, click **More info**, then
   **Run anyway** (the app is not code-signed yet).
3. Click **Next → Install → Finish**. No administrator password is needed.
   The app is in the Start menu; uninstall it from Settings → Apps.

No permission to install? Use `...-Windows-Portable.zip`: unzip it and run
`pgsl-pdf-toolkit.exe` (keep it inside its folder).

### macOS (Apple Silicon: M1 and later)

1. Download `PGSL-PDF-Toolkit-<version>-macOS.dmg` and double-click it.
2. Drag **PGSL PDF Toolkit** onto the **Applications** folder in the window.
3. The first time, macOS blocks it because it is not code-signed:
   - macOS 15 or newer: **System Settings → Privacy & Security → Open Anyway**.
   - macOS 14 or older: **right-click** the app → **Open** → **Open**.
4. If macOS says the app **"is damaged"**, run this once in Terminal:

   ```bash
   xattr -cr "/Applications/PGSL PDF Toolkit.app"
   ```

### Linux

Needs 64-bit Linux with glibc 2.35 or newer: Ubuntu 22.04 or newer, Linux
Mint 21 or newer (check with `ldd --version`).

1. Download `PGSL-PDF-Toolkit-<version>-Linux.tar.gz`.
2. Unpack it and start the app:

   ```bash
   tar -xzf PGSL-PDF-Toolkit-*-Linux.tar.gz
   ./pgsl-pdf-toolkit/pgsl-pdf-toolkit
   ```

## Finding your way around

The window has three parts:

- **Explorer** (left): click **Open folder…**, then double-click a PDF (or
  select it and press Enter) to open it. Tick files (click the box or press
  Space) to merge them or to make one PDF from images.
- **Preview** (middle): the open page, with all pages as small pictures
  underneath. Drag a picture to move that page.
- **PDF Toolkit** (right): five big buttons choose a group of tools
  (Pages, Compress, Convert, Stamp, Text). **Undo** is always at the bottom.

Nothing is changed in your original file until you choose **File → Save**.

## Using it with the keyboard

Everything works without a mouse. Press **F1** in the app for the full list.
On a Mac, use **⌘ Cmd** wherever this says Ctrl.

| Keys | Does |
| --- | --- |
| Tab / Shift+Tab | Move between controls |
| Ctrl+O | Open a PDF |
| Ctrl+Shift+O | Open a folder in the Explorer |
| ← / → or Page Up / Page Down | Previous / next page |
| Shift+← / → (in the thumbnails) | Select several pages |
| Ctrl+Shift+← / → (in the thumbnails) | Move the selected pages left / right |
| Ctrl+Z | Undo |
| Ctrl+S / Ctrl+Shift+S | Save / Save As |
| Esc | Cancel a running task |
| Ctrl+W / Ctrl+Q | Close the document / quit |
| F8 / F9 | Show or hide the Explorer / Toolkit |
| Ctrl+D | Switch between light and dark mode |
| F1 | Show all keyboard shortcuts |

Screen readers (VoiceOver on macOS, Narrator on Windows) read out every
button and each page thumbnail.

## For developers

Run from source (needs [uv](https://docs.astral.sh/uv/)):

```bash
uv sync --all-extras --dev
uv run pdf-toolkit
```

Before opening a pull request, run the same checks as CI:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest tests/
```

To build the double-click app yourself, or to make a release with apps for
all three systems, see [docs/BUILDING.md](docs/BUILDING.md).
