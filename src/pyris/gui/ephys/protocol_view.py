"""Current or voltage for the cell, on the page Stim: the protocol, what it will give, and its start."""

from __future__ import annotations

import pyqtgraph as pg
from PySide6 import QtWidgets

from labstyle import SIZE, plot_pen

from ...engine.ephys.protocol import about, command_hz, outline
from ...engine.ephys.settings import MODES
from .. import theme
from ..reset_view import ResetView
from .fields import Fields, Item

SHAPES = (("steps", "Steps"), ("ramp", "Ramps"), ("pulses", "Trains of pulses"))
DRAWN = 40  # sweeps
RUN_TIP = "Gives the protocol that is set below to the cell. Press again to stop it"


class RunProtocol(QtWidgets.QWidget):
    """The button that starts and stops the protocol, with what it does now."""

    def __init__(self, engine, tell):
        super().__init__()
        self.engine, self.tell = engine, tell
        self.button = QtWidgets.QPushButton("Run protocol")
        self.button.setToolTip(RUN_TIP)
        theme.show_icon(self.button, "play")
        self.button.clicked.connect(self._run)
        self.words = theme.Status()
        row = theme.side_by_side((self.button, 0), (self.words, 1))
        row.setContentsMargins(0, 0, 0, 0)
        self.setLayout(row)

    def _run(self):
        now = self.engine.now
        try:
            (self.engine.stop_protocol if now.get("protocol") or now.get("armed") else self.engine.start_protocol)()
        except Exception as error:
            self.tell(error)

    def update_status(self) -> None:
        e, now = self.engine, self.engine.now
        busy, armed = bool(now.get("protocol")), bool(now.get("armed"))
        self.button.setEnabled(e.listening and e.stim.uses("patch"))
        self.button.setToolTip(RUN_TIP if e.stim.uses("patch") else "Patch clamp is not used in this experiment: page Stimulation")
        self.button.setText("Stop protocol" if busy or armed else "Run protocol")
        theme.show_icon(self.button, "stop" if busy or armed else "play")
        self.words.set(*(("active", "Running") if busy else ("active", "Waits for the next recording") if armed else ("", "")))


class ProtocolView(QtWidgets.QWidget):
    """change(sections) gives new settings to the engine, tell(problem) shows what was refused."""

    def __init__(self, engine, change, tell):
        super().__init__()
        self.engine, self.cfg, self.change = engine, engine.cfg, change
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        p = theme.Panel("Patch clamp")
        self.shape = Fields([Item("shape", "Shape", "choice", options=SHAPES, tip="The course of the command in each sweep, as drawn below"),
                             Item("sweeps", "Sweeps", "whole", 1, 1000, tip="How many times the command is given, each time one step higher"),
                             Item("first", "First sweep", low=-10000, high=10000, tip="Added to the holding value"),
                             Item("increment", "From sweep to sweep", low=-10000, high=10000, tip="So much more is given with each next sweep. 0: all are the same")], 4)
        self.times = Fields([Item("before_ms", "Before", high=60000, suffix=" ms", tip="Time at the holding value before the command"),
                             Item("on_ms", "On", low=0.01, high=60000, suffix=" ms", decimals=2, tip="How long the command lasts"),
                             Item("after_ms", "After", high=60000, suffix=" ms", tip="Time at the holding value after the command"),
                             Item("repeats", "Repeats of all sweeps", "whole", 1, 1000, tip="How many times the whole series of sweeps is given")], 4)
        self.train = Fields([Item("pulses", "Pulses in a sweep", "whole", 1, 10000, tip="How many pulses the train of each sweep has"),
                             Item("frequency_hz", "Frequency", low=0.01, high=5000, suffix=" Hz", tip="How fast the pulses of a sweep follow each other")], 4)
        self.when = Fields([Item("start", "Start", "choice", options=(("now", "At once"), ("recording", "With the next recording")),
                                 tip="At once: when you press the button. Else it waits for the start trigger"),
                            Item("start_after_s", "After its start trigger", high=3600, suffix=" s", tip="So long after the start of the recording the protocol begins")], 4)
        self.parts = (self.shape, self.times, self.train, self.when)
        for f in self.parts:
            f.changed.connect(lambda key, value: self._set(**{key: value}))
            p.body.addWidget(f)
        self.run = RunProtocol(engine, tell)
        p.body.addWidget(self.run)
        lay.addWidget(p)
        p = theme.Panel("What it gives")
        self.words = theme.Status()
        p.body.addWidget(self.words)
        self.plot = pg.PlotWidget()
        self.plot.setLabel("bottom", "Time in a sweep (ms)")
        self.plot.getPlotItem().getAxis("bottom").enableAutoSIPrefix(False)
        self.plot.setMenuEnabled(False)
        self.reset = ResetView(self.plot.enableAutoRange)
        self.reset.add(self.plot)
        p.body.addWidget(self.plot, 1)
        lay.addWidget(p, 1)
        self._shown = None
        self.update_state()

    def _set(self, **values):
        self.change({"protocol": {**self.cfg["protocol"], **values}})
        self._shown = None
        self.update_state()

    def update_state(self) -> None:
        self.run.update_status()
        now = repr((self.cfg["protocol"], self.cfg["command"], self.engine.rate))
        if now != self._shown:
            self._shown = now
            self.load()

    def load(self) -> None:
        p, units = self.cfg["protocol"], MODES[self.cfg["command"]["mode"]][0]
        for f in self.parts:
            f.show_values(p)
        for key in ("first", "increment"):
            self.shape.inputs[key].setSuffix(f" {units}")
        self.train.setVisible(p["shape"] == "pulses")
        self.when.cells["start_after_s"].setEnabled(p["start"] == "recording")
        self.plot.clear()
        self.plot.setLabel("left", f"Command ({units})")
        try:
            lines, seconds = outline(self.cfg, command_hz(self.cfg, self.engine.rate))
        except ValueError as error:
            self.words.set("error", str(error))
            return
        self.words.setText(f"{about(self.cfg)}. {seconds:.1f} s in all")
        for k, (t, v) in enumerate(lines[:DRAWN]):
            self.plot.plot(t, v, pen=plot_pen(k))
        self.reset.reset()
