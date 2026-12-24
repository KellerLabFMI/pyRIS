"""The signals of many electrodes, under each other in one plot, and the other inputs in a second one below."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtWidgets

from labstyle import SIZE

from ...engine.ephys.settings import electrodes
from .. import theme
from ..downsample import Downsample
from .views import StimRows, fixed

STEP = {"V": 6.0, "mV": 4000.0}  # from one line to the next, for inputs that are no electrodes
ROW = 14  # pixels that a name needs


class _Stack:
    """The channels of one plot. A colour is one curve, with gaps between its channels: that is drawn faster than a curve for each."""

    def __init__(self, plot, channels: list[tuple[int, str]]):
        self.plot = plot
        self.columns, self.names = [k for k, _ in channels], [n for _, n in channels]
        self.curves = []
        for k in range(min(len(theme.SET2), len(channels))):
            curve = pg.PlotCurveItem(pen=theme.signal_pen(k), skipFiniteCheck=True)
            curve.setSegmentedLineMode("on")
            plot.addItem(curve, ignoreBounds=True)
            self.curves.append(curve)

    def draw(self, t: np.ndarray, v: np.ndarray, step: float, seconds: float) -> None:
        n, some = len(t), len(self.curves)
        for k, curve in enumerate(self.curves):
            rows = np.arange(k, len(self.columns), some)
            y = v[:, [self.columns[r] for r in rows]] - rows * step
            joined = np.ones(y.size, np.int32)
            joined[n - 1::n] = 0
            curve.setData(np.tile(t, len(rows)), y.T.ravel(), connect=joined)
        self.plot.setXRange(-seconds, 0, padding=0)
        self.plot.setYRange(-(len(self.columns) - 0.5) * step, 0.5 * step, padding=0)
        every = max(1, int(np.ceil(ROW * len(self.columns) / max(1.0, self.plot.vb.height()))))
        self.plot.getAxis("left").setTicks([[(-r * step, self.names[r]) for r in range(0, len(self.columns), every)]])


class Traces(theme.Panel):
    def __init__(self, engine):
        super().__init__("Signals")
        self.engine, self.cfg = engine, engine.cfg
        shown = self.cfg["display"]
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(SIZE["gap"])
        self.words = theme.label("")
        top.addWidget(self.words)
        top.addStretch(1)
        self.boxes = {}
        for key, words, low, high, decimals, suffix in (("spacing_uv", "From one electrode to the next", 1, 1e5, 0, " µV"),
                                                        ("seconds", "Show the last", 0.1, 55, 1, " s")):
            box = self.boxes[key] = QtWidgets.QDoubleSpinBox()
            box.setRange(low, high)
            box.setDecimals(decimals)
            box.setSuffix(suffix)
            box.setKeyboardTracking(False)
            box.setValue(float(shown[key]))
            box.valueChanged.connect(lambda v, key=key: shown.update({key: v}))
            top.addWidget(theme.label(words))
            top.addWidget(box)
        self.keep = Downsample(shown)
        top.addWidget(self.keep)
        self.boxes["spacing_uv"].setStepType(QtWidgets.QAbstractSpinBox.StepType.AdaptiveDecimalStepType)
        self.body.addLayout(top)
        self.graphs = pg.GraphicsLayoutWidget()
        self.body.addWidget(self.graphs, 1)
        names, channels = electrodes(self.cfg), list(enumerate(self.cfg["channels"]))
        groups = {"uV": [(k, c["name"]) for k, c in channels if c["name"] in names]}
        for k, c in channels:
            if c["name"] not in names:
                groups.setdefault(c["units"], []).append((k, c["name"]))
        self.stacks = {}
        groups = {units: chosen for units, chosen in groups.items() if chosen}
        for row, (units, chosen) in enumerate(groups.items()):
            p = self.graphs.addPlot(row=row, col=0)
            fixed(p)
            p.getAxis("left").setWidth(72)
            rows = max(3, len(chosen))
            p.setPreferredHeight(10 * rows)
            self.graphs.ci.layout.setRowStretchFactor(row, rows)
            if row < len(groups) - 1:
                p.hideAxis("bottom")
            else:
                p.setLabel("bottom", "Time (s)")
                p.getAxis("bottom").setHeight(42)
                p.setPreferredHeight(10 * rows + 42)
            self.stacks[units] = _Stack(p, chosen)
        self.stim = StimRows(engine, self.graphs, len(groups), 1, 72)
        top.addWidget(self.stim.switch.button())
        self.graphs.ci.layout.setVerticalSpacing(4)

    def thresholds(self) -> None:
        """Levels are not drawn between so many lines."""

    def draw(self) -> np.ndarray:
        """Returns what was drawn."""
        seconds, reference = self.boxes["seconds"].value(), str(self.cfg["reference"]).strip()
        self.keep.name(self.engine.rate)
        t, v, end = self.engine.latest(seconds, points=self.keep.points(seconds * self.engine.rate, self.graphs.width()))
        others = ", ".join(f"{STEP[u]:g} {u}" for u in self.stacks if u in STEP)
        self.words.setText("Newest at the right" + (f". Other inputs: {others} from one to the next" if others else "")
                           + (". Less the reference" if reference else ""))
        if len(t):
            self.stim.draw(end, seconds)
            for units, stack in self.stacks.items():
                stack.draw(t, v, self.boxes["spacing_uv"].value() if units == "uV" else STEP[units], seconds)
        return v
