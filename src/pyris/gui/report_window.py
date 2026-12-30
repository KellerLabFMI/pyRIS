"""The window with the report of an error or a crash, or with a request for a feature or an issue in the person's own words (engine/report.py): the person reads it,
changes it, and opens it as a new issue on GitHub.

It blocks nothing, so that a recording can be watched and stopped beside it. The text is put together in a thread. No browser is started while something
is recorded on this computer: it takes much of the processor and the disk.
"""

from __future__ import annotations

import threading
from dataclasses import replace

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, set_kind

from ..engine import alone, helpers, journal, report, users
from . import theme


class ReportWindow(QtWidgets.QDialog):
    def __init__(self, parent=None, messages=(), crash=None, wish: bool = False, cfg: dict | None = None, make=None):
        """messages: what the problem strip shows. crash: (log file, file with where it was) of a pyRIS that did not close.
        wish: a request for a feature or an issue, which the person chooses, from the window with these settings (cfg). make: a function of the names that have to go, for any other report."""
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.wish = wish  # False as well while the person writes an issue
        self._kept: dict = {}  # wish: (report, title, text, log), what the other choice had when it was left
        self.resize(820, 720)
        self.report: report.Report | None = None
        self._made: list = []  # by the thread
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*4 * (SIZE["padding"],))
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.label("Everybody can read the issues of pyRIS. Folders, computers, people, subjects, recordings and serial numbers were taken out: "
                                  "please look whether anything private is left.", wrap=True, whole=True))
        self.choice: list = []
        if wish:
            row = QtWidgets.QHBoxLayout()
            row.setSpacing(SIZE["gap"])
            for words, tip in (("Feature request", "Something that pyRIS does not have yet, also a device"),
                               ("Issue", "Something that does not work as it should. The last steps and the end of the log come with it")):
                b = QtWidgets.QRadioButton(words)
                b.setToolTip(tip)
                self.choice.append(b)
                row.addWidget(b)
            row.addStretch(1)
            self.choice[0].setChecked(True)
            self.choice[0].toggled.connect(self._choose)
            lay.addLayout(row)
        lay.addWidget(theme.label("Title"))
        self.title = QtWidgets.QLineEdit()
        self.title.setToolTip("The headline of the issue on GitHub, in a few words")
        self.title.setAccessibleName("Title")
        lay.addWidget(self.title)
        self.what = theme.label("")
        lay.addWidget(self.what)
        self.text = QtWidgets.QPlainTextEdit()
        self.text.setTabChangesFocus(True)
        lay.addWidget(self.text, 3)
        self.log_label = theme.label("End of the log, too long for a link: it is copied when GitHub opens, and you paste it there", wrap=True, whole=True)
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setAccessibleName("End of the log")
        self.log.setTabChangesFocus(True)
        self.log.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
        lay.addWidget(self.log_label)
        lay.addWidget(self.log, 2)
        self.status = theme.Status("busy", "Putting the text together")
        lay.addWidget(self.status)
        row = QtWidgets.QHBoxLayout()
        self.copy_btn = QtWidgets.QPushButton("Copy")
        self.copy_btn.setIcon(theme.own_icon("copy"))
        self.copy_btn.setToolTip("Copy all of it, to send it from another computer")
        self.copy_btn.clicked.connect(self._copy)
        self.close_btn = QtWidgets.QPushButton("Close")
        self.close_btn.setToolTip("Closes this window. Nothing is sent")
        self.close_btn.clicked.connect(self.close)
        self.open_btn = QtWidgets.QPushButton("Open on GitHub")
        self.open_btn.setToolTip("The browser opens with a new issue that has this text. It is sent when you press Create there, with your GitHub account")
        self.open_btn.clicked.connect(self._open)
        set_kind(self.open_btn, "primary")
        for b in (self.copy_btn, self.close_btn, self.open_btn):
            b.setAutoDefault(False)
        row.addWidget(self.copy_btn)
        row.addStretch(1)
        row.addWidget(self.close_btn)
        row.addWidget(self.open_btn)
        lay.addLayout(row)
        self._said = None  # (kind, words) after a press, until the text is changed
        for w in (self.title, self.text, self.log):
            w.textChanged.connect(self._changed)
        from .base_window import BaseWindow
        windows = list(BaseWindow.open_windows)
        names = report.names_in([w.cfg for w in windows], [getattr(w.engine, "session", None) for w in windows])
        roots = {users.folder(w.cfg["_path"]) for w in windows if w.cfg.get("_path")}
        messages, own_words = tuple(messages), wish

        def of(wish: bool, names: set) -> report.Report:
            """Runs in the thread."""
            if own_words:
                return report.of_wish(cfg, names) if wish else report.of_issue(cfg, journal.log_file(), names)
            return make(names) if make else report.of_crash(*crash, names) if crash else report.of_problems(messages, journal.log_file(), names)
        self._of, self._names, self._roots = of, names, roots
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._look)
        self._begin()

    def _begin(self) -> None:
        """Put the text together, or show again what was written before the other choice."""
        self.setWindowTitle(report.WISH_TITLE if self.wish else report.OWN_TITLE)
        what = "Request" if self.wish else "Report"
        self.what.setText(what)
        self.text.setAccessibleName(what)
        self.report, self._made = None, []
        for w in (self.title, self.text, self.log):
            w.clear()
            w.setEnabled(False)
        for w in (self.log_label, self.log):
            w.hide()
        self._said = None
        if kept := self._kept.pop(self.wish, None):
            self._made.append(kept)
        else:
            self.status.set("busy", "Putting the text together")
            threading.Thread(target=self._make, args=(self._made, self._of, self.wish, self._names, self._roots), name="report", daemon=True).start()
        self.timer.start(100)
        self._look()

    def _choose(self, wish: bool) -> None:
        """Between a request and an issue. What was written for the one comes back with it."""
        if self.report is not None:
            self._kept[self.wish] = replace(self.report, title=self.title.text(), text=self.text.toPlainText(), log=self.log.toPlainText())
        self.wish = wish
        self._begin()

    @staticmethod
    def _make(made: list, of, wish: bool, names, roots) -> None:
        try:
            made.append(of(wish, names | report.names_here(roots)))
        except Exception as error:  # not one more error to report
            made.append(error)

    def _look(self) -> None:
        if self.report is None:
            if not self._made:
                self._buttons(False)
                return
            made = self._made[0]
            if isinstance(made, Exception):
                self.timer.stop()
                self.status.set("error", f"The text could not be made: {type(made).__name__}: {made}. Please write the issue by hand at {report.NEW_ISSUE}")
                return
            self.report = made
            self.title.setText(made.title)
            if made.log:
                self.log.setPlainText(made.log)
                self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())
                self.log.show()
                self.log_label.show()
            self.title.setCursorPosition(0)  # a long one is seen from its beginning
            self.text.setPlainText(made.text)
            self.timer.setInterval(500)
            for w in (self.title, self.text, self.log):
                w.setEnabled(True)
            cursor = self.text.textCursor()  # what only the person knows is written first
            at, asked = min(((at, a) for a in (report.WISHED, report.ASKED, report.FAULT, report.NOTHING) if (at := made.text.find(a)) >= 0), default=(-1, ""))
            if at >= 0:
                cursor.setPosition(at)
                cursor.setPosition(at + len(asked), QtGui.QTextCursor.MoveMode.KeepAnchor)
                self.text.setTextCursor(cursor)
            (self.title if made.head else self.text).setFocus()
            if made.head:
                self.title.end(False)
        over = report.too_long(self.title.text(), self.text.toPlainText())
        recording = self._recording()
        self._buttons(not over and not recording and self._has_title())
        if over:
            self.status.set("warning", f"Too long for GitHub's form: please take out about {over:,} characters, for example of the last steps.")
        elif recording:
            self.status.set("warning", "A recording is running. GitHub can be opened when it has ended; the text stays here until then.")
        elif self._said:
            self.status.set(*self._said)
        elif not self._has_title():
            self.status.set("", f"Say in the title what {'you wish for' if self.wish else 'does not work'}, in a few words.")
        else:
            self.status.set("", "Nothing is sent before you press Create on GitHub.")

    def _has_title(self) -> bool:
        return bool(self.title.text().strip().removeprefix(self.report.head).strip())

    @staticmethod
    def _recording() -> bool:
        """On this computer, also one that goes on after a crash of its program."""
        return helpers.recording() or bool(alone.running())

    def done(self, result: int) -> None:
        """Also with Esc, which gives no closeEvent."""
        self.timer.stop()
        super().done(result)

    def _buttons(self, on: bool) -> None:
        self.open_btn.setEnabled(on)
        self.copy_btn.setEnabled(self.report is not None)

    def _changed(self) -> None:
        self._said = None

    def _checked(self) -> bool:
        """What was written meanwhile is looked through as well. False: something was taken out, which the person has to see first."""
        title, text = self.report.cleaned(self.title.text(), self.text.toPlainText())
        log = self.report.cleaned("", self.log.toPlainText())[1]
        if (title, text, log) == (self.title.text(), self.text.toPlainText(), self.log.toPlainText()):
            return True
        if title != self.title.text():
            self.title.setText(title)
        if text != self.text.toPlainText():
            self.text.setPlainText(text)
        if log != self.log.toPlainText():
            self.log.setPlainText(log)
        self._said = "warning", "Something private was taken out of what you wrote (see the words in < >). Please look at the text, then press again."
        self._look()
        return False

    def _copy(self) -> None:
        if self._checked():
            QtWidgets.QApplication.clipboard().setText(f"{self.title.text()}\n\n{report.with_log(self.text.toPlainText(), self.log.toPlainText())}")
            self._said = "ok", f"Copied. Paste it at {report.NEW_ISSUE}"
            self._look()

    def _open(self) -> None:
        if not self._checked() or self._recording():
            return
        with_log = report.LOG_HERE in self.text.toPlainText()
        if with_log:
            QtWidgets.QApplication.clipboard().setText(report.with_log(report.LOG_HERE, self.log.toPlainText()))
        address = QtCore.QUrl.fromEncoded(report.link(self.title.text(), self.text.toPlainText()).encode())
        if QtGui.QDesktopServices.openUrl(address):
            self._said = "ok", "GitHub opens in the browser. Sign in if it asks" + (
                ", put the end of the log in its place with Ctrl+V" if with_log else "") + ", then press Create there: only that sends it."
        else:
            self._said = "error", f"No browser could be opened. Press Copy, and paste the text at {report.NEW_ISSUE}"
        journal.write("INFO", f"A {'request' if self.wish else 'report'} was opened on GitHub" if self._said[0] == "ok" else "No browser could be opened for it")
        self._look()


