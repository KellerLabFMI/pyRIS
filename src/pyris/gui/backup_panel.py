"""Panel "Backup" of the Recordings page: the buttons Primary backup and Check backup, and the log of what they do (engine/backup.py)."""

from __future__ import annotations

import datetime

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, set_kind

from ..engine import backup
from . import theme

TODAY, WEEK, ALL, IDS = "Made today", "Last 7 days", "All in the save folders", "By stack ID"


class BackupPanel(theme.Panel):
    def __init__(self, cfgs):
        """cfgs(): the settings of all programs in this window, for their save folders."""
        super().__init__("Backup")
        self._cfgs, self.job, self._shown = cfgs, None, 0
        self.which = QtWidgets.QComboBox()
        self.which.addItems([TODAY, WEEK, ALL, IDS])
        self.which.setAccessibleName("Recordings")
        self.ids = QtWidgets.QLineEdit()
        self.ids.setPlaceholderText("350012, 350020-350031")
        self.ids.setAccessibleName("Stack IDs")
        self.ids_error = QtWidgets.QLabel()
        self.ids_error.hide()
        self.whole = QtWidgets.QCheckBox("Compare whole files")
        self.whole.setChecked(True)
        self.whole.setToolTip("Every byte, by a checksum. It takes about twice as long.\nOff: a backup compares only the size, a check the size, "
                              "the time and a part of each file.")
        self.combined = QtWidgets.QCheckBox("Combined .h5 files")
        self.backup_btn = QtWidgets.QPushButton("Primary backup")
        self.backup_btn.setIcon(icon("floppy-disk"))
        self.backup_btn.setToolTip("Copy all files of these recordings to the backup folders. Nothing that is there is written over")
        self.check_btn = QtWidgets.QPushButton("Check backup")
        self.check_btn.setIcon(icon("check"))
        self.check_btn.setProperty("kind", "secondary")
        self.check_btn.setToolTip("Look for files that are missing in the backup, differ, are in the wrong folder or there twice. Changes nothing")
        if not backup.COMBINED_IN_USE:
            theme.lock([self.combined], "Locked until recordings are saved as one combined .h5 file")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.ids_field = theme.form_field("Stack IDs", self.ids, self.ids_error)
        row.addWidget(theme.form_field("Recordings", self.which))
        row.addWidget(self.ids_field, 1)
        row.addStretch(0)
        self.body.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        for w in (self.backup_btn, self.check_btn, self.whole, self.combined):
            row.addWidget(w)
        row.addStretch(1)
        self.body.addLayout(row)
        self.status = theme.Status()
        self.working = theme.Working()
        self.body.addLayout(self.working.beside(self.status))
        self.log = QtWidgets.QPlainTextEdit(readOnly=True)
        self.log.setAccessibleName("Log of the backup")
        self.log.setPlaceholderText("What a backup or a check does is written here.")
        self.log.setMaximumBlockCount(20000)
        set_kind(self.log, "log")
        self.body.addWidget(self.log, 1)
        self.which.currentTextChanged.connect(self._chosen)
        self.ids.textChanged.connect(lambda _t, me=self: me._no_error())
        self.backup_btn.clicked.connect(self._backup)
        self.check_btn.clicked.connect(self._check)
        self.working.stopped.connect(self._stop)
        self._timer = QtCore.QTimer(self, interval=200)  # only while something is done
        self._timer.timeout.connect(self._look)
        self._chosen()

    def _chosen(self, *_):
        self.ids_field.setVisible(self.which.currentText() == IDS)
        self._no_error()

    def _no_error(self):
        self.ids_error.hide()
        theme.set_error(self.ids, False)

    def choice(self) -> backup.Choice:
        """Raises ValueError if the stack IDs cannot be read."""
        which = self.which.currentText()
        if which == IDS:
            return backup.Choice(stacks=backup.stack_ids(self.ids.text()))
        if which == ALL:
            return backup.Choice()
        day = datetime.date.today() - datetime.timedelta(days=0 if which == TODAY else 6)
        return backup.Choice(since=datetime.datetime.combine(day, datetime.time()).timestamp())

    def _backup(self):
        self.start("backup")

    def _check(self):
        self.start("check")

    def start(self, what: str) -> None:
        if self.job is not None and not self.job.over:
            return
        try:
            choice = self.choice()
        except ValueError as error:
            self.ids_error.setText(str(error))
            self.ids_error.show()
            theme.set_error(self.ids, True)
            return
        self.log.clear()
        self._shown = 0
        self.job = backup.Job(what, self._cfgs(), choice, self.whole.isChecked(), self.combined.isEnabled() and self.combined.isChecked()).start()
        self._timer.start()
        self._look()

    def _stop(self):
        if self.job is not None:
            self.job.stop()

    def _look(self):
        job = self.job
        over = job.over  # asked first: what comes after that is taken the next time
        new = job.lines[self._shown:self._shown + 2000]
        if new:
            bar = self.log.verticalScrollBar()
            at_end = bar.value() >= bar.maximum()  # who has scrolled up to read is left there
            self.log.appendPlainText("\n".join(f"{when}  {level:<5}  {text}" for when, level, text in new))
            self._shown += len(new)
            if at_end:
                bar.setValue(bar.maximum())
        over = over and self._shown == len(job.lines)
        for w in (self.backup_btn, self.check_btn, self.which, self.ids, self.whole):
            w.setEnabled(over)
        if over:
            self._timer.stop()
            self.working.set(None)
            self.status.set(*job.result)
            return
        self.working.set(job.part)
        if job.waiting:
            self.status.set("warning", "Waits until the recording has ended")
        else:
            self.status.set("busy", f"{'Backup' if job.what == 'backup' else 'Check'}: {job.now or 'beginning'}")
