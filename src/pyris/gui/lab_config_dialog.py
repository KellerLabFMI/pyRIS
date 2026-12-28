"""The window in which the lab-config of the lab is chosen, or made from a template (engine/lab_shared.py, engine/lab_config.py)."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ..engine import config, lab_config, lab_shared
from . import theme


class LabConfigDialog(QtWidgets.QDialog):
    """After accept() another lab-config is in use."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose lab-config")
        self.setMinimumWidth(620)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.label("The private settings of your lab: names of the computers, folders on the server, serial numbers. One folder for all computers, for "
                                  "example on the file server. This computer keeps a copy and brings it up to date at each start.", wrap=True))
        self.edit = QtWidgets.QLineEdit(config.shared_lab())
        self.edit.setToolTip("The path as this computer reaches it, for example \\\\server\\lab-config")
        self.edit.setAccessibleName("Folder of lab-config")
        self.edit.setPlaceholderText("Empty: the folder lab-config beside that of pyRIS")
        lay.addWidget(theme.form_field("Folder of lab-config", theme.folder_row(self.edit, self._browse)))
        self.msg = theme.Status()
        lay.addWidget(self.msg)
        row = QtWidgets.QHBoxLayout()
        cancel, self.admin_btn, self.make_btn, self.use_btn = (QtWidgets.QPushButton(t) for t in ("Cancel", "Admins", "Make a template here", "Use this folder"))
        self.admin_btn.setToolTip("Optional: only admins of the lab can change lab-config. They sign it here, and each computer uses only what they signed")
        self.admin_btn.setAutoDefault(False)
        self.admin_btn.clicked.connect(self._admins)
        row.addWidget(self.admin_btn)
        self.share_btn = QtWidgets.QPushButton("Share with another lab")
        self.share_btn.setToolTip("Your setups as a zip file for a lab with the same hardware, without the private settings of this folder")
        self.share_btn.setAutoDefault(False)
        self.share_btn.clicked.connect(self._share)
        row.addWidget(self.share_btn)
        self.make_btn.setToolTip("Makes the folder with a README and a file for each setup, to be filled in. Existing files are not changed")
        cancel.setToolTip("Leaves everything as it was")
        self.use_btn.setToolTip("From now on pyRIS reads the private settings of the lab from this folder")
        set_kind(cancel, "quiet")
        set_kind(self.use_btn, "primary")
        self.use_btn.setDefault(True)
        row.addStretch(1)
        for b, do in ((cancel, self.reject), (self.make_btn, self._make), (self.use_btn, self._use)):
            b.clicked.connect(do)
            row.addWidget(b)
        lay.addLayout(row)
        self.make_btn.hide()  # until it is known that there is none
        self.edit.textChanged.connect(self._other)
        if lab_shared.fixed():
            self.edit.setText(lab_shared.fixed())
            self.msg.set("idle", f"The folder is fixed on this computer. {lab_shared.HOW_TO_MOVE}")
        elif os.environ.get("LAB_CONFIG"):
            self.edit.setText(os.environ["LAB_CONFIG"])
            self.msg.set("warning", "The environment variable LAB_CONFIG of this computer names the folder. Remove it to choose one here.")
            for w in (self.edit, self.edit.browse, self.use_btn):
                w.setEnabled(False)
            self.make_btn.setVisible(lab_config.missing())
        elif lab_config.missing():
            self._other()

    def _admins(self) -> None:
        folder = self.edit.text().strip() or str(config.private_source().parent)
        if not Path(folder).is_absolute():
            return self.msg.set("error", "Enter the whole path, from the drive or the server on.")
        from .lab_admin_dialog import LabAdminDialog
        before = lab_shared.checked(), lab_shared.signed(), lab_shared.fixed()
        d = LabAdminDialog(self, Path(folder))
        d.exec()
        d.deleteLater()
        if (lab_shared.checked(), lab_shared.signed(), lab_shared.fixed()) != before:  # other settings are in use now
            self.accept()

    def _share(self) -> None:
        from .share_dialog import share
        try:
            if file := share(self):
                self.msg.set("ok", f"Saved: {file}")
        except (OSError, ValueError) as error:
            self.msg.set("error", f"Could not share it: {error}")

    def _browse(self) -> None:
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder of lab-config", self.edit.text())
        if folder:
            self.edit.setText(folder)

    def _other(self, *_) -> None:
        self.msg.clear()
        self.make_btn.setVisible(not self.edit.text().strip() and not config.private_folder().is_dir())

    def _do(self, words: str, do) -> bool:
        """While the server is asked the window stands still, for a few seconds at most."""
        self.msg.set("busy", words)
        for _ in range(2):
            QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        try:
            do()
        except (OSError, ValueError) as error:
            self.msg.set("error", str(error))
            return False
        return True

    def _use(self) -> None:
        folder = self.edit.text().strip()
        if self._do("Reading lab-config", lambda: lab_shared.choose(folder)):
            self.accept()
        elif folder and Path(folder).is_absolute():
            self.make_btn.show()

    def _make(self) -> None:
        folder = self.edit.text().strip()
        if folder and not Path(folder).is_absolute():
            return self.msg.set("error", "Enter the whole path, from the drive or the server on.")

        def make():
            lab_shared.within(lab_shared.PRESSED_S, lambda: lab_config.make(folder or None))
            if self.use_btn.isEnabled():
                lab_shared.choose(folder)
        if self._do("Making lab-config", make):
            self.accept()