class RequestButton(QtWidgets.QPushButton):
    """Request a feature or report an issue: for the bar of every window. words: beside the icon, where there is room."""

    def __init__(self, cfg=lambda: None, words: str = ""):
        super().__init__(words)
        self._cfg = cfg
        self.window_ = None  # while it is open
        self.setIcon(theme.own_icon("lightbulb"))
        self.setAccessibleName(words or "Request a feature or report an issue")
        self.setToolTip("Request a feature or a device that pyRIS does not have, or report an issue: goes to GitHub. You see and change the text first")
        self.setAutoDefault(False)
        self.clicked.connect(self._ask)

    def _ask(self) -> None:
        if self.window_ is None:
            self.window_ = ReportWindow(self.window(), wish=True, cfg=self._cfg())
            self.window_.finished.connect(self._closed)
        self.window_.show()
        self.window_.raise_()
        self.window_.activateWindow()

    def _closed(self, _result) -> None:
        self.window_ = None


def offer(what: str, more: str, parent=None, **about) -> None:
    """A question, and the report if the answer is yes. For where there is no window with a problem strip."""
    box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, "pyRIS", what, parent=parent)
    box.setInformativeText(more)
    yes = box.addButton("Report…", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
    no = box.addButton("Not now", QtWidgets.QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(no)
    box.setEscapeButton(no)
    box.exec()
    if box.clickedButton() is yes:
        ReportWindow(parent, **about).exec()


def offer_crash() -> None:
    """At the start: the last pyRIS on this computer did not close. Asked once, before anything of a setup is opened."""
    if not journal.crashes:
        return
    log, trace = journal.crashes[-1]
    journal.crashes.clear()
    offer("pyRIS did not close properly the last time.",
          ("It crashed, and has kept where. " if trace else "It crashed, was ended by force, or the power was cut. ")
          + "You can report it on GitHub, so that it gets corrected. You see the text first.", crash=(log, trace))
