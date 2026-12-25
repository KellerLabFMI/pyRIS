"""What is drawn: the signals of the last seconds, and below them the seal test, the sweeps of a protocol, the spectrum, the spikes, or what comes
around an event."""

from __future__ import annotations

import time

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, plot_pen

from ...engine.auxrec.settings import START_IN
from ...engine.ephys.around import AROUND, PULSES
from ...engine.ephys.settings import electrodes
from ...engine.ephys.spectrum import spectrum
from .. import theme
from ..downsample import Downsample
from ..overlay import Overlay, reserve
from ..stim_trace import ROW_PX, StimSwitch, draw
from .pause import Pause


NAMES_PX = 112  # room for the names of the signals


def fixed(plot) -> None:
    """The program sets the range."""
    plot.setMouseEnabled(x=False, y=False)
    plot.setMenuEnabled(False)
    plot.hideButtons()


def words_of(channel: dict, cfg: dict) -> str:
    """With the units: on one line if there is room, so that the plot can be low."""
    if cfg["started_by"] == "trigger" and channel["name"] == cfg["trigger"]["channel"]:
        first, last = START_IN.rsplit(" ", 2)[0], " ".join(START_IN.rsplit(" ", 2)[1:])
        return f"{first}<br>{last} ({channel['units']})"
    return f"{channel['name']}{' ' if len(channel['name']) <= 12 else '<br>'}({channel['units']})"


class StimRows:
    """The pulses of the last seconds in line below the signals: one line for each line of the stimulation. No room is taken while there is none."""

    def __init__(self, engine, graphs, row: int, columns: int, left: int):
        """columns: of the layout. left: where the plots above begin."""
        self.engine, self.switch, self.graphs, self.names = engine, StimSwitch(engine.cfg, graphs), graphs, None
        self.plot = graphs.addPlot(row=row, col=0, colspan=columns)
        fixed(self.plot)
        self.plot.hideAxis("bottom")
        self.left = left
        axis = self.plot.getAxis("left")
        axis.setWidth(left)
        axis.setStyle(tickLength=0)
        graphs.ci.layout.setRowStretchFactor(row, 0)
        self.switch.changed.connect(lambda _on: self._room([]))
        self._room([])

    def _room(self, names: list) -> None:
        if names == self.names:
            return
        self.names, height = names, ROW_PX * len(names) + 6 if names else 0
        self.plot.setVisible(bool(names))
        self.plot.setMinimumHeight(height)
        self.plot.setMaximumHeight(height)
        short = self.graphs.fontMetrics().elidedText
        self.plot.getAxis("left").setTicks([[(-k - 0.6, short(n, QtCore.Qt.TextElideMode.ElideRight, self.left - 6)) for k, n in enumerate(names)]])
        self.plot.setToolTip("\n".join(["Stimulation", *names]))

    def draw(self, end: int, first: float, last: float = 0.0) -> None:
        """Between these seconds. 0 is the sample with the number `end`."""
        rows = self.engine.stim_rows(end, -first) if self.switch.on else []
        self._room([r.name for r in rows])
        if rows:
            draw(self.plot, rows, first, last)
            self.plot.setXRange(first, last, padding=0)


