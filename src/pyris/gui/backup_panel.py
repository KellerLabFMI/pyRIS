"""The page Backup: who makes the backup (Calliopy with or without the ExpLog, or pyRIS alone), the buttons Primary backup and Check backup with the log of what
they do, and the list of all folders with recorded data. And the question before closing."""

from __future__ import annotations

import datetime
import threading

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import COLOR, SIZE, icon, set_kind

from ..engine import backup, backup_links, calliopy_backup, data_paths, helpers, lab_config
from . import tables, theme
from .borders import UP, Borders
from .lab_config_dialog import LabConfigDialog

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
        self._then = None  # what comes after a backup that went well: closing
        self._wanted = None  # (what, choice) that waits until it is known whether Calliopy is there
        self.by = QtWidgets.QComboBox()
        for key, name in calliopy_backup.WAYS.items():
            self.by.addItem(name, key)
        self.by.setAccessibleName("Backup by")
        self.by.setToolTip("Calliopy with ExpLog: only recordings that are in the ExpLog, to the user and mouse that it says.\n"
                           "Calliopy without ExpLog: all chosen recordings.\npyRIS alone: without Calliopy, by what pyRIS knows of user and mouse")
        self.why = ""  # this way cannot be used here
        self.way = theme.Status()
        self.way.hide()
        self.lab_btn = QtWidgets.QPushButton("Choose lab-config…")
        self.lab_btn.setProperty("kind", "secondary")
        self.lab_btn.setToolTip("No private settings of your lab were found. They say where the backup and the ExpLog are.\nChoose their folder, or make it from a template")
        self.lab_btn.clicked.connect(self._choose_lab_config)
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
        self.combined = QtWidgets.QCheckBox("Combined files")
        self.backup_btn = QtWidgets.QPushButton("Primary backup")
        self.backup_btn.setIcon(icon("floppy-disk"))
        self.backup_btn.setToolTip("Copy all files of these recordings to the backup folders. Nothing that is there is written over.\n"
                                   "The other computers of this setup do the same with theirs, if pyRIS is open there")
        self.check_btn = QtWidgets.QPushButton("Check backup")
        self.check_btn.setIcon(icon("check"))
        self.check_btn.setProperty("kind", "secondary")
        self.check_btn.setToolTip("Look for files that are missing in the backup, differ, are in the wrong folder or there twice. Changes nothing")
        if not backup.COMBINED_IN_USE:
            theme.lock([self.combined], "Locked until recordings are saved as one combined file (.h5 or .nwb)")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.ids_field = theme.form_field("Stack IDs", self.ids, self.ids_error)
        row.addWidget(theme.form_field("Backup by", self.by))
        row.addWidget(theme.form_field("Recordings", self.which))
        row.addWidget(self.ids_field, 1)
        row.addStretch(0)
        self.body.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        for w in (self.backup_btn, self.check_btn, self.whole, self.combined):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(self.lab_btn)
        self.body.addLayout(row)
        self.body.addWidget(self.way)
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
        self._found: dict[str, str] = {}  # way: why it cannot be used, for those that were looked at
        self._looking = ""
        self._look_at_it = QtCore.QTimer(self, interval=200)
        self._look_at_it.timeout.connect(self._looked)
        self.by.setCurrentIndex(self.by.findData(self._usual()))
        self.by.currentIndexChanged.connect(self._way_chosen)
        self._show_way()

    # -------------------------------------------------------------- who makes it
    def _usual(self) -> str:
        """The choice of the user, else that of the lab. Simulated recordings are never given to Calliopy."""
        cfg = self._cfgs()[0]
        own = str((cfg.get("display") or {}).get("backup_by") or "")
        if own in calliopy_backup.WAYS:
            return own
        try:
            return "pyris" if cfg.get("_simulate") else calliopy_backup.usual()
        except ValueError:  # a word in lab.yaml that nobody knows
            return "explog"

    def _way_chosen(self, *_):
        self._cfgs()[0].setdefault("display", {})["backup_by"] = self.by.currentData()
        self._look_for_the_way()

    def showEvent(self, ev):
        super().showEvent(ev)
        self._found.clear()  # it may have been installed meanwhile
        self._look_for_the_way()

    def _look_for_the_way(self) -> None:
        by = self.by.currentData()
        if by != "pyris" and by not in self._found and not self._looking and not helpers.recording():
            self._looking = by
            threading.Thread(target=self._find, args=(by,), name="look for Calliopy", daemon=True).start()
            self._look_at_it.start()
        self._show_way()

    def _find(self, by: str) -> None:
        try:
            self._found[by] = calliopy_backup.missing(by)
        except Exception as error:
            self._found[by] = str(error) or type(error).__name__
        self._looking = ""

    def _looked(self) -> None:
        if self._looking:
            return
        self._look_at_it.stop()
        self._look_for_the_way()  # another one may have been chosen meanwhile
        if self._wanted is not None and not self._looking:
            wanted, self._wanted = self._wanted, None
            self._begin(*wanted)

    def _without_calliopy(self, what: str) -> bool:
        """Calliopy is the way of the lab: pyRIS takes its place only if the user says so. It holds until pyRIS is closed and is not kept in the profile, so that
        Calliopy is used as soon as it is there."""
        Box = QtWidgets.QMessageBox
        box = Box(Box.Icon.Question, "Backup", f"{self.why}.", parent=self)
        box.setInformativeText(f"{'Make' if what == 'backup' else 'Check'} the backup without Calliopy? pyRIS then goes by the user and mouse that it knows itself, "
                               "without the ExpLog, until it is closed.")
        yes = box.addButton("Use pyRIS alone", Box.ButtonRole.AcceptRole)
        no = box.addButton("Cancel", Box.ButtonRole.RejectRole)
        box.setDefaultButton(no)
        box.setEscapeButton(no)
        box.exec()
        if box.clickedButton() is not yes:
            return False
        with QtCore.QSignalBlocker(self.by):
            self.by.setCurrentIndex(self.by.findData("pyris"))
        self._show_way()
        return True

    def _show_way(self) -> None:
        by = self.by.currentData()
        self.why = self._found.get(by, "") if by != "pyris" else ""
        if self._looking == by:
            self.way.set("busy", "Looking for Calliopy")
        elif self.why:
            self.way.set("warning", f"{self.why}. " + ("Without it, choose Calliopy without ExpLog" if self.why == calliopy_backup.NO_EXPLOG else
                                                       "The buttons ask before pyRIS does it alone"))
        self.way.setVisible(self._looking == by or bool(self.why))
        self.lab_btn.setVisible(lab_config.missing())
        self._enable()

    def _enable(self) -> None:
        free = not self.running()
        locked = self.why if self.why == calliopy_backup.NO_EXPLOG else ""  # else the buttons ask whether to go without Calliopy
        for w in (self.by, self.which, self.ids, self.whole):
            w.setEnabled(free)
        for b in (self.backup_btn, self.check_btn):
            b.setEnabled(free and not locked)
        theme.lock([self.backup_btn, self.check_btn], locked)

    def _choose_lab_config(self) -> None:
        if LabConfigDialog(self).exec() == QtWidgets.QDialog.DialogCode.Accepted:
            self._cfgs()[0].setdefault("display", {}).pop("backup_by", None)
            self.by.setCurrentIndex(self.by.findData(self._usual()))
            self._found.clear()
            self._look_for_the_way()

    # -------------------------------------------------------------- the work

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
        if self.running():
            return
        try:
            choice = self.choice()
        except ValueError as error:
            self.ids_error.setText(str(error))
            self.ids_error.show()
            theme.set_error(self.ids, True)
            return
        self._begin(what, choice)

    def _begin(self, what: str, choice: backup.Choice) -> None:
        self._look_for_the_way()
        by = self.by.currentData()
        if self._looking and by != "pyris" and by not in self._found:
            self._wanted = what, choice
            self._enable()
            return
        if self.why and self.why != calliopy_backup.NO_EXPLOG and not self._without_calliopy(what):
            self._then = None
            self.status.set("idle", f"Nothing was {'copied' if what == 'backup' else 'checked'}")
            self._enable()
            return
        self._follow(backup_links.job(what, self._cfgs(), choice, self.whole.isChecked(), self.combined.isEnabled() and self.combined.isChecked(),
                                      by=self.by.currentData()).start())

    def back_up(self, stacks, then) -> None:
        """These recordings. then(): called when all of it went well."""
        if self.running():
            return
        self._then = then
        self._begin("backup", backup.Choice(stacks=[range(n, n + 1) for n in stacks]))

    def running(self) -> bool:
        return self._wanted is not None or (self.job is not None and not self.job.over)

    def _follow(self, job) -> None:
        self.log.clear()
        self._shown, self.job = 0, job
        self._timer.start()
        self._look()

    def _look_for_a_request(self):
        """Another computer of this setup may have asked for a backup of all of them: it is shown here like one that was started here."""
        if self.running():
            return
        job = self._listener.job
        if job is not None and job is not self._asked:
            self._asked = job
            self._follow(job)
            self.log.add([(job.lines[0][0] if job.lines else "", "INFO", f"Asked for by {self._listener.asked_by}")])
        elif not self._listener.busy():
            self._listener.look(self._cfgs())

    def _stop(self):
        self._then = None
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
        if not over:
            for w in (self.backup_btn, self.check_btn, self.by, self.which, self.ids, self.whole):
                w.setEnabled(False)
        if over:
            self._timer.stop()
            if job.problems and not (len(job.problems) == 1 and job.lines[-1] == job.problems[0]):  # so that they are not buried
                self.log.add([("", "", ""), ("", "", "Errors once more:"), *job.problems])
            self.working.set(None)
            self.status.set(*job.result)
            self._enable()
            then, self._then = self._then, None
            if then is not None and job.result[0] == "ok":
                QtCore.QTimer.singleShot(0, self, then)
            return
        self.working.set(job.part)
        if job.waiting:
            self.status.set("warning", "Waits until the recording has ended")
        else:
            self.status.set("busy", f"{'Backup' if job.what == 'backup' else 'Check'}: {job.now or 'beginning'}")


