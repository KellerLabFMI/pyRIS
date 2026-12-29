"""Asks which folder a trained network of a quest labels (engine/quests/choice.py), and where the table goes."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtWidgets

from labstyle import SIZE, set_kind

from .. import theme

WIDE = 560  # pixels


class LabelDialog(QtWidgets.QDialog):
    """`folder`, `every` and `table` are what was chosen, once it was accepted."""

    def __init__(self, parent, title: str, tested: str):
        """tested: how good the network is."""
        super().__init__(parent)
        self.title, self.table = title, ""
        self.setWindowTitle("Label a folder")
        self.setMinimumWidth(WIDE)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.label(f"The network of \"{title}\" answers each image in a folder, without anybody looking at it. You get a table (.csv) with the answer for "
                                  "each image and how sure the network is. The images are only read.", wrap=True))
        lay.addWidget(theme.label(tested, wrap=True))
        self.where = theme.PathEdit()
        self.where.setPlaceholderText("Folder with images or videos")
        self.where.setAccessibleName("Folder with images or videos")
        self.where.setToolTip("Images (.png, .jpg, .tif) and videos (.avi, .mp4, .mov, .mkv, .eye), also in folders within it, up to three deep")
        lay.addWidget(theme.form_field("Images", theme.folder_row(self.where, self._choose)))
        self.each = QtWidgets.QSpinBox()
        self.each.setRange(1, 100_000)
        self.each.setPrefix("every ")
        self.each.setToolTip("Of a video, or a file with several images, only every so many are labelled. 1: all of them")
        lay.addWidget(theme.form_field("Images of a video", self.each))
        self.state = theme.Status()
        lay.addWidget(self.state)
        cancel, self.go_btn = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton("Choose the table and start")
        cancel.setAutoDefault(False)
        set_kind(self.go_btn, "primary")
        cancel.clicked.connect(self.reject)
        self.go_btn.clicked.connect(self._go)
        lay.addLayout(theme.side_by_side((QtWidgets.QWidget(), 1), (cancel, 0), (self.go_btn, 0)))

    @property
    def folder(self) -> str:
        return self.where.text().strip().strip('"')

    @property
    def every(self) -> int:
        return self.each.value()

    def _choose(self) -> None:
        if path := QtWidgets.QFileDialog.getExistingDirectory(self, "Folder with images or videos", self.folder):
            self.where.setText(path)

    def _go(self) -> None:
        if not self.folder or not Path(self.folder).is_absolute():
            self.state.set("warning", "Choose the folder with the images" if not self.folder else "The folder needs its whole path")
            return
        name = "".join(c if c.isalnum() or c in " -_" else "" for c in self.title).strip() or "quest"
        file, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save the table as", f"{name}.csv", "Table (*.csv)")
        if file and not file.lower().endswith(".csv"):
            file += ".csv"
            if Path(file).exists():  # the dialog has asked about another name
                self.state.set("warning", f"There is a table {Path(file).name} already")
                return
        if file:
            self.table = file
            self.accept()
