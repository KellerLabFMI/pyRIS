"""The page Sensory stimuli: what the animal sees, hears and feels. Three views: the VR controller (vr/page.py), sound with the modules that a user has made here
(stim_page.py), and the air puff that a trigger gives (auxrec/events_view.py), which is also on the page Training. What acts directly on the brain is on the page Stimulation.

Its name in the code and in the settings is VR, as before it had the sound. Each view belongs to a module of the setup (engine/machines.py): the VR controller to
vr, the sound to stim, because its card follows the same start trigger as the other stimulation, the air puff to training. A view whose module is on another machine is not shown, and the page
is open while one of them is here."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from .. import drivers
from ..engine.stim.own import PREFIX
from . import theme
from .later import Later
from .pages import Views
from .stim_page import StimPage
from .vr.page import VRPlace

VIEWS = ("VR controller", "Sound and own modules", "Air puff")
VR, SOUND, PUFF = range(3)
NO_CARD = "No sound card is entered (Settings, Stimulation)."


def why_locked(elsewhere: dict) -> tuple[dict, str]:
    """elsewhere: page -> why its device is not on this computer (base_window.py). Returns why each view is locked, and why the whole page is."""
    views = {VR: elsewhere.get("VR", ""), SOUND: elsewhere.get("Stim", ""), PUFF: elsewhere.get("Training", "")}
    return views, views[VR] if all(views.values()) else ""


def no_sound(cfg: dict, stim) -> bool:
    """Nothing for the view of the sound: this setup has no sound card, and nobody has made a module there. A program that is only tried out has a simulated card."""
    card = cfg["hardware"].get("sound_out", drivers.NONE)
    none = card == drivers.NONE or card == drivers.SIMULATED and not cfg.get("_simulate") and bool((cfg.get("rig") or {}).get("ready"))
    return none and not any(m.sensory and key.startswith(PREFIX) for key, m in stim.modules.items())


def _puff(engine) -> QtWidgets.QWidget:
    from .auxrec.events_view import EventsView
    return EventsView(engine, only="puff")


class SensoryPage(QtWidgets.QWidget):
    def __init__(self, win, stim: StimPage, recorder=None):
        """win: the window that this is a page of. stim: its page Stimulation. recorder: the window of the auxiliary recorder, if that is a page of win: then
        its boards give the sound and the air puff."""
        super().__init__()
        self.locked = dict(win.view_locks)
        self.vr = VRPlace(win)
        if recorder is None:
            self.sound = StimPage(stim.engine, stim=stim.stim, sensory=True, beside=stim.own)
        else:
            self.locked[SOUND] = self.locked[PUFF] = ""
            stim.has_all_own = True  # else one that was made here for the board of win would be on no page
            self.sound = StimPage(recorder.engine, sensory=True, beside=recorder.stim.own)
        self.sound.parts_made.connect(win.detach.restore)
        engine = win.engine if recorder is None else recorder.engine
        if not self.locked[SOUND] and no_sound(engine.cfg, self.sound.stim):
            self.locked[SOUND] = NO_CARD
        if hasattr(engine, "events"):
            self.puff = Later(lambda: _puff(engine))
            self.puff.built.connect(win.detach.restore)
        else:
            self.puff = QtWidgets.QWidget()
            self.locked[PUFF] = self.locked[PUFF] or "No device for it is entered on this machine."
        win.elsewhere["VR"] = self.locked[VR] if all(self.locked.values()) else ""
        self.tabs, self.stack = theme.Tabs(), Views()
        self.stack.addWidget(QtWidgets.QWidget())  # until the page is looked at: opening a view starts what is in it
        for i, (words, view) in enumerate(zip(VIEWS, (self.vr, self.sound, self.puff))):
            self.tabs.addTab(words)
            self.stack.addWidget(view)
            if self.locked[i]:
                self.tabs.setTabEnabled(i, False)
                self.tabs.setTabToolTip(i, self.locked[i])
                self.tabs.setTabVisible(i, False)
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
        """Called again and again. A panel can be in a window of its own while another page is open."""
        outside = getattr(self, "parts_out", 0) > 0
        self.sound.update_state(outside=outside)
        if getattr(self.puff, "made", False):
            self.puff.page.update_state(outside=outside)
