"""
check_build.py
--------------
Checks a PyInstaller build after `uv run pyinstaller pdf-toolkit.spec`.

    uv run python packaging/check_build.py          # check files and size
    uv run python packaging/check_build.py --run    # also start the app once
    uv run python packaging/check_build.py --max-glibc 2.35   # Linux

It answers these questions:
1. Did the files the app needs at run time make it into the build?
2. How big is the build?
3. (with --run) Does the app start and stay open, or crash straight away?
4. (Linux) Which glibc does the build need? A Linux build runs only on
   systems with that glibc or a newer one, and PyInstaller copies some
   system libraries of the BUILD computer into it. The v0.3.0 release,
   built on GitHub's ubuntu-latest, needed glibc 2.43 and did not start on
   Ubuntu 24.04 or 22.04. --max-glibc makes the check fail above a version.

It exits with code 0 when everything is fine and 1 when something is
missing, so the GitHub build workflow can use it too.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
APP_NAME = "PGSL PDF Toolkit"
EXE_NAME = "pgsl-pdf-toolkit"

# File name patterns that must exist somewhere inside the build.
REQUIRED = {
    "style sheet": ["style.qss"],
    "Devanagari font": ["NotoSansDevanagari-Regular.ttf"],
    "PDFium library (page rendering)": [
        "pdfium.dll",
        "libpdfium.dylib",
        "libpdfium.so",
    ],
    "OCR models": ["*.onnx"],
}


def find_build() -> tuple[Path, Path]:
    """Return (folder to measure, program to start) for this system's build."""
    if sys.platform == "darwin":
        app = DIST / f"{APP_NAME}.app"
        return app, app / "Contents" / "MacOS" / EXE_NAME
    folder = DIST / EXE_NAME
    program = folder / (EXE_NAME + (".exe" if sys.platform == "win32" else ""))
    return folder, program


def size_mb(folder: Path) -> float:
    """Total size of all real files in `folder`, in megabytes."""
    total = sum(
        f.stat().st_size
        for f in folder.rglob("*")
        if f.is_file() and not f.is_symlink()
    )
    return total / (1024 * 1024)


def check_files(folder: Path) -> list[str]:
    """Return the names of required items that are missing from the build."""
    missing = []
    for label, patterns in REQUIRED.items():
        if not any(next(folder.rglob(p), None) for p in patterns):
            missing.append(label)
    return missing


def glibc_needed(folder: Path) -> tuple[tuple[int, ...], list[str]] | None:
    """The newest glibc version that any program file in the build asks
    for, and the files that ask for it. None when objdump is missing
    (it comes with binutils, which PyInstaller itself needs on Linux)."""
    objdump = shutil.which("objdump")
    if objdump is None:
        return None
    newest: tuple[int, ...] = (0,)
    files: list[str] = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        with path.open("rb") as stream:
            if stream.read(4) != b"\x7fELF":
                continue
        listing = subprocess.run(
            [objdump, "-T", str(path)], capture_output=True, text=True, check=False
        ).stdout
        found = re.findall(r"\bGLIBC_(\d+(?:\.\d+)+)\b", listing)
        if not found:
            continue
        top = max(tuple(int(part) for part in v.split(".")) for v in found)
        if top > newest:
            newest, files = top, [path.name]
        elif top == newest:
            files.append(path.name)
    return newest, files


def version_text(version: tuple[int, ...]) -> str:
    return ".".join(str(part) for part in version)


def try_start(program: Path, seconds: int = 10) -> bool:
    """Start the app; it passes if it is still running after `seconds`."""
    env = dict(os.environ)
    if sys.platform.startswith("linux") and not env.get("DISPLAY"):
        env["QT_QPA_PLATFORM"] = "offscreen"  # no screen (e.g. on GitHub)
    print(f"Starting {program.name} for {seconds} seconds...")
    proc = subprocess.Popen(
        [str(program)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env
    )
    time.sleep(seconds)
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        print("OK   the app started and stayed open")
        return True
    output = proc.stdout.read().decode(errors="replace") if proc.stdout else ""
    print(f"FAIL the app closed by itself (exit code {proc.returncode})")
    print("---- its output (paste this into the GitHub issue) ----")
    print(output.strip() or "(no output)")
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--run", action="store_true", help="also start the app once")
    parser.add_argument(
        "--max-glibc",
        help="Linux: fail if the build needs a newer glibc than this, e.g. 2.35",
    )
    args = parser.parse_args()

    folder, program = find_build()
    if not folder.exists():
        print(f"FAIL no build found at {folder}")
        print("     Run first:  uv run pyinstaller pdf-toolkit.spec --noconfirm")
        return 1

    print(f"Build:  {folder}")
    print(f"System: {sys.platform}")
    print(f"Size:   {size_mb(folder):.0f} MB")

    ok = True
    missing = check_files(folder)
    for label in REQUIRED:
        status = "MISSING" if label in missing else "OK     "
        print(f"{status} {label}")
    ok = ok and not missing

    if not program.is_file():
        print(f"FAIL program not found: {program}")
        return 1

    if sys.platform.startswith("linux"):
        needed = glibc_needed(folder)
        if needed is None:
            print("?       glibc needed: unknown (install binutils for objdump)")
            ok = ok and not args.max_glibc
        else:
            version, files = needed
            shown = ", ".join(files[:5]) + (" ..." if len(files) > 5 else "")
            print(f"INFO    needs glibc {version_text(version)} or newer ({shown})")
            if args.max_glibc:
                limit = tuple(int(part) for part in args.max_glibc.split("."))
                if version > limit:
                    print(
                        f"FAIL    newer than {args.max_glibc}: build on an older "
                        "Linux (see docs/BUILDING.md)"
                    )
                    ok = False

    if args.run:
        ok = try_start(program) and ok

    print("\nAll checks passed." if ok else "\nSome checks failed; see above.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
