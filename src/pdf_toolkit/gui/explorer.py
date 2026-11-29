from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from pdf_toolkit.core.converter import images_to_pdf
from pdf_toolkit.gui.session import Session
from pdf_toolkit.gui.widgets.dialogs import Choice, MessageDialog

PDF_EXT = {".pdf"}
# The same image types as the Toolkit's Images -> PDF window accepts (the
# Explorer used to hide .bmp, .tif and .webp files that the Toolkit takes).
IMG_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}

PATH_ROLE = Qt.ItemDataRole.UserRole
KIND_ROLE = Qt.ItemDataRole.UserRole + 1  # "dir" | "pdf" | "img"


def move_item(items: list, index: int, delta: int) -> tuple[list, int]:
    """Move items[index] by delta (-1 up, +1 down). Returns (new_list, new_index)."""
    new = index + delta
    if not 0 <= new < len(items):
        return list(items), index
    out = list(items)
    out[index], out[new] = out[new], out[index]
    return out, new


# Small helper function


class ElidedLabel(QLabel):
    """QLabel that shortens long paths with '…' instead of widening the panel."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self._full = text
        self.setMinimumWidth(10)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._refresh()

    def setFullText(self, text: str) -> None:
        self._full = text
        self.setToolTip(text)
        self._refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh()

    def _refresh(self) -> None:
        fm = QFontMetrics(self.font())
        elided = fm.elidedText(
            self._full, Qt.TextElideMode.ElideMiddle, max(20, self.width())
        )
        super().setText(elided)


class MergeOrderDialog(MessageDialog):
    """Lets the user arrange files (top = first) before merging or converting.

    exec() returns Accepted when "Use This Order" is pressed, like before."""

    def __init__(self, files, parent=None, title="Choose file order"):
        super().__init__(
            parent,
            "question",
            title,
            "Files are used from top to bottom. Select one and move it up or down.",
            choices=[
                Choice("cancel", "Cancel", "cancel"),
                Choice("ok", "Use This Order", "primary"),
            ],
        )
        self._files = [Path(f) for f in files]

        self.list = QListWidget()
        self.list.setMinimumHeight(200)
        up, down = QPushButton("\u2191  Move Up"), QPushButton("\u2193  Move Down")
        up.clicked.connect(lambda: self._move(-1))
        down.clicked.connect(lambda: self._move(+1))

        side = QVBoxLayout()
        side.addWidget(up)
        side.addWidget(down)
        side.addStretch()
        body = QWidget()
        row = QHBoxLayout(body)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.list, 1)
        row.addLayout(side)
        self.set_body(body)
        self.resize(500, 400)
        self._refill(0)

    def _refill(self, current: int) -> None:
        self.list.clear()
        for p in self._files:
            item = QListWidgetItem(f"{self.list.count() + 1}.  {p.name}")
            item.setToolTip(str(p))
            self.list.addItem(item)
        self.list.setCurrentRow(current)

    def _move(self, delta: int) -> None:
        row = self.list.currentRow()
        if row < 0:
            return
        self._files, new_row = move_item(self._files, row, delta)
        self._refill(new_row)

    def ordered_files(self) -> list[Path]:
        return list(self._files)


class ExplorerList(QListWidget):
    """QListWidget that also reports Enter/Return as 'open this item'."""

    enterPressed = Signal(object)  # the QListWidgetItem

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            item = self.currentItem()
            if item is not None:
                self.enterPressed.emit(item)
                event.accept()
                return
        super().keyPressEvent(event)


# The panel


class ExplorerPanel(QFrame):
    def __init__(self, session: Session, parent=None):
        super().__init__(parent)
        self.session = session
        self.setObjectName("sidePanel")
        self.setMinimumWidth(230)

        self._build_ui()
        self._connect_widgets()
        self._connect_session()

        # If a folder is already known (session was restored), show it
        if self.session.folder:
            self._on_folder_changed(self.session.folder)

    # Construction

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(10)

        title = QLabel("EXPLORER")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        self.open_btn = QPushButton("Open folder…")
        self.open_btn.setObjectName("openFolder")
        self.open_btn.setAccessibleName("Open folder")
        self.open_btn.setToolTip("Choose a folder with PDFs and images")
        layout.addWidget(self.open_btn)

        self.path_label = ElidedLabel("No folder opened")
        self.path_label.setObjectName("pathLabel")
        self.path_label.setAccessibleName("Current folder")
        layout.addWidget(self.path_label)

        self.list = ExplorerList()
        self.list.setObjectName("explorer")
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.setAccessibleName("Files in this folder")
        self.list.setAccessibleDescription(
            "Arrow keys move, Space ticks a file, Enter opens a file or folder."
        )
        self.list.setToolTip("Arrows move, Space ticks, Enter opens")
        layout.addWidget(self.list, stretch=1)

        btn_row = QHBoxLayout()
        self.order_btn = QPushButton("Order…")
        self.order_btn.setToolTip("Choose the order of ticked files")
        self.order_btn.setAccessibleName("Choose file order")
        btn_row.addWidget(self.order_btn)

        self.img_pdf_btn = QPushButton("Images → PDF")
        self.img_pdf_btn.setToolTip("Combine the ticked images into one PDF")
        self.img_pdf_btn.setAccessibleName("Convert ticked images to PDF")
        btn_row.addWidget(self.img_pdf_btn)

        layout.addLayout(btn_row)
        self._update_buttons()

        QWidget.setTabOrder(self.open_btn, self.list)
        QWidget.setTabOrder(self.list, self.order_btn)
        QWidget.setTabOrder(self.order_btn, self.img_pdf_btn)

        # Merge and Images -> PDF use the TICKED files. The hint used to say
        # "Ctrl + click to select several files", which only highlights them.
        hint = QLabel(
            "Arrows move, Space ticks, Enter opens. Tick files to merge them "
            "or to make one PDF from images."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

    def _connect_widgets(self) -> None:
        self.open_btn.clicked.connect(self._on_open_folder)
        self.list.customContextMenuRequested.connect(self._on_context_menu)
        self.list.itemClicked.connect(self._on_item_clicked)
        self.list.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.list.itemChanged.connect(self._on_item_changed)
        self.list.enterPressed.connect(self._open_item)
        self.order_btn.clicked.connect(self._on_choose_order)
        self.img_pdf_btn.clicked.connect(self._on_images_to_pdf)

    def _connect_session(self) -> None:
        self.session.folderChanged.connect(self._on_folder_changed)
        self.session.busyChanged.connect(self._on_busy_changed)
        self.session.pickedFilesChanged.connect(lambda _files: self._update_buttons())

    # Session callbacks

    def _on_folder_changed(self, folder) -> None:
        # (It passed the result of setAccessibleDescription(), which is
        # None, so the label under "Open folder..." always stayed empty.)
        text = str(folder) if folder else "No folder opened"
        self.path_label.setFullText(text)
        self.path_label.setAccessibleDescription(text)
        self._populate(folder)

    def _on_busy_changed(self, busy: bool) -> None:
        # While a background task runs, freeze file picking
        self.open_btn.setEnabled(not busy)
        self.list.setEnabled(not busy)
        self._update_buttons()

    def _update_buttons(self) -> None:
        idle = not self.session.busy
        picked = self.session.picked_files
        has_image = any(p.suffix.lower() in IMG_EXT for p in picked)

        self.order_btn.setEnabled(idle and len(picked) >= 2)
        self.img_pdf_btn.setEnabled(idle and has_image)

        if not idle:
            wait = "Please wait for the current task to finish."
            self.order_btn.setToolTip(wait)
            self.img_pdf_btn.setToolTip(wait)
            return
        self.order_btn.setToolTip(
            "Choose the order of the ticked files (used by Merge)"
            if len(picked) >= 2
            else "Tick at least two files to set their order."
        )
        self.img_pdf_btn.setToolTip(
            "Combine the ticked images into one PDF"
            if has_image
            else "Tick one or more images first."
        )

    def _on_choose_order(self) -> None:
        dlg = MergeOrderDialog(self.session.picked_files, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.session.set_picked_files(dlg.ordered_files())
            self.session.statusMessage.emit("Merge order updated.")

    # Widget callbacks

    def _on_open_folder(self) -> None:
        start = str(self.session.folder) if self.session.folder else str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "Open folder", start)
        if folder:
            self.session.set_folder(Path(folder))

    def _on_images_to_pdf(self) -> None:
        images = [p for p in self.session.picked_files if p.suffix.lower() in IMG_EXT]
        if not images:
            self.session.statusMessage.emit("Tick one or more images first.")
            return

        dlg = MergeOrderDialog(images, self, title="Choose page order")
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        start = (self.session.folder or images[0].parent) / "images.pdf"
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save PDF as", str(start), "PDF (*.pdf)"
        )
        if not chosen:
            return
        out_path = Path(chosen)
        if out_path.suffix.lower() != ".pdf":
            out_path = out_path.with_suffix(".pdf")
        if self.session.is_open_file(out_path):
            # It would be replaced on disk while the app shows the old one
            self.session.errorMessage.emit(
                f"{out_path.name} is the PDF that is open now. "
                "Choose another name for the new PDF."
            )
            return

        self.session.run(
            images_to_pdf,
            on_done=self._on_images_pdf_done,
            description="Converting images to PDF…",
            images=dlg.ordered_files(),
            out_path=out_path,
        )

    def _on_images_pdf_done(self, result: Path) -> None:
        self.session.open(result)
        if self.session.folder:
            self._populate(self.session.folder)  # show the new file in the list

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        # Single click only selects. Opening it would prevent
        # Ctrl + click multi-selection for batch tools.
        pass

    def _on_item_double_clicked(self, item: QListWidgetItem) -> None:
        self._open_item(item)

    def _open_item(self, item: QListWidgetItem) -> None:
        kind = item.data(KIND_ROLE)
        path = Path(item.data(PATH_ROLE))
        if kind == "dir":
            self.session.set_folder(path)
        elif kind == "pdf":
            self.session.open(path)
        elif kind == "img":
            self.session.statusMessage.emit(
                "Images can't be previewed. Tick them and use Images → PDF."
            )

    def _on_item_changed(self, item: QListWidgetItem | None) -> None:
        # Keep already-picked files in their current order; new ticks go at the end.
        if item is not None:
            # One file was ticked or unticked: update just that one (looking
            # at every file of a big folder made each tick slow)
            if item.data(KIND_ROLE) not in ("pdf", "img"):
                return
            path = Path(item.data(PATH_ROLE))
            picked = [p for p in self.session.picked_files if p != path]
            if item.checkState() == Qt.CheckState.Checked:
                picked.append(path)
            self.session.set_picked_files(picked)
            return
        ticked = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if (
                it.data(KIND_ROLE) in ("pdf", "img")
                and it.checkState() == Qt.CheckState.Checked
            ):
                ticked.append(Path(it.data(PATH_ROLE)))
        ticked_set = set(ticked)
        kept = [p for p in self.session.picked_files if p in ticked_set]
        kept_set = set(kept)
        added = [p for p in ticked if p not in kept_set]
        self.session.set_picked_files(kept + added)

    def _on_context_menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        menu = QMenu(self)
        act_open = act_tick = None

        if item is not None and item.data(KIND_ROLE) in ("pdf", "img"):
            act_open = menu.addAction("Open preview")
        if item is not None and item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            act_tick = menu.addAction("Tick / untick selected")
        act_refresh = menu.addAction("Refresh folder")

        chosen = menu.exec(self.list.mapToGlobal(pos))
        if chosen is None:
            return
        if chosen is act_open:
            self._open_item(item)
        elif chosen is act_tick:
            new_state = (
                Qt.CheckState.Unchecked
                if item.checkState() == Qt.CheckState.Checked
                else Qt.CheckState.Checked
            )
            self.tick_selected(new_state)
        elif chosen is act_refresh:
            self._populate(self.session.folder)

    def tick_selected(self, state: Qt.CheckState) -> None:
        """Tick (or untick) every selected file, then update the picked files
        once. Each tick used to update them on its own, looking at the whole
        list each time: "tick all" in a folder of 20,000 files took minutes."""
        self.list.blockSignals(True)
        try:
            for it in self.list.selectedItems():
                if it.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                    it.setCheckState(state)
        finally:
            self.list.blockSignals(False)
        self._on_item_changed(None)

    # Population

    def _populate(self, folder: Path | None) -> None:
        self.session.set_picked_files([])  # rebuilds the list so that nothing is ticked
        self.list.blockSignals(True)
        self.list.clear()

        if folder is None or not Path(folder).is_dir():
            self.list.blockSignals(False)
            return

        folder = Path(folder)

        # Up-one-level entry
        if folder.parent != folder:
            up = QListWidgetItem("↑  ../")
            up.setData(PATH_ROLE, str(folder.parent))
            up.setData(KIND_ROLE, "dir")
            up.setToolTip("Up one folder (double-click)")
            self.list.addItem(up)

        try:
            entries = sorted(folder.iterdir(), key=self._sort_key)
        except OSError as e:
            self.session.errorMessage.emit(f"Cannot read folder: {e}")
            self.list.blockSignals(False)
            return

        for p in entries:
            if p.name.startswith("."):
                continue
            try:
                if p.is_dir():
                    kind, label = "dir", p.name + "/"
                elif p.suffix.lower() in PDF_EXT:
                    kind, label = "pdf", p.name
                elif p.suffix.lower() in IMG_EXT:
                    kind, label = "img", p.name
                else:
                    continue
            except OSError:
                continue

            item = QListWidgetItem(label)
            item.setData(PATH_ROLE, str(p))
            item.setData(KIND_ROLE, kind)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.list.addItem(item)

        if self.list.count():
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)

    @staticmethod
    def _sort_key(p: Path):
        """Directories first, then alphabetical (case-insensitive)."""
        try:
            is_dir = p.is_dir()
        except OSError:
            is_dir = False
        return (not is_dir, p.name.lower())
