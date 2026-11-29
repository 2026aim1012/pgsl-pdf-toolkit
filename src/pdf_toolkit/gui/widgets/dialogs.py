"""
dialogs.py
----------
One look for every pop-up window in the app.

Every window has the same parts:

    (✓)  Title in big bold letters
         One or two plain sentences saying what happened.
    [optional extra content: a list of files, a text box, a table]
    Show technical details ▸            (only for errors)
    [left button]            [Cancel] [Main button]

The coloured circle says what kind of message it is:

    success   ✓ green     the task worked
    info      i blue      something to know
    warning   ! amber     check something before going on
    error     ✕ red       the task failed
    question  ? blue      the user must choose

Use the small helpers instead of QMessageBox:

    show_message(parent, "error", "Could not open the PDF", "It is damaged.")
    choice = ask(parent, "Delete 3 pages?", "You can undo this.", [...])
    ask_save_changes(parent, "report.pdf", "closing it")  -> "save" / "discard" / "cancel"
    show_text(parent, "Extracted text", text)
    show_files_saved(parent, "Split complete", "3 new PDFs saved.", files, ...)
"""

from __future__ import annotations

import html
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

# symbol and colour of the circle for each kind of message
KINDS: dict[str, tuple[str, str]] = {
    "success": ("✓", "#16a34a"),
    "info": ("i", "#2563eb"),
    "warning": ("!", "#d97706"),
    "error": ("✕", "#dc2626"),
    "question": ("?", "#2563eb"),
}

RED = "#dc2626"
BORDER = "rgba(148, 163, 184, 0.6)"  # works in light and dark theme


def folder_button_text() -> str:
    """What the file manager is called on this computer."""
    if sys.platform == "darwin":
        return "Show in Finder"
    if sys.platform.startswith("win"):
        return "Show in Explorer"
    return "Open Folder"


def open_with_system(path: Path | str) -> None:
    """Open a file or folder in the computer's own app (Preview, Finder...)."""
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


@dataclass
class Choice:
    """One button of a dialog.

    key       what ask() returns when it is clicked
    text      the button label
    role      "primary" (blue, pressed by Enter), "danger" (red),
              "cancel" (also chosen by Esc or closing the window) or "normal"
    left      put the button on the left side (e.g. "Don't Save")
    action    run this when clicked; the window stays open unless closes=True
    """

    key: str
    text: str
    role: str = "normal"
    left: bool = False
    action: Callable[[], None] | None = None
    closes: bool = True


OK = [Choice("ok", "OK", "primary")]


