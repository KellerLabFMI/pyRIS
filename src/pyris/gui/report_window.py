"""The window with the report of an error or a crash (engine/report.py): the person reads it, changes it, and opens it as a new issue on GitHub.

It blocks nothing, so that a recording can be watched and stopped beside it. The text is put together in a thread. No browser is started while something
is recorded on this computer: it takes much of the processor and the disk.
"""

from __future__ import annotations

import threading

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, icon, set_kind

from ..engine import alone, helpers, journal, report, users
from . import theme


class ReportWindow(QtWidgets.QDialog):
    def __init__(self, parent=None, messages=(), crash=None):
        """messages: what the problem strip shows. crash: (log file, file with where it was) of a pyRIS that did not close."""
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(report.OWN_TITLE)
        self.resize(820, 720)
        self.report: report.Report | None = None
        self._made: list = []  # by the thread
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*4 * (SIZE["padding"],))
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.label("Everybody can read the issues of pyRIS. Folders, computers, people, mice, recordings and serial numbers were taken out: "
                                  "please look whether anything private is left.", wrap=True, whole=True))
        lay.addWidget(theme.label("Title"))
        self.title = QtWidgets.QLineEdit()
        self.title.setAccessibleName("Title")
        lay.addWidget(self.title)
        lay.addWidget(theme.label("Report"))
        self.text = QtWidgets.QPlainTextEdit()
        self.text.setAccessibleName("Report")
        self.text.setTabChangesFocus(True)
        lay.addWidget(self.text, 1)
        self.status = theme.Status("busy", "Putting the report together")
        lay.addWidget(self.status)
        row = QtWidgets.QHBoxLayout()
        self.copy_btn = QtWidgets.QPushButton("Copy")
        self.copy_btn.setIcon(theme.own_icon("copy"))
        self.copy_btn.setToolTip("Copy title and report, to send them from another computer")
        self.copy_btn.clicked.connect(self._copy)
        self.close_btn = QtWidgets.QPushButton("Close")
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
        for w in (self.title, self.text):
            w.setEnabled(False)
            w.textChanged.connect(self._changed)
        from .base_window import BaseWindow
        windows = list(BaseWindow.open_windows)
        names = report.names_in([w.cfg for w in windows], [getattr(w.engine, "session", None) for w in windows])
        roots = {users.folder(w.cfg["_path"]) for w in windows if w.cfg.get("_path")}
        threading.Thread(target=self._make, args=(self._made, tuple(messages), crash, names, roots), name="report", daemon=True).start()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._look)
        self.timer.start(100)
        self._look()

    @staticmethod
    def _make(made: list, messages, crash, names, roots) -> None:
        try:
            names = names | report.names_here(roots)
            made.append(report.of_crash(*crash, names) if crash else report.of_problems(messages, journal.log_file(), names))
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
                self.status.set("error", f"The report could not be made: {type(made).__name__}: {made}. Please write the issue by hand at {report.NEW_ISSUE}")
                return
            self.report = made
            self.title.setText(made.title)
            self.title.setCursorPosition(0)  # a long one is seen from its beginning
            self.text.setPlainText(made.text)
            self.timer.setInterval(500)
            for w in (self.title, self.text):
                w.setEnabled(True)
            cursor = self.text.textCursor()  # what only the person knows is written first
            at = made.text.find(report.ASKED)
            if at >= 0:
                cursor.setPosition(at)
                cursor.setPosition(at + len(report.ASKED), QtGui.QTextCursor.MoveMode.KeepAnchor)
                self.text.setTextCursor(cursor)
            self.text.setFocus()
        over = report.too_long(self.title.text(), self.text.toPlainText())
        recording = self._recording()
        self._buttons(not over and not recording and bool(self.title.text().strip()))
        if over:
            self.status.set("warning", f"Too long for GitHub's form: please take out about {over:,} characters, for example of the last steps.")
        elif recording:
            self.status.set("warning", "A recording is running. GitHub can be opened when it has ended; the report stays here until then.")
        elif self._said:
            self.status.set(*self._said)
        else:
            self.status.set("", "Nothing is sent before you press Create on GitHub.")

    @staticmethod
    def _recording() -> bool:
        """On this computer, also one that goes on after a crash of its program."""
        return helpers.recording() or bool(alone.running())

    def _buttons(self, on: bool) -> None:
        self.open_btn.setEnabled(on)
        self.copy_btn.setEnabled(self.report is not None)

    def _changed(self) -> None:
        self._said = None

    def _checked(self) -> bool:
        """What was written meanwhile is looked through as well. False: something was taken out, which the person has to see first."""
        title, text = self.report.cleaned(self.title.text(), self.text.toPlainText())
        if (title, text) == (self.title.text(), self.text.toPlainText()):
            return True
        if title != self.title.text():
            self.title.setText(title)
        if text != self.text.toPlainText():
            self.text.setPlainText(text)
        self._said = "warning", "Something private was taken out of what you wrote (see the words in < >). Please look at the text, then press again."
        self._look()
        return False

    def _copy(self) -> None:
        if self._checked():
            QtWidgets.QApplication.clipboard().setText(f"{self.title.text()}\n\n{self.text.toPlainText()}")
            self._said = "ok", f"Copied. Paste it at {report.NEW_ISSUE}"
            self._look()

    def _open(self) -> None:
        if not self._checked() or self._recording():
            return
        address = QtCore.QUrl.fromEncoded(report.link(self.title.text(), self.text.toPlainText()).encode())
        if QtGui.QDesktopServices.openUrl(address):
            self._said = "ok", "GitHub opens in the browser. Sign in if it asks, then press Create there: only that sends the report."
        else:
            self._said = "error", f"No browser could be opened. Press Copy, and paste the text at {report.NEW_ISSUE}"
        journal.write("INFO", "A report was opened on GitHub" if self._said[0] == "ok" else "No browser could be opened for a report")
        self._look()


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
