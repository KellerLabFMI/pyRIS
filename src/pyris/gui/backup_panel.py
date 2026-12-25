"""Panel "Backup" of the Recordings page: the buttons Primary backup and Check backup, and the log of what they do (engine/backup.py)."""

from __future__ import annotations

import datetime

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import COLOR, SIZE, icon, set_kind

from ..engine import backup, backup_links
from . import theme

TODAY, WEEK, ALL, IDS = "Made today", "Last 7 days", "All in the save folders", "By stack ID"


DOTS = {"OK": "ok", "WARN": "warning", "ERROR": "error"}  # level of a line: role of its colour. Other lines only say what is done
ASKED_MS = 5000  # how often it is looked whether another computer of the setup asks for a backup


class DotLog(QtWidgets.QPlainTextEdit):
    """Lines of a log, each followed by a dot in the colour of how it went. The word of the level is in the line too, so it never depends on the colour alone.
    The dots are painted, in the colours of the theme at that moment."""
    ROOM = "\u00a0" * 4  # at the end of a line, so that a dot never goes over the edge

    def __init__(self):
        super().__init__(readOnly=True)
        self.setMaximumBlockCount(20000)
        set_kind(self, "log")

    def add(self, lines) -> None:
        bar = self.verticalScrollBar()
        at_end = bar.value() >= bar.maximum()  # who has scrolled up to read is left there
        self.setUpdatesEnabled(False)
        for when, level, text in lines:
            text = " ".join(text.splitlines())
            self.appendPlainText(f"{when}  {level:<5}  {text}{self.ROOM}" if when else text)
            self.document().lastBlock().setUserState(list(DOTS).index(level) if level in DOTS and when else -1)
        self.setUpdatesEnabled(True)
        if at_end:
            bar.setValue(bar.maximum())

    def dot(self, block) -> str:
        """Role of the colour of its dot, or an empty text."""
        return list(DOTS.values())[block.userState()] if block.userState() >= 0 else ""

    def paintEvent(self, ev):
        super().paintEvent(ev)
        p = QtGui.QPainter(self.viewport())
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        r = self.fontMetrics().xHeight() / 2 + 1
        block = self.firstVisibleBlock()
        while block.isValid():
            box = self.blockBoundingGeometry(block).translated(self.contentOffset())
            if box.top() > ev.rect().bottom():
                break
            if (role := self.dot(block)) and block.layout().lineCount():
                line = block.layout().lineAt(block.layout().lineCount() - 1)
                x = line.cursorToX(max(line.textStart(), block.length() - 1 - len(self.ROOM)))
                p.setBrush(QtGui.QColor(COLOR[role]))
                p.drawEllipse(QtCore.QPointF(box.left() + (x[0] if isinstance(x, tuple) else x) + 2 * r + 4, box.top() + line.y() + line.height() / 2), r, r)
            block = block.next()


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
        self.backup_btn.setToolTip("Copy all files of these recordings to the backup folders. Nothing that is there is written over.\n"
                                   "The other computers of this setup do the same with theirs, if pyRIS is open there")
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
        self.log = DotLog()
        self.log.setAccessibleName("Log of the backup")
        self.log.setPlaceholderText("What a backup or a check does is written here.")
        self.body.addWidget(self.log, 1)
        self.which.currentTextChanged.connect(self._chosen)
        self.ids.textChanged.connect(lambda _t, me=self: me._no_error())
        self.backup_btn.clicked.connect(self._backup)
        self.check_btn.clicked.connect(self._check)
        self.working.stopped.connect(self._stop)
        self._timer = QtCore.QTimer(self, interval=200)  # only while something is done
        self._timer.timeout.connect(self._look)
        self._listener, self._asked = backup_links.Listener(), None
        self._listen = QtCore.QTimer(self, interval=ASKED_MS)
        self._listen.timeout.connect(self._look_for_a_request)
        self._listen.start()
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
        self._follow(backup_links.job(what, self._cfgs(), choice, self.whole.isChecked(), self.combined.isEnabled() and self.combined.isChecked()).start())

    def _follow(self, job) -> None:
        self.log.clear()
        self._shown, self.job = 0, job
        self._timer.start()
        self._look()

    def _look_for_a_request(self):
        """Another computer of this setup may have asked for a backup of all of them: it is shown here like one that was started here."""
        if self.job is not None and not self.job.over:
            return
        job = self._listener.job
        if job is not None and job is not self._asked:
            self._asked = job
            self._follow(job)
            self.log.add([(job.lines[0][0] if job.lines else "", "INFO", f"Asked for by {self._listener.asked_by}")])
        elif not self._listener.busy():
            self._listener.look(self._cfgs())

    def _stop(self):
        if self.job is not None:
            self.job.stop()

    def _look(self):
        job = self.job
        over = job.over  # asked first: what comes after that is taken the next time
        new = job.lines[self._shown:self._shown + 2000]
        if new:
            self.log.add(new)
            self._shown += len(new)
        over = over and self._shown == len(job.lines)
        for w in (self.backup_btn, self.check_btn, self.which, self.ids, self.whole):
            w.setEnabled(over)
        if over:
            self._timer.stop()
            if job.problems and not (len(job.problems) == 1 and job.lines[-1] == job.problems[0]):  # so that they are not buried
                self.log.add([("", "", ""), ("", "", "Errors once more:"), *job.problems])
            self.working.set(None)
            self.status.set(*job.result)
            return
        self.working.set(job.part)
        if job.waiting:
            self.status.set("warning", "Waits until the recording has ended")
        else:
            self.status.set("busy", f"{'Backup' if job.what == 'backup' else 'Check'}: {job.now or 'beginning'}")