class MessageDialog(QDialog):
    """The app's pop-up window. See the top of this file."""

    def __init__(
        self,
        parent: QWidget | None,
        kind: str,
        title: str,
        message: str = "",
        *,
        details: str = "",
        body: QWidget | None = None,
        choices: Sequence[Choice] | None = None,
        window_title: str | None = None,
        default: str | None = None,
    ) -> None:
        super().__init__(parent)
        if sys.platform == "darwin" and parent is not None:
            # On a Mac, slide the window down from the app's title bar (a
            # "sheet"), like Mac apps do. A free-floating window opened
            # outside the app's full-screen space: the screen switched to
            # the desktop to show it, then back again.
            self.setWindowFlags(Qt.WindowType.Sheet)
            self.setWindowModality(Qt.WindowModality.WindowModal)
        self.kind = kind if kind in KINDS else "info"
        self.choice: str | None = None
        self.buttons: dict[str, QPushButton] = {}
        choices = list(choices or OK)
        self._cancel_key = next((c.key for c in choices if c.role == "cancel"), None)
        if self._cancel_key is None and len(choices) == 1:
            self._cancel_key = choices[0].key  # Esc on an OK-only window = OK

        self.setWindowTitle(window_title or title)
        self.setModal(True)
        self.setMinimumWidth(440)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(14)
        layout.addLayout(self._header(title, message))
        self._layout = layout
        if body is not None:
            layout.addWidget(body)
        if details:
            layout.addWidget(self._details(details))
        layout.addLayout(self._button_row(choices, default))

    # ── Parts ────────────────────────────────────────────────────────

    def _header(self, title: str, message: str) -> QHBoxLayout:
        symbol, colour = KINDS[self.kind]
        self.badge = QLabel(symbol)
        self.badge.setObjectName("dialogBadge")
        self.badge.setFixedSize(44, 44)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setStyleSheet(
            f"background-color: {colour}; color: #ffffff; border-radius: 22px;"
            "font-size: 22px; font-weight: 800; padding: 0;"
        )
        self.badge.setAccessibleName(self.kind.capitalize())

        self.title_label = QLabel(title)
        self.title_label.setObjectName("dialogTitle")
        self.title_label.setStyleSheet("font-size: 17px; font-weight: 700;")
        self.title_label.setWordWrap(True)

        self.message_label = QLabel(message)
        self.message_label.setObjectName("dialogMessage")
        self.message_label.setStyleSheet("font-size: 13px;")
        self.message_label.setWordWrap(True)
        self.message_label.setMinimumWidth(320)
        self.message_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.message_label.setVisible(bool(message))

        words = QVBoxLayout()
        words.setSpacing(4)
        words.addWidget(self.title_label)
        words.addWidget(self.message_label)
        words.addStretch(1)

        row = QHBoxLayout()
        row.setSpacing(16)
        row.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        row.addLayout(words, 1)
        return row

    def _details(self, details: str) -> QWidget:
        """A "Show technical details" link that unfolds the raw error text,
        handy when reporting a bug, but hidden so it does not scare anyone."""
        box = QWidget()
        inner = QVBoxLayout(box)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(6)

        self.details_button = QPushButton("Show technical details ▸")
        self.details_button.setFlat(True)
        self.details_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.details_button.setStyleSheet(
            "QPushButton { border: none; background: transparent; padding: 2px 0;"
            " text-align: left; color: #2563eb; }"
        )
        self.details_text = QPlainTextEdit(details)
        self.details_text.setReadOnly(True)
        self.details_text.setFixedHeight(90)
        self.details_text.setVisible(False)
        self.details_button.clicked.connect(self._toggle_details)

        inner.addWidget(self.details_button, 0, Qt.AlignmentFlag.AlignLeft)
        inner.addWidget(self.details_text)
        return box

    def _toggle_details(self) -> None:
        show = not self.details_text.isVisibleTo(self)
        self.details_text.setVisible(show)
        arrow = "▾" if show else "▸"
        word = "Hide" if show else "Show"
        self.details_button.setText(f"{word} technical details {arrow}")
        self.adjustSize()

    def _button_row(self, choices: list[Choice], default: str | None) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        left = [c for c in choices if c.left]
        right = [c for c in choices if not c.left]
        for choice in left:
            row.addWidget(self._make_button(choice))
        row.addStretch(1)
        for choice in right:
            row.addWidget(self._make_button(choice))

        default = default or next(
            (c.key for c in choices if c.role == "primary"), choices[-1].key
        )
        for key, button in self.buttons.items():
            button.setAutoDefault(key == default)
            button.setDefault(key == default)
        self.buttons[default].setFocus()
        return row

    def _make_button(self, choice: Choice) -> QPushButton:
        button = QPushButton(choice.text)
        button.setMinimumWidth(88)
        if choice.role == "primary":
            button.setObjectName("primaryButton")
        elif choice.role == "danger":
            button.setStyleSheet(
                f"QPushButton {{ background-color: {RED}; color: #ffffff;"
                f" border: 1px solid #b91c1c; font-weight: 600; }}"
                "QPushButton:hover { background-color: #b91c1c; }"
            )
        button.clicked.connect(lambda _=False, c=choice: self._clicked(c))
        self.buttons[choice.key] = button
        return button

    def set_body(self, widget: QWidget) -> None:
        """Put extra content (a list, a text box) under the message."""
        self._layout.insertWidget(1, widget)

    # ── Results ──────────────────────────────────────────────────────

    def _clicked(self, choice: Choice) -> None:
        if choice.action is not None:
            choice.action()
        if choice.closes:
            self.choice = choice.key
            self.accept()

    def reject(self) -> None:
        """Esc or the window's close button: counts as Cancel."""
        self.choice = self._cancel_key
        super().reject()

    def ask(self) -> str | None:
        """Show the window and wait. Returns the key of the button pressed
        (or the Cancel key / None if the window was just closed)."""
        self.exec()
        return self.choice


# ── Small helpers ────────────────────────────────────────────────────


def show_message(
    parent: QWidget | None,
    kind: str,
    title: str,
    message: str = "",
    *,
    details: str = "",
    body: QWidget | None = None,
) -> None:
    """A window with one OK button."""
    MessageDialog(parent, kind, title, message, details=details, body=body).ask()


def ask(
    parent: QWidget | None,
    title: str,
    message: str,
    choices: Sequence[Choice],
    *,
    kind: str = "question",
    default: str | None = None,
) -> str | None:
    """A window with several buttons; returns the key of the one pressed."""
    return MessageDialog(
        parent, kind, title, message, choices=choices, default=default
    ).ask()


