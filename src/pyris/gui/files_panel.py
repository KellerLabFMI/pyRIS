"""Every file of the recording that the data viewer shows, and what each one is."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from ..engine.endings import format_of
from ..engine.recorded import what_is
from . import tables, theme


class FilesPanel(theme.Panel):
    def __init__(self):
        super().__init__("Files of this recording")
        self.paths: list[Path] = []
        self.words = theme.Status()
        self.words.setText("No recording open.")
        self.body.addWidget(self.words)
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, ("File", "What it is"), read_only=True)
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setAccessibleName("Files of this recording")
        self.table.cellDoubleClicked.connect(lambda row, _column: self._open_folder(self.paths[row]))
        self.body.addWidget(self.table, 1)

    def set_files(self, paths, words: str = "") -> None:
        """words: in place of the number of files, while they are looked for."""
        self.paths = list(paths)
        folders = len({p.parent for p in self.paths})
        self.words.set("busy" if words else "", words or f"{len(self.paths)} files in {folders} folder{'s' if folders != 1 else ''}. A double click opens the folder.")
        self.table.setRowCount(len(self.paths))
        names = {p.name for p in self.paths}
        for row, path in enumerate(self.paths):
            for column, text in enumerate((path.name, what_is(path.stem + format_of(path), names))):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip(f"{text}\n{path.parent}")
                self.table.setItem(row, column, item)

    @staticmethod
    def _open_folder(path: Path) -> None:
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(path.parent.resolve())))
