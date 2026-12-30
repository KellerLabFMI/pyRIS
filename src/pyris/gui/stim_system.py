"""The page Stimulation of the auxiliary computer: all that acts on the brain, from the laser for optogenetics to the triggers of a magnetic stimulator.

Viewer: which devices there are, their pulses on or off, one train by hand, what one train looks like and the signals that were recorded with it.
Settings: the pulses, lines and triggers of each device (stim_page.py). Which devices there are is chosen on the page Devices (stim_devices.py)."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, plot_pen, set_kind

from ..engine.stim.rows import Row, line_name, source_nm
from . import theme
from .auxrec.display import fixed
from .borders import SIDE, UP, Borders
from .plots import TimedGraphs, name_beside
from .stim_page import StimPage
from .stim_trace import draw
from .system import System

SCREEN = {"opto": "Optogenetics", "tms": "rTMS", "ttis": "Temporal interference"}  # a longer name than that of the module
SECONDS = 10.0  # of the signals


def title(module) -> str:
    return SCREEN.get(module.key, module.name)


class Entry(QtWidgets.QFrame):
    """A device in the list: name, settings in short and its state. The whole of it can be clicked."""
    chosen = QtCore.Signal(str)

    def __init__(self, key: str, name: str):
        super().__init__()
        self.key = key
        self.button = QtWidgets.QPushButton(name)
        self.button.setToolTip("Shows this device below, and one train of it at the right")
        self.button.clicked.connect(lambda: self.chosen.emit(key))
        self.state, self.short = theme.Status(short=True), theme.ElidedLabel()
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        grid.addWidget(self.button, 0, 0)
        grid.addWidget(self.state, 0, 1)
        grid.addWidget(self.short, 1, 0, 1, 2)


class StimSystem(System):
    def __init__(self, win, page: StimPage):
        """win: the window of the auxiliary recorder. page: its settings."""
        page.chosen_elsewhere = True
        self.win, self.page, self.stim, self.engine = win, page, page.stim, win.engine
        self.shown, self._refused, self._drawn, self._channels = "", "", None, None
        self.entries: dict[str, Entry] = {}
        super().__init__(self._build_viewer(), page)
        self.changed.connect(self._other_view)
        self._list()

    # ------------------------------------------------------------------ the viewer
    def _build_viewer(self) -> QtWidgets.QWidget:
        view = Borders(SIDE, "columns")
        side = QtWidgets.QWidget()
        left = QtWidgets.QVBoxLayout(side)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(SIZE["gap"])
        self.list_panel = theme.Panel("Stimulation")
        self.rows = QtWidgets.QVBoxLayout()
        self.rows.setSpacing(SIZE["padding"])
        self.list_panel.body.addLayout(self.rows)
        self.none = theme.label("No device is chosen. Tick those of this setup on the page Devices.", wrap=True)
        self.list_panel.body.addWidget(self.none)
        left.addWidget(self.list_panel)

        self.panel = theme.Panel("")
        self.panel_title = self.panel.findChild(QtWidgets.QLabel)
        self.on_btn, self.train_btn, self.leave_btn = (QtWidgets.QPushButton(t) for t in ("Pulses off", "Give one train", "Leave them off"))
        self.on_btn.setCheckable(True)
        self.on_btn.setIcon(theme.own_icon("power"))
        self.on_btn.clicked.connect(lambda _on: self._switch())
        self.train_btn.clicked.connect(lambda: self._do(self.stim.by_hand, self.shown))
        self.leave_btn.setToolTip("Recordings are made without this stimulation, and no message says that it is missing")
        self.leave_btn.clicked.connect(lambda: self._do(self.stim.use, self.shown, False))
        self.given, self.light, self.words = theme.label("0", "numbers"), theme.label("", "numbers"), theme.Status()
        b = self.panel.body
        for w in (self.on_btn, self.leave_btn, self.train_btn):
            b.addWidget(w)
        b.addLayout(theme.side_by_side((theme.label("Given"), 1), (self.given, 0)))
        self.light_name = theme.label("Light")
        b.addLayout(theme.side_by_side((self.light_name, 1), (self.light, 0)))
        b.addWidget(self.words)
        left.addWidget(self.panel)
        left.addStretch(1)
        view.add(side, 330)

        right = Borders(UP, "rows")
        self.train_panel = theme.Panel("One train")
        self.train_words = theme.label("")
        self.train_panel.body.addWidget(self.train_words)
        self.train_graphs = TimedGraphs()
        self.plot = self.train_graphs.addPlot()
        self.plot.setLabel("bottom", "Time from the first pulse (s)")
        self.plot.hideAxis("left")
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.setMenuEnabled(False)
        self.plot.hideButtons()
        self.train_panel.body.addWidget(self.train_graphs, 1)
        self.signals_panel = theme.Panel("Signals")
        self.signals_words = theme.label("")
        self.signals_panel.body.addWidget(self.signals_words)
        self.graphs = TimedGraphs()
        self.signals_panel.body.addWidget(self.graphs, 1)
        self.lines: list = []
        right.add(self.train_panel, share=1)
        right.add(self.signals_panel, share=1)
        view.add(right, share=1)
        return view

    def _list(self) -> None:
        for e in self.entries.values():
            self.rows.removeWidget(e)
            e.hide()
            e.deleteLater()
        self.entries = {}
        for key in self.page._listed():
            e = self.entries[key] = Entry(key, title(self.stim.modules[key]))
            e.chosen.connect(self.select)
            self.rows.addWidget(e)
        self.none.setVisible(not self.entries)
        self.select(self.shown if self.shown in self.entries else next(iter(self.entries), ""))

    def select(self, key: str) -> None:
        self.shown, self._refused, self._drawn = key, "", None
        for k, e in self.entries.items():
            set_kind(e.button, "primary" if k == key and len(self.entries) > 1 else "")
        self.panel.setVisible(bool(key))
        self.train_panel.setVisible(bool(key))
        if key:
            self.panel_title.setText(title(self.stim.modules[key]))
        self.refresh()

    # ------------------------------------------------------------------ on, off, by hand
    def _do(self, what, /, *args) -> None:
        try:
            what(*args)
            self._refused = ""
        except Exception as error:
            self._refused = str(error)
        self.refresh()

    def _switch(self) -> None:
        self._do(self._off if self.shown in self.stim.armed else self._on)

    def _on(self) -> None:
        s, key = self.stim, self.shown
        used = s.uses(key)
        if not used:
            s.use(key, True)
        try:
            s.arm(key)
        except Exception:
            if not used:
                s.use(key, False)  # a recording would say that it is missing
            raise

    def _off(self) -> None:
        """In a recording: no more pulses of any device, at once. The recording goes on."""
        s, key = self.stim, self.shown
        if s.busy():
            s.abort()
            return
        s.disarm(key)
        s.use(key, False)

    def _other_view(self) -> None:
        if self.view == "Settings" and self.shown in self.page._listed():
            self.page.select(self.shown)

    # ------------------------------------------------------------------ display
    def update_state(self) -> None:
        """Called again and again."""
        self.page.update_state(getattr(self.page, "parts_out", 0) > 0)
        if self.viewer.isVisible() or getattr(self, "parts_out", 0) > 0:
            self.stim.look_around()
            if self.page._listed() != list(self.entries):
                self._list()
            self.refresh()
            self._draw_signals()

    def state(self, key: str) -> tuple[str, str]:
        s = self.stim
        if not s.is_here(key):
            return "idle", f"On {s.where(key)}"
        if key in s.armed:
            kind, words = s.state(key)
            return ("active", "On") if kind in ("ok", "active") else (kind, words)
        return ("warning", "Not on yet") if s.uses(key) else ("idle", "Off")

    def refresh(self) -> None:
        s, key = self.stim, self.shown
        for k, e in self.entries.items():
            e.state.set(*self.state(k))
            try:
                e.short.setText(s.modules[k].short(s.settings(k)))
            except (ValueError, ZeroDivisionError, KeyError):
                e.short.setText("")
        if not key:
            return
        here, armed, busy = s.is_here(key), key in s.armed, s.busy()
        problems = s.problems(key) if here and not armed else []
        self.on_btn.setText("Pulses on" if armed else "Pulses off")
        self.on_btn.setChecked(armed)
        set_kind(self.on_btn, "primary" if armed else "")
        self.on_btn.setEnabled(here and (armed or not busy and not problems))
        self.on_btn.setToolTip(("Press to stop the pulses of all devices at once. The recording goes on" if busy else "Press to switch them off") if armed else
                               "Press to switch them on: they are then given in each recording" if not s.modules[key].once else "Press to switch them on, for the next recording only")
        self.leave_btn.setVisible(here and not armed and not busy and s.uses(key))
        why = s.not_by_hand(key) if here else ""
        self.train_btn.setVisible(here)
        self.train_btn.setEnabled(not why)
        self.train_btn.setToolTip(why or "Now, by hand. It is in no recording: if one begins meanwhile, the train ends")
        self.given.setText(str(s.times_given(key)))
        light = s.light(key)
        self.light.setText(light)
        self.light.setVisible(bool(light))
        self.light_name.setVisible(bool(light))
        if self._refused:
            self.words.set("error", self._refused)
        elif not here:
            self.words.set("idle", f"It is controlled on {s.where(key)}.")
        elif problems:
            self.words.set("warning", problems[0])
        elif armed:
            kind, words = s.state(key)
            self.words.set(kind, "Given with each recording" if words == "Armed" and not s.modules[key].once else "Given with the next recording" if words == "Armed" else words)
        elif s.uses(key):
            self.words.set("warning", "It was on in the last session. Press Pulses off to switch it on again; until then recordings get no pulses.")
        else:
            self.words.setText("Recordings get no pulses")
        self._draw_train()

    def _draw_train(self) -> None:
        s, key = self.stim, self.shown
        now = repr((key, s.settings(key), s.lines(key), s.rate(), s.light(key)))
        if now == self._drawn:
            return
        self._drawn, m, rate = now, s.modules[key], s.rate()
        try:
            plays = [p for p in s.train(key) if p.line or p.signal == "trigger" or m.device]
        except (ValueError, RuntimeError, ZeroDivisionError) as error:
            self.plot.clear()
            self.train_words.setText(str(error))
            return
        first = min(float(p.on[0]) for p in plays) / rate
        end = max(float(p.off[-1]) for p in plays) / rate - first
        rows = []
        for p in plays:
            forms = tuple((n, shape, volts or 1.0) for n, shape, volts in p.forms)
            rows.append(Row(line_name(m, p.signal), p.on / rate - first, p.off / rate - first, forms, source_nm(self.engine.cfg, key, m.name, p.signal)))
        draw(self.plot, rows, 0.0, end)
        self.plot.setXRange(-0.01 * end, 1.01 * end, padding=0)
        n = len(plays[0].on)
        self.train_words.setText(f"{end:.4g} s, {n:,} pulse{'s' * (n != 1)}")

    def _shown_channels(self) -> list[dict]:
        """What records the pulses of the shown device, and how the animal runs."""
        cfg, device = self.engine.cfg, self.stim.device(self.shown)["channel"] if self.shown else ""
        running = str(((cfg.get("events") or {}).get("running") or {}).get("channel") or "")
        there = {c["name"]: c for c in cfg["channels"]}
        return [there[n] for n in dict.fromkeys((device, running)) if n in there]

    def _draw_signals(self) -> None:
        channels = self._shown_channels()
        names = [c["name"] for c in channels]
        if names != self._channels:
            self._channels, self.lines = names, []
            self.graphs.clear()
            every = [c["name"] for c in self.engine.cfg["channels"]]
            for r, name in enumerate(names):
                name_beside(self.graphs, r, name)
                p = self.graphs.addPlot(row=r, col=1)
                p.getAxis("left").setWidth(40)
                p.setMouseEnabled(x=False, y=False)
                p.setMenuEnabled(False)
                p.hideButtons()
                p.setXRange(-SECONDS, 0, padding=0)
                if r < len(names) - 1:
                    p.hideAxis("bottom")
                else:
                    p.setLabel("bottom", "Time (s), 0 is now")
                self.lines.append((p, theme.add_trace(p, plot_pen(every.index(name)))))
        live = bool(self.engine.cfg["display"].get("live_traces", True))
        self.graphs.setVisible(live and bool(names))
        self.signals_words.setText("Live traces are off (AuxRec)." if not live else f"Last {SECONDS:g} s, in volts" if names else
                                   "No channel records these pulses: choose it on the page Devices.")
        if not live or not names or not self.win.live_view.due("stimulation"):
            return
        t, v = self.stim.latest(names, SECONDS)
        for k, (channel, (p, line)) in enumerate(zip(channels, self.lines)):
            line.setData(t, v[:, k])
            if len(t):
                low, high = fixed(self.engine.cfg, channel) or (float(v[:, k].min()) - 0.1, float(v[:, k].max()) + 0.1)
                if low < high:
                    p.setYRange(low, high, padding=0)