class Signals(theme.Panel):
    def __init__(self, engine):
        super().__init__("Signals")
        self.engine, self.cfg = engine, engine.cfg
        shown = self.cfg["display"]
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(SIZE["gap"])
        top.addWidget(theme.label("Newest at the right. Dashed: threshold of a detector"))
        top.addStretch(1)
        top.addWidget(theme.label("Show the last"))
        self.seconds = QtWidgets.QDoubleSpinBox()
        self.seconds.setRange(0.1, 55)
        self.seconds.setDecimals(1)
        self.seconds.setSuffix(" s")
        self.seconds.setValue(float(self.cfg["display"]["seconds"]))
        self.seconds.valueChanged.connect(lambda v: self.cfg["display"].update(seconds=v))
        top.addWidget(self.seconds)
        self.keep = Downsample(shown)
        top.addWidget(self.keep)
        top.addWidget(theme.label("Over the cell"))
        self.over = theme.ShortCombo(8)
        self.over.setMaximumWidth(150)
        self.over.setAccessibleName("Over the cell")
        self.over.addItems([c["name"] for c in self.cfg["channels"]])
        self.over.setCurrentIndex(max(0, self.over.findText(shown.get("over_signal") or self.cfg["patch"]["im"])))
        self.over.currentTextChanged.connect(lambda name: self._switch(over_signal=name))
        top.addWidget(self.over)
        self.over_btn = theme.icon_button("overlay", "Draw this signal over the potential of the cell (current clamp) or over its current (voltage clamp). For "
                                                     "example the injected current. Its axis is at the right.", lambda: None)
        self.over_btn.setCheckable(True)
        self.over_btn.setChecked(bool(shown.get("over_on")))
        self.over_btn.clicked.connect(lambda on: self._switch(over_on=on))
        top.addWidget(self.over_btn)
        self.body.addLayout(top)
        self.graphs = pg.GraphicsLayoutWidget()
        self.lines = []
        channels = self.cfg["channels"]
        main = {self.cfg["patch"]["vm"], self.cfg["patch"]["im"]}
        for k, c in enumerate(channels):
            words = self.graphs.addLabel(words_of(c, self.cfg), row=k, col=0, justify="left")
            words.setToolTip(c["name"])
            p = self.graphs.addPlot(row=k, col=1)
            fixed(p)
            p.setMinimumHeight(24)
            p.getAxis("left").setWidth(56)
            share = 4 if c["name"] in main else 1
            p.setPreferredHeight(40 * share)
            if k < len(channels) - 1:
                p.hideAxis("bottom")
            else:
                p.setLabel("bottom", "Time (s)")
                p.getAxis("bottom").setHeight(42)
                p.setMinimumHeight(24 + 42)
                p.setPreferredHeight(40 * share + 42)
            self.graphs.ci.layout.setRowStretchFactor(k, share)
            line = p.plot(pen=theme.signal_pen(k), skipFiniteCheck=True)
            line.curve.setSegmentedLineMode("on")
            self.lines.append((p, line, []))
        self.overlays = {}  # number of the plot: Overlay
        self.graphs.ci.layout.setHorizontalSpacing(4)
        self.stim = StimRows(engine, self.graphs, len(channels), 2, NAMES_PX + 4 + 56)
        self.pause = Pause(engine, self.graphs, self.seconds.value)
        self.pause.use([p for p, *_ in self.lines])
        self.seconds.valueChanged.connect(lambda _v: self.pause.home())
        top.addWidget(self.stim.switch.button())
        top.addWidget(self.pause.button)
        self.graphs.ci.layout.setVerticalSpacing(4)
        self.graphs.ci.layout.setColumnFixedWidth(0, NAMES_PX)
        self.body.addWidget(self.graphs, 1)
        self.thresholds()
        self._switch()

    def _switch(self, **values) -> None:
        self.cfg["display"].update(values)
        for o in self.overlays.values():
            o.clear()
        for p in (*(plot for plot, *_ in self.lines), self.stim.plot):
            reserve(p, self.over_btn.isChecked())

    def _draw_over(self, t, v) -> None:
        """The chosen signal over what the amplifier measures in its present mode, or if it is that one, the other one over it."""
        names, patch = [c["name"] for c in self.cfg["channels"]], self.cfg["patch"]
        cell = ("vm", "im") if self.cfg["command"]["mode"] == "current" else ("im", "vm")
        below, over = names.index(patch[cell[0]]), names.index(self.over.currentText())
        if over == below:
            over = names.index(patch[cell[1]])
        for k, o in self.overlays.items():
            if k != below and o.lines:
                o.clear()
                reserve(o.item, True)
        if below not in self.overlays:
            self.overlays[below] = Overlay(self.lines[below][0])
        c = self.cfg["channels"][over]
        self.overlays[below].show([(t, v[:, over], theme.signal_pen(over))], f"{c['name']} ({c['units']})")

    def thresholds(self) -> None:
        """A line for each detector that waits for a signal to cross a fixed value."""
        for k, (plot, _, marks) in enumerate(self.lines):
            for m in marks:
                plot.removeItem(m)
            marks.clear()
            for d in self.cfg["event_detectors"]:
                if d["on"] and d["kind"] == "crossing" and d["unit"] == "signal" and d["channel"] == self.cfg["channels"][k]["name"]:
                    pen = plot_pen(k)
                    pen.setStyle(QtCore.Qt.PenStyle.DashLine)
                    marks.append(pg.InfiniteLine(float(d["threshold"]), angle=0, pen=pen))
                    plot.addItem(marks[-1], ignoreBounds=True)

    def draw(self) -> np.ndarray:
        """Returns what was drawn."""
        seconds, over = self.seconds.value(), self.over_btn.isChecked()
        self.keep.name(self.engine.rate)
        if self.pause.held:
            if not self.pause.new(over, self.over.currentText(), self.stim.switch.on, [[m.value() for m in marks] for *_, marks in self.lines]):
                return np.zeros((0, len(self.lines)))
            t, v, end, (first, last) = self.pause.picture()
        else:
            first, last = -seconds, 0.0
            t, v, end = self.engine.latest(seconds, points=self.keep.points(seconds * self.engine.rate, self.graphs.width()))
        if not len(t):
            return v
        self.stim.draw(end, first, last)
        if over:
            self._draw_over(t, v)
        there = v[(t >= first) & (t <= last)] if self.pause.held else v  # what is beside it does not count for the height
        for k, (plot, line, marks) in enumerate(self.lines):
            line.setData(t, v[:, k])
            y = there[:, k] if len(there) else v[:, k]
            low, top = (float(f([f(y), *(m.value() for m in marks)])) for f in (np.min, np.max))
            room = max(0.05 * (top - low), 0.05)  # noise of a signal that stands still is not blown up
            if not self.pause.held:
                plot.setXRange(first, last, padding=0)
            plot.setYRange(low - room, top + room, padding=0)
            if plot.vb.height() < 60:  # no room for more than the ends
                ends = (low, top) if top - low > 2 * room else ((low + top) / 2,)
                plot.getAxis("left").setTicks([[(x, f"{round(x, 2) + 0.0:g}") for x in ends]])
        return v


