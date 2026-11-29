"""Make the app icon files from one square picture.

    uv run python scripts/make_app_icon.py my_icon.png

The current icon was made from packaging/app_icon_1024.png.

The picture should be a square PNG, ideally 1024 x 1024 pixels with a
transparent background (512 x 512 at the very least). The script writes, in
src/pdf_toolkit/resources/icons/:

    app.icns   macOS icon (Finder, Dock, the .dmg)
    app.ico    Windows icon (the .exe, Start menu, installer)
    app.png    512 x 512 copy
    and the same three as app_icon.* and icon.* (older names some code uses)

Then rebuild the app (uv run pyinstaller pdf-toolkit.spec --noconfirm):
pdf-toolkit.spec picks up app.icns / app.ico by itself.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

ICONS = (
    Path(__file__).resolve().parent.parent
    / "src"
    / "pdf_toolkit"
    / "resources"
    / "icons"
)
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 1
    source = Path(sys.argv[1])
    image = Image.open(source).convert("RGBA")
    width, height = image.size
    if width != height:
        print(f"The picture must be square; {source.name} is {width} x {height}.")
        return 1
    if width < 512:
        print(f"The picture is only {width} x {width}; use at least 512 x 512.")
        return 1
    if width != 1024:
        image = image.resize((1024, 1024), Image.Resampling.LANCZOS)

    for name in ("app", "app_icon", "icon"):
        image.save(ICONS / f"{name}.icns")  # Pillow makes every Mac size
        image.save(ICONS / f"{name}.ico", sizes=ICO_SIZES)
        image.resize((512, 512), Image.Resampling.LANCZOS).save(ICONS / f"{name}.png")
    print(f"Made app.icns, app.ico and app.png (and copies) in {ICONS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
