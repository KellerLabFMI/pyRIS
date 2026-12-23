"""What is seen when the program closes: the checklist of every engine (engine/shutdown.py), step by step.

The engines work in threads of their own, those of several setups at the same time, so the panel stays alive while files
are written. If everything is green it closes by itself after 2 s; if a step failed it stays until somebody closes it, and
so does the program.
"""

from __future__ import annotations

import math
import threading

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, Panel, StatusDot

from ..engine.shutdown import DONE, FAILED, RUNNING, UNUSED, WAITING
from . import theme

SHOWN = {WAITING: ("idle", "Waiting"), RUNNING: ("active", "Running"), DONE: ("ok", "Done"), FAILED: ("error", "Failed"),
         UNUSED: ("idle", "Not used")}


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
                dot, words = StatusDot(*SHOWN[WAITING]), theme.label("", "", wrap=True)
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


class ShutdownPanel(QtWidgets.QWidget):
    CLOSES_AFTER_MS = 2000

    finished = QtCore.Signal()  # every step has been done
    open_panels: set = set()  # keeps them alive after their main window has gone

    def __init__(self, checklists, threads, near: QtWidgets.QWidget | None = None):
        super().__init__()
        self.open_panels.add(self)
        self.setWindowTitle("pyRIS: shutting down")
        self.threads, self.done = threads, False
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*[SIZE["padding"]] * 4)
        lay.setSpacing(SIZE["padding"])
        self.head = theme.Status("active", "Shutting down. Leave the hardware switched on until this is finished.")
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
        self.button.setEnabled(False)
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
            self.head.set("error", f"{failed} step{'s' * (failed > 1)} failed. Check what is marked red before you leave the setup, "
                                   "then close this window.")
        else:
            self.head.set("ok", "Everything is shut down. This window closes by itself.")
            QtCore.QTimer.singleShot(self.CLOSES_AFTER_MS, self, self.close)
        self.button.setEnabled(True)
        self._fit()
        self.finished.emit()

    def _fit(self) -> None:
        """Long reasons wrap: the window grows with them, so that nothing is cut off."""
        for rows in self.lists:
            for _dot, words, _shown in rows.rows:
                words.setMinimumHeight(max(0, words.heightForWidth(words.width())))  # -1: no text yet
        needed = self.minimumSizeHint().height()
        if needed > self.height():
            self.resize(self.width(), needed)

    def closeEvent(self, ev) -> None:
        if not self.done:
            ev.ignore()
            return
        ev.accept()
        self.open_panels.discard(self)
        self.deleteLater()


def _work(engine, checklist) -> None:
    try:
        engine.shutdown(checklist)
    except Exception as error:  # an error in the program; the steps themselves never raise
        checklist.add_failure("Program", f"{type(error).__name__}: {error}. Check that everything is off, and report this.")


def shut_down(windows, main: QtWidgets.QWidget | None = None) -> ShutdownPanel:
    """End the engines of these windows and show it. Returns when all steps are done; the panel closes later. main: the
    window that they are pages of."""
    main = main or windows[0]
    checklists = [w.begin_end() for w in windows]
    threads = [threading.Thread(target=_work, args=(w.engine, c), name="shutdown", daemon=True) for w, c in zip(windows, checklists)]
    for t in threads:
        t.start()
    panel = ShutdownPanel(checklists, threads, main)
    panel.show()
    if main.isWindow():
        main.hide()
    loop = QtCore.QEventLoop()
    panel.finished.connect(loop.quit)
    loop.exec()
    for t in threads:  # the program was told to quit meanwhile
        t.join()
    for w in windows:
        w.ended = True
    return panel