class AroundRow(QtWidgets.QWidget):
    """Which signal, and how often what, is shown around which event."""

    def __init__(self, engine):
        super().__init__()
        self.engine, self.cfg = engine, engine.cfg
        self.now = self.cfg["display"].setdefault("around", dict(AROUND))
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        self.boxes, self.names = {}, {}
        for key, words, tip in (
                ("event", "Around", "What a detector finds, or the pulses of a stimulation. Of a train of pulses only the first one counts: one that comes "
                                    "after a pause that is longer than the time shown after it"),
                ("signal", "Mean of", "The band around the mean is its standard error"),
                ("spikes", "Rate of", "How often this detector finds something around the event")):
            box = self.boxes[key] = theme.ShortCombo(8)
            box.help = tip
            box.setAccessibleName(words)
            box.setMaximumWidth(180)
            box.activated.connect(lambda _i, k=key: self.now.update({k: self.boxes[k].currentText()}))
            row.addWidget(theme.label(words))
            row.addWidget(box)
        for key, words in (("before_s", "s before"), ("after_s", "s after")):
            box = self.boxes[key] = QtWidgets.QDoubleSpinBox()
            box.setRange(0.01, 10)
            box.setDecimals(2)
            box.setSingleStep(0.1)
            box.setSuffix(f" {words}")
            box.setKeyboardTracking(False)
            box.setValue(float(self.now[key]))
            box.valueChanged.connect(lambda v, k=key: self.now.update({k: v}))
            row.addWidget(box)
        row.addWidget(theme.icon_button("arrow-clockwise", "Begin the mean anew, without what has come so far", engine.forget_around, own=False))
        row.addStretch(1)

    def look(self) -> None:
        """The choices that there are now, and what is chosen, for the engine."""
        on, now = [d for d in self.cfg["event_detectors"] if d["on"]], self.now
        events = self.engine.events_to_look_at()
        if now["event"].startswith(PULSES) and now["event"] not in events:  # not given yet since listening began
            events.append(now["event"])
        channels = [c["name"] for c in self.cfg["channels"]]
        found = [d["name"] for d in sorted(on, key=lambda d: d["kind"] != "spikes")]
        answered = [r["detector"] for r in self.cfg["closed_loop"]["rules"] if r["detector"] in events]  # most likely what the experiment is about
        first = {"event": next(iter(answered), ""), "signal": self.cfg["patch"]["vm"] if "patch" in self.cfg else ""}
        for key, names in (("event", events), ("signal", channels), ("spikes", found)):
            box = self.boxes[key]
            if self.names.get(key) != names:
                self.names[key] = names
                box.clear()
                box.addItems(names)
            wanted = now[key] if now[key] in names else first.get(key) or next((n for n in names if key != "spikes" or n != now["event"]), "")
            if box.currentText() != wanted:
                box.setCurrentIndex(box.findText(wanted))
            now[key] = box.currentText()
        self.engine.look_around(now["event"], now["signal"], now["spikes"], now["before_s"], now["after_s"])


