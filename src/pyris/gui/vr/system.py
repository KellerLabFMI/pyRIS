"""The page VR of the auxiliary recorder: all that is feedback to the animal. The virtual reality with its screen, the ball with the VR controller, air puffs,
rewards and, where there is a sound card, sounds. Viewer: start, stop, perturbations on or off, a puff or a reward by hand, what the animal sees and the signals.
Settings: everything else, in one list.

The two programs behind it are the same as on the page of an imaging program (page.py): the windows VRWindow and VRControlWindow, each with its engine in a
process of its own. Here they are never seen as windows; their panels stand in the two views of this page."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, set_kind

from ...engine import streams
from ...engine.events.settings import LAB
from ...engine.vr import host
from ...engine.vr.settings import CALIBRATION
from ...engine.vrcontrol.signals import INPUT
from .. import theme
from ..borders import SIDE, UP, Borders
from ..sensory_page import NO_CARD, PUFF, SOUND, VR, no_sound
from ..stim_page import StimPage
from ..system import WIDTH, System, SystemSettings
from .page import VRPage

SCREEN, BALL = range(2)  # the parts of VRPage
WATER = tuple(k for k in LAB if k != "puff")
EVENTS = {"puff": LAB["puff"], "water_a": "Reward A", "water_b": "Reward B"}  # what the events of the lab are called here
OF_SCREEN, OF_BALL = ("Stimulus", "Screen"), ("Ball", "Perturbations", "Flow gain", "Playback")
WIRING = ("Wiring of the screen", "Wiring of the ball")


class Slot(QtWidgets.QWidget):
    """The place of panels that come and go with the setup of the screen."""

    def __init__(self):
        super().__init__()
        self.column = QtWidgets.QVBoxLayout(self)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(SIZE["gap"])
        self.inside: list = []

    def put(self, *widgets, wide: bool = False) -> None:
        for w in widgets:
            if not wide:
                w.setMaximumWidth(WIDTH)
            self.column.addWidget(w, int(wide))
            w.show()
            self.inside.append(w)
        if not wide:
            self.column.addStretch(1)

    def clear(self) -> None:
        while self.column.count():
            self.column.takeAt(0)
        for w in self.inside:
            w.hide()
            w.deleteLater()
        self.inside = []


class _Engines(VRPage):
    """Opens and closes the two programs; the page itself is not shown. Here both are opened together."""

    def __init__(self, win, system: "VRSystem"):
        self.system = system
        super().__init__(win, win.cfg, win.HERE)
        self.wanted = [i for i, engine in enumerate(("vr", "vrcontrol")) if host.has(win.cfg, win.HERE, engine)]

    def _screens(self) -> dict:
        """One window for each: several setups together have a page of their own (units_window.py)."""
        rigs = streams.setups("vr")
        return {name: words for name, words in host.screens().items() if not rigs[name].units}

    def _wait(self) -> None:
        busy = self._recording()
        self.screen.setEnabled(not busy)
        if not busy and self.system.isVisible() and any(p.waits for p in self.parts):
            self.look()

    def _part_chosen(self, i: int) -> None:
        """Whichever it is: both."""
        for k in self.wanted:
            if not self.parts[k].name:
                self._open(self.parts[k], self._wanted(k))
        self.system.show_parts()

    def _place(self, part, name, whole, windows) -> None:
        whole.bare = True
        whole.setWindowFlags(QtCore.Qt.WindowType.Widget)
        part.show_setup(name, whole, windows)
        self.system.take(self.parts.index(part), whole)

    def _leave(self, part) -> None:
        self.system.give_back(self.parts.index(part))


class EventPanel(theme.Panel):
    """Air puff or reward by hand: engine/events/. What it is, and what starts it by itself, stands in the settings."""

    def __init__(self, events, key: str, title: str, button: str):
        super().__init__(title)
        self.events, self.key, self._refused = events, key, ""
        self.give_btn = QtWidgets.QPushButton(button)
        self.give_btn.setToolTip("Now, by hand. In a recording it is written like the others")
        self.give_btn.clicked.connect(self._give)
        self.given = theme.label("0", "numbers")
        self.words = theme.Status()
        self.body.addWidget(self.give_btn)
        self.body.addLayout(theme.side_by_side((theme.label("Given"), 1), (self.given, 0)))
        self.body.addWidget(self.words)

    def _give(self) -> None:
        try:
            self.events.give(self.key)
            self._refused = ""
        except Exception as error:
            self._refused = str(error)
        self.update_state()

    def update_state(self) -> None:
        e, key = self.events, self.key
        ms, armed = float(e.settings(key)["ms"]), key in e.armed
        unset = "Its line is not set yet: Settings of this page." if not str(e.wired(key)["line"]).strip() else "Enter how long it is open: Settings of this page." if not ms > 0 else ""
        self.give_btn.setEnabled(not unset and (armed or not e.busy()))
        self.given.setText(str(e.counts.get(key, 0)))
        if self._refused:
            self.words.set("error", self._refused)
        elif unset:
            self.words.set("warning", unset)
        elif armed:
            self.words.set("active" if e.busy() else "ok", f"{ms:g} ms each, given by its trigger too")
        else:
            self.words.setText(f"{ms:g} ms each" + (". Arm it in the settings to give it in a recording" if e.busy() else ""))


class VRSystem(System):
    def __init__(self, win, stim: StimPage):
        """win: the window of the auxiliary recorder. stim: its page Stimulation."""
        self.win, self.engine = win, win.engine
        self.locked = dict(win.view_locks)
        self.sound = StimPage(stim.engine, stim=stim.stim, sensory=True, beside=stim.own)
        self.sound.parts_made.connect(win.detach.restore)
        if not self.locked[SOUND] and no_sound(win.cfg, self.sound.stim):
            self.locked[SOUND] = NO_CARD
        win.elsewhere["VR"] = self.locked[VR] if all(self.locked.values()) else ""
        self.page: _Engines | None = None  # made when the page is looked at for the first time: opening the programs takes some seconds
        self.display = self.ball = None  # their windows
        super().__init__(self._build_viewer(), self._build_settings())
        self.holder = QtWidgets.QWidget(self)
        self.holder.hide()

    @property
    def vr(self):
        return self

    # ------------------------------------------------------------------ the viewer
    def _build_viewer(self) -> QtWidgets.QWidget:
        page = Borders(SIDE, "columns")
        side = QtWidgets.QWidget()
        left = QtWidgets.QVBoxLayout(side)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(SIZE["gap"])
        self.main_panel = theme.Panel("Virtual reality")
        self.states = [theme.Status(), theme.Status()]
        for s in self.states:
            self.main_panel.body.addWidget(s)
        self.feedback_btn, self.playback_btn, self.stop_btn = (QtWidgets.QPushButton(t) for t in ("Feedback", "Playback", "Stop, grey screen"))
        set_kind(self.feedback_btn, "primary")
        self.feedback_btn.setIcon(icon("arrow-clockwise", "on_accent"))
        self.playback_btn.setIcon(icon("play"))
        self.stop_btn.setIcon(icon("stop"))
        self.feedback_btn.setToolTip("Shows the chosen stimulus, and what the animal runs moves it")
        self.playback_btn.setToolTip("Shows the visual flow of an earlier recording again (chosen under Settings). It starts with the trigger of the next recording; feedback follows")
        self.stop_btn.setToolTip("Grey screen, and all outputs to 0 V")
        self.feedback_btn.clicked.connect(self._feedback)
        self.playback_btn.clicked.connect(self._playback)
        self.stop_btn.clicked.connect(self._stop)
        self.main_panel.body.addLayout(theme.side_by_side(self.feedback_btn, self.playback_btn))
        self.main_panel.body.addWidget(self.stop_btn)
        self.numbers = theme.label("", wrap=True)
        self.main_panel.body.addWidget(self.numbers)
        left.addWidget(self.main_panel)

        self.perturbations = theme.Panel("Perturbations")
        self.on_slot = Slot()  # the button of the VR controller
        self.given, self.how = theme.label("0", "numbers"), theme.label("", wrap=True)
        self.perturbations.body.addWidget(self.on_slot)
        self.perturbations.body.addLayout(theme.side_by_side((theme.label("Given"), 1), (self.given, 0)))
        self.perturbations.body.addWidget(self.how)
        self.perturbations.hide()
        left.addWidget(self.perturbations)

        self.by_hand = {"puff": EventPanel(self.engine.events, "puff", "Air puff", "Give one puff")}
        for key in WATER:
            self.by_hand[key] = EventPanel(self.engine.events, key, EVENTS[key], "Give one reward")
        for panel in self.by_hand.values():
            left.addWidget(panel)
        left.addStretch(1)
        page.add(side, 330)

        rows = Borders(UP, "rows")
        self.seen_slot, self.signals_panel, self.signals_slot = Slot(), theme.Panel("Ball and signals"), Slot()
        self.signals_panel.body.addWidget(self.signals_slot, 1)
        self.speed = theme.Status()
        self.signals_panel.body.insertWidget(0, self.speed)
        rows.add(self.seen_slot, share=3)
        rows.add(self.signals_panel, share=2)
        self.seen_slot.hide()
        self.signals_panel.hide()
        page.add(rows, share=1)
        self._show_events()
        return page

    def _show_events(self) -> None:
        """A reward only where a valve is entered."""
        for key, panel in self.by_hand.items():
            wired = bool(str(self.engine.events.wired(key)["line"]).strip())
            on = not self.locked[PUFF] and (key == "puff" or wired)
            if panel.isHidden() == on:
                panel.setVisible(on)

    # ------------------------------------------------------------------ the settings
    def _build_settings(self) -> SystemSettings:
        s = SystemSettings("VR")
        self.slots = {}

        def slot(name, wide=False):
            self.slots[name] = Slot()
            s.add(name, self.slots[name], wide=True)
        for name in (*OF_SCREEN, *OF_BALL):
            slot(name)
        self.event_views = {}
        for key in LAB:
            s.add(EVENTS[key], self._event(key), wide=True)
        s.add("Sound", self.sound, wide=True)
        slot("Devices")
        for name in WIRING:
            slot(name)
        for name in self.slots:
            s.hide_section(name, True)
        for key in LAB:
            s.hide_section(EVENTS[key], bool(self.locked[PUFF]))
        s.hide_section("Sound", bool(self.locked[SOUND]))
        self.settings_list = s
        return s

    def _event(self, key: str) -> QtWidgets.QWidget:
        from ..auxrec.events_view import EventsView
        from ..later import Later
        view = self.event_views[key] = Later(lambda: EventsView(self.engine, only=key))
        view.built.connect(self.win.detach.restore)
        return view

    # ------------------------------------------------------------------ the two programs
    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        QtCore.QTimer.singleShot(0, self, self._look)  # the page comes first, then the devices

    def _look(self) -> None:
        if not self.isVisible() or self.locked[VR]:
            return
        if self.page is None:
            self.page = _Engines(self.win, self)
            self.page.setParent(self.holder)
            self.win.closed.connect(self.page.end)
        self.page.look()

    def take(self, which: int, window) -> None:
        """The panels of a program that was opened."""
        if which == SCREEN:
            self.display = d = window
            self.seen_slot.put(d.seen_panel, wide=True)
            d.stimulus_panel.body.addWidget(d.rec_btn)  # after a change of the stimulus: shown again
            self.slots["Stimulus"].put(d.stimulus_panel)
            chosen = []
            if self.page.screen.count() > 1:
                chosen = [theme.Panel("Screen of the animal")]
                chosen[0].body.addWidget(self.page.screen)
            self.slots["Screen"].put(*chosen, d.screen_panel, d.place_panel, d.picture_panel)
        else:
            self.ball = b = window
            b.pert_on.setMinimumHeight(b.pert_on.sizeHint().height())
            self.on_slot.put(b.pert_on, wide=True)
            b.signals.part_name = ""  # its panel can be taken out
            self.signals_slot.put(b.signals, wide=True)
            for name, panel in zip(OF_BALL, (b.feedback_panel, b.perturbation_panel, b.gain_panel, b.playback_panel)):
                self.slots[name].put(panel)
        bar = next(iter(window.f.values())).parentWidget()
        self.slots["Devices"].put(window.devices, bar, wide=True)
        self.slots["Devices"].column.setStretchFactor(bar, 0)
        self.slots[WIRING[which]].put(window.settings, wide=True)
        self.show_parts()

    def give_back(self, which: int) -> None:
        """This program has ended."""
        if which == SCREEN and self.page.screen.parentWidget() is not self.page:
            self.page.screen.setParent(self.page)
        slots = [self.slots[n] for n in (OF_SCREEN if which == SCREEN else OF_BALL)] + [self.slots["Devices"], self.slots[WIRING[which]]]
        slots += [self.seen_slot] if which == SCREEN else [self.on_slot, self.signals_slot]
        for s in slots:
            self.win.detach.leave(s)
        if which == SCREEN:
            self.display = None
        else:
            self.ball = None
        for s in slots:
            s.clear()

    def show_parts(self) -> None:
        """What is there now."""
        for names, window in ((OF_SCREEN, self.display), (OF_BALL, self.ball)):
            for n in names:
                self.settings_list.hide_section(n, window is None)
        self.settings_list.hide_section("Devices", self.display is None and self.ball is None)
        for name, window in zip(WIRING, (self.display, self.ball)):
            self.settings_list.hide_section(name, window is None)
        self.seen_slot.setVisible(self.display is not None)
        self.signals_panel.setVisible(self.ball is not None)
        self.perturbations.setVisible(self.ball is not None)
        self.update_state()

    # ------------------------------------------------------------------ what the user does
    def _feedback(self) -> None:
        if self.display is not None and self.display.rec_btn.isEnabled():
            self.display._record()
        if self.ball is not None and self.ball.rec_btn.isEnabled():
            self.ball._record()

    def _playback(self) -> None:
        if self.display is not None and self.display.rec_btn.isEnabled() and self.display.engine.showing in ("", CALIBRATION):
            self.display._record()
        self.ball._live()

    def _stop(self) -> None:
        for w in (self.ball, self.display):
            if w is not None and w.stop_btn.isEnabled():
                w._stop()

    # ------------------------------------------------------------------ display
    def _state_of(self, which: int) -> tuple[str, str]:
        window = (self.display, self.ball)[which]
        name = ("Screen", "Ball")[which]
        if window is None:
            part = self.page and self.page.parts[which]
            return ("idle", f"{name}: {part.words.text()}") if part and part.words.text() else ("", "")
        kind, words = window.state_shown()
        words = words.replace(", not saving", "").replace(", perturbations on", "").replace(", perturbations off", "")
        return kind, f"{name}: {words[0].lower()}{words[1:]}"

    def update_state(self) -> None:
        """Called again and again. A panel can be in a window of its own while another page is open."""
        outside = getattr(self, "parts_out", 0) > 0
        self.sound.update_state(outside=outside)
        for view in self.event_views.values():
            if view.made:
                view.page.update_state(outside=outside)
        if not self.isVisible() and not outside:
            return
        self._show_events()
        for panel in self.by_hand.values():
            if panel.isVisible():
                panel.update_state()
        if self.locked[VR]:
            self.main_panel.hide()
            return
        for which, s in enumerate(self.states):
            kind, words = self._state_of(which)
            s.setVisible(bool(words))
            s.set(kind, words)
        d, b = self.display, self.ball
        self.feedback_btn.setEnabled(any(w is not None and w.rec_btn.isEnabled() for w in (d, b)))
        self.playback_btn.setVisible(b is not None)
        self.playback_btn.setEnabled(b is not None and b.live_btn.isEnabled() and bool(b.cfg["playback"]["file"]))
        self.stop_btn.setEnabled(any(w is not None and w.stop_btn.isEnabled() for w in (d, b)))
        late = d is not None and bool(d.engine.showing)
        n = d.engine.numbers() if late else {}
        self.numbers.setText(f"{n['rate_hz']:.0f} pictures per second, {n['late']:.0f} late" if late else "")
        if b is not None:
            self.given.setText(str(b.engine.perturbations))
            self.how.setText(perturbation_words(b.cfg["perturbation"]))
            kind, words = b.animal_shown()
            self.speed.set(kind, words if not b.engine.mode else f"{words}, {b.f['Forward'].text()}")


def perturbation_words(p: dict) -> str:
    """For example: 1 s, every 10 ± 5 s, flow stopped"""
    lasts = "durations from the list" if p["random_duration"] else f"{float(p['duration_s']):g} s"
    when = "by the signal at the input" if p["started_by"] == INPUT else f"every {float(p['mean_interval_s']):g} ± {float(p['range_s']):g} s"
    left = float(p["flow_left"])
    return f"{lasts}, {when}, " + ("flow stopped" if left == 0 else f"flow × {left:g}")
