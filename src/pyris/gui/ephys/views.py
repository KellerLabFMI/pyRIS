"""What is drawn: the signals of the last seconds, and below them the seal test, the sweeps of a protocol, the spectrum, or the spikes."""

from __future__ import annotations

import time

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, plot_pen

from ...engine.auxrec.settings import START_IN
from ...engine.ephys.settings import electrodes
from ...engine.ephys.spectrum import spectrum
from .. import theme


def fixed(plot) -> None:
    """The program sets the range."""
    plot.setMouseEnabled(x=False, y=False)
    plot.setMenuEnabled(False)
    plot.hideButtons()


def words_of(channel: dict, cfg: dict) -> str:
    """On two lines, the second one with the units."""
    if cfg["started_by"] == "trigger" and channel["name"] == cfg["trigger"]["channel"]:
        first, last = START_IN.rsplit(" ", 2)[0], " ".join(START_IN.rsplit(" ", 2)[1:])
        return f"{first}<br>{last} ({channel['units']})"
    return f"{channel['name']}<br>({channel['units']})"


class Signals(theme.Panel):
    def __init__(self, engine):
        super().__init__("Signals")
        self.engine, self.cfg = engine, engine.cfg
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
            line = p.plot(pen=plot_pen(k), skipFiniteCheck=True)
            line.curve.setSegmentedLineMode("on")
            self.lines.append((p, line, []))
        self.graphs.ci.layout.setVerticalSpacing(4)
        self.graphs.ci.layout.setColumnFixedWidth(0, 96)
        self.body.addWidget(self.graphs, 1)
        self.thresholds()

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
        seconds = self.seconds.value()
        t, v, _ = self.engine.latest(seconds, points=max(400, self.graphs.width()))
        if not len(t):
            return v
        for k, (plot, line, marks) in enumerate(self.lines):
            line.setData(t, v[:, k])
            low, top = (float(f([f(v[:, k]), *(m.value() for m in marks)])) for f in (np.min, np.max))
            room = max(0.05 * (top - low), 0.05)  # noise of a signal that stands still is not blown up
            plot.setXRange(-seconds, 0, padding=0)
            plot.setYRange(low - room, top + room, padding=0)
            if plot.vb.height() < 60:  # no room for more than the ends
                ends = (low, top) if top - low > 2 * room else ((low + top) / 2,)
                plot.getAxis("left").setTicks([[(x, f"{round(x, 2) + 0.0:g}") for x in ends]])
        return v


class _Below(theme.Panel):
    """Two plots, for one view at a time. A subclass names the views, their axes and what draws them."""

    TITLE = ""
    VIEWS: dict = {}  # name: (method that draws it, (x, y) of the left plot, (x, y) of the right one or None if there is only one)
    SPIKES = "Spikes"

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
        self.own = {self.SPIKES: (self.sorter, self.learn_btn)}  # view: what only it needs
        self.controls(top)
        self.body.addLayout(top)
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


SPIKES = ("_spikes", ("Time (ms)", "Mean of each unit"), ("Component 1", "Component 2"))
MV, PA = ("Time (ms)", "Potential (mV)"), ("Time (ms)", "Current (pA)")


class CellAnswers(_Below):
    TITLE = "Cell"
    VIEWS = {"Seal test": ("_seal", MV, PA), "Sweeps": ("_sweeps", MV, PA), "Spikes": SPIKES}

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
    VIEWS = {"Spectrum": ("_spectrum", ("Frequency (Hz)", "µV / √Hz"), None), "Spikes": SPIKES}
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
