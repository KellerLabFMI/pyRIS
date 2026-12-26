"""The mean response around each trigger, beside the traces of the page Data viewer: a plot for the ROIs of each channel, and one for the chosen signals of the
other devices. A trigger is the begin of a train of pulses of the stimulation, of a digital input, or an event.

The button is there when the recording has any of these. The user sets the baseline before the trigger; what is made of it: engine/responses.py. The choices are
kept in display.responses.
"""

from __future__ import annotations

import time

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import plot_pen

from ..engine.playback import Trace
from ..engine.responses import SETTINGS, SignalResponses, Window, frames_around, of_trace, triggers
from . import theme
from .detach import mark
from .ephys_traces import Row, name_of, nice

WORDS = ("Mean response around each trigger of the stimulation, of a digital input or an event, compared with a baseline before it. Beside the traces of the images "
         "and of the other signals.")
FIELDS = (  # key, name for screen readers, lowest value, words after the number, tooltip
    ("from_s", "Baseline from", 0.01, " s", "The baseline begins so long before each trigger. Its mean is what the response is compared with"),
    ("to_s", "Baseline to", 0.0, " s before", "The baseline ends so long before each trigger. 0: it goes up to the trigger"),
    ("before_s", "Shown before", 0.01, " s before", "The plots begin so long before the trigger"),
    ("after_s", "Shown after", 0.01, " s after", "The plots end so long after the trigger"),
    ("interval_s", "Minimum interval between stimuli", 0.0, " s", "A pulse is a trigger only if so much time has passed since the end of the one before it. So a train of "
                                                                "pulses counts once, from its first pulse on. Make it shorter than the pause between two pulses to count each "
                                                                "of them; 0: always every pulse"))
LONGEST_S = 300.0