class _Below(theme.Panel):
    """Two plots, for one view at a time. A subclass names the views, their axes and what draws them."""

    TITLE = ""
    VIEWS: dict = {}  # name: (method that draws it, (x, y) of the left plot, (x, y) of the right one or None if there is only one)
    SPIKES, AROUND = "Spikes", "Around an event"

    def __init__(self, engine, tell):
        super().__init__(self.TITLE)
        self.engine, self.cfg, self.tell = engine, engine.cfg, tell
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(SIZE["gap"])
        self.tabs = QtWidgets.QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        for v in self.VIEWS:
            self.tabs.addTab(v)
        self.tabs.currentChanged.connect(self._changed)
        top.addWidget(self.tabs)
        top.addStretch(1)
        self.words = theme.label("")
        top.addWidget(self.words)
        self.sorter = theme.ShortCombo()
        self.sorter.setToolTip("The detector whose spikes are shown")
        self.learn_btn = QtWidgets.QPushButton("Learn units again")
        self.learn_btn.setIcon(icon("arrow-clockwise"))
        self.learn_btn.setToolTip("Forget the units and find new ones from the next spikes. The raw data stay as they are")
        self.learn_btn.clicked.connect(self._learn)
        top.addWidget(self.sorter)
        top.addWidget(self.learn_btn)
        self.what = AroundRow(engine)
        self.own = {self.SPIKES: (self.sorter, self.learn_btn), self.AROUND: (self.what,)}  # view: what only it needs
        self.controls(top)
        self.body.addLayout(top)
        self.body.addWidget(self.what)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.left, self.right = pg.PlotWidget(), pg.PlotWidget()
        for p in (self.left, self.right):
            fixed(p)
            p.getPlotItem().getAxis("left").setWidth(56)
            p.getPlotItem().getAxis("bottom").enableAutoSIPrefix(False)
            row.addWidget(p, 1)
        self.body.addLayout(row, 1)
        self._drawn = None
        self._changed(0)

    def _changed(self, i) -> None:
        name = self.tabs.tabText(i)
        axes = self.VIEWS[name][1:]
        self.right.setVisible(axes[1] is not None)
        for p, words in zip((self.left, self.right), axes):
            p.clear()
            p.getPlotItem().getAxis("left").setLogMode(False)
            p.getPlotItem().getAxis("left").setTicks(None)
            if words is not None:
                p.setLabel("bottom", words[0])
                p.setLabel("left", words[1])
        for of, widgets in self.own.items():
            for w in widgets:
                w.setVisible(of == name)
        self.words.clear()
        self._drawn = None

    def controls(self, row) -> None:
        """More widgets in the row of the views, also into self.own."""

    def _learn(self) -> None:
        try:
            self.engine.learn(self.sorter.currentText())
        except Exception as error:
            self.tell(error)

    def _lines(self, plot, lines) -> None:
        """lines: (x, y, number of the pen)"""
        plot.clear()
        for x, y, k in lines:
            plot.plot(x, y, pen=plot_pen(k)).curve.setSegmentedLineMode("on")
        if lines:
            low, top = min(float(np.min(y)) for _, y, _ in lines), max(float(np.max(y)) for _, y, _ in lines)
            room = max(0.05 * (top - low), 0.05)
            plot.setXRange(float(lines[0][0][0]), float(lines[0][0][-1]), padding=0)
            plot.setYRange(low - room, top + room, padding=0)

    def draw(self) -> None:
        getattr(self, self.VIEWS[self.tabs.tabText(self.tabs.currentIndex())][0])()

    def _spikes(self) -> None:
        views = {v["name"]: v for v in self.engine.now.get("detectors", ()) if "sorting" in v}
        names = [self.sorter.itemText(i) for i in range(self.sorter.count())]
        if names != list(views):
            now = self.sorter.currentText()
            self.sorter.clear()
            self.sorter.addItems(list(views))
            self.sorter.setCurrentIndex(max(0, self.sorter.findText(now)))
        self.learn_btn.setEnabled(bool(views))
        view = views.get(self.sorter.currentText())
        if view is None:
            self.words.setText("No detector for spikes is on" if self.engine.listening else "Not listening")
            return
        s = view["sorting"]
        self.words.setText(f"{view['count']:,} spikes, {s['state']}" if view["ready"] else "Learning the noise")
        if not s["means"] or not len(s["points"]):
            return
        d = next(d for d in self.cfg["event_detectors"] if d["name"] == view["name"])
        units = sorted(u for u in s["means"] if u)
        channels = max(1, len(d["channel"].split(",")))
        lines = []
        for u in units:
            wave = s["means"][u].reshape(-1, channels)
            t = np.arange(len(wave)) / self.engine.rate * 1000 - float(d.get("before_ms", 0.4))
            lines += [(t + c * (t[-1] - t[0] + 0.2), wave[:, c], u - 1) for c in range(channels)]
        self._lines(self.left, lines)
        if lines:
            self.left.setXRange(float(lines[0][0][0]), float(lines[-1][0][-1]), padding=0)
        self.right.clear()
        for u in units:
            points = s["points"][s["points"][:, 2] == u]
            self.right.addItem(pg.ScatterPlotItem(points[:, 0], points[:, 1], size=4, pen=None, brush=plot_pen(u - 1).color()))
        self.right.enableAutoRange()

    def _around(self) -> None:
        self.what.look()
        now, a = self.what.now, self.engine.around
        if not now["event"]:
            self.words.setText("No detector is on, and there were no pulses yet")
            return
        if a is None or not a.count:
            self.words.setText("Waits for the event" if self.engine.listening else "Not listening")
            return
        if (a, a.count) == self._drawn:
            return
        self._drawn = a, a.count
        self.words.setText(f"{a.count:,} time{'s' * (a.count > 1)}" + (f", {a.missed:,} more were too long ago" if a.missed else ""))
        t, mean, error = a.mean()
        units = next((c["units"] for c in self.cfg["channels"] if c["name"] == now["signal"]), "")
        self.left.setLabel("left", f"{now['signal']} ({units})")
        self._lines(self.left, [(t, mean, 0)])
        color = plot_pen(0).color()
        color.setAlpha(70)
        ends = [pg.PlotCurveItem(t, mean + k * error, pen=None) for k in (-1, 1)]
        self.left.addItem(pg.FillBetweenItem(*ends, brush=color))
        low, top = float((mean - error).min()), float((mean + error).max())
        room = max(0.05 * (top - low), 0.05)
        self.left.setYRange(low - room, top + room, padding=0)
        self.right.clear()
        t, rates = a.rates()
        edges = (np.arange(len(t) + 1) * a.n / len(t) - a.before) / a.rate
        for unit, rate in rates.items():
            self.right.plot(edges, rate, stepMode="center", pen=plot_pen(max(0, unit - 1)))
        self.right.setXRange(edges[0], edges[-1], padding=0)
        self.right.setYRange(0, 1.05 * max((float(r.max()) for r in rates.values()), default=1.0), padding=0)
        for plot in (self.left, self.right):
            plot.addItem(pg.InfiniteLine(0, angle=90, pen=pg.mkPen(theme.current().text2, width=1)), ignoreBounds=True)


