"""
main_window.py
--------------
Main application window for PGSL PDF Toolkit (IIT Ropar).
Acts as the central UI integrator connecting the 3 primary panels:
  1. ExplorerPanel (Left - explorer.py)
  2. PreviewPanel (Center - preview.py)
  3. Toolkit (Right - toolkit.py)
along with the bottom status and progress bar, and system menu.

All panels communicate exclusively through the shared Session hub.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pdf_toolkit.platform_compat import init_platform

init_platform()

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import (
    QAction,
    QFontDatabase,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

# Ensure this directory is in sys.path so direct imports within panels resolve
_gui_dir = str(Path(__file__).resolve().parent)
if _gui_dir not in sys.path:
    sys.path.insert(0, _gui_dir)

from pdf_toolkit import __version__
from pdf_toolkit.gui.app_settings import app_settings
from pdf_toolkit.gui.explorer import ExplorerPanel
from pdf_toolkit.gui.preview import PreviewPanel
from pdf_toolkit.gui.session import Session
from pdf_toolkit.gui.toolkit import Toolkit
from pdf_toolkit.gui.widgets.dialogs import (
    ask_save_changes,
    shortcuts_body,
    show_message,
)
from pdf_toolkit.gui.widgets.status_bar import StatusBarWidget

if TYPE_CHECKING:
    from collections.abc import Callable

APP_TITLE = "PGSL PDF Toolkit — IIT Ropar"

_FONTS_LOADED = False


def ensure_application_fonts() -> None:
    """Register embedded fonts such as Devanagari into the global font database."""
    global _FONTS_LOADED
    if _FONTS_LOADED:
        return
    resources_dir = Path(__file__).resolve().parent.parent / "resources"
    deva_font = resources_dir / "NotoSansDevanagari-Regular.ttf"
    if deva_font.is_file():
        QFontDatabase.addApplicationFont(str(deva_font))
    _FONTS_LOADED = True


def load_stylesheet(dark_mode: bool = False) -> str:
    """Load application QSS stylesheet for light or dark mode."""
    resources_dir = Path(__file__).resolve().parent.parent / "resources"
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


def get_resource_icon(name: str) -> QIcon:
    """Load an icon by name from the application resources/icons directory."""
    icon_path = (
        Path(__file__).resolve().parent.parent / "resources" / "icons" / f"{name}.png"
    )
    if icon_path.is_file():
        return QIcon(str(icon_path))
    return QIcon()


from pdf_toolkit.core import (
    delete_pages,
    export_text,
    get_default_registry,
    images_to_pdf,
    merge_pdfs,
    ocr_document,
    pdf_to_images,
    reverse_pages,
    rotate_pages,
)

# Aliases for backwards compatibility
default_rotate = rotate_pages
default_reverse = reverse_pages
default_delete = delete_pages
default_merge = merge_pdfs
default_export_text = export_text
default_ocr = ocr_document
default_images_to_pdf = images_to_pdf
default_pdf_to_images = pdf_to_images


# ── MainWindow Class ─────────────────────────────────────────────────


class MainWindow(QMainWindow):
    """
    Main application window implementing the 3-panel architecture
    and status bar specified in the UI Wireframe and Guidelines.
    """

    def __init__(
        self,
        session: Session | None = None,
        operations: dict[str, Callable[..., Any]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        ensure_application_fonts()
        self.session = session or Session(self)

        # Built-in or injected operations from operations registry
        self.operations = (
            operations
            if operations is not None
            else get_default_registry().bind_session(self.session)
        )

        settings = app_settings()
        saved_dark = settings.value("dark_mode", False, type=bool)
        self._dark_mode = False

        self._setup_window()
        self._build_layout()
        self._create_menus()
        self._setup_ui_interactions()
        self.set_dark_mode(saved_dark)
        self._connect_session()
        self._update_window_title()
        # Ask before opening another file would throw away unsaved changes
        self.session.confirm_discard = self._confirm_discard_changes

    # ── Window Setup ─────────────────────────────────────────────────

    def _setup_window(self) -> None:
        self.setWindowTitle(APP_TITLE)
        self.setMinimumSize(960, 540)

        # Restore window geometry (size & position) from QSettings
        self._restore_window_geometry()

        # Window icon left empty per design requirements (no title bar icon)
        self.setWindowIcon(QIcon())

        # Global Esc shortcut to cancel background worker
        esc_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        esc_shortcut.activated.connect(self._on_escape_pressed)

    def _build_layout(self) -> None:
        central_container = QWidget(self)
        self.setCentralWidget(central_container)

        root_layout = QVBoxLayout(central_container)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # 3-Column horizontal splitter
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setObjectName("mainSplitter")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setOpaqueResize(True)
        self.splitter.setHandleWidth(1)

        # 1. Left: Explorer Panel
        self.explorer_panel = ExplorerPanel(self.session, parent=self.splitter)
        self.explorer_panel.setObjectName("sidePanel")
        self.explorer_panel.setMinimumWidth(220)
        self.splitter.addWidget(self.explorer_panel)

        # 2. Center: Preview Panel
        self.preview_panel = PreviewPanel(self.session, parent=self.splitter)
        self.preview_panel.setObjectName("previewContainer")
        self.splitter.addWidget(self.preview_panel)

        # 3. Right: Toolkit Panel
        self.toolkit_panel = Toolkit(
            self.session, operations=self.operations, parent=self.splitter
        )
        self.toolkit_panel.setObjectName("toolkitContainer")
        self.toolkit_panel.setMinimumWidth(330)
        self.splitter.addWidget(self.toolkit_panel)

        # Proportions: Explorer ~250px, Toolkit ~340px, Preview occupies rest
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self._restore_splitter_sizes()

        root_layout.addWidget(self.splitter, stretch=1)

        # Bottom: Status & Progress Bar
        self.status_bar_widget = StatusBarWidget(self.session, parent=self)
        root_layout.addWidget(self.status_bar_widget)

    # ── Menus & Actions ──────────────────────────────────────────────

    def _create_menus(self) -> None:
        menubar = self.menuBar()
        # macOS: menus live in the bar at the top of the screen, like every
        # other Mac app. Windows/Linux: the usual menu bar inside the window.
        menubar.setNativeMenuBar(sys.platform == "darwin")

        # ── File Menu ──
        file_menu = menubar.addMenu("&File")

        act_open_pdf = QAction("&Open PDF...", self)
        act_open_pdf.setIcon(get_resource_icon("file-pdf"))
        act_open_pdf.setShortcut(QKeySequence("Ctrl+O"))
        act_open_pdf.setStatusTip("Open a PDF file for preview and editing")
        act_open_pdf.triggered.connect(self._on_open_pdf_dialog)
        file_menu.addAction(act_open_pdf)

        act_open_folder = QAction("Open &Folder...", self)
        act_open_folder.setIcon(get_resource_icon("folder-open"))
        act_open_folder.setShortcut(QKeySequence("Ctrl+Shift+O"))
        act_open_folder.setStatusTip("Browse a folder in the Explorer panel")
        act_open_folder.triggered.connect(self._on_open_folder_dialog)
        file_menu.addAction(act_open_folder)

        file_menu.addSeparator()

        self.act_save = QAction("&Save", self)
        self.act_save.setIcon(get_resource_icon("save"))
        self.act_save.setShortcut(QKeySequence("Ctrl+S"))
        self.act_save.setStatusTip("Save changes back to the original PDF")
        self.act_save.triggered.connect(self._on_save)
        file_menu.addAction(self.act_save)

        self.act_save_as = QAction("Save &As...", self)
        self.act_save_as.setIcon(get_resource_icon("save-as"))
        self.act_save_as.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self.act_save_as.setStatusTip("Save current PDF to a new file location")
        self.act_save_as.triggered.connect(self._on_save_as)
        file_menu.addAction(self.act_save_as)

        self.act_close_doc = QAction("&Close Document", self)
        self.act_close_doc.setIcon(get_resource_icon("close"))
        self.act_close_doc.setShortcut(QKeySequence("Ctrl+W"))
        self.act_close_doc.setStatusTip("Close the current document")
        self.act_close_doc.triggered.connect(self._on_close_document)
        file_menu.addAction(self.act_close_doc)

        file_menu.addSeparator()

        act_exit = QAction("E&xit", self)
        act_exit.setIcon(get_resource_icon("exit"))
        act_exit.setShortcut(QKeySequence("Ctrl+Q"))
        act_exit.setStatusTip("Exit the application")
        act_exit.triggered.connect(self.close)
        file_menu.addAction(act_exit)

        # ── Edit Menu ──
        edit_menu = menubar.addMenu("&Edit")

        self.act_undo = QAction("&Undo", self)
        self.act_undo.setIcon(get_resource_icon("undo"))
        self.act_undo.setShortcut(QKeySequence("Ctrl+Z"))
        self.act_undo.setStatusTip("Undo the last modifying operation")
        self.act_undo.triggered.connect(self.session.undo)
        self.act_undo.setEnabled(False)
        edit_menu.addAction(self.act_undo)

        # ── View Menu ──
        view_menu = menubar.addMenu("&View")

        act_prev_page = QAction("&Previous Page", self)
        act_prev_page.setIcon(get_resource_icon("chevron-left"))
        act_prev_page.setShortcuts([QKeySequence("Left"), QKeySequence("Page Up")])
        act_prev_page.triggered.connect(self.session.prev_page)
        view_menu.addAction(act_prev_page)

        act_next_page = QAction("&Next Page", self)
        act_next_page.setIcon(get_resource_icon("chevron-right"))
        act_next_page.setShortcuts([QKeySequence("Right"), QKeySequence("Page Down")])
        act_next_page.triggered.connect(self.session.next_page)
        view_menu.addAction(act_next_page)

        view_menu.addSeparator()

        act_toggle_explorer = QAction("Toggle &Explorer Panel", self)
        act_toggle_explorer.setIcon(get_resource_icon("panel-explorer"))
        act_toggle_explorer.setShortcut(QKeySequence("F8"))
        act_toggle_explorer.setCheckable(True)
        act_toggle_explorer.setChecked(True)
        act_toggle_explorer.toggled.connect(self.explorer_panel.setVisible)
        view_menu.addAction(act_toggle_explorer)

        act_toggle_toolkit = QAction("Toggle &Toolkit Panel", self)
        act_toggle_toolkit.setIcon(get_resource_icon("panel-toolkit"))
        act_toggle_toolkit.setShortcut(QKeySequence("F9"))
        act_toggle_toolkit.setCheckable(True)
        act_toggle_toolkit.setChecked(True)
        act_toggle_toolkit.toggled.connect(self.toolkit_panel.setVisible)
        view_menu.addAction(act_toggle_toolkit)

        act_reset_layout = QAction("&Reset Panel Layout", self)
        act_reset_layout.setIcon(get_resource_icon("reset-layout"))
        act_reset_layout.setShortcut(QKeySequence("Ctrl+0"))
        act_reset_layout.triggered.connect(
            lambda: self.splitter.setSizes([250, 690, 340])
        )
        view_menu.addAction(act_reset_layout)

        self.act_toggle_theme = QAction("Toggle &Dark Mode", self)
        self.act_toggle_theme.setIcon(get_resource_icon("moon"))
        self.act_toggle_theme.setShortcut(QKeySequence("Ctrl+D"))
        self.act_toggle_theme.setStatusTip("Toggle between light and dark appearance")
        self.act_toggle_theme.setToolTip("Toggle dark mode (Ctrl+D)")
        self.act_toggle_theme.triggered.connect(self.toggle_theme)
        view_menu.addAction(self.act_toggle_theme)

        # ── Help Menu ──
        help_menu = menubar.addMenu("&Help")

        self.act_shortcuts = QAction("&Keyboard Shortcuts", self)
        self.act_shortcuts.setIcon(get_resource_icon("keyboard"))
        self.act_shortcuts.setShortcut(QKeySequence("F1"))
        self.act_shortcuts.setStatusTip("View accessible keyboard shortcuts guide")
        self.act_shortcuts.setToolTip("View keyboard shortcuts (F1)")
        self.act_shortcuts.triggered.connect(self._show_shortcuts_dialog)
        help_menu.addAction(self.act_shortcuts)

        self.act_about = QAction("&About PGSL PDF Toolkit", self)
        self.act_about.setIcon(get_resource_icon("info"))
        self.act_about.setStatusTip("View application version and credits")
        self.act_about.setToolTip("About PGSL PDF Toolkit")
        self.act_about.triggered.connect(self._show_about_dialog)
        help_menu.addAction(self.act_about)

        # Qt opens and closes these menus itself. Hiding them by hand (as an
        # earlier version did) confused the menu bar and left menus stuck on
        # the screen, so nothing here touches them.
        self._app_menus = [file_menu, edit_menu, view_menu, help_menu]

        # ── Corner Widget: Dark/Light Mode Switch Button ──
        self.theme_btn = QPushButton("Dark Mode", self)
        self.theme_btn.setObjectName("themeToggleBtn")
        self.theme_btn.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.theme_btn.setIcon(get_resource_icon("moon"))
        self.theme_btn.setToolTip("Switch to dark appearance (Ctrl+D)")
        self.theme_btn.setAccessibleName("Toggle light or dark appearance")
        self.theme_btn.clicked.connect(self.toggle_theme)
        if menubar.isNativeMenuBar():
            # The Mac menu bar has no room for buttons: put it in the status
            # bar, made a little taller so the button fits without clipping
            self.status_bar_widget.setFixedHeight(46)
            self.status_bar_widget.layout().addWidget(self.theme_btn)
        else:
            menubar.setCornerWidget(self.theme_btn, Qt.Corner.TopRightCorner)

    # ── Session Connections ──────────────────────────────────────────

    def _connect_session(self) -> None:
        self.toolkit_panel.requestStatus.connect(self.session.statusMessage.emit)
        self.session.documentChanged.connect(self._on_document_changed)
        self.session.modifiedChanged.connect(self._on_modified_changed)
        self.session.undoAvailable.connect(self.act_undo.setEnabled)
        self.session.busyChanged.connect(self._on_busy_changed)

    def _update_window_title(self) -> None:
        if self.session.has_document and self.session.source:
            mod = "● " if self.session.modified else ""
            self.setWindowTitle(f"{mod}{self.session.source.name} — {APP_TITLE}")
        else:
            self.setWindowTitle(APP_TITLE)

    def _on_document_changed(self, _path: Path | None) -> None:
        has_doc = self.session.has_document
        self.act_save.setEnabled(has_doc and not self.session.busy)
        self.act_save_as.setEnabled(has_doc and not self.session.busy)
        self.act_close_doc.setEnabled(has_doc and not self.session.busy)
        self._update_window_title()

    def _on_modified_changed(self, _modified: bool) -> None:
        self._update_window_title()

    def _on_busy_changed(self, busy: bool) -> None:
        has_doc = self.session.has_document
        self.act_save.setEnabled(has_doc and not busy)
        self.act_save_as.setEnabled(has_doc and not busy)
        self.act_close_doc.setEnabled(has_doc and not busy)
        self.act_undo.setEnabled(self.session.can_undo and not busy)

    # ── User Actions ─────────────────────────────────────────────────

    def _on_open_pdf_dialog(self) -> None:
        start_dir = str(self.session.folder or Path.home())
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Open PDF Document",
            start_dir,
            "PDF Files (*.pdf);;All Files (*.*)",
        )
        if file_path:
            self.session.open(file_path)

    def _on_open_folder_dialog(self) -> None:
        start_dir = str(self.session.folder or Path.home())
        folder = QFileDialog.getExistingDirectory(
            self,
            "Open Folder in Explorer",
            start_dir,
        )
        if folder:
            self.session.set_folder(folder)

    def _on_save(self) -> None:
        if not self.session.has_document:
            return
        if self.session.source:
            self.session.save()
        else:
            self._on_save_as()

    def _on_save_as(self) -> None:
        if not self.session.has_document:
            return
        default_name = (
            self.session.source.name if self.session.source else "document.pdf"
        )
        start_dir = str(
            self.session.source.parent
            if self.session.source
            else (self.session.folder or Path.home())
        )
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Save PDF As",
            str(Path(start_dir) / default_name),
            "PDF Files (*.pdf);;All Files (*.*)",
        )
        if dest:
            self.session.save_as(dest)

    def _confirm_discard_changes(self) -> bool:
        """Before another file replaces the open one: Save, Discard or Cancel.
        Returns True when it is fine to go ahead."""
        choice = ask_save_changes(self, self._document_name(), "opening another file")
        if choice == "cancel":
            return False
        if choice == "save":
            self._on_save()
            return not self.session.modified  # only go ahead if it was saved
        return True

    def _document_name(self) -> str:
        return self.session.source.name if self.session.source else "Untitled.pdf"

    def _on_close_document(self) -> None:
        if not self.session.has_document:
            return
        if self.session.modified:
            choice = ask_save_changes(self, self._document_name(), "closing it")
            if choice == "cancel":
                return
            if choice == "save":
                self._on_save()
                if self.session.modified:  # saving failed or was cancelled
                    return

        self.session.close()

    def _on_escape_pressed(self) -> None:
        if self.session.busy:
            self.session.cancel()

    # ── Dialogs ──────────────────────────────────────────────────────

    def _show_shortcuts_dialog(self) -> None:
        groups = [
            (
                "Files",
                [
                    ("Ctrl + O", "Open a PDF"),
                    ("Ctrl + Shift + O", "Open a folder in the Explorer"),
                    ("Ctrl + S", "Save"),
                    ("Ctrl + Shift + S", "Save As\u2026"),
                    ("Ctrl + W", "Close the document"),
                    ("Ctrl + Q", "Quit"),
                ],
            ),
            (
                "Editing",
                [
                    ("Ctrl + Z", "Undo the last change"),
                    ("Escape", "Cancel the running task"),
                    ("Shift + Left / Right", "Select several pages (thumbnails)"),
                    ("Ctrl + Shift + Left / Right", "Move the selected pages"),
                ],
            ),
            (
                "Moving around",
                [
                    ("Left / Right", "Previous / next page"),
                    ("Page Up / Page Down", "Previous / next page"),
                    ("Tab / Shift + Tab", "Next / previous control"),
                    (
                        "Space",
                        "Tick a file in the Explorer, or press the focused button",
                    ),
                    ("Enter", "Open the selected file in the Explorer"),
                ],
            ),
            (
                "Window",
                [
                    ("F8", "Show or hide the Explorer"),
                    ("F9", "Show or hide the Toolkit"),
                    ("Ctrl + 0", "Reset the panel layout"),
                    ("Ctrl + D", "Dark / light appearance"),
                    ("F1", "This list"),
                ],
            ),
        ]
        show_message(
            self,
            "info",
            "Keyboard shortcuts",
            "Work faster without the mouse.",
            body=shortcuts_body(groups),
        )

    def _show_about_dialog(self) -> None:
        features = QLabel(
            "<ul style='margin-left: -20px;'>"
            "<li>Merge, split, reorder, rotate, insert and delete pages</li>"
            "<li>Images \u2194 PDF</li>"
            "<li>Compression that never makes a file bigger</li>"
            "<li>Watermarks in English, Hindi and Punjabi; page numbers in "
            "Latin or Devanagari numerals</li>"
            "<li>Text export, and OCR for English scans, fully offline</li>"
            "<li>Undo for every change; your original stays safe</li>"
            "</ul>"
            "<p>Made for the IIT Ropar Store &amp; Purchase and Student "
            "Affairs sections.<br>"
            "<i>Team: Piyush \u00b7 Harsh \u00b7 Johan \u00b7 Chiranton</i></p>"
        )
        features.setTextFormat(Qt.TextFormat.RichText)
        features.setWordWrap(True)
        show_message(
            self,
            "info",
            "PGSL PDF Toolkit",
            f"Version {__version__} \u00b7 Works fully offline",
            body=features,
        )

    # ── Lifecycle ────────────────────────────────────────────────────

    def _setup_ui_interactions(self) -> None:
        """Configure button focus policies for clean mouse and keyboard behavior.

        Windows/Linux: TabFocus = reachable with Tab, but a mouse click does
        not leave a focus ring behind. macOS skips TabFocus-only buttons when
        tabbing (unless a hidden system setting is on), which would make the
        buttons unreachable without a mouse, so there they get StrongFocus.
        """
        policy = (
            Qt.FocusPolicy.StrongFocus
            if sys.platform == "darwin"
            else Qt.FocusPolicy.TabFocus
        )
        for btn in self.findChildren(QPushButton):
            btn.setFocusPolicy(policy)

    def mousePressEvent(self, event: Any) -> None:
        """Clicking somewhere empty in the window reverts all active UI states."""
        self._revert_ui_state()
        super().mousePressEvent(event)

    def _revert_ui_state(self) -> None:
        """Clear keyboard focus when clicking an empty part of the window."""
        app = QApplication.instance()
        if app:
            focused = app.focusWidget()
            if focused is not None and not isinstance(
                focused, (QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox)
            ):
                focused.clearFocus()

    def closeEvent(self, event: Any) -> None:
        """Prompt to save if modified, then cleanup temporary session state."""
        if self.session.modified:
            choice = ask_save_changes(self, self._document_name(), "quitting")
            if choice == "cancel":
                event.ignore()  # stay open; nothing is lost
                return
            if choice == "save":
                # Ignored first: if saving fails in any way, even with an
                # unexpected error, the window stays open and nothing is lost.
                # (A save error used to escape from here and the app quit.)
                event.ignore()
                self._on_save()
                if self.session.modified:
                    return
                event.accept()

        # Persist window geometry and splitter sizes
        self._save_settings()

        # Clean up temporary files and cancel running workers
        self.session.cleanup()
        event.accept()

    def toggle_theme(self) -> None:
        """Toggle between light and dark appearance modes."""
        self.set_dark_mode(not self._dark_mode)

    def set_dark_mode(self, enabled: bool) -> None:
        """Apply light or dark theme and update button / action text."""
        self._dark_mode = bool(enabled)
        if hasattr(self, "theme_btn") and self.theme_btn is not None:
            self.theme_btn.setText("Light Mode" if self._dark_mode else "Dark Mode")
            self.theme_btn.setIcon(
                get_resource_icon("sun")
                if self._dark_mode
                else get_resource_icon("moon")
            )
            self.theme_btn.setToolTip(
                "Switch to light appearance (Ctrl+D)"
                if self._dark_mode
                else "Switch to dark appearance (Ctrl+D)"
            )
            self.theme_btn.clearFocus()
        if hasattr(self, "act_toggle_theme") and self.act_toggle_theme is not None:
            self.act_toggle_theme.setText(
                "Toggle &Light Mode" if self._dark_mode else "Toggle &Dark Mode"
            )
            self.act_toggle_theme.setIcon(
                get_resource_icon("sun")
                if self._dark_mode
                else get_resource_icon("moon")
            )

        stylesheet = load_stylesheet(dark_mode=self._dark_mode)
        app = QApplication.instance()
        if app:
            app.setStyleSheet(stylesheet)

    # ── Settings Persistence ─────────────────────────────────────────

    def _save_settings(self) -> None:
        """Persist window geometry and splitter sizes using standard QSettings key."""
        settings = app_settings()
        settings.setValue("geometry", self.saveGeometry())
        settings.setValue("window_size", self.size())
        settings.setValue("window_pos", self.pos())
        settings.setValue("dark_mode", self._dark_mode)
        if hasattr(self, "splitter") and self.splitter is not None:
            sizes = self.splitter.sizes()
            if sum(sizes) > 150:
                settings.setValue("splitter_sizes", sizes)

    def _restore_window_geometry(self) -> None:
        """Restore window geometry and size from QSettings, falling back to default 1280x720."""
        settings = app_settings()
        geo = settings.value("geometry")
        if geo:
            self.restoreGeometry(geo)
        size = settings.value("window_size")
        if isinstance(size, QSize) and size.isValid():
            self.resize(size)
        elif isinstance(size, (tuple, list)) and len(size) == 2:
            try:
                self.resize(int(size[0]), int(size[1]))
            except (ValueError, TypeError):
                pass
        elif not geo:
            self.resize(1280, 720)

        pos = settings.value("window_pos")
        if isinstance(pos, QPoint):
            self.move(pos)
        elif isinstance(pos, (tuple, list)) and len(pos) == 2:
            try:
                self.move(int(pos[0]), int(pos[1]))
            except (ValueError, TypeError):
                pass
        self._keep_on_screen()

    def _keep_on_screen(self) -> None:
        """Bring the window back if it would open (mostly) off-screen: the
        saved position can be on a monitor that is no longer connected,
        and then the window could not be seen or moved back."""
        frame = self.frameGeometry()
        for screen in QGuiApplication.screens():
            seen = screen.availableGeometry().intersected(frame)
            if seen.width() >= 120 and seen.height() >= 60:
                return  # enough of it (with the title bar) is visible
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        self.resize(min(self.width(), area.width()), min(self.height(), area.height()))
        self.move(area.center() - self.rect().center())

    def _restore_splitter_sizes(self) -> None:
        """Restore splitter sizes from QSettings, falling back to default [250, 690, 340]."""
        settings = app_settings()
        saved = settings.value("splitter_sizes")
        if saved and isinstance(saved, list) and len(saved) == 3:
            try:
                sizes = [int(x) for x in saved]
                if all(s > 0 for s in sizes):
                    self.splitter.setSizes(sizes)
                    return
            except (ValueError, TypeError):
                pass
        self.splitter.setSizes([250, 690, 340])
