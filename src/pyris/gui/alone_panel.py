"""The small window of a recording that goes on although pyRIS itself has gone (engine/alone.py): until when, and a button that stops it.

    python -m pyris.gui.alone_panel <process number of the program>

A pyRIS that is started meanwhile shows the same window and opens when the recording has ended.
"""

from __future__ import annotations

import sys
import time

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ..engine import alone
from . import theme


class AlonePanel(QtWidgets.QDialog):
    SEEN_S = 5.0  # the processes notice one after the other that the program has gone

    def __init__(self, program: int | None = None, waits: bool = False):
        """program: only its recording, otherwise all. waits: pyRIS was started and opens afterwards."""
        super().__init__()
        self.program, self.waits, self.stopped, self._programs, self._begun = program, waits, False, set(), time.monotonic()
        self.setWindowTitle("pyRIS: a recording goes on")
        self.setWindowFlag(QtCore.Qt.WindowType.WindowStaysOnTopHint)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*[SIZE["padding"]] * 4)
        lay.setSpacing(SIZE["padding"])
        self.head = theme.Status("busy", "")
        lay.addWidget(self.head)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        self.stop_button = QtWidgets.QPushButton("Stop the recording")
        self.stop_button.setToolTip("The files are closed as after Stop. What is recorded until now is kept.")
        self.stop_button.clicked.connect(self._stop)
        self.close_button = QtWidgets.QPushButton("Open pyRIS now" if waits else "Close")
        if waits:
            self.close_button.setToolTip("The recording goes on. Its camera and board cannot be used before it has ended.")
        self.close_button.clicked.connect(self.accept)
        row.addWidget(self.stop_button)
        row.addWidget(self.close_button)
        lay.addLayout(row)
        self.setMinimumWidth(460)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._look)
        self.timer.start(500)
        self._look()

    def _look(self) -> None:
        now = alone.running(self.program)
        self._programs |= set(now)
        if now:
            ends = [p["ends"] for ps in now.values() for p in ps if p.get("ends")]
            until = f" until about {time.strftime('%H:%M', time.localtime(max(ends) + 59))}" if ends else ""
            self.head.set("busy", "The files are being closed." if self.stopped else
                          f"pyRIS ended unexpectedly. Its recording goes on{until}, with the lights and lasers that belong to it.")
        elif self._programs or time.monotonic() - self._begun > self.SEEN_S:
            self.timer.stop()
            for program in self._programs:
                alone.tidy(program)
            self.stop_button.setEnabled(False)
            self.head.set("ok", "The recording has ended and its files are closed. Start pyRIS again to go on.")
            if self.waits:
                self.accept()

    def _stop(self) -> None:
        for program in self._programs:
            alone.stop(program)
        self.stopped = True
        self.stop_button.setEnabled(False)
        self._look()


def wait_for_recordings() -> None:
    """At the start of pyRIS: devices that still record cannot be opened."""
    if alone.running():
        AlonePanel(waits=True).exec()


def main(program: int) -> int:
    from labstyle import apply_style

    from ..engine.compression import _set_low_priority
    _set_low_priority()
    app = QtWidgets.QApplication(sys.argv[:1])
    theme.set_program_icon(app)
    theme.use(theme.default())
    apply_style(app)
    panel = AlonePanel(program)
    panel.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1])))