SPIKES = ("_spikes", ("Time (ms)", "Mean of each unit"), ("Component 1", "Component 2"))
AROUND_EVENT = ("_around", ("Time (s)", "Mean"), ("Time (s)", "Per second"))
MV, PA = ("Time (ms)", "Potential (mV)"), ("Time (ms)", "Current (pA)")


class CellAnswers(_Below):
    TITLE = "Cell"
    VIEWS = {"Seal test": ("_seal", MV, PA), "Sweeps": ("_sweeps", MV, PA), "Spikes": SPIKES, "Around an event": AROUND_EVENT}

    def _seal(self) -> None:
        s = self.engine.now.get("seal")
        if s is None:
            self.words.setText("" if self.engine.now.get("sealing") else "Off")
            return
        if s is self._drawn or "vm_trace" not in s:
            return
        self._drawn = s
        self.words.setText("Mean of the last pulses")
        t = np.arange(len(s["vm_trace"])) / self.engine.rate * 1000
        for plot, key, k in ((self.left, "vm_trace", 0), (self.right, "im_trace", 1)):
            self._lines(plot, [(t, s[key], k)])

    def _sweeps(self) -> None:
        p = self.engine.last_protocol()
        if p is None:
            self.words.setText("No protocol yet")
            return
        key = (id(p["settings"]), len(p["sweeps"]))
        if key == self._drawn or not p["sweeps"]:
            return
        self._drawn = key
        self.words.setText(f"Sweep {len(p['sweeps'])} of {p['of']}")
        shown = p["sweeps"][-40:]
        for plot, c in ((self.left, 1), (self.right, 2)):
            self._lines(plot, [(s[0], s[c], k) for k, s in enumerate(shown)])


