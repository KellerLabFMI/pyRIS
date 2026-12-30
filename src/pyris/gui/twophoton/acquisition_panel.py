"""What is recorded next: a time series, a z series, or both. What is chosen before an experiment stands in the settings (system_settings.py): file_box,
average_box and z_more. The positions of a z series are fine + coarse z, shown from the
origin of the stage; each of start, middle and stop can be set to where the stage is now, and gone to."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine import labformats
from ...engine.twophoton.devices import LOCKED
from ...engine.twophoton.scan import GALVOS, MOST_FRAMES, MOST_LINES, RESONANT, by_laser, input_mhz, pixel_time
from ...engine.twophoton.settings import pmt_name
from ...engine.twophoton.stage import depth
from .. import lab_lock, theme

TYPES = {"time": ("Time series", "time-series"), "z": ("Z series", "z-series"), "time_z": ("Time + z", "time-z-series")}
PLACES = {"start": ("Start", "z-start"), "middle": ("Middle", "z-middle"), "stop": ("Stop", "z-stop")}


def _number(lo, hi, value, suffix="", decimals=1, tip=""):
    w = QtWidgets.QDoubleSpinBox() if decimals else QtWidgets.QSpinBox()
    w.setRange(lo, hi)
    if decimals:
        w.setDecimals(decimals)
    w.setSuffix(suffix)
    w.setValue(value)
    w.setKeyboardTracking(False)
    w.setToolTip(tip)
    w.setFixedHeight(SIZE["control_height"])
    w.setMinimumWidth(60)
    return w


class _Icon(QtWidgets.QLabel):
    def __init__(self, name, words):
        super().__init__()
        self.setPixmap(theme.own_icon(name, "text_secondary").pixmap(18, 18))
        self.setToolTip(words)


class AcquisitionPanel(theme.Panel):
    changed = QtCore.Signal()  # a setting was changed: cfg is up to date

    def __init__(self, engine, problem):
        super().__init__("Next recording")
        self.engine, self.problem = engine, problem
        cfg = engine.cfg
        a, z = cfg["acquisition"], cfg["zseries"]
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])

        # ---- what
        self.kind = theme.ShortCombo()
        self.kind.help = ("Time series: frames at one depth for a given time. Z series: one stack, some frames at every depth from start to stop. "
                          "Time + z: stacks that are repeated, or a time series at every depth")
        for key, (words, name) in TYPES.items():
            self.kind.addItem(theme.own_icon(name), words, key)
        self.set_type(a["type"])
        self.kind.setAccessibleName("Kind of recording")

        self.across = QtWidgets.QPushButton("At several locations")  # in the panel of the locations
        self.across.setCheckable(True)
        self.across.setIcon(theme.own_icon("locations"))
        self.across.setToolTip("Open a table under the images: at which saved locations to record, and what at each of them. The stage goes to one, "
                               "records there, and goes on to the next.")

        # ---- time
        self.duration = _number(0.1, 86400, a["duration_s"], " s", tip="The recording ends by itself after this time")
        self.duration_cell = theme.form_field("Duration", self.duration)
        self.max_file = _number(0.1, 1440, cfg["storage"]["max_file_min"], " min",
                                tip="Longer recordings go on in a new file with its own stack ID"
                                    + (", after 2 s without images" if cfg["scanner"]["restart_for_each_file"] else ", without a gap") + ". Stacks are "
                                    "never divided unless one is longer. Switched on and off in Program settings, Storage.")
        v.addLayout(theme.side_by_side(theme.form_field("Kind", self.kind), self.duration_cell))
        self.file_box = theme.form_field("Longest file", self.max_file)
        self.average_box, self.z_more = QtWidgets.QWidget(), QtWidgets.QWidget()
        theme.set_aside(self, self.across, self.file_box, self.average_box, self.z_more)
        self.show_file_limit()
        self.layers_row = QtWidgets.QHBoxLayout()  # number of layers and the one that is shown: the window puts them here
        self.layers_row.setSpacing(SIZE["gap"])
        v.addLayout(self.layers_row)

        # ---- averaging and dwell time
        per_us = input_mhz(cfg) or 1.0
        self.dwell = _number(1 / per_us, max(1 / per_us, float(cfg["scan"]["turn_us"]) / 2), pixel_time(cfg), " µs", decimals=2,
                             tip="How long the beam stays on each pixel. Longer: less noise, fewer frames per second, more light on each place. "
                                 + ("It is a whole number of pulses of the laser." if by_laser(cfg) else "All samples of the PMTs during this time are averaged."))
        self.dwell.setSingleStep(1 / per_us)
        self.lines_avg = _number(1, MOST_LINES, int(a["line_average"]), " times", decimals=0,
                                 tip="Each line is scanned so many times in turn, and the mean is shown and saved. The frame rate falls by as much. "
                                     "The single scans are not kept.")
        self.frames_avg = _number(1, MOST_FRAMES, int(a["frame_average"]), " frames", decimals=0,
                                  tip="Each frame that is shown and saved is the mean of so many. The frame rate falls by as much. The single "
                                      "frames are not kept.")
        for w in (self.lines_avg, self.frames_avg):
            theme.word_at_lowest(w, "Off")
        self.dwell_cell = theme.form_field("Pixel dwell time", self.dwell)
        self.lines_cell, self.frames_avg_cell = theme.form_field("Line averaging", self.lines_avg), theme.form_field("Frame averaging", self.frames_avg)
        lay = theme.side_by_side(self.dwell_cell, self.lines_cell, self.frames_avg_cell)
        lay.setContentsMargins(0, 0, 0, 0)
        self.average_box.setLayout(lay)
        self.show_averaging()

        # ---- z
        self.z_box = QtWidgets.QWidget()
        zl = QtWidgets.QVBoxLayout(self.z_box)
        zl.setContentsMargins(0, 0, 0, 0)
        zl.setSpacing(SIZE["gap"])
        v.addWidget(self.z_box)
        more = QtWidgets.QVBoxLayout(self.z_more)
        more.setContentsMargins(0, 0, 0, 0)
        more.setSpacing(SIZE["gap"])
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(SIZE["gap"])
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(2, 1)
        self.at, self.set_btns, self.go_btns = {}, {}, {}
        for r, (key, (words, name)) in enumerate(PLACES.items()):
            grid.addWidget(_Icon(name, words), r, 0)
            grid.addWidget(theme.label(words), r, 1)
            box = self.at[key] = _number(-100000, 100000, 0, " µm", tip="z (fine + coarse), from the origin of the stage")
            theme.word_at_lowest(box, "not set")
            grid.addWidget(box, r, 2)
            self.set_btns[key] = theme.icon_button("set-here", {
                "start": "Set start to the present position", "stop": "Set stop to the present position",
                "middle": "Move the whole range so that its middle is the present position"}[key],
                lambda k=key: self._set_here(k))
            self.go_btns[key] = theme.icon_button("go-to", f"Go to {key}", lambda k=key: self._go(k))
            grid.addWidget(self.set_btns[key], r, 3)
            grid.addWidget(self.go_btns[key], r, 4)
            if key == "middle":
                box.setReadOnly(True)
                box.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
            else:
                box.editingFinished.connect(lambda k=key: self._typed(k))
        zl.addLayout(grid)
        self.step = _number(0.1, 1000, z["step_um"], " µm", tip="From one depth to the next. Smaller shows more of thin structures and takes longer")
        self.frames = _number(1, 100000, int(z["frames"]), decimals=0, tip="Frames that are saved at every depth")
        self.frames_cell = theme.form_field("Frames per depth", self.frames)
        self.depth_s = _number(0.1, 86400, z["depth_duration_s"], " s", tip="How long is recorded at each depth before the stage goes on")
        self.depth_s_cell = theme.form_field("Time per depth", self.depth_s)
        self.go_back = QtWidgets.QCheckBox("Return")
        self.go_back.setToolTip("Go back to the present position after the last depth")
        self.go_back.setChecked(bool(z["go_back"]))
        zl.addLayout(theme.side_by_side(theme.form_field("Step", self.step), self.frames_cell, self.depth_s_cell))

        # ---- both
        self.order = theme.ShortCombo()
        self.order.help = "The whole stack again and again, or one long recording at each depth"
        self.order.addItem("Repeat the stack", "stacks")
        self.order.addItem("Time series at each depth", "depths")
        self.order.setCurrentIndex(max(0, self.order.findData(z["order"])))
        self.repeats = _number(1, 100000, int(z["repeats"]), decimals=0, tip="How many times the stack is recorded")
        self.interval = _number(0, 86400, z["interval_s"], " s", tip="From the start of one stack to the start of the next. "
                                                                     "0: without a pause")
        self.repeats_cell = theme.form_field("Stacks", self.repeats)
        self.interval_cell = theme.form_field("One every", self.interval)
        self.both_box = QtWidgets.QWidget()
        lay = theme.side_by_side((theme.form_field("Order", self.order), 3), (self.repeats_cell, 2), (self.interval_cell, 2))
        lay.setContentsMargins(0, 0, 0, 0)
        self.both_box.setLayout(lay)
        more.addWidget(self.both_box)
        more.addWidget(self.go_back)

        # ---- compensation
        self.comp_power = QtWidgets.QCheckBox("Laser power follows depth")
        self.comp_power.setToolTip("From the value at start to the one at stop, exponentially with depth, because light is "
                                   "lost exponentially in tissue")
        self.comp_power.setChecked(bool(z["power_on"]))
        self.comp_gain = QtWidgets.QCheckBox("PMT gain follows depth")
        self.comp_gain.setToolTip("From the values at start to those at stop, in a straight line")
        self.comp_gain.setChecked(bool(z["gain_on"]))
        if engine.pmts_by_hand:
            self.comp_gain.hide()
        row = theme.side_by_side((self.comp_power, 0), (self.comp_gain, 0))
        row.addStretch(1)
        more.addLayout(row)
        self.comp_box = QtWidgets.QWidget()
        g = QtWidgets.QGridLayout(self.comp_box)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(SIZE["gap"])
        g.setVerticalSpacing(4)
        for c, words in enumerate(("Laser", *(pmt_name(cfg, k) for k in range(len(cfg["detectors"]))))):
            g.addWidget(theme.label(words), 0, c + 1)
        self.comp = {}
        for r, end in enumerate(("start", "stop")):
            g.addWidget(theme.label(f"At {end}"), r + 1, 0)
            power = _number(0, float(cfg["power"]["max_percent"]), z["power_percent"][r], " %", tip=f"Laser power at the {end} of the range")
            gains = [_number(0, float(cfg["detector"]["max_percent"]), z["gain_percent"][r][k], " %", tip=f"Gain of this detector at the {end} of the range")
                     for k in range(len(cfg["detectors"]))]
            for c, w in enumerate((power, *gains)):
                g.addWidget(w, r + 1, c + 1)
                g.setColumnStretch(c + 1, 1)
                w.editingFinished.connect(self._changed)
            g.addWidget(theme.icon_button("set-here", f"Use the present power and gain at {end}",
                                          lambda e=end: self._present(e)), r + 1, 2 + len(gains))
            self.comp[end] = (power, gains)
        more.addWidget(self.comp_box)

        self.words = theme.ElidedLabel()
        v.addWidget(self.words)
        self.status = theme.StatusList(short=True)
        v.addWidget(self.status)
        for w in (self.duration, self.max_file, self.step, self.frames, self.depth_s,
                  self.repeats, self.interval, self.dwell, self.lines_avg, self.frames_avg):
            w.editingFinished.connect(self._changed)
            w.valueChanged.connect(self._changed)
        for w in (self.order, self.kind):
            w.currentIndexChanged.connect(self._changed)
        for w in (self.go_back, self.comp_power, self.comp_gain):
            w.toggled.connect(self._changed)
        self.show_places()
        self._show_rows()

    def show_averaging(self) -> None:
        """What these mirrors can do and Settings, Averaging, allows."""
        on, mirrors = self.engine.cfg["averaging"], self.engine.cfg["scan"]["mirrors"]
        shown = {self.dwell_cell: mirrors == GALVOS, self.lines_cell: mirrors == RESONANT and bool(on["lines"]), self.frames_avg_cell: bool(on["frames"])}
        for cell, yes in shown.items():
            cell.setVisible(yes)
        self.average_box.setVisible(any(shown.values()))

    def show_file_limit(self) -> None:
        """The longest file, or "No limit" if that is chosen in Settings."""
        storage, w = self.engine.cfg["storage"], self.max_file
        on = storage["limit_file"]
        w.blockSignals(True)
        theme.word_at_lowest(w, "" if on else "No limit")
        w.setMinimum(0.1 if on else 0)
        w.setValue(float(storage["max_file_min"]) if on else 0)
        w.setEnabled(on and not self._limit_fixed())
        w.blockSignals(False)

    def _limit_fixed(self) -> bool:
        fixed = labformats.fixed(self.engine.cfg, "storage", "max_file_min")
        if fixed:
            self.max_file.setToolTip(lab_lock.WORDS)
        return fixed

    # ------------------------------------------------------------------ values
    @property
    def type(self) -> str:
        return self.kind.currentData()

    def set_type(self, key: str) -> None:
        self.kind.setCurrentIndex(max(0, self.kind.findData(key)))

    def store(self) -> None:
        """The fields into cfg."""
        a, z = self.engine.cfg["acquisition"], self.engine.cfg["zseries"]
        a.update(type=self.type, duration_s=self.duration.value())
        if self.engine.cfg["storage"]["limit_file"] and not self._limit_fixed():
            self.engine.cfg["storage"]["max_file_min"] = self.max_file.value()
        dwell = None if self.engine.cfg["scan"]["mirrors"] != GALVOS or abs(self.dwell.value() - pixel_time(self.engine.cfg)) < 0.005 else self.dwell.value()
        chosen = self.lines_avg.value(), self.frames_avg.value()
        if dwell is not None or chosen != (a["line_average"], a["frame_average"]):
            self.engine.set_averaging(*chosen, dwell)
        z.update(step_um=self.step.value(), frames=self.frames.value(), depth_duration_s=self.depth_s.value(),
                 go_back=self.go_back.isChecked(), order=self.order.currentData(), repeats=self.repeats.value(),
                 interval_s=self.interval.value(), power_on=self.comp_power.isChecked(), gain_on=self.comp_gain.isChecked(),
                 power_percent=[self.comp[e][0].value() for e in ("start", "stop")],
                 gain_percent=[[w.value() for w in self.comp[e][1]] for e in ("start", "stop")])

    def _changed(self, *_):
        self._show_rows()
        self.store()
        self.changed.emit()

    def _show_rows(self):
        kind, by_depth = self.type, self.order.currentData() == "depths"
        self.z_box.setVisible(kind != "time")
        self.duration_cell.setVisible(kind == "time")
        series = kind == "time_z" and by_depth
        self.repeats_cell.setVisible(not series)
        self.interval_cell.setVisible(not series)
        self.frames_cell.setVisible(not series)
        self.depth_s_cell.setVisible(series)
        power, gain = self.comp_power.isChecked(), self.comp_gain.isChecked()
        self.comp_box.setVisible(power or gain)
        for p, gains in self.comp.values():
            p.setEnabled(power)
            for w in gains:
                w.setEnabled(gain)

    # ------------------------------------------------------------------ start, middle, stop
    def _origin(self) -> float:
        return depth(self.engine.map.origin)

    def _absolute(self, key) -> float | None:
        z = self.engine.cfg["zseries"]
        a, b = z["start_um"], z["stop_um"]
        if key == "middle":
            return None if a is None or b is None else (a + b) / 2
        return a if key == "start" else b

    def show_places(self):
        """Also after a new origin."""
        for key, box in self.at.items():
            v = self._absolute(key)
            box.blockSignals(True)
            box.setValue(box.minimum() if v is None else v - self._origin())  # the minimum is shown as "not set"
            box.blockSignals(False)

    def _typed(self, key):
        v = self.at[key].value()
        self.engine.cfg["zseries"][f"{key}_um"] = None if v == self.at[key].minimum() else v + self._origin()
        self.show_places()
        self.changed.emit()

    def _set_here(self, key):
        z, at = self.engine.cfg["zseries"], self.engine.position()
        now = depth(at)  # fine + coarse
        if "z_fine" not in at:
            return self.problem("The stage gives no position.")
        if key == "middle":
            by = now - self._absolute("middle")
            z["start_um"] += by
            z["stop_um"] += by
        else:
            z[f"{key}_um"] = now
        self.show_places()
        self.changed.emit()

    def _go(self, key):
        try:
            self.engine.go_to_z(self._absolute(key))
        except Exception as error:
            self.problem(str(error))

    def _present(self, end):
        links = self.engine.links
        power, gains = self.comp[end]
        power.setValue(links["power"].state.get("percent", power.value()))
        for w, g in zip(gains, links["detector"].state.get("gain", [])):
            w.setValue(g)
        self._changed()

    # ------------------------------------------------------------------ state
    def show_plan(self, scan, plan):
        if self.across.isChecked():
            self.words.setText("For new locations, see the table",
                               detail="The table below the images says what is recorded. A new location gets the settings from here, and Take "
                                      "present gives them to the selected ones.")
            self.status.set_rows([])
            return
        if scan is None:
            self.words.setText("")
        else:
            text = f"{plan.rounds:,} frames"
            if plan.uses_z and plan.depths:
                text = f"{len(plan.depths)} depths, {text}"
            minutes = plan.seconds / 60
            text += f", {'about ' if plan.uses_z else ''}" + (f"{plan.seconds:.1f} s" if minutes < 2 else f"{minutes:.1f} min")
            text += f", {len(plan.files)} files" if len(plan.files) > 1 else ""
            per = " per channel, layer and laser" if scan.layers > scan.lasers > 1 else " per channel and laser" if scan.lasers > 1 else " per channel and layer" if scan.layers > 1 else " per channel"
            self.words.setText(text, detail=text + ". Frames are counted" + per + (f", each the mean of {scan.frame_average}." if scan.frame_average > 1 else "."))
        self.status.set_rows([("error", e) for e in plan.errors] + [("warning", w) for w in plan.warnings])

    def update_state(self):
        free = self.engine.state != "recording" and not self.engine.tour.busy
        there = self.engine.links["stage"].connected
        for key in PLACES:
            known = self._absolute(key) is not None
            self.set_btns[key].setEnabled(free and there and (key != "middle" or known))
            self.go_btns[key].setEnabled(free and there and known)
        theme.lock(self.go_btns.values(), LOCKED if self.engine.stage_locked else "")
        for w in (self.kind, self.across, self.duration, self.max_file, *self.at.values(),
                  self.step, self.frames, self.depth_s, self.order, self.repeats, self.interval,
                  self.comp_power, self.comp_gain, self.go_back, self.comp_box, self.average_box):
            w.setEnabled(free)
        self.max_file.setEnabled(free and self.engine.cfg["storage"]["limit_file"] and not self._limit_fixed())
        if free:
            self._show_rows()
