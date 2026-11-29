import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest
import shiboken6
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QWidget

# Run headless in test environments. To run the GUI tests in real windows
# on the screen instead (to check a fix on the real platform), set
# PGSL_TEST_QPA, e.g.  PGSL_TEST_QPA=xcb uv run pytest tests/unit
os.environ["QT_QPA_PLATFORM"] = os.environ.get("PGSL_TEST_QPA", "offscreen")

# Keep the app's settings (window size, dark mode...) in a throwaway file.
# Without this every test run changed, and even cleared, the real settings
# of the person running the tests. See pdf_toolkit/gui/app_settings.py.
_settings_dir = tempfile.mkdtemp(prefix="pgsl-test-settings-")
os.environ["PGSL_SETTINGS_FILE"] = str(Path(_settings_dir) / "settings.ini")
atexit.register(shutil.rmtree, _settings_dir, True)

# Ensure src and src/pdf_toolkit/gui are in sys.path
root_dir = Path(__file__).resolve().parent.parent
gui_dir = root_dir / "src" / "pdf_toolkit" / "gui"
for p in [str(root_dir / "src"), str(gui_dir)]:
    if p not in sys.path:
        sys.path.insert(0, p)


@pytest.fixture(scope="session")
def qapp():
    """Ensure a single QApplication instance exists for Qt tests."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app


def _windows() -> dict[int, QWidget]:
    """The top-level windows alive now, by their C++ address."""
    return {
        shiboken6.getCppPointer(widget)[0]: widget
        for widget in QApplication.topLevelWidgets()
        if widget.parentWidget() is None
    }


@pytest.fixture(autouse=True)
def _delete_windows_a_test_leaves():
    """Delete the windows a test leaves behind and undo its style sheet.

    close() only hides a window. Every new MainWindow sets the app's style
    sheet, which restyles every widget still alive, so the hidden windows of
    earlier tests (about 100 after test_main_window.py) made each new window
    take 1-3 s instead of 0.15 s, and the whole suite three times as long.
    """
    app = QApplication.instance()
    if app is None:
        yield
        return
    before = set(_windows())
    style_sheet = app.styleSheet()
    yield
    leftovers = [w for key, w in _windows().items() if key not in before]
    for widget in leftovers:
        widget.hide()
        widget.deleteLater()
    if leftovers:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    if app.styleSheet() != style_sheet:
        app.setStyleSheet(style_sheet)


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    """Path to the tests/fixtures directory."""
    return Path(__file__).resolve().parent / "fixtures"


@pytest.fixture(scope="session")
def english_pdf(fixtures_dir: Path) -> Path:
    """Path to English 3-page test PDF."""
    return fixtures_dir / "english.pdf"


@pytest.fixture(scope="session")
def hindi_pdf(fixtures_dir: Path) -> Path:
    """Path to Hindi (Devanagari) 2-page test PDF."""
    return fixtures_dir / "hindi.pdf"


@pytest.fixture(scope="session")
def punjabi_pdf(fixtures_dir: Path) -> Path:
    """Path to Punjabi (Gurmukhi) 2-page test PDF."""
    return fixtures_dir / "punjabi.pdf"


@pytest.fixture(scope="session")
def scanned_pdf(fixtures_dir: Path) -> Path:
    """Path to scanned image-only 2-page test PDF."""
    return fixtures_dir / "scanned.pdf"


@pytest.fixture(scope="session")
def sample_images(fixtures_dir: Path) -> list[Path]:
    """Paths to the two sample images (PNG and JPG)."""
    return [fixtures_dir / "image1.png", fixtures_dir / "image2.jpg"]