class ElectrodeAnswers(_Below):
    TITLE = "Electrodes"
    VIEWS = {"Spectrum": ("_spectrum", ("Frequency (Hz)", "µV / √Hz"), None), "Spikes": SPIKES, "Around an event": AROUND_EVENT}
    OF_S = 10.0  # the spectrum is that of the last so many seconds
    NEW_S = 0.5  # and is made again this often

    def __init__(self, engine, tell):
        super().__init__(engine, tell)
        self._made = 0.0

    def controls(self, row) -> None:
        self.channel = theme.ShortCombo()
        self.channel.addItems(electrodes(self.cfg))
        self.channel.setToolTip("The electrode whose spectrum is shown")
        self.channel.currentIndexChanged.connect(self._again)
        self.highest = QtWidgets.QDoubleSpinBox()
        self.highest.setRange(5, 10000)
        self.highest.setDecimals(0)
        self.highest.setPrefix("to ")
        self.highest.setSuffix(" Hz")
        self.highest.setKeyboardTracking(False)
        self.highest.setValue(float(self.cfg["display"]["spectrum_hz"]))
        self.highest.valueChanged.connect(self._again)
        row.addWidget(self.channel)
        row.addWidget(self.highest)
        self.own["Spectrum"] = (self.channel, self.highest)

    def _again(self, *_) -> None:
        self._made = 0.0
        self.cfg["display"]["spectrum_hz"] = self.highest.value()

    def _spectrum(self) -> None:
        if time.monotonic() - self._made < self.NEW_S or not self.channel.count():
            return
        self._made = time.monotonic()
        x = self.engine.signal(self.channel.currentText(), self.OF_S)
        f, density = spectrum(x, self.engine.rate, self.highest.value())
        self.words.setText(f"Of the last {len(x) / self.engine.rate:.0f} s" if len(f) else "Not enough signal yet")
        if len(f):
            self.left.getPlotItem().getAxis("left").setLogMode(True)
            self._lines(self.left, [(f, np.log10(np.maximum(density, 1e-4)), 0)])
