"""The window that shows a checklist of the engines (engine/shutdown.py) step by step: at the start (startup_panel.py) and at
the end of the program (shutdown_panel.py).

The engines work in threads of their own, those of several setups at the same time. If everything is green the panel closes
by itself after 2 s; if a step failed it stays until somebody closes it.
"""

from __future__ import annotations

import math

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, Panel

from ..engine.shutdown import DONE, FAILED, RUNNING, UNTESTED, UNUSED, WAITING
from . import theme

SHOWN = {WAITING: ("idle", "Waiting"), RUNNING: ("busy", "Running"), DONE: ("ok", "Done"), FAILED: ("error", "Failed"),
         UNUSED: ("idle", "Not used"), UNTESTED: ("warning", "Untested")}


class _List(QtWidgets.QWidget):
    """The rows of one checklist: state, step, what came out."""

    def __init__(self, checklist):
        super().__init__()
        self.checklist, self.rows = checklist, []
        self.grid = QtWidgets.QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(2 * SIZE["gap"])
        self.grid.setVerticalSpacing(SIZE["gap"])
        self.grid.setColumnMinimumWidth(0, 84)
        self.grid.setColumnMinimumWidth(1, 190)
        self.grid.setColumnStretch(2, 1)
        self.update_rows()

    def update_rows(self) -> None:
        top = QtCore.Qt.AlignmentFlag.AlignTop
        for i, item in enumerate(self.checklist.items):
            state, text = item.state, item.text
            if i == len(self.rows):
                dot, words = theme.StateDot(*SHOWN[WAITING]), theme.label("", "", wrap=True, whole=True)
                words.setMinimumWidth(300)
                words.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
                for column, w in enumerate((dot, QtWidgets.QLabel(item.name), words)):
                    self.grid.addWidget(w, i, column, top)
                self.rows.append([dot, words, None])
            dot, words, shown = self.rows[i]
            if shown != (state, text):
                self.rows[i][2] = (state, text)
                dot.set_status(*SHOWN[state])
                words.setText(text)


class ChecklistPanel(QtWidgets.QWidget):
    CLOSES_AFTER_MS = 2000
    TITLE = WORKING = ALL_GREEN = LOOK = ""  # window title; what the head says meanwhile, at the end, and after "2 steps failed."

    finished = QtCore.Signal()  # every step has been done
    open_panels: set = set()  # keeps them alive after their main window has gone

    def __init__(self, checklists, threads, near: QtWidgets.QWidget | None = None, parent: QtWidgets.QWidget | None = None):
        super().__init__(parent, QtCore.Qt.WindowType.Window)
        self.open_panels.add(self)
        self.setWindowTitle(self.TITLE)
        self.threads, self.done = threads, False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*[SIZE["padding"]] * 4)
        lay.setSpacing(SIZE["padding"])
        self.head = theme.Status("busy", self.WORKING)
        lay.addWidget(self.head)
        self.lists, grid = [_List(c) for c in checklists], QtWidgets.QGridLayout()
        grid.setSpacing(SIZE["gap"])
        columns = math.ceil(math.sqrt(len(checklists)))
        for i, (c, rows) in enumerate(zip(checklists, self.lists)):
            box = Panel(c.title or "Checklist")
            box.body.addWidget(rows)
            box.body.addStretch(1)
            grid.addWidget(box, i // columns, i % columns)
        lay.addLayout(grid, 1)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        self.button = QtWidgets.QPushButton("Close")
        self.button.setToolTip("Closes this list. It can be opened again on the page Devices")
        self.button.clicked.connect(self.close)
        row.addWidget(self.button)
        lay.addLayout(row)
        self.resize(720 * columns, self.sizeHint().height())
        if near is not None:
            at = self.frameGeometry()
            at.moveCenter(near.frameGeometry().center())
            self.move(at.topLeft())
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._look)
        self.timer.start(50)

    def _look(self) -> None:
        over = not any(t.is_alive() for t in self.threads)  # asked first: then the rows are the last word
        for rows in self.lists:
            rows.update_rows()
        self._fit()
        if not over:
            return
        self.timer.stop()
        self.done = True
        failed = sum(len(rows.checklist.failed) for rows in self.lists)
        if failed:
            self.head.set("error", f"{failed} step{'s' * (failed > 1)} failed. {self.LOOK}")
        else:
            self.head.set("ok", f"{self.ALL_GREEN} This window closes by itself.")
            QtCore.QTimer.singleShot(self.CLOSES_AFTER_MS, self, self.close)
        self.end_of_steps(failed)
        self._fit()
        self.finished.emit()

    def end_of_steps(self, failed: int) -> None:
        """What else a panel does when the last step is done."""

    def _fit(self) -> None:
        """Long reasons wrap: the window grows with them, so that nothing is cut off."""
        for rows in self.lists:
            for _dot, words, _shown in rows.rows:
                words.setMinimumHeight(max(0, words.heightForWidth(words.width())))  # -1: no text yet
        needed = self.minimumSizeHint().height()
        if needed > self.height():
            self.resize(self.width(), needed)

    def closeEvent(self, ev) -> None:
        ev.accept()
        self.timer.stop()
        self.open_panels.discard(self)
        self.deleteLater()
