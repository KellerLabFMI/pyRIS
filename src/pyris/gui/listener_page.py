"""The page Recordings of a program that records along: its recordings."""

from __future__ import annotations

from PySide6 import QtWidgets

from .recording_list import RecordingsPanel


class ListenerRecordings(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        done = RecordingsPanel(("name", "started", "duration", "status"), "Made since the program started, newest first", kind="Recordings of this program")
        self.table = done.table
        lay.addWidget(done)
