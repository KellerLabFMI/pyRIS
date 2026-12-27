"""Settings, Triggers: whether other computers get what this program records, for triggers there (engine/triggers/link.py)."""

from __future__ import annotations

from PySide6 import QtCore

from .. import theme
from ..settings_page import RESTART
from ..settings_page import _Field as F

def fields() -> list:
    return [F(("traces", "give"), "Give the data of this program to other computers", "bool",
              tip="The newest values, for triggers there (Stimulation, Behaviour events). They can change nothing here. Any computer of the network that asks gets them."),
            F(("traces", "port"), "Port", "int", lo=1024, hi=65533,
              tip="The same on all computers. Each program takes the first free one of this and the next two; the firewall has to let them through.")]


def section() -> tuple:
    """For SettingsPage."""
    return "Triggers", ("traces",), RESTART, fields()


class State(theme.Status):
    """Below these settings: whether a computer takes them, or whether those of the others come. link_state() -> (status kind, words)"""

    def __init__(self, link_state):
        super().__init__()
        self.link_state = link_state
        self._timer = QtCore.QTimer(self, interval=1000)
        self._timer.timeout.connect(self.look)
        self.look()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.look()
        self._timer.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def look(self, *_) -> None:
        self.set(*self.link_state())