class PathsPanel(theme.Panel):
    """What data/recorded_data.json says (engine/data_paths.py): the folders of all programs of the setup, for Calliopy to look at."""
    HEAD = ("Setup", "Computer", "Role", "Holds", "Folder")

    def __init__(self):
        super().__init__("Recorded data")
        words = theme.label("Where Calliopy looks for recordings, of Main and Listeners. Each computer backs up its own.")
        words.setToolTip(f"{data_paths.FILE}\nWritten by pyRIS. Change a folder where it is used: on the page of that recording, or in Settings.")
        self.body.addWidget(words)
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, self.HEAD, read_only=True)
        self.table.setAccessibleName("Folders with recorded data")
        self.table.horizontalHeader().setStretchLastSection(True)
        self.body.addWidget(self.table, 1)
        self._shown = None
        self._timer = QtCore.QTimer(self, interval=2000)  # only while it is seen
        self._timer.timeout.connect(self.refresh)

    def showEvent(self, ev):
        super().showEvent(ev)
        self.refresh()
        self._timer.start()

    def hideEvent(self, ev):
        self._timer.stop()
        super().hideEvent(ev)

    def refresh(self) -> None:
        rows = [(e.get("setup", ""), e.get("computer", ""), e.get("role", ""), e.get("records") or "" if f.get("holds") == "recordings" else f.get("holds", ""),
                 f.get("path") or f"{f.get('path_there', '')} (not shared)") for e in data_paths.read() for f in e.get("folders", ())]
        if rows == self._shown:
            return
        self._shown = rows
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for k, text in enumerate(row):
                item = QtWidgets.QTableWidgetItem(str(text))
                item.setToolTip(str(text))
                self.table.setItem(i, k, item)
        self.table.resizeColumnsToContents()


