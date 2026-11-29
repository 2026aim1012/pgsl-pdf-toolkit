# PGSL PDF Toolkit: install and test

Thank you for testing! The app works fully offline: your files never leave
your computer.

**Works on:** Windows 10 or 11 (64-bit), and Macs with Apple Silicon
(M1, M2, M3, M4 or later). To check a Mac: Apple menu → **About This Mac**;
it should say "Chip: Apple M…".

## Install on Windows

1. Double-click **PGSL-PDF-Toolkit-…-Windows-Setup.exe**.
   - If your browser warns that the file "isn't commonly downloaded", choose
     **Keep** (Edge: **⋯ → Keep → Keep anyway**).
2. If a blue box says **"Windows protected your PC"**, click **More info**,
   then **Run anyway**. (The app is not yet signed with a paid certificate,
   which is why Windows asks.)
3. Click **Next → Install → Finish**. No administrator password is needed.
4. Open it from the **Start menu** (type "PGSL") or the desktop shortcut.

*Cannot install programs on this computer?* Use
**PGSL-PDF-Toolkit-…-Windows-Portable.zip** instead: right-click → **Extract
All**, open the folder and double-click **pgsl-pdf-toolkit.exe**. Keep the
whole folder together.

**Uninstall:** Settings → Apps → PGSL PDF Toolkit → Uninstall.

## Install on a Mac

1. Double-click **PGSL-PDF-Toolkit-…-macOS.dmg**. A window opens.
2. Drag **PGSL PDF Toolkit** onto the **Applications** folder in that window.
3. Close the window and eject the disk ("PGSL PDF Toolkit" in Finder's
   sidebar).
4. Open **Applications** and double-click **PGSL PDF Toolkit**.

The first time, macOS says it cannot check the app for malicious software
(the app is not signed with a paid Apple certificate yet). To allow it once:

- **macOS 15 Sequoia or newer:** click **Done**, open **System Settings →
  Privacy & Security**, scroll down and click **Open Anyway** next to
  "PGSL PDF Toolkit", enter your password, then **Open Anyway** again.
- **macOS 14 or older:** right-click the app → **Open** → **Open**.

If macOS says the app **"is damaged and can't be opened"**, open Terminal
and run this once, then open the app again:

```bash
xattr -cr "/Applications/PGSL PDF Toolkit.app"
```

**Uninstall:** drag the app from Applications to the Bin.

## What to try (about 20 minutes)

Use copies of real PDFs you work with, not originals.

1. **Open** a PDF (File → Open, or the Explorer on the left).
2. **Pages:** rotate a page, delete a page, move pages around, insert pages
   from another PDF, then **Undo** (Ctrl+Z / ⌘Z).
3. **Split** a PDF into two or three files.
4. **Merge** two or more PDFs (tick them in the Explorer).
5. **Compress** a large PDF and compare the size.
6. Add a **watermark** (try English and Hindi text) and **page numbers**.
7. **Images → PDF** with a few photos; **PDF → Images**.
8. **Export text**, and **OCR** on a scanned PDF.
9. **Save As** a new file and open it in your usual PDF reader.
10. Close the app with unsaved changes: does it warn you?

## Tell us what happened

Send your notes to the team member who gave you the app. Most helpful:

- Your computer (Windows 10/11 or macOS version).
- What you tried, what you expected, and what happened instead.
- A **screenshot** of any error message (click **Show technical details**
  in the error window and include that text too).
- Anything confusing, slow or hard to find, even if it worked.
- If it is safe to share, the PDF that caused the problem.