class Responses(QtCore.QObject):
    def __init__(self, page):
        """page: the PlaybackPage."""
        super().__init__(page)
        self.page, self.state = page, page.engine.cfg["display"].setdefault("responses", {})
        for k, v in SETTINGS.items():
            self.state.setdefault(k, v)
        self.rows: list = []  # stim.rows.Row that can be the trigger
        self.at, self.pulses, self.late, self.window, self.problem = np.zeros(0), 0, 0, None, ""  # late: triggers with a pulse in their baseline
        self.plots: dict[int, pg.PlotWidget] = {}  # number of the channel
        self.of_images: dict = {}  # (channel, ROI): Response, as they are drawn
        self.of_signals: dict = {}  # (source, channel): Response
        self.scales: dict = {}  # (source, channel): height of its row, of signals under each other
        self.reader = SignalResponses(page.ephys.waits)
        self._drawn = self._drawn_signals = None
        self._next, self._read = 0.0, 0.0
        self.button = theme.icon_button("response", WORDS, lambda: None)
        self.button.setCheckable(True)
        self.button.setChecked(bool(self.state["on"]))
        self.button.clicked.connect(self._switched)
        self.button.hide()
        self.around = theme.ShortCombo(12)
        self.around.help = "What the triggers are. Of a train of pulses only the first one counts"
        self.around.setAccessibleName("Around")
        self.around.setMaximumWidth(220)
        self.around.activated.connect(lambda _i: self._set("around", self.around.currentText()))
        self.fields = {key: self._field(key, *rest) for key, *rest in FIELDS}
        f, self.status = self.fields, theme.Status()
        self.row = Row((theme.label("Around"), self.around, theme.label("Baseline"), f["from_s"], theme.label("to"), f["to_s"], theme.label("Shown"), f["before_s"],
                        f["after_s"], theme.label("Min. interval"), f["interval_s"]), self.status)
        self.row.hide()
        self.signals = self._plot("Responses of the signals")

    def _field(self, key: str, name: str, lowest: float, after: str, tip: str) -> QtWidgets.QDoubleSpinBox:
        box = QtWidgets.QDoubleSpinBox()
        box.setDecimals(2)
        box.setRange(lowest, LONGEST_S)
        box.setStepType(QtWidgets.QAbstractSpinBox.StepType.AdaptiveDecimalStepType)
        box.setSuffix(after)
        box.setKeyboardTracking(False)
        box.setAccessibleName(name)
        box.setToolTip(tip)
        box.setValue(float(self.state[key]))
        box.valueChanged.connect(lambda v: self._set(key, float(v)))
        return box

    def _plot(self, name: str) -> pg.PlotWidget:
        p = mark(pg.PlotWidget(), "Responses")
        p.part_name = name
        p.setMinimumHeight(90)
        p.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Ignored)
        p.setLabel("bottom", "Time from the trigger (s)")
        axis = p.getPlotItem().getAxis("left")
        axis.setWidth(70)
        axis.enableAutoSIPrefix(False)
        p.getPlotItem().getAxis("bottom").enableAutoSIPrefix(False)
        p.setMenuEnabled(False)
        p.setMouseEnabled(x=False, y=False)
        p.hideButtons()
        p.hide()
        return p

    def add_plot(self, k: int) -> pg.PlotWidget:
        """For the ROIs of this channel."""
        self.plots[k] = self._plot("Responses")
        return self.plots[k]

    # ------------------------------------------------------------------ what there is
    def open(self) -> None:
        """Another recording is on the screen. What there is of it comes with found()."""
        self.found(())

    def found(self, rows) -> None:
        """rows: the stimulation first, then digital inputs and events."""
        rows = [r for r in rows if len(r.on)]
        same = len(rows) == len(self.rows) and all(a.name == b.name and np.array_equal(a.on, b.on) for a, b in zip(rows, self.rows))
        self.rows = rows
        if same and rows:
            return
        self.around.clear()
        self.around.addItems(list(dict.fromkeys(r.name for r in rows)))
        self.around.setCurrentIndex(max(0, self.around.findText(self.state["around"])))
        self.button.setVisible(bool(rows))
        self._again()

    @property
    def on(self) -> bool:
        return bool(self.state["on"] and self.rows)

    def _switched(self, on: bool) -> None:
        self.state["on"] = bool(on)
        self._again()

    def _set(self, key: str, value) -> None:
        self.state[key] = value
        self._again()

    def _again(self) -> None:
        """After a change of the triggers or of a choice."""
        self.at, self.pulses, self.late, self.window, self.problem = np.zeros(0), 0, 0, None, ""
        if self.on:
            row = next(r for r in self.rows if r.name == self.around.currentText())
            self.pulses = len(row.on)
            try:
                self.window = Window.of(self.state)
                self.at, self.late = triggers(row.on, row.off, self.window)
            except ValueError as error:
                self.problem = str(error)
        for key in ("from_s", "to_s"):
            theme.set_error(self.fields[key], bool(self.problem))
        rec = self.page._rec
        frames = frames_around(self.at, rec.fps, rec.n, self.window)[0] if self._of_images() and self.window else ()
        self.page.player.set_also(np.unique(frames))
        self.of_images, self.of_signals, self._drawn, self._drawn_signals, self._next = {}, {}, None, None, 0.0
        if self.window is None:
            self.reader.forget()
            for p in (*self.plots.values(), self.signals):
                p.clear()
        self.show()
        self.tick()

    def _of_images(self) -> bool:
        """Without the frame rate nobody knows which frames are around a trigger."""
        rec = self.page._rec
        return rec is not None and bool(rec.movies) and rec.rate_known

    # ------------------------------------------------------------------ display
    def show(self) -> None:
        """After a change of what is shown beside it."""
        n = len(self.page._rec.movies) if self.page._rec else 0
        below = any(p.isVisibleTo(self.page.below) for p in self.page.ephys.plots.values())
        for k, p in self.plots.items():
            p.setVisible(self.on and k < n)
            p.showAxis("bottom", k == n - 1 and not below)
        self.signals.setVisible(self.on and below)
        self.row.setVisible(self.on)
        self.page.plots_box.setColumnStretch(self.page.RESPONSES, 2 if self.on else 0)

    def tick(self) -> None:
        """Called some times per second. Draws only what is new, and less often when that takes long."""
        now = time.perf_counter()
        if not self.on or now < self._next:
            return
        self._read = self._reading()  # before they are drawn: what is read meanwhile is not in them yet
        if self.window is not None:
            self._draw_images()
            self._draw_signals()
        self._words()
        self._next = now + 8 * (time.perf_counter() - now)

    def _traces(self) -> dict[tuple, Trace]:
        page = self.page
        if not self._of_images():
            return {}
        some = {(k, i): page.player.trace(k, page.regions[i]) for k in range(len(page._rec.movies)) for i in page._with_traces()}
        return {key: t for key, t in some.items() if t is not None and not t.error}

    def _draw_images(self) -> None:
        traces = self._traces()
        state = [(key, id(t), t.count) for key, t in traces.items()]
        if state == self._drawn:
            return
        self._drawn = state
        w, fps = self.window, self.page._rec.fps
        self.of_images = {key: of_trace(np.where(t.done, t.values, np.nan), fps, self.at, w) for key, t in traces.items()}
        for k, p in self.plots.items():
            if k < len(self.page._rec.movies):
                p.setLabel("left", f"{self.page._rec.movies[k].suffix} ΔF/F")
                self._draw(p, [(r, plot_pen(i), 0.0, 1.0) for (of, i), r in self.of_images.items() if of == k])

    def _draw_signals(self) -> None:
        e = self.page.ephys
        if not self.signals.isVisibleTo(self.page.below):
            self.reader.forget()
            return
        chosen = e.chosen
        filters = {what: f for what in chosen if (f := e.filter.of(e.filter_keys.get(what)))}
        self.reader.want(e.sources, chosen, filters, self.at, self.window)
        if (got := self.reader.take()) is not None:
            self.of_signals = got
        elif chosen == self._drawn_signals:
            return
        self._drawn_signals = chosen
        there, axis, p = {what: r for what in chosen if (r := self.of_signals.get(what))}, self.signals.getPlotItem().getAxis("left"), self.signals
        if len(chosen) == 1:
            axis.setTicks(None)
            name, unit = e.sources[chosen[0][0]].channels[chosen[0][1]]
            light = e.sources[chosen[0][0]].light(chosen[0][1])
            p.setLabel("left", f"{name} ΔF/F" if light else f"Change of {name}" + f" ({unit.replace('uV', 'µV')})" * bool(unit))
            self._draw(p, [(r, e._pen(what), 0.0, 1.0) for what, r in there.items()])
            return
        self.scales = self._measure(there)
        p.setLabel("left", "")
        axis.setTicks(e.names_of_rows(chosen, p))
        self._draw(p, [(r, e._pen(what, row), -row, self.scales[what]) for row, what in enumerate(chosen) if (r := there.get(what))], len(chosen))

    def _measure(self, there: dict) -> dict:
        """How high the row of each signal is. That of all electrodes of a board is the same."""
        out, boards = {}, {}
        for (k, c), r in there.items():
            seen = r.mean[np.isfinite(r.mean)]
            height = 2 * float(np.abs(seen).max()) if len(seen) else 0.0
            if self.page.ephys.sources[k].together(c):
                boards.setdefault(k, []).append(height)
            out[k, c] = height / 0.8 or 1.0
        boards = {k: nice(1.2 * float(np.median(heights))) for k, heights in boards.items()}
        return {(k, c): boards[k] if self.page.ephys.sources[k].together(c) else height for (k, c), height in out.items()}

    def _draw(self, plot, lines, rows: int = 0) -> None:
        """lines: (Response, pen, middle, height of 1). rows: so many lie under each other, 0: all have the same axis."""
        plot.clear()
        w, low, high = self.window, np.inf, -np.inf
        quiet = theme.current()
        base = pg.LinearRegionItem((-w.from_s, -w.to_s), movable=False, brush=pg.mkBrush(quiet.control), pen=pg.mkPen(None))
        base.setZValue(-20)
        plot.addItem(base, ignoreBounds=True)
        plot.addItem(pg.InfiniteLine(0, angle=90, pen=pg.mkPen(quiet.text2, width=1)), ignoreBounds=True)
        for r, pen, middle, height in lines:
            seen = np.isfinite(r.mean) & (r.t >= -w.before_s - 1e-9)
            t, y, error = r.t[seen], r.mean[seen] / height + middle, np.nan_to_num(r.error[seen]) / height
            if not len(t):
                continue
            color = pen.color()
            color.setAlpha(60)
            band = pg.FillBetweenItem(*(pg.PlotCurveItem(t, y + sign * error) for sign in (-1, 1)), brush=color)
            band.setZValue(-10)
            plot.addItem(band, ignoreBounds=True)
            theme.add_trace(plot, pen).setData(t, y)
            low, high = min(low, float((y - error).min())), max(high, float((y + error).max()))
        plot.setXRange(-w.before_s, w.after_s, padding=0)
        if rows:
            plot.setYRange(0.6 - rows, 0.6, padding=0)
        elif low <= high:
            room = max(0.05 * (high - low), 1e-9)
            plot.setYRange(low - room, high + room, padding=0)

    def _words(self) -> None:
        now = self._say()
        if now != getattr(self, "_said", None):
            self._said = now
            self.status.set(*now)
            self.row.place()

    def _say(self) -> tuple[str, str]:
        if self.problem:
            return "error", self.problem[0].upper() + self.problem[1:] + "."
        if self.reader.error:
            return "error", self.reader.error[0].upper() + self.reader.error[1:] + "."
        every, reading = len(self.at), self._read
        if reading < 1:
            if self.page.ephys.waits():
                return "idle", "The responses are read when the recording that runs has ended."
            return "busy", f"Reading the responses: {100 * reading:.0f} %"
        shown = [*self.of_images.values(), *(r for what, r in self.of_signals.items() if what in self.page.ephys.chosen and self.signals.isVisibleTo(self.page.below))]
        if not shown:
            return "idle", f"{every:,} trigger{'s' * (every != 1)}. Draw an ROI on the image, or choose a signal, to see its response."
        counts = {r.count for r in shown}
        most, least = max(counts), min(counts)
        words = [f"Mean of {most:,} trigger{'s' * (most != 1)} and its standard error, compared with the baseline (shaded)"]
        if self.pulses != every:
            words[0] += f"; {self.pulses:,} pulses in {every:,} train{'s' * (every != 1)}"
        if least < every:
            words.append(f"Up to {every - least:,} of {every:,} triggers are left out: too close to the start or the end, or without a baseline"
                         if len(counts) > 1 else f"{every - least:,} of {every:,} triggers are left out: too close to the start or the end, or without a baseline")
        e = self.page.ephys
        if len(e.chosen) > 1 and self.signals.isVisibleTo(self.page.below):
            words += [f"{name_of(s)}: {height:g} µV from one line to the next" for k, s in enumerate(e.sources)
                      if (height := next((h for (of, c), h in self.scales.items() if of == k and s.together(c)), 0))]
        if self.late:
            words.append(f"The baseline of {self.late:,} trigger{'s' * (self.late != 1)} has pulses of the train before in it: make it shorter")
        return "warning" if self.late or not most else "ok", ". ".join(words) + "."

    def _reading(self) -> float:
        """The share of all that is read."""
        page, share = self.page, self.reader.share
        if self._of_images() and self.window:
            for k in range(len(page._rec.movies)):
                for i in page._with_traces():
                    t = page.player.trace(k, page.regions[i])
                    if t is None or not t.error:
                        share = min(share, t.share(page.player.also) if t else 0.0)
        return share