def ask_save_changes(parent: QWidget | None, name: str, before: str) -> str:
    """Save / Don't Save / Cancel, worded like macOS and Windows apps.

    before: what happens next, e.g. "closing it" or "opening another file".
    Returns "save", "discard" or "cancel".
    """
    choice = ask(
        parent,
        f"Save changes to “{name}”?",
        f"Your changes will be lost if you don’t save them before {before}.",
        [
            Choice("discard", "Don’t Save", left=True),
            Choice("cancel", "Cancel", "cancel"),
            Choice("save", "Save", "primary"),
        ],
        kind="warning",
    )
    return choice or "cancel"


def _count_words(text: str) -> str:
    words, chars = len(text.split()), len(text)
    return f"{words:,} word{'s' if words != 1 else ''} · {chars:,} characters"


class TextResultDialog(MessageDialog):
    """Shows text found in a PDF (Export Text, OCR) in a scrollable box,
    with Copy All and Save as Text File buttons."""

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        text: str,
        *,
        suggested_name: str = "text.txt",
    ) -> None:
        super().__init__(
            parent,
            "success",
            title,
            _count_words(text),
            choices=[
                Choice("copy", "Copy All", left=True, closes=False),
                Choice("save", "Save as Text File\u2026", left=True, closes=False),
                Choice("done", "Done", "primary"),
            ],
        )
        self.text = text
        self.suggested_name = suggested_name
        self.buttons["copy"].clicked.connect(self.copy_all)
        self.buttons["save"].clicked.connect(self.save_as_file)

        self.text_box = QPlainTextEdit(text)
        self.text_box.setReadOnly(True)
        self.text_box.setMinimumSize(560, 320)
        self.text_box.setStyleSheet(
            f"QPlainTextEdit {{ border: 1px solid {BORDER}; border-radius: 8px;"
            " padding: 8px; font-size: 13px; }"
        )
        self.set_body(self.text_box)
        self.resize(680, 520)

    def copy_all(self) -> None:
        QGuiApplication.clipboard().setText(self.text)
        self.buttons["copy"].setText("Copied ✓")

    def save_as_file(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Save text", self.suggested_name, "Text files (*.txt)"
        )
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".txt":
            target = target.with_suffix(".txt")
        try:
            target.write_text(self.text, encoding="utf-8")
        except OSError as e:
            show_message(self, "error", "Could not save the text", str(e))
            return
        self.message_label.setText(f"Saved to {target.name}")
        self.buttons["save"].setText("Saved ✓")


def show_text(
    parent: QWidget | None, title: str, text: str, *, suggested_name: str = "text.txt"
) -> None:
    TextResultDialog(parent, title, text, suggested_name=suggested_name).ask()


# ── "Files saved" window (Split, PDF to Images) ─────────────────────


