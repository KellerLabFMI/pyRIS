"""The page Sensory stimuli: what the animal sees and hears. Two views: the VR controller (vr/page.py), and sound with the modules that a user has made here
(stim_page.py). What acts directly on the brain is on the page Stimulation.

Its name in the code and in the settings is VR, as before it had the sound. Each view belongs to a module of the setup (engine/machines.py): the VR controller to
vr, the sound to stim, because its card follows the same start trigger as the other stimulation. A view whose module is on another machine is locked, and the page
is open while one of them is here."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from .stim_page import StimPage
from .vr.page import VRPlace

VIEWS = ("VR controller", "Sound and own modules")
VR, SOUND = range(2)


def why_locked(elsewhere: dict) -> tuple[dict, str]:
    """elsewhere: page -> why its device is not on this computer (base_window.py). Returns why each view is locked, and why the whole page is."""
    views = {VR: elsewhere.get("VR", ""), SOUND: elsewhere.get("Stim", "")}
    return views, views[VR] if all(views.values()) else ""


class SensoryPage(QtWidgets.QWidget):
    def __init__(self, win, stim: StimPage, recorder=None):
        """win: the window that this is a page of. stim: its page Stimulation. recorder: the window of the auxiliary recorder, if that is a page of win: then
        its boards give the sound."""
        super().__init__()
        self.locked = dict(win.view_locks)
        self.vr = VRPlace(win)
        if recorder is None:
            self.sound = StimPage(stim.engine, stim=stim.stim, sensory=True, beside=stim.own)
        else:
            self.locked[SOUND] = ""
            stim.has_all_own = True  # else one that was made here for the board of win would be on no page
            self.sound = StimPage(recorder.engine, sensory=True, beside=recorder.stim.own)
        self.sound.parts_made.connect(win.detach.restore)
        self.tabs, self.stack = QtWidgets.QTabBar(), QtWidgets.QStackedWidget()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.stack.addWidget(QtWidgets.QWidget())  # until the page is looked at: opening a view starts what is in it
        for i, (words, view) in enumerate(zip(VIEWS, (self.vr, self.sound))):
            self.tabs.addTab(words)
            self.stack.addWidget(view)
            if self.locked[i]:
                self.tabs.setTabEnabled(i, False)
                self.tabs.setTabToolTip(i, self.locked[i])
        self.tabs.setCurrentIndex(next((i for i in range(len(VIEWS)) if not self.locked[i]), 0))
        self.tabs.currentChanged.connect(self._show)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(self.tabs, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.stack, 1)

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        if self.stack.currentIndex() == 0:
            self._show(self.tabs.currentIndex())

    def _show(self, i: int) -> None:
        if self.isVisible():
            self.stack.setCurrentIndex(1 + i)

    def show_view(self, i: int) -> None:
        self.tabs.setCurrentIndex(i)

    def make(self) -> None:
        """Before the page goes into a window of its own (detach.py)."""
        self.stack.setCurrentIndex(1 + self.tabs.currentIndex())

    def update_state(self) -> None:
        """Called again and again. A panel of the sound can be in a window of its own while another page is open."""
        self.sound.update_state(outside=getattr(self, "parts_out", 0) > 0)
