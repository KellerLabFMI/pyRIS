"""Data viewer: estimated spikes of the ROIs beside their ΔF/F (engine/spikes.py). Only a button beside the traces makes them, for the
recording that is open: the next one begins without. The row under it has the indicator of each channel with its decay time, and says what the estimate needs
and what it cannot tell. For the screen only.
"""

from __future__ import annotations

import time

import numpy as np
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ..engine.spikes import DECAYS_S, LONGEST_S, OF_THE_LAB_S, SHORTEST_S, estimate, lowest_rate, usual
from . import theme
from .ephys_traces import Row

KIND, WORDS = "spikes", "Estimate spikes"
AT_ONCE_S = 0.05  # the window waits no longer for them, the others come with the next look
OTHER, NONE = "Other", "None"
NOTE = ("Jumps of ΔF/F that explain the trace, for each frame. No count of spikes, and not comparable between cells. Light from around the cell is not taken off.")


class Choice(QtWidgets.QWidget):
    """The indicator of one channel, and its decay time."""
    changed = QtCore.Signal()

    def __init__(self, state: dict):
        """state: {channel: {indicator, decay_s}}, kept in the profile."""
        super().__init__()
        self.state, self.channel = state, ""
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.name = theme.label("")
        self.indicator = QtWidgets.QComboBox()
        self.indicator.addItems([*DECAYS_S, OTHER, NONE])
        self.indicator.insertSeparator(len(OF_THE_LAB_S))
        self.indicator.setToolTip("The calcium indicator in this channel. It sets a usual decay time for cells in mice, which need not be exact: a factor of two "
                                  "hardly changes the result. None: this channel shows no calcium")
        self.decay = QtWidgets.QDoubleSpinBox()
        self.decay.setDecimals(2)
        self.decay.setSingleStep(0.05)
        self.decay.setRange(SHORTEST_S, LONGEST_S)
        self.decay.setSuffix(" s")
        self.decay.setKeyboardTracking(False)
        self.decay.setToolTip("Decay: time in which the light of the indicator falls to 37 % (1/e) after a spike. The half-life is 0.7 of it")
        for w in (self.name, self.indicator, self.decay):
            lay.addWidget(w)
        self.indicator.activated.connect(self._indicator_chosen)
        self.decay.valueChanged.connect(self._decay_chosen)

    def set_channel(self, channel: str) -> None:
        self.channel = channel
        self.name.setText(channel)
        self.indicator.setAccessibleName(f"Indicator of {channel}")
        self.decay.setAccessibleName(f"Decay of {channel}")
        known = self.state.get(channel)
        self._show(*((known["indicator"], known["decay_s"]) if known else (usual(channel), DECAYS_S[usual(channel)])))

    def _show(self, indicator: str, decay_s: float) -> None:
        self.decay.blockSignals(True)
        self.decay.setValue(decay_s)
        self.decay.blockSignals(False)
        self.indicator.setCurrentText(indicator if self.indicator.findText(indicator) >= 0 else OTHER)
        self.decay.setEnabled(self.on)

    def _keep(self) -> None:
        self.state[self.channel] = {"indicator": self.indicator.currentText(), "decay_s": self.decay_s}
        self.changed.emit()

    def _indicator_chosen(self, _i) -> None:
        name = self.indicator.currentText()
        self._show(name, DECAYS_S.get(name, self.decay_s))
        self._keep()

    def _decay_chosen(self, _s) -> None:
        self._show(OTHER, self.decay_s)
        self._keep()

    @property
    def on(self) -> bool:
        return self.indicator.currentText() != NONE

    @property
    def decay_s(self) -> float:
        return round(self.decay.value(), 2)


