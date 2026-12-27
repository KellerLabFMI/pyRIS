"""The signals of many electrodes, under each other in one plot, and the other inputs in a second one below."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtWidgets

from labstyle import SIZE

from ...engine.ephys.settings import electrodes
from ...engine.ephys.view import Band, usable
from .. import theme
from ..downsample import Downsample
from ..signal_choice import SignalChoice
from .pause import Pause
from .views import StimRows, fixed

STEP = {"V": 6.0, "mV": 4000.0, "0/1": 2.5, "g": 3.0, "deg/s": 500.0, "steps": 10000.0}  # from one line to the next, for inputs that are no electrodes
ROW = 14  # pixels that a name needs
LEFT = 72  # and their width
BELOW = 42  # height of the time axis


class _Stack:
    """The channels of one plot. A colour is one curve, with gaps between its channels: that is drawn faster than a curve for each."""

    def __init__(self, plot, channels: list[tuple[int, str]]):
        """[(number in the settings, name)]"""
        self.plot, self.all, self.rows = plot, channels, []
        self.curves = []
        for k in range(min(len(theme.SET2), len(channels))):
            curve = pg.PlotCurveItem(pen=theme.signal_pen(k), skipFiniteCheck=True)
            curve.setSegmentedLineMode("on")
            plot.addItem(curve, ignoreBounds=True)
            self.curves.append(curve)

    def choose(self, hidden) -> list[int]:
        """A channel keeps its colour, whichever others are shown. Returns the numbers of those that are."""
        self.rows = [(own, number, name) for own, (number, name) in enumerate(self.all) if name not in hidden]
        return [number for _, number, _ in self.rows]

    def draw(self, t: np.ndarray, v: np.ndarray, step: float) -> None:
        """v: the columns are the channels that choose() has returned."""
        n, some = len(t), len(self.curves)
        for k, curve in enumerate(self.curves):
            rows = np.array([row for row, (own, *_) in enumerate(self.rows) if own % some == k], int)
            y = v[:, rows] - rows * step
            joined = np.ones(y.size, np.int32)
            joined[n - 1::n] = 0
            curve.setData(np.tile(t, len(rows)), y.T.ravel(), connect=joined)
        count = max(1, len(self.rows))
        self.plot.setYRange(-(count - 0.5) * step, 0.5 * step, padding=0)
        every = max(1, int(np.ceil(ROW * count / max(1.0, self.plot.vb.height()))))
        self.plot.getAxis("left").setTicks([[(-r * step, self.rows[r][2]) for r in range(0, len(self.rows), every)]])


class Traces(theme.Panel):
    def __init__(self, engine):
        super().__init__("Signals")
        self.engine, self.cfg = engine, engine.cfg
        self.shown = shown = self.cfg["display"]
        for key, first in (("hidden", []), ("band_hz", [0.0, 0.0]), ("negative_up", False)):
            shown.setdefault(key, first)
        names, channels = electrodes(self.cfg), list(enumerate(self.cfg["channels"]))
        groups = {"uV": [(k, c["name"]) for k, c in channels if c["name"] in names]}
        for k, c in channels:
            if c["name"] not in names:
                groups.setdefault("LFP" if c["units"] == "uV" else c["units"], []).append((k, c["name"]))
        groups = {units: chosen for units, chosen in groups.items() if chosen}
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(SIZE["gap"])
        top.addStretch(1)
        self.choice = SignalChoice("Signals that are drawn")
        self.choice.set_groups([("Electrodes" if units == "uV" else f"Other inputs ({units})", [(name, name) for _, name in some])
                                for units, some in groups.items()])
        self.choice.choose([c["name"] for _, c in channels if c["name"] not in shown["hidden"]])
        self.choice.changed.connect(self._choose)
        top.addWidget(theme.label("Signals"))
        top.addWidget(self.choice)
        others = ", ".join(f"{STEP[u]:g} {u}" for u in groups if u in STEP)
        self.boxes = {}
        for key, words, low, high, decimals, suffix, tip in (
                ("spacing_uv", "From one electrode to the next", 1, 1e5, 0, " µV", f"Of the other inputs: {others}" if others else ""),
                ("seconds", "Show the last", 0.1, 55, 1, " s", "The newest is at the right")):
            box = self.boxes[key] = QtWidgets.QDoubleSpinBox()
            box.setRange(low, high)
            box.setDecimals(decimals)
            box.setSuffix(suffix)
            box.setKeyboardTracking(False)
            box.setToolTip(tip)
            box.setAccessibleName(words)
            box.setValue(float(shown[key]))
            box.valueChanged.connect(lambda v, key=key: shown.update({key: v}))
            top.addWidget(theme.label(words))
            top.addWidget(box)
        self.keep = Downsample(shown)
        top.addWidget(self.keep)
        self.boxes["spacing_uv"].setStepType(QtWidgets.QAbstractSpinBox.StepType.AdaptiveDecimalStepType)
        self.body.addLayout(top)
        self.words = theme.ElidedLabel()  # what is different from the file, if anything is
        self.words.hide()
        self.body.addWidget(self.words)
        self.graphs = pg.GraphicsLayoutWidget()
        self.body.addWidget(self.graphs, 1)
        self.stacks = {}
        for row, (units, some) in enumerate(groups.items()):
            p = self.graphs.addPlot(row=row, col=0)
            fixed(p)
            p.getAxis("left").setWidth(LEFT)
            self.stacks[units] = _Stack(p, some)
        self.stim = StimRows(engine, self.graphs, len(groups), 1, LEFT)
        top.addWidget(self.stim.switch.button())
        self.pause = Pause(engine, self.graphs, self.boxes["seconds"].value)
        self.pause.use([s.plot for s in self.stacks.values()])
        self.boxes["seconds"].valueChanged.connect(lambda _v: self.pause.home())
        top.addWidget(self.pause.button)
        self.graphs.ci.layout.setVerticalSpacing(4)
        self._arrange()

    def _choose(self, names: list) -> None:
        self.shown["hidden"] = [c["name"] for c in self.cfg["channels"] if c["name"] not in names]
        self._arrange()

    def _arrange(self) -> None:
        """Room for each plot by the number of its signals. The lowest one has the time axis."""
        self.columns = {units: s.choose(self.shown["hidden"]) for units, s in self.stacks.items()}
        lowest = next((s for s in reversed(self.stacks.values()) if s.rows), None)
        for row, s in enumerate(self.stacks.values()):
            rows, last, p = max(3, len(s.rows)) if s.rows else 0, s is lowest, s.plot
            p.setVisible(bool(rows))
            p.showAxis("bottom", last)
            if last:
                p.setLabel("bottom", self.pause.axis)
                p.getAxis("bottom").setHeight(BELOW)
            p.setPreferredHeight(10 * rows + BELOW * last)
            p.setMaximumHeight(16777215 if rows else 0)
            self.graphs.ci.layout.setRowStretchFactor(row, rows)

    def thresholds(self) -> None:
        """Levels are not drawn between so many lines."""

    def _state_words(self, band) -> str:
        """What makes the picture different from the file."""
        low, high = (f"{f:g} Hz" for f in band)
        words = [w for w, on in (("less the reference", str(self.cfg["reference"]).strip()),
                                 (f"{low} to {high}" if all(band) else f"from {low}" if band[0] else f"up to {high}", any(band)),
                                 ("negative upwards", self.shown["negative_up"])) if on]
        return "No signal is chosen" if not any(self.columns.values()) else "Electrodes " + ", ".join(words) if words else ""

    def draw(self) -> np.ndarray:
        """Returns what was drawn."""
        seconds, width = self.boxes["seconds"].value(), self.graphs.width()
        columns, band = [k for some in self.columns.values() for k in some], usable(self.shown["band_hz"], self.engine.rate)
        if any(band) and not Band.ready():
            band = (0.0, 0.0)  # in a moment
        self.keep.name(self.engine.rate)
        self.words.setText(words := self._state_words(band))
        self.words.setVisible(bool(words))
        spacing, up = self.boxes["spacing_uv"].value(), bool(self.shown["negative_up"])
        if self.pause.held:
            if not self.pause.new(columns, band, spacing, up, str(self.cfg["reference"]), self.stim.switch.on):
                return np.zeros((0, len(columns)))
            t, v, end, (first, last) = self.pause.picture(columns, band)
        else:
            first, last = -seconds, 0.0
            t, v, end = self.engine.latest(seconds, self.keep.points(seconds * self.engine.rate, width), columns, band)
        if len(t):
            self.stim.draw(end, first, last)
            at = 0
            for units, stack in self.stacks.items():
                n = len(self.columns[units])
                if n:
                    part = v[:, at:at + n]
                    stack.draw(t, -part if up and units == "uV" else part, spacing if units == "uV" else STEP[units])
                    if not self.pause.held:
                        stack.plot.setXRange(first, last, padding=0)
                at += n
        return v
