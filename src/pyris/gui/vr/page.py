"""The view VR controller of an imaging program and of the auxiliary recorder: a list to choose the screen of the mouse (dome, or two flat displays in a V),
and below it what is shown there and the VR controller with the ball. Which setups these are: engine/vr/host.py.

They are the windows of the separate programs (window.py, units_window.py, vrcontrol/), each with its engine in a process of its own, so that neither the images nor
this window can delay a picture or an output. They are opened when the page is looked at for the first time, so the start does not get slower,
and never while something is recorded: making them takes up to some seconds, in which this window does not look after the recording."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine import streams
from ...engine.config import whole_setup
from ...engine.profiles import split
from ...engine.vr import host
from .. import theme
from ..auxrec.page import tabs_of
from ..detach import seen
from ..pages import Views
from ..shutdown_panel import shut_down
from ..startup_panel import start_up

PARTS = ("Display for the animal", "Ball and signals")


def _single(rig, simulate: bool, profile: str, win):
    """The window of a setup that is not one of several."""
    cfg = host.own_settings(rig, simulate, profile)
    if rig.engine == "vr":
        from ...engine.vr.engine import VREngine
        from .window import VRWindow
        return VRWindow(VREngine(cfg), win)
    from ...engine.vrcontrol.process import VRControlProcess
    from ..vrcontrol.window import VRControlWindow
    return VRControlWindow(VRControlProcess(cfg), win)


def _as_page(window) -> None:
    """The window around it has the top bar and the list of pages."""
    window.setWindowFlags(QtCore.Qt.WindowType.Widget)
    for x in (window.resources, window.header, window.page_list):
        x.hide()
    window.body.setContentsMargins(0, 0, 0, SIZE["gap"])
    window.body.insertWidget(window.body.indexOf(window.toolbar), tabs_of(window))


class _Part(Views):
    """What is open of one setup, or why nothing is."""

    def __init__(self):
        super().__init__()
        self.name = ""  # of the setup
        self.windows: list = []  # of its engines
        self.whole = None  # the widget with all of them
        self.waits = False  # for the end of a recording
        self.words = theme.Status()
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(SIZE["padding"], SIZE["padding"], SIZE["padding"], SIZE["padding"])
        lay.addWidget(self.words)
        lay.addStretch(1)
        self.addWidget(w)

    def say(self, text: str) -> None:
        self.words.set("idle", text)
        self.setCurrentIndex(0)

    def show_setup(self, name: str, whole, windows) -> None:
        self.name, self.whole, self.windows = name, whole, windows
        self.addWidget(whole)
        self.setCurrentWidget(whole)

    def end(self) -> None:
        """The engines have ended."""
        if self.whole is not None:
            if hasattr(self.whole, "end_as_page"):
                self.whole.end_as_page()
            self.removeWidget(self.whole)
            self.whole.deleteLater()
        self.name, self.whole, self.windows = "", None, []


class VRPage(QtWidgets.QWidget):
    def __init__(self, win, cfg: dict, here: str):
        """win: the window that this is a page of, with `guests` and _problem(); here: imaging | aux."""
        super().__init__()
        self.win, self.cfg, self.here = win, cfg, here
        self.simulate = bool(cfg.get("_simulate"))
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.known = self._screens()
        self.screen = QtWidgets.QComboBox()
        self.screen.setAccessibleName("Screen of the animal")
        self.screen.setToolTip("What the animal looks at. A change ends what is shown now and opens the other setup.")
        rigs = streams.setups("vr")
        for name, words in self.known.items():
            self.screen.addItem(f"{words} ({rigs[name].setup})", name)
        self.screen.setCurrentIndex(max(0, self.screen.findData(host.usual_screen(cfg, here))))
        self.screen.activated.connect(self._changed)
        row.addWidget(theme.label("Screen of the animal"))
        row.addWidget(self.screen)
        self.tabs = theme.Tabs(*PARTS)
        row.addSpacing(SIZE["padding"])
        row.addWidget(self.tabs)
        row.addStretch(1)
        lay.addLayout(row)
        self.stack = Views()
        self.parts = [_Part() for _ in PARTS]
        for p in self.parts:
            self.stack.addWidget(p)
        lay.addWidget(self.stack, 1)
        self._now = self.screen.currentData()
        self._unit = ""  # the setup whose page this is on, if there are several
        self.tabs.currentChanged.connect(self._part_chosen)
        self.waiting = QtCore.QTimer(self)
        self.waiting.timeout.connect(self._wait)
        self.waiting.start(300)

    def _screens(self) -> dict:
        """name of the setup -> what its screen is, in words."""
        return host.screens()

    # ------------------------------------------------------------------ opening and closing
    def _recording(self) -> bool:
        """In this window, or in one of several setups."""
        wins = [w for x in getattr(self.win, "wins", {}).values() for w in x.windows] or self.win.windows
        return any(w.engine.state == "recording" for w in wins)

    def _wait(self) -> None:
        """What a recording holds up is done after it."""
        busy = self._recording()
        self.screen.setEnabled(not busy)
        if not busy and self.isVisible() and self.stack.currentWidget().waits:
            self._part_chosen(self.tabs.currentIndex())

    def _wanted(self, i: int) -> str:
        return self._now if i == 0 else host.controller_of(self.cfg, self.here, self._now)

    def look(self, unit: str = "") -> None:
        """The page is on the screen. unit: on the page of this one of several setups, whose own tab is opened then."""
        self._unit = unit
        self._part_chosen(self.tabs.currentIndex())

    def _part_chosen(self, i: int) -> None:
        self.stack.setCurrentIndex(i)
        part = self.parts[i]
        if not part.name:
            self._open(part, self._wanted(i))
        if self._unit and self._unit in getattr(part.whole, "wins", {}):
            part.whole.tabs.setCurrentIndex(1 + list(part.whole.wins).index(self._unit))

    def _open(self, part: _Part, name: str) -> None:
        part.waits = self._recording()
        if part.waits:
            part.say("Something is being recorded. This is opened when the recording has ended, so that it cannot disturb it.")
            return
        if why := host.refused(self.cfg, self.here, name):
            part.say(why)
            return
        rig, profile = streams.setups("vr")[name], self.cfg.get("_profile", "")
        try:
            if rig.units:
                from ..units_window import window_class
                whole = window_class(rig.engine)(rig, self.simulate, split(profile)[0] if profile else "")
                whole.as_page()
                windows = list(whole.wins.values())
            else:
                whole = _single(rig, self.simulate, profile, self.win)
                windows = [whole]
        except (ValueError, OSError, RuntimeError) as error:
            part.say(f"{name} could not be opened.")
            self.win._problem(f"VR controller, {name}: {error}")
            return
        self._place(part, name, whole, windows)
        self.win.detach.restore()  # its panels may have been in windows of their own
        self.win.guests.extend(windows)
        start_up(windows, self.window())

    def _place(self, part: _Part, name: str, whole, windows: list) -> None:
        """Onto this page."""
        for w in windows:
            _as_page(w)
        if hasattr(self.win, "guest_states") and len(windows) == 1:
            whole.host_state = theme.StateDot("idle", "")
            self.win.guest_states.addWidget(whole.host_state)
        part.show_setup(name, whole, windows)
        whole.part_scope = name

    def _leave(self, part: _Part) -> None:
        """Its engines have ended."""
        self.win.detach.leave(part.whole)

    def _changed(self, _=0) -> None:
        name = self.screen.currentData()
        if self._recording():  # it has started since the list was opened
            self.screen.setCurrentIndex(self.screen.findData(self._now))
        if self.screen.currentData() == self._now:
            return
        ending = [p for i, p in enumerate(self.parts) if p.name and p.name != (name if i == 0 else host.controller_of(self.cfg, self.here, name))]
        if not all(w.may_close() for p in ending for w in p.windows):
            for p in ending:
                for w in p.windows:
                    w._may_close = False
            self.screen.setCurrentIndex(self.screen.findData(self._now))
            return
        if ending:
            shut_down([w for p in ending for w in p.windows], self)
        for p in ending:
            self._leave(p)
            for w in p.windows:
                self.win.guests.remove(w)
                w.open_windows.discard(w)
                if getattr(w, "host_state", None) is not None:
                    w.host_state.hide()
                    w.host_state.deleteLater()
            p.end()
        self._now = name
        self.cfg["display"]["vr_screen"] = name
        self._part_chosen(self.tabs.currentIndex())

    def end(self) -> None:
        """The program closes and all engines have ended."""
        self.waiting.stop()
        for p in self.parts:
            p.end()


class VRPlace(QtWidgets.QWidget):
    """The place of the page in a window. Nothing is made before it is looked at."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.page: VRPage | None = None
        self.share = None  # several setups in one window have the page together: gives (page, name of the setup)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        QtCore.QTimer.singleShot(0, self, self._look)  # the page comes first, then the devices

    def _look(self) -> None:
        if not self.isVisible():
            return
        unit = ""
        if self.share is not None:
            page, unit = self.share()
        elif self.page is None:
            if whole_setup(Path(self.win.cfg.get("_path") or "")) is not None:
                return  # one of several, but without the others
            page = VRPage(self.win, self.win.cfg, self.win.HERE)
            self.win.closed.connect(page.end)
        else:
            page = self.page
        self.page = page
        if page.parent() is not self:
            self.layout().addWidget(page)
            page.show()
        page.look(unit)

    def let_go(self) -> None:
        """The window ends, and the page is still wanted by the other setups."""
        if self.share is not None and self.page is not None and self.page.parent() is self:
            self.page.setParent(None)


def tell_host(window, kind: str, words: str) -> None:
    """The state in the top bar of the window around it."""
    if getattr(window, "host_state", None) is not None:
        window.host_state.set_status(kind, f"{window.IN_WORDS}: {words[0].lower()}{words[1:]}")


def problem_to_host(window, message) -> None:
    """Also where the user is, if that is another page."""
    if window.host is not None and not seen(window):
        window.host._problem(f"VR controller: {message}")
