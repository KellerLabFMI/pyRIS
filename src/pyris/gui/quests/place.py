"""What the windows have of the page Quests before somebody opens it: its place, and the list of recordings from which its images are taken. The page
itself, and all that it needs, is loaded when it is opened for the first time: a window opens as fast as without it. Not during a recording: loading it
takes a moment, in which the window would not look after its devices."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ... import drivers
from ...engine import helpers, profiles
from ...engine.config import rig_name
from .. import theme


class QuestsPlace(QtWidgets.QWidget):
    AGAIN_MS = 500  # until it is asked again whether the recording has ended

    def __init__(self, win):
        super().__init__()
        self.win, self.page, self.why = win, None, None
        self._again = QtCore.QTimer(self, interval=self.AGAIN_MS, singleShot=True)
        self._again.timeout.connect(self._look)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        QtCore.QTimer.singleShot(0, self, self._look)  # the page comes first, then what is in it

    def _look(self) -> None:
        if self.page is not None or not self.isVisible():
            return
        if helpers.recording():
            if self.why is None:
                self.why = theme.Panel("Quests")
                self.why.detachable = False
                self.why.body.addWidget(theme.Status("idle", "This computer records: Quests opens when it has ended."))
                self.layout().addWidget(self.why, 0, QtCore.Qt.AlignmentFlag.AlignCenter)
            self._again.start()
            return
        if self.why is not None:
            self.why.deleteLater()
            self.why = None
        from .page import QuestsPage
        self.page = QuestsPage(profiles.split(self.win.cfg.get("_profile") or "")[0], say=self.win.engine._msg)
        self.page.desk.scales = self.win.cfg.get("stack3d")
        self.layout().addWidget(self.page)
        self.win.closed.connect(self.page.end)


class Finished:
    """The recordings of a window come into the list that all setups share, once their files are closed. A thread writes it, and only while nothing is
    recorded. Images of simulated devices do not."""

    def __init__(self, engine, view: str = ""):
        """view: name of what the camera of this setup sees, see engine/behaviour/training.set_name. Empty: that of the setup."""
        self.engine, self.view, self._told, self._entries = engine, view, 0, None

    def look(self) -> None:
        """With every picture of the window: mostly nothing is new."""
        recordings = self.engine.recordings
        if len(recordings) == self._told:
            return
        new, self._told = recordings[self._told:], len(recordings)
        if any(drivers.is_simulated(self.engine.cfg, k) for k in ("camera", "digitizer") if k in self.engine.cfg["hardware"]):
            return
        if self._entries is None:
            from ...engine.quests.sources import Entries
            self._entries = Entries()
        for r in new:
            self._entries.add(self.view or rig_name(self.engine.cfg), r["folder"], r["base"], str(r.get("mouse") or ""))
