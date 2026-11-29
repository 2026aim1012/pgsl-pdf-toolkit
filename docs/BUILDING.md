# Building the app

This turns the project into a normal app people can double-click, with no
Python needed. We use PyInstaller with the recipe in `pdf-toolkit.spec`.

**PyInstaller only builds for the system it runs on.** A Mac makes the Mac
app, Windows makes the Windows `.exe`, and Linux makes the Linux app. To get
all three, build on each system, or let GitHub build them (next section).

## Get all three apps from GitHub

The workflow `.github/workflows/build.yml` builds on a Windows, a macOS and
a Linux machine at the same time, checks each build, and uploads the apps.

- **By hand:** on GitHub open **Actions**, then **Build apps**, then **Run
  workflow** (pick the branch). It takes about 10 minutes.
- **Automatically:** on a pull request that changes the build files, and
  whenever a version tag like `v0.3.1` is pushed.

When a run finishes, open it and scroll to **Artifacts**. There are three
downloads, kept for 14 days:

| Download | What is inside |
| --- | --- |
| `PGSL-PDF-Toolkit-macOS` | `PGSL-PDF-Toolkit-<version>-macOS.dmg`: the Mac installer, for Apple Silicon Macs (M1 and later) |
| `PGSL-PDF-Toolkit-Windows` | `PGSL-PDF-Toolkit-<version>-Windows-Setup.exe`: the Windows installer; and `...-Windows-Portable.zip`, which runs without installing |
| `PGSL-PDF-Toolkit-Linux` | `PGSL-PDF-Toolkit-<version>-Linux.tar.gz` |

GitHub wraps each download in one more zip: unzip it once to get the
installer. Each run also installs the Windows Setup.exe silently and opens
the Mac dmg, to check the installers really work.

How people install and give feedback: see [INSTALL.md](INSTALL.md). Send
testers that page together with the installer.

**Releases:** pushing a tag does the rest. For example:

```bash
git tag v0.3.1
git push origin v0.3.1
```

GitHub then creates the v0.3.1 release with the three apps attached.

## Build on your own computer

From the project folder:

```bash
uv sync --all-extras --dev                    # installs PyInstaller too
uv run pyinstaller pdf-toolkit.spec --noconfirm
uv run python packaging/check_build.py --run  # checks the result
```

Then, to make the Mac installer (`PGSL-PDF-Toolkit-<version>-macOS.dmg` in
the project folder):

```bash
bash packaging/macos/make_dmg.sh
```

The Windows installer needs Windows and [Inno Setup 6](https://jrsoftware.org/isdl.php):

```powershell
& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DAppVersion=0.3.1 packaging\windows\installer.iss
```

The first build takes a few minutes. You get:

| System  | Where the app is                                   |
| ------- | -------------------------------------------------- |
| macOS   | `dist/PGSL PDF Toolkit.app`                        |
| Windows | `dist/pgsl-pdf-toolkit/pgsl-pdf-toolkit.exe`       |
| Linux   | `dist/pgsl-pdf-toolkit/pgsl-pdf-toolkit`           |

On Windows and Linux, share the whole `dist/pgsl-pdf-toolkit` folder (zip
it), not just the program file: the program needs the `_internal` folder
next to it.

### Linux builds to share: build on Ubuntu 22.04

A Linux build runs only on systems whose glibc is as new as the build
computer's, or newer. PyInstaller also copies some system libraries of the
build computer into the app. The v0.3.0 release, built on GitHub's
`ubuntu-latest`, needs glibc 2.43: it does not start on Ubuntu 24.04
(`version 'GLIBC_2.43' not found`) or 22.04. A build made on Ubuntu 24.04
needs 2.38, so it does not start on Ubuntu 22.04, Linux Mint 21 or Debian 12.
So:

- The GitHub build (`build.yml`) builds Linux on **Ubuntu 22.04** (glibc
  2.35), the oldest Linux we support (PySide6 6.11 needs glibc 2.34 anyway),
  and `check_build.py --max-glibc 2.35` fails the job if a build ever needs
  more. If GitHub retires the `ubuntu-22.04` runner, build in an Ubuntu
  22.04 container instead and keep the check.
- A build made on your own newer Linux is fine for testing on that computer.
  For people, share the GitHub build. Use a uv-managed Python
  (`uv python install`), not one compiled on your computer (pyenv): that one
  also needs your glibc.
- `src/pdf_toolkit/resources/lib/libxcb-cursor.so.0` (Qt needs it to open
  windows on X11, and many systems lack it) must come from Ubuntu 22.04 too;
  see the README next to it.

## What `check_build.py` tells you

- The **size** of the build.
- Whether these made it in: the style sheet, the Devanagari font (page
  numbers in Hindi), the PDFium library (page previews) and the OCR models.
- With `--run`: whether the app starts and stays open for 10 seconds. If it
  crashes, it prints the error to paste into a GitHub issue.
- On Linux: the newest **glibc** the build needs, and which files need it.
  With `--max-glibc 2.35` the check fails above that version (the GitHub
  build uses this).

## Opening the app the first time

The app is not code-signed (that costs money), so the system warns once:

- **macOS:** "cannot be opened because the developer cannot be verified".
  Right-click the app, choose **Open**, then **Open** again.
- **Windows:** "Windows protected your PC". Click **More info**, then
  **Run anyway**.

## If something goes wrong

| What you see | Likely cause | Fix |
| --- | --- | --- |
| App opens with no colours or styling | `resources/` not in the build | Check `datas` in `pdf-toolkit.spec` |
| Blank page previews, or a PDFium error | PDFium library missing | `check_build.py` shows "MISSING PDFium"; check `binaries` in the spec |
| `ModuleNotFoundError: No module named ...` | PyInstaller missed an import | Add the module name to `hiddenimports` in the spec |
| Linux: `version 'GLIBC_2.38' not found` | Built on a newer Linux than the one it runs on | Use the GitHub build (Ubuntu 22.04); `check_build.py` shows what the build needs |
| Linux: "xcb-cursor0 or libxcb-cursor0 is needed" | The bundled `libxcb-cursor` could not load | Check it with `objdump -T` (see `resources/lib/README.md`), or install `libxcb-cursor0` |
| macOS: "is damaged and can't be opened" | macOS quarantine on a downloaded app | Run `xattr -cr "PGSL PDF Toolkit.app"` once |
| Build is very large | The OCR library (ONNX Runtime + OpenCV) | Expected for now; note the size in the issue |

## Measure what a computer can do

`scripts/device_capacity.py` runs the built app on generated PDFs of
growing size and reports the largest workload of each kind that finished
reliably. See [DEVICE_CAPACITY.md](DEVICE_CAPACITY.md).