class FilesSavedDialog(MessageDialog):
    """Says a task made new files, where they are, and lists them.

    headings[i] and notes[i] describe files[i], e.g. "Part 2" and
    "Pages 150–254 · 105 pages". Double-click a file to open it.
    """

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        message: str,
        files: Sequence[Path],
        headings: Sequence[str] | None = None,
        notes: Sequence[str] | None = None,
        *,
        window_title: str | None = None,
    ) -> None:
        super().__init__(
            parent,
            "success",
            title,
            message,
            window_title=window_title,
            choices=[
                Choice("folder", folder_button_text(), left=True, closes=False),
                Choice("done", "Done", "primary"),
            ],
        )
        self.files = [Path(f) for f in files]
        self.folder = self.files[0].parent if self.files else Path.home()
        self.buttons["folder"].clicked.connect(lambda: open_with_system(self.folder))

        n = len(self.files)
        headings = list(headings or [])
        notes = list(notes or [])
        if len(headings) != n:
            headings = [f"File {i}" for i in range(1, n + 1)]
        if len(notes) != n:
            notes = [""] * n

        content = QWidget()
        inner = QVBoxLayout(content)
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(10)
        inner.addWidget(self._folder_box())
        inner.addWidget(self._file_list(headings, notes))
        tip = QLabel("Double-click a file to open it.")
        tip.setObjectName("hint")
        inner.addWidget(tip)
        self.set_body(content)

    def _folder_box(self) -> QFrame:
        box = QFrame()
        box.setObjectName("savedFolder")
        box.setStyleSheet(
            f"QFrame#savedFolder {{ border: 1px solid {BORDER}; border-radius: 8px; }}"
            "QFrame#savedFolder QLabel { border: none; background: transparent; }"
        )
        inner = QVBoxLayout(box)
        inner.setContentsMargins(12, 10, 12, 10)
        inner.setSpacing(2)

        self.folder_label = QLabel(
            f"\U0001f4c1  Saved in <b>{html.escape(self.folder.name)}</b>"
        )
        self.folder_label.setTextFormat(Qt.TextFormat.RichText)
        path = QLabel(str(self.folder))
        path.setObjectName("hint")
        path.setWordWrap(True)
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        inner.addWidget(self.folder_label)
        inner.addWidget(path)
        return box

    def _file_list(self, headings: list[str], notes: list[str]) -> QListWidget:
        self.file_list = QListWidget()
        self.file_list.setObjectName("savedFiles")
        self.file_list.setAccessibleName("New files")
        self.file_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.file_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.file_list.itemDoubleClicked.connect(self._open_item)

        widest = 0
        for path, heading, note in zip(self.files, headings, notes, strict=True):
            row = self._file_row(heading, note, path.name)
            row.ensurePolished()  # apply the app's styles before measuring
            item = QListWidgetItem(self.file_list)
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(str(path))
            item.setSizeHint(QSize(0, row.sizeHint().height() + 4))
            self.file_list.setItemWidget(item, row)
            widest = max(widest, row.sizeHint().width())

        # Wide enough for the longest name (up to a point); up to 5 rows shown
        self.file_list.setMinimumWidth(min(widest + 30, 760))
        shown = min(len(self.files), 5)
        row_height = self.file_list.sizeHintForRow(0) if self.files else 48
        self.file_list.setFixedHeight(shown * row_height + 12)
        return self.file_list

    @staticmethod
    def _file_row(heading: str, note: str, name: str) -> QWidget:
        row = QWidget()
        # Rows sit on the list's own background in light and dark theme
        row.setStyleSheet("QWidget { background: transparent; }")
        layout = QVBoxLayout(row)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(1)
        top = f"<b>{html.escape(heading)}</b>"
        if note:
            top += f"&nbsp;&nbsp;{html.escape(note)}"
        title = QLabel(top)
        title.setTextFormat(Qt.TextFormat.RichText)
        file_name = QLabel(name)
        file_name.setObjectName("hint")
        layout.addWidget(title)
        layout.addWidget(file_name)
        return row

    def _open_item(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if path:
            open_with_system(path)


def show_files_saved(
    parent: QWidget | None,
    title: str,
    message: str,
    files: Sequence[Path],
    headings: Sequence[str] | None = None,
    notes: Sequence[str] | None = None,
) -> None:
    FilesSavedDialog(parent, title, message, files, headings, notes).ask()


def page_text(first: int, last: int) -> str:
    """'Pages 150–254 · 105 pages' or 'Page 7 · 1 page'."""
    count = last - first + 1
    if count == 1:
        return f"Page {first} · 1 page"
    return f"Pages {first}–{last} · {count} pages"


# ── Keyboard shortcuts and About ─────────────────────────────────────


def key_names(keys: str) -> list[str]:
    """'Ctrl + Shift + S' -> ['Ctrl', 'Shift', 'S']; Ctrl is ⌘ on a Mac."""
    parts = [k.strip() for k in keys.split("+")]
    if sys.platform == "darwin":
        parts = ["\u2318" if p == "Ctrl" else p for p in parts]
    return parts


def _keycaps(keys: str) -> QWidget:
    """The keys of a shortcut drawn as little key boxes."""
    holder = QWidget()
    row = QHBoxLayout(holder)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(4)
    for name in key_names(keys):
        cap = QLabel(name)
        cap.setObjectName("keycap")
        cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cap.setMinimumWidth(24)
        cap.setStyleSheet(
            f"QLabel#keycap {{ border: 1px solid {BORDER}; border-bottom-width: 2px;"
            " border-radius: 5px; padding: 1px 6px; font-weight: 600; }"
        )
        row.addWidget(cap)
    row.addStretch(1)
    return holder


def shortcuts_body(groups: Sequence[tuple[str, Sequence[tuple[str, str]]]]) -> QWidget:
    """The shortcuts in named groups, keys on the left, what they do on the
    right. Scrolls if the window is small."""
    content = QWidget()
    content.setObjectName("shortcutList")
    grid = QGridLayout(content)
    grid.setContentsMargins(0, 0, 8, 0)
    grid.setHorizontalSpacing(18)
    grid.setVerticalSpacing(6)
    row = 0
    for group, items in groups:
        heading = QLabel(group)
        heading.setStyleSheet("font-weight: 700; padding-top: 8px;")
        grid.addWidget(heading, row, 0, 1, 2)
        row += 1
        for keys, action in items:
            grid.addWidget(_keycaps(keys), row, 0)
            grid.addWidget(QLabel(action), row, 1)
            row += 1
    grid.setColumnStretch(1, 1)

    scroll = QScrollArea()
    scroll.setWidget(content)
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setMinimumWidth(content.sizeHint().width() + 24)
    scroll.setMinimumHeight(min(content.sizeHint().height() + 8, 420))
    return scroll