class Spikes(QtCore.QObject):
    def __init__(self, page):
        """page: the PlaybackPage."""
        super().__init__(page)
        self.page, self.state = page, page.engine.cfg["display"].setdefault("spikes", {})
        self._known: dict = {}  # (channel, ROI): (what it was made from, estimate)
        self.later = False  # some are still to be made
        self._share_before = None  # of the frames, at "Downsample to", if the button has changed it
        self.button = QtWidgets.QPushButton(WORDS)
        self.button.setIcon(theme.own_icon("spikes"))  # in the accent colour while it is on
        self.button.setCheckable(True)
        self.button.setToolTip("When the cells were active, from the decay of the calcium indicator, beside the traces. It needs every frame, so Downsample "
                               "goes to 100% and a long recording takes a while to read. Off again for the next recording")
        self.button.clicked.connect(self._switched)
        self.button.hide()
        self.choices: list[Choice] = []  # one for each channel of the recording; more, hidden, of one with more
        self._box = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(self._box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2 * SIZE["gap"])
        self.status = theme.Status()
        self.row = Row((theme.label("Indicator"), self._box), self.status)
        self.row.hide()

    @property
    def on(self) -> bool:
        return self.button.isChecked()

    def _switched(self, on: bool) -> None:
        keep = self.page.keep
        if on and keep.currentIndex():
            self._share_before = keep.currentIndex()
            keep.setCurrentIndex(0)  # each frame that is left out makes the estimate worse
        elif not on:
            self._share_back()
        self.page.kind_chosen()

    def _share_back(self) -> None:
        """Unless the user has chosen another one since."""
        if self._share_before is not None and self.page.keep.currentIndex() == 0:
            self.page.keep.setCurrentIndex(self._share_before)
        self._share_before = None

    def close(self) -> None:
        """Another recording comes."""
        if self.on:
            self.button.setChecked(False)
            self._share_back()

    def offer(self) -> None:
        """Only for a time series of images."""
        self.button.setVisible(bool(self.page._rec.movies) and not self.page.is_z_series)

    def show(self) -> None:
        """After a change of the recording, or of what is shown."""
        rec = self.page._rec
        there = self.on and rec is not None and bool(rec.movies)
        if there:
            channels = [m.suffix for m in rec.movies]
            while len(self.choices) < len(channels):
                choice = Choice(self.state)
                choice.changed.connect(self.page.draw_again)
                self._box.layout().addWidget(choice)
                self.choices.append(choice)
            for k, choice in enumerate(self.choices):
                choice.setVisible(k < len(channels))
                if k < len(channels) and choice.channel != channels[k]:
                    choice.set_channel(channels[k])
        else:
            self._known = {}
        self.row.setVisible(there)
        self.row.place()

    # ------------------------------------------------------------------ what is possible
    def _never(self) -> str:
        """Why there can be no estimate in any channel, or empty."""
        if not self.page._rec.rate_known:
            return "The frame rate of this recording is not known, so spikes cannot be estimated."
        return ""

    def _too_slow(self, choice: Choice) -> str:
        fps, need = self.page._rec.fps, lowest_rate(choice.decay_s)
        if fps / self.page._step >= need:
            return ""
        return f"{choice.channel}: a decay of {choice.decay_s:g} s needs {need:.3g} frames per second or more" + \
            (f", and this recording has {fps:.3g}." if fps < need else ". Choose a higher share at Downsample to.")

    # ------------------------------------------------------------------ estimates
    def of_traces(self, traces: dict, step: int, fps: float) -> dict:
        """traces: {(channel, ROI): Trace or None}. Gives {(channel, ROI): estimate for each step-th frame}, of those that are read to the end."""
        out, self.later, waits, began = {}, False, False, time.perf_counter()
        never, slow = self._never(), {}
        if not never:
            slow = {k: why for k in {k for k, _ in traces} if self.choices[k].on and (why := self._too_slow(self.choices[k]))}
        used = {} if never else {key: t for key, t in traces.items() if self.choices[key[0]].on and key[0] not in slow}
        for key, t in used.items():
            if t is None or t.missing(step):
                waits = True
                continue
            decay_s = self.choices[key[0]].decay_s
            known = self._known.get(key)
            if known is None or known[0][0] is not t or known[0][1:] != (step, decay_s):
                if time.perf_counter() - began > AT_ONCE_S:
                    self.later = True
                    continue
                known = self._known[key] = (t, step, decay_s), estimate(t.values[::step], fps / step, decay_s)
            out[key] = known[1]
        self._known = {k: v for k, v in self._known.items() if k in used}
        self._say(never or " ".join(slow[k] for k in sorted(slow)), traces, used, waits, out)
        return out

    def _say(self, problem: str, traces: dict, used: dict, waits: bool, out: dict) -> None:
        if problem:
            self.status.set("warning", problem)
        elif not traces:
            self.status.set("idle", "Draw an ROI on a cell to estimate its spikes.")
        elif not used:
            self.status.set("idle", "Choose the indicator of a channel to estimate spikes.")
        elif waits or self.later:
            self.status.set("active", "The spikes are estimated when all frames of a trace are read.", busy=True)
        elif any(not np.isfinite(y).any() for y in out.values()):
            self.status.set("warning", "Without a positive median there is no ΔF/F, and no estimate. " + NOTE)
        else:
            self.status.set("ok", NOTE)
        self.row.place()
