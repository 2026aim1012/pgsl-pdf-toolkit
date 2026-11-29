"""
main.py
-------
Application entry point for PGSL PDF Toolkit.
Initializes the Qt Application, loads stylesheets and resources,
and displays the integrated MainWindow.
"""

import sys
from pathlib import Path

from pdf_toolkit.platform_compat import init_platform

# Ensure platform configuration (e.g., XCB / libxcb-cursor on Linux) runs before Qt initialization
init_platform()

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication

# Ensure gui directory is in sys.path
_gui_dir = str(Path(__file__).resolve().parent / "gui")
if _gui_dir not in sys.path:
    sys.path.insert(0, _gui_dir)

from pdf_toolkit.gui.app_settings import app_settings
from pdf_toolkit.gui.main_window import MainWindow, ensure_application_fonts
from pdf_toolkit.gui.session import Session, remove_stale_temp_folders


def load_stylesheet(dark_mode: bool = False) -> str:
    """Load application QSS stylesheet for light or dark mode."""
    resources_dir = Path(__file__).resolve().parent / "resources"
    filename = "style_dark.qss" if dark_mode else "style.qss"
    qss_path = resources_dir / filename
    if qss_path.is_file():
        try:
            return qss_path.read_text(encoding="utf-8")
        except OSError:
            pass
    if dark_mode:
        fallback = resources_dir / "style.qss"
        if fallback.is_file():
            try:
                return fallback.read_text(encoding="utf-8")
            except OSError:
                pass
    return ""


def main() -> None:
    # Developer-only: a measured task for scripts/device_capacity.py, run by
    # the built app itself (see pdf_toolkit/devtools/benchmark.py). Users
    # never start the app this way, and no window opens.
    if len(sys.argv) > 1 and sys.argv[1] == "--pgsl-benchmark-worker":
        from pdf_toolkit.devtools.benchmark import run_from_command_line

        sys.exit(run_from_command_line(sys.argv[2:]))

    init_platform()

    app = QApplication(sys.argv)
    app.setApplicationName("PGSL PDF Toolkit")
    app.setApplicationDisplayName("PGSL PDF Toolkit — IIT Ropar")
    app.setOrganizationName("IIT Ropar")

    # Load embedded application fonts
    ensure_application_fonts()

    # Default UI font: the system's own font (Segoe UI on Windows, San
    # Francisco on macOS), sized in PIXELS. A size in points is drawn a third
    # bigger on Windows (96 dpi) than on a Mac (72 dpi), so text that fitted
    # its box on a Mac was cut off on Windows. Pixels look the same on both,
    # and Windows display scaling (125%, 150%) still enlarges them.
    font = QFont(app.font())
    font.setPixelSize(12)
    app.setFont(font)

    # Apply stylesheet based on persisted theme setting
    settings = app_settings()
    dark_mode = settings.value("dark_mode", False, type=bool)
    stylesheet = load_stylesheet(dark_mode=dark_mode)
    if stylesheet:
        app.setStyleSheet(stylesheet)

    # Copies of documents left in the temp folder by a copy of the app
    # that crashed (or was killed) are deleted; ones in use are kept
    remove_stale_temp_folders()

    # Initialize shared Session hub and MainWindow
    session = Session()
    window = MainWindow(session=session)
    window.show()

    exit_code = app.exec()
    session.cleanup()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