class BackupPage(QtWidgets.QWidget):
    def __init__(self, all_settings):
        """all_settings: BaseWindow.all_settings"""
        super().__init__()
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        rows = Borders(UP, "backup")
        lay.addWidget(rows)
        self.panel, self.paths = BackupPanel(all_settings), PathsPanel()
        rows.add(self.panel, share=3)
        rows.add(self.paths, share=1)


# ------------------------------------------------------------------ before closing
LOOK_S = 5.0  # a save folder on a server that is away must not hold up closing


def may_close(parent: QtWidgets.QWidget, windows) -> bool:
    """Asks if recordings of these windows are not backed up. False: stay open. After "Back up, then close" parent is closed when all went well."""
    windows = [w for w in windows if getattr(w, "backup", None) is not None]
    Box = QtWidgets.QMessageBox
    if any(w.backup.panel.running() for w in windows):
        return Box.question(parent, "Backup", "A backup is running. Stop it and quit?") == Box.StandardButton.Yes
    left = {}
    for w in windows:
        try:
            if stacks := backup.in_time(lambda w=w: backup.not_done(w.all_settings()), LOOK_S, "The save folder"):
                left[w] = stacks
        except (OSError, RuntimeError, ValueError):
            pass  # the folder is away: nothing can be backed up now
    if not left:
        return True
    stacks = sorted({n for some in left.values() for n in some})
    names = ", ".join(map(str, stacks[:8])) + (f" and {len(stacks) - 8} more" if len(stacks) > 8 else "")
    box = Box(Box.Icon.Question, "Backup", f"{len(stacks)} recording{'s are' if len(stacks) > 1 else ' is'} not backed up yet.", parent=parent)
    box.setInformativeText(f"Of the last {backup.ASK_DAYS} days: {names}")
    now = box.addButton("Back up, then close", Box.ButtonRole.AcceptRole)
    leave = box.addButton("Close without backup", Box.ButtonRole.DestructiveRole)
    stay = box.addButton("Cancel", Box.ButtonRole.RejectRole)
    box.setDefaultButton(now)
    box.setEscapeButton(stay)
    box.exec()
    if box.clickedButton() is now:
        open_ones = set(left)

        def one_done(w):
            open_ones.discard(w)
            if not open_ones:
                parent.close()
        for w, some in left.items():
            w.show_page("Backup")
            w.backup.panel.back_up(some, lambda w=w: one_done(w))
    return box.clickedButton() is leave
