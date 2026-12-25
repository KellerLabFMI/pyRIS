"""The page Recordings of a program that records along: its recordings, and the backup of all computers of the setup."""

from __future__ import annotations

from PySide6 import QtWidgets

from .backup_panel import BackupPanel
from .borders import UP, Borders
from .recording_list import RecordingsPanel


class ListenerRecordings(QtWidgets.QWidget):
    def __init__(self, all_settings):
        """all_settings: BaseWindow.all_settings"""
        super().__init__()
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        rows = Borders(UP, "rows")
        lay.addWidget(rows)
        done = RecordingsPanel(("name", "started", "duration", "status"), "Made since the program started, newest first", kind="Recordings of this program")
        self.table = done.table
        rows.add(done, share=1)
        self.backup = BackupPanel(all_settings)
        rows.add(self.backup, share=1)
