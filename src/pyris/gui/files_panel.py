"""Every file of the recording that the data viewer shows, and what each one is."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from ..engine.endings import format_of
from ..engine.files import stack_id_of
from ..engine.recorded import base_of, what_is
from . import tables, theme


class FilesPanel(theme.Panel):
    check_wanted = QtCore.Signal(object)  # the file with everything of the recording
    more_wanted = QtCore.Signal()  # files of other devices, to be shown with it

    def __init__(self):
        super().__init__("Files of this recording")
        self.paths: list[Path] = []
        self.words = theme.Status()
        self.words.setText("No recording open.")
        self.check_btn = QtWidgets.QPushButton("Check NWB file")
        self.check_btn.setToolTip("Does everything in it still match the recorded files? Shows a log of each comparison")
        self.check_btn.clicked.connect(lambda: self.check_wanted.emit(self.combined()))
        self.check_btn.hide()
        self.more_btn = QtWidgets.QPushButton("Show with it")
        self.more_btn.setToolTip("EEG, videos, results of DeepLabCut, Suite2p, CaImAn, Kilosort or Phy that belong to this recording, and how each is lined up with it")
        self.more_btn.clicked.connect(lambda: self.more_wanted.emit())
        self.more_btn.hide()
        self.body.addLayout(theme.side_by_side((self.words, 1), (self.more_btn, 0), (self.check_btn, 0)))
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
        self.check_btn.setVisible(self.combined() is not None)
        self.table.setRowCount(len(self.paths))
        names = {p.name for p in self.paths}
        for row, path in enumerate(self.paths):
            for column, text in enumerate((path.name, what_is(path.stem + format_of(path), names))):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip(f"{text}\n{path.parent}")
                self.table.setItem(row, column, item)

    def combined(self) -> Path | None:
        """The file that pyRIS has made of all others (engine/combine.py), the NWB file first."""
        return next((p for end in (".nwb", ".h5") for p in self.paths if p.suffix == end and stack_id_of(p.stem) is not None and base_of(p.name) == p.stem), None)

    @staticmethod
    def _open_folder(path: Path) -> None:
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(path.parent.resolve())))
