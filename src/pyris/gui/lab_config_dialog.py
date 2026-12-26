"""The window that makes a first Lab-Config, for a lab that has none (engine/lab_config.py)."""

from __future__ import annotations

from PySide6 import QtWidgets

from labstyle import SIZE, set_kind

from ..engine import lab_config
from ..engine.calliopy_backup import WAYS
from . import theme


class LabConfigDialog(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Make a Lab-Config")
        self.setModal(True)
        self.setMinimumWidth(620)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        words = theme.label("The settings of your lab that pyRIS and Calliopy share. Only the backup folder is needed for a start.", wrap=True)
        words.setToolTip(f"{lab_config.lab_file()}\nEvery setting is explained in this file, and README.md in its folder lists what else can be entered.\n"
                         "Keep the folder private, and put a copy beside pyRIS on every computer.")
        lay.addWidget(words)
        self.folders = self._field(lay, "Backup folder on the server", True, "Several with ; in between. They must exist. Recordings go to <folder>/<user>/<mouse>")
        self.by = QtWidgets.QComboBox()
        for key, name in WAYS.items():
            self.by.addItem(name, key)
        self.by.setAccessibleName("Backup by")
        lay.addWidget(theme.form_field("Backup by", self.by))
        self.explog = self._field(lay, "ExpLog", False, "The SQLite file of the ExpLog. Empty: the package calliopy_config connects to it")
        self.python = self._field(lay, "Python with Calliopy", False, "python.exe of the environment that has Calliopy. Empty: that in .venv of Lab-Config, "
                                                                      "else the one of pyRIS")
        self.error = theme.Status()
        self.error.hide()
        lay.addWidget(self.error)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        cancel, make = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton("Make it")
        set_kind(cancel, "quiet")
        make.setDefault(True)
        for b, do in ((cancel, self.reject), (make, self._make)):
            b.clicked.connect(do)
            row.addWidget(b)
        lay.addLayout(row)

    def _field(self, lay, name: str, folder: bool, tip: str) -> QtWidgets.QLineEdit:
        edit = QtWidgets.QLineEdit()
        edit.setAccessibleName(name)
        edit.setToolTip(tip)
        lay.addWidget(theme.form_field(name, theme.folder_row(edit, lambda: self._browse(edit, folder))))
        return edit

    def _browse(self, edit, folder: bool) -> None:
        chosen = QtWidgets.QFileDialog.getExistingDirectory(self, "Backup folder") if folder else QtWidgets.QFileDialog.getOpenFileName(self, "File")[0]
        if chosen:
            edit.setText(f"{edit.text()}; {chosen}" if folder and edit.text().strip() else chosen)

    def _make(self) -> None:
        try:
            if not self.folders.text().strip():
                raise ValueError("Enter a backup folder.")
            lab_config.make(self.folders.text().split(";"), self.by.currentData(), self.explog.text(), self.python.text())
        except (OSError, ValueError) as error:
            self.error.set("error", str(error))
            self.error.show()
            return
        self.accept()
