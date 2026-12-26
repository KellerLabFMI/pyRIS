"""Data viewer: estimated spikes of the ROIs beside their ΔF/F (engine/spikes.py). "Traces" switches them on. The row under it has the indicator with its
decay time, and says what the estimate needs and what it cannot tell. For the screen only.
"""

from __future__ import annotations

import time

import numpy as np
from PySide6 import QtCore, QtWidgets

from ..engine.spikes import DECAYS_S, LONGEST_S, SETTINGS, SHORTEST_S, estimate, lowest_rate
from . import theme
from .ephys_traces import Row

KIND, WORDS = "spikes", "Estimated spikes"
AT_ONCE_S = 0.05  # the window waits no longer for them, the others come with the next look
OTHER = "Other"
NOTE = ("Jumps of ΔF/F that explain the trace, for each frame. No count of spikes, and not comparable between cells. Light from around the cell is not taken off.")


class Spikes(QtCore.QObject):
    def __init__(self, page):
        """page: the PlaybackPage."""
        super().__init__(page)
        self.page, self.state = page, page.engine.cfg["display"].setdefault("spikes", {})
        for k, v in SETTINGS.items():
            self.state.setdefault(k, v)
        self._known: dict = {}  # (channel, ROI): (what it was made from, estimate)
        self.later = False  # some are still to be made
        self.indicator = QtWidgets.QComboBox()
        self.indicator.addItems([*DECAYS_S, OTHER])
        self.indicator.setAccessibleName("Indicator")
        self.indicator.setToolTip("Sets a usual decay time for cells in mice. It need not be exact: a factor of two hardly changes the result")
        self.decay = QtWidgets.QDoubleSpinBox()
        self.decay.setDecimals(2)
        self.decay.setSingleStep(0.05)
        self.decay.setRange(SHORTEST_S, LONGEST_S)
        self.decay.setSuffix(" s")
        self.decay.setKeyboardTracking(False)
        self.decay.setAccessibleName("Decay")
        self.decay.setToolTip("Time in which the light of the indicator falls to 37 % (1/e) after a spike. The half-life is 0.7 of it")
        self.status = theme.Status()
        self.row = Row((theme.label("Indicator"), self.indicator, theme.label("Decay"), self.decay), self.status)
        self.row.hide()
        self.decay.setValue(float(self.state["decay_s"]))
        self._name()
        self.indicator.activated.connect(self._indicator_chosen)
        self.decay.valueChanged.connect(self._decay_chosen)

    # ------------------------------------------------------------------ choices
    def _name(self) -> None:
        """The indicator of this decay. Some have the same: the chosen one stays."""
        now = self.decay.value()
        if DECAYS_S.get(self.indicator.currentText()) != now:
            self.indicator.setCurrentText(next((name for name, s in DECAYS_S.items() if s == now), OTHER))

    def _indicator_chosen(self, _i) -> None:
        if (s := DECAYS_S.get(self.indicator.currentText())) is not None:
            self.decay.setValue(s)

    def _decay_chosen(self, s: float) -> None:
        self.state["decay_s"] = round(s, 2)
        self._name()
        self.page.draw_again()

    @property
    def on(self) -> bool:
        return KIND in self.page.kinds()

    # ------------------------------------------------------------------ what is possible
    def why_not(self) -> str:
        """Empty: there can be an estimate."""
        page, rec = self.page, self.page._rec
        if page.is_z_series:
            return "Spikes can only be estimated from a time series, not from a z series."
        if not rec.rate_known:
            return "The frame rate of this recording is not known, so spikes cannot be estimated."
        need = lowest_rate(self.decay.value())
        if rec.fps < need:
            return f"A decay of {self.decay.value():g} s needs {need:.3g} frames per second or more. This recording has {rec.fps:.3g}."
        if rec.fps / page._step < need:
            return f"A decay of {self.decay.value():g} s needs {need:.3g} frames per second or more: choose a higher share at Downsample to."
        return ""

    def show(self) -> None:
        there = self.on and self.page._rec is not None and bool(self.page._rec.movies)
        self.row.setVisible(there)
        if not there:
            self._known = {}

    # ------------------------------------------------------------------ estimates
    def of_traces(self, traces: dict, step: int, fps: float) -> dict:
        """traces: {(channel, ROI): Trace or None}. Gives {(channel, ROI): estimate for each step-th frame}, of those that are read to the end."""
        out, self.later, began = {}, False, time.perf_counter()
        why, waits = self.why_not(), False
        for key, t in traces.items() if not why else ():
            if t is None or t.missing(step):
                waits = True
                continue
            made_from = t, step, self.decay.value()
            known = self._known.get(key)
            if known is None or known[0][0] is not t or known[0][1:] != made_from[1:]:
                if time.perf_counter() - began > AT_ONCE_S:
                    self.later = True
                    continue
                known = self._known[key] = made_from, estimate(t.values[::step], fps / step, self.decay.value())
            out[key] = known[1]
        self._known = {k: v for k, v in self._known.items() if k in traces}
        if why:
            self.status.set("warning", why)
        elif not traces:
            self.status.set("idle", "Draw an ROI on a cell to estimate its spikes.")
        elif waits or self.later:
            self.status.set("active", "The spikes are estimated when all frames of a trace are read.", busy=True)
        elif any(not np.isfinite(y).any() for y in out.values()):
            self.status.set("warning", "Without a positive median there is no ΔF/F, and no estimate. " + NOTE)
        else:
            self.status.set("ok", NOTE)
        return out
