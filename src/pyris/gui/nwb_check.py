"""The window that checks an NWB file, or the .h5 file of pyris-combine: does every original still come out of it as it was, by one checksum or by two?
It shows each comparison and keeps them in a log beside the file. After a check in which everything was the same, the user can delete the separate files."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ..engine import checksums, helpers, nwb
from ..engine.combine import LOG
from . import theme

LOOK_MS = 200
DELETE = "Delete separate files"


class CheckWindow(QtWidgets.QDialog):
    deleted = QtCore.Signal()

    def __init__(self, parent, cfg: dict, file, let_go=lambda file: None):
        """let_go(file): show this file instead of the separate ones, which cannot be deleted while they are open."""
        super().__init__(parent)
        self.cfg, self.file, self.let_go, self.check = cfg, Path(file), let_go, None
        self.setWindowTitle(f"Check {self.file.name}")
        self.resize(900, 420)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.label("Compares everything in this file with the recorded files, byte for byte.", wrap=True))
        row = QtWidgets.QHBoxLayout()
        self.kind = QtWidgets.QComboBox()
        self.kind.setToolTip("The checksum by which every part of the two is compared. That of your profile is chosen first")
        for key, title in checksums.CHOICES.items():
            self.kind.addItem(title, key)
        self.kind.setCurrentIndex(self.kind.findData(checksums.chosen(cfg)))
        self.kind.setAccessibleName("Checksum")
        self.go = QtWidgets.QPushButton("Check")
        self.go.setToolTip("Reads the file and the recorded files again and compares them. It can take minutes")
        self.go.clicked.connect(self.start)
        self.working = theme.Working()
        self.working.stopped.connect(self.stop)
        row.addWidget(self.kind)
        row.addWidget(self.go)
        row.addWidget(self.working)
        row.addStretch(1)
        lay.addLayout(row)
        self.log = QtWidgets.QPlainTextEdit(readOnly=True)
        self.log.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
        self.log.setAccessibleName("Log of the check")
        set_kind(self.log, "log")
        lay.addWidget(self.log, 1)
        self.status = theme.Status("idle", f"The log is also kept in {self.file.stem}{LOG}, beside the file.")
        lay.addWidget(self.status)
        row = QtWidgets.QHBoxLayout()
        self.delete = QtWidgets.QPushButton(DELETE)
        set_kind(self.delete, "danger")
        self.delete.clicked.connect(self._delete)
        close = QtWidgets.QPushButton("Close")
        close.setToolTip(theme.CLOSE)
        close.clicked.connect(self.close)
        for b in (self.go, self.delete, close):
            b.setAutoDefault(False)
        row.addWidget(self.delete)
        self.why = theme.label("", wrap=True)
        row.addWidget(self.why, 1)
        row.addWidget(close)
        lay.addLayout(row)
        self.copy = None
        self.backup = QtWidgets.QPushButton("Choose backup")
        self.backup.setToolTip("The backup of this file, on another drive. The check compares it too. Without it nothing can be deleted")
        self.backup.setAutoDefault(False)
        self.backup.clicked.connect(self._choose)
        row.insertWidget(0, self.backup)
        for b in (self.backup, self.delete, self.why):
            b.setVisible(bool(cfg.get("nwb")) and self.file.suffix.lower() == nwb.ENDING)
        self._may_delete("Only after a check in which everything was the same.")
        self.timer = QtCore.QTimer(self, interval=LOOK_MS)
        self.timer.timeout.connect(self._look)

    def _may_delete(self, why: str) -> None:
        self.delete.setEnabled(not why)
        self.why.setText(why)
        self.delete.setToolTip(why or "Deletes the recorded files beside this one that are in it")

    def _choose(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, f"Backup of {self.file.name}", "", f"{self.file.name} ({self.file.name})")
        if path:
            self.copy = Path(path)
            self.backup.setToolTip(path)
            self.status.set("idle", f"Backup: {path}. Press Check.")
            self._may_delete("Check again first: the backup is compared too.")

    def start(self) -> None:
        self.stop()
        self.log.clear()
        self._may_delete("Only after a check in which everything was the same.")
        try:
            self.check = nwb.Check(self.file, self.kind.currentData(), self.copy)
        except OSError as error:
            self.status.set("error", f"{self.file.name} cannot be read: {error}")
            return
        self.go.setEnabled(False)
        self.backup.setEnabled(False)
        self.kind.setEnabled(False)
        self.working.set(0)
        self.timer.start()
        self._look()

    def stop(self) -> None:
        self.timer.stop()
        self.working.hide()
        self.go.setEnabled(True)
        self.backup.setEnabled(True)
        self.kind.setEnabled(True)
        if self.check is not None and not self.check.done:
            self.check.stop()
            self.check = None
            self.status.set("idle", "Stopped. Not everything was compared.")

    def _look(self) -> None:
        check = self.check
        for c in check.look():
            self.log.appendPlainText(str(c))
        if not check.done:
            self.working.set(len(check.compared) / max(1, check.total))
            self.status.set("active", "Waits: something is recorded on this computer." if helpers.recording()
                            else f"{len(check.compared)} of {check.total or '?'} files compared")
            return
        self.stop()
        check.stop()
        wrong = [c.name for c in check.compared if not c.right]
        if check.copy is not None and not check.problem:
            self.log.appendPlainText(f"{'same' if check.copy_right else 'DIFFERENT'}  backup {check.copy}")
        if check.problem:
            self.status.set("error", check.problem)
        elif wrong or not check.compared:
            self.status.set("error", f"Not the same: {', '.join(wrong)}. Keep the separate files." if wrong else "There is nothing in this file to compare.")
        elif check.copy is not None and not check.copy_right:
            self.status.set("error", "The backup is not the same as this file. Keep the separate files.")
        else:
            self.status.set("ok", f"All {len(check.compared)} files are the same. Log: {self.file.stem}{LOG}")
        self._may_delete(nwb.why_not_without(check, self.cfg))

    def _delete(self) -> None:
        files = nwb.separate(self.check)
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, DELETE,
                                    f"Delete {len(files)} files ({sum(c.bytes for c in files) / 1e9:.2f} GB)? {self.file.name} stays.", parent=self)
        box.setInformativeText("The backup was compared and is the same. pyris-combine --restore makes the separate files again.")
        box.setDetailedText("\n".join(c.name for c in files))
        yes = box.addButton("Delete", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel))
        box.exec()
        if box.clickedButton() is not yes:
            return
        self._may_delete("They are being deleted")
        self.status.set("active", "Deleting the separate files")
        self.let_go(self.file)
        QtCore.QTimer.singleShot(500, self._delete_now)  # until the viewer has closed them

    def _delete_now(self) -> None:
        gone, problems = nwb.delete_separate(self.check, self.cfg)
        for text in (*(f"deleted  {name}" for name in gone), *problems):
            self.log.appendPlainText(text)
        self.status.set("warning" if problems else "ok", f"Separate files deleted: {len(gone)}." + (f" Problems: {len(problems)}, see the log." if problems else ""))
        self._may_delete("Check the file again first")
        self.deleted.emit()

    def done(self, result):
        """Also with Esc, which gives no closeEvent."""
        self.stop()
        super().done(result)

    def closeEvent(self, ev):
        self.stop()
        super().closeEvent(ev)
