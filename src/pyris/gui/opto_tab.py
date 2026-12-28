"""Opto tab: the camera image (live, or a max / mean projection of the last seconds) with the
targets drawn on it, the target list and the stimulation sequence.

The image here uses only the preview frames the display already gets (never the camera queues
or the files), so looking at it cannot slow or change an acquisition."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import asdict, fields
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from ..engine import opto as opto_mod
from ..engine.config import top_count
from ..engine.optics import wavelength_color
from ..engine.stim.rows import source_nm
from .borders import SIDE, UP, Borders
from .detach import seen
from .image_panel import TARGET_COLORS, ImagePanel
from . import tables, theme
from .reset_view import ResetView

# column of a plan: its heading
T_HEADS = {"name": "Name", "shape": "Shape", "x": "x (px)", "y": "y (px)", "z_um": "Depth (µm)", "radius": "Radius (px)", "width": "Width (px)", "height": "Height (px)",
           "fill": "Fill", "spacing_px": "Spacing (px)"}
E_HEADS = {"start_s": "Start (s)", "targets": "Targets", "pulse_ms": "Pulse (ms)", "freq_hz": "Frequency (Hz)", "n_pulses": "Pulses",
           "power_mw": "Power (mW)", "repeats": "Repeats", "repeat_interval_s": "Repeat every (s)", "dwell_us": "Dwell (µs)", "label": "Label"}
T_COLS, E_COLS = list(T_HEADS), list(E_HEADS)


def projection(frames, mode: str) -> np.ndarray:
    """The "max" or "mean" of frames of the same size, in their own data type (float would count as ΔF/F). Some lines of all frames at a
    time: they stay in the fast memory of the processor, and no copy of all frames is made."""
    first = frames[0]
    out = np.empty_like(first)
    for y in range(0, len(first), 32):
        lines = slice(y, y + 32)
        if mode == "max":
            top = first[lines].copy()
            for f in frames[1:]:
                np.maximum(top, f[lines], out=top)
            out[lines] = top
        else:
            total = np.zeros(first[lines].shape, np.int64 if first.dtype.itemsize > 2 else np.int32)  # enough for 30,000 frames
            for f in frames:
                total += f[lines]
            out[lines] = np.rint(total / len(frames))
    return out


class OptoTab(QtWidgets.QWidget):
    aspect = 1.0  # height / width in pixels of something round

    changed = QtCore.Signal()  # targets changed (redraw overlays)
    place_requested = QtCore.Signal(str)  # shape to place with the next click on camera 1

    live_requested = QtCore.Signal(bool)  # True: start Live view, False: stop it
    IMAGE = "Camera image"

    def __init__(self, engine, parent=None, targets: bool = True):
        """targets False: a laser without a scan head lights the whole field, so events have only times and pulses."""
        super().__init__(parent)
        self.engine = engine
        self.with_targets = targets
        self._busy = False
        outer = QtWidgets.QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        outer.addWidget(columns)

        # --- image to place targets on
        ip = theme.Panel(self.IMAGE)
        il = theme.body_layout(ip)
        bar = QtWidgets.QHBoxLayout()
        self.image_bar = bar
        self.live_btn = QtWidgets.QPushButton("Live")
        self.live_btn.setCheckable(True)
        self.live_btn.setToolTip("Start or stop Live view (the same as Live on the Imaging page)")
        self.live_btn.clicked.connect(lambda on: self.live_requested.emit(on))
        self.view_mode = QtWidgets.QComboBox()
        self.view_mode.addItem("Live frame", "live")
        self.view_mode.addItem("Max projection", "max")
        self.view_mode.addItem("Mean projection", "mean")
        self.view_mode.setCurrentIndex(1)
        self.view_mode.setToolTip("Max projection shows every place that lit up in the last seconds")
        self.window_s = QtWidgets.QDoubleSpinBox()
        self.window_s.setRange(0.5, 30.0)
        self.window_s.setValue(3.0)
        self.window_s.setSuffix(" s")
        self.window_s.setDecimals(1)
        self.window_s.setToolTip("Projection over the frames shown in this many seconds")
        self.freeze = QtWidgets.QCheckBox("Hold")
        self.freeze.setToolTip("Keep the current image while you place targets")
        self.clear_btn = QtWidgets.QPushButton("Clear")
        self.clear_btn.setToolTip("Start the projection again")
        self.clear_btn.clicked.connect(self.clear_stack)
        for w in (self.live_btn, self.view_mode, self.window_s, self.freeze, self.clear_btn):
            bar.addWidget(w)
        bar.addStretch(1)
        self.stack_label = QtWidgets.QLabel("")
        self.stack_label.setProperty("kind", "secondary")
        bar.addWidget(self.stack_label)
        il.addLayout(bar)
        self.images = self._make_images()  # one for each channel that is shown; the targets are on the first one
        self.image = self.images[0]
        for k, w in enumerate(self.images):
            il.addWidget(w, 1 if k == 0 else 0)
        self.hint = theme.label("Start Live, then add a target and click on the image. Drag targets to move them." if targets else
                                "No scan head: the opto laser lights the whole field.", wrap=True)
        il.addWidget(self.hint)
        columns.add(ip, share=3)
        self._stacks = [deque() for _ in self.images]  # (time, frame) of recent preview frames
        self._roi = None
        self._last_draw = 0.0
        self.view_mode.currentIndexChanged.connect(self._redraw)
        self.window_s.valueChanged.connect(self._redraw)

        rows = columns.add(Borders(UP, "rows"), share=2)

        # --- targets
        tg = theme.Panel("Targets")
        tl = self.target_body = theme.body_layout(tg)
        self.target_panel = tg
        row = self.target_row = QtWidgets.QHBoxLayout()
        for shape, text in (("point", "Add point"), ("circle", "Add circle"), ("rect", "Add rectangle")):
            b = QtWidgets.QPushButton(text)
            b.setToolTip("Then click on the live image to place it. " + ("The laser stands still there" if shape == "point" else "The laser scans its area"))
            b.clicked.connect(lambda _, s=shape: self.place_requested.emit(s))
            row.addWidget(b)
        self.del_target = QtWidgets.QPushButton("Delete target")
        self.del_target.setToolTip("Deletes the chosen target")
        self.del_target.clicked.connect(self._delete_target)
        self.aim_btn = QtWidgets.QPushButton("Aim galvos here")
        self.aim_btn.setToolTip("Sends the mirrors to the chosen target. The laser stays off")
        self.aim_btn.clicked.connect(self._aim)
        self.test_btn = QtWidgets.QPushButton("Test pulse 50 ms")
        self.test_btn.setToolTip("One pulse on the selected target, timed by the board, at the power of the target's "
                                 "first event (without an event: the laser power on the Calibration page)")
        self.test_btn.clicked.connect(self._test_pulse)
        row.addWidget(self.del_target)
        row.addWidget(self.aim_btn)
        row.addWidget(self.test_btn)
        tl.addLayout(row)
        self.tt = QtWidgets.QTableWidget()
        tables.set_up(self.tt, T_HEADS.values(), [T_HEADS[k] for k in T_COLS if k not in ("name", "shape", "fill")])
        self.tt.setColumnHidden(T_COLS.index("z_um"), True)  # only holograms reach other depths
        self.tt.itemChanged.connect(self._targets_edited)
        self.tt.itemSelectionChanged.connect(self.changed.emit)
        tl.addWidget(self.tt)
        rows.add(tg, share=2)
        tg.setVisible(targets)

        # --- events
        eg = theme.Panel("Stimulation sequence")
        el = self.event_body = theme.body_layout(eg)
        row = self.event_row = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton("Add event")
        add.setToolTip("Times count from the first frame.")
        add.clicked.connect(self._add_event)
        dele = QtWidgets.QPushButton("Delete events")
        dele.setToolTip("Deletes the chosen rows of the sequence")
        dele.clicked.connect(self._delete_events)
        gen = QtWidgets.QPushButton("Generate sequence…")
        gen.setToolTip("Makes many events at once, at regular or given times")
        gen.clicked.connect(self._generate)
        load = QtWidgets.QPushButton("Load plan…")
        load.setToolTip("Reads targets and events from a file that was saved here")
        load.clicked.connect(self._load)
        save = QtWidgets.QPushButton("Save plan…")
        save.setToolTip("Writes targets and events to a file, to use them again")
        save.clicked.connect(self._save)
        check = QtWidgets.QPushButton("Check plan")
        check.setToolTip("Tests whether laser, mirrors and board can do this sequence. Nothing is switched on")
        check.clicked.connect(self.check)
        for b in (add, dele, gen, load, save, check):
            row.addWidget(b)
        el.addLayout(row)
        self.et = QtWidgets.QTableWidget()
        tables.set_up(self.et, E_HEADS.values(), [E_HEADS[k] for k in E_COLS if k not in ("targets", "label")], count=True)
        self.et.itemChanged.connect(self._events_edited)
        for table in (self.tt, self.et):  # every heading can be read in full
            table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        tables.widen(self.tt, T_COLS.index("name"))
        self.et.horizontalHeader().setStretchLastSection(True)
        for k in () if targets else ("targets", "dwell_us"):
            self.et.setColumnHidden(E_COLS.index(k), True)
        el.addWidget(self.et)
        self.result = theme.Status()
        el.addWidget(self.result)
        self.plot = pg.PlotWidget()
        self.plot.setLabel("bottom", "Time from the first frame (s)")
        self.plot.setLabel("left", "Target" if targets else "Whole field")
        self.plot.setMaximumHeight(170)
        self.reset = ResetView(self._whole)
        self.reset.add(self.plot)
        el.addWidget(self.plot)
        rows.add(eg, share=3)
        self.refresh()

    # ------------------------------------------------------------ what depends on the engine
    def _make_images(self) -> list[ImagePanel]:
        e = self.engine
        first = e.installed[0]
        panel = ImagePanel(f"{e.cfg['cameras'][first]['suffix']} · camera {first}", (e.sensor.width, e.sensor.height), corner_thumbnail=True)
        panel.set_top_count(top_count(e.cfg))
        return [panel]

    def _expand(self, duration_s):
        """(laser segments [(on, off, target)], ticks per second, errors, words about the plan)"""
        sched = self.engine.plan()
        if duration_s is None:
            duration_s = float(self.engine.cfg["acquisition"]["duration_s"])
        table, errors = self.engine.expand_opto(sched, duration_s)
        rate = sched.sample_rate_hz
        words = (f"{len(table.log)} laser segments, power {table.powers_used} mW, last pulse at "
                 f"{(table.laser_off.max() / rate if len(table.laser_off) else 0):.2f} s "
                 f"(recording {duration_s:.1f} s at {sched.fps:.2f} Hz)")
        return [(row[0], row[1], row[5]) for row in table.log], rate, errors, words

    def pulses(self) -> tuple[list, list]:
        """(on, off) of all pulses in s, for the Stim page."""
        rows, rate, _, _ = self._expand(None)
        return [r[0] / rate for r in rows], [r[1] / rate for r in rows]

    # ------------------------------------------------------------ image
    def add_frame(self, frame, roi, binning, info, running: bool, k: int = 0):
        """A preview frame for the k-th image (called by the window's display timer)."""
        if self.freeze.isChecked():
            return
        now = time.perf_counter()
        key = (tuple(roi), binning, frame.shape)
        if key != self._roi:  # region or binning changed: a projection over both would be wrong
            for stack in self._stacks:
                stack.clear()
            self._roi = key
            self.image.set_region(roi)
        stack = self._stacks[k]
        stack.append((now, frame))
        while stack and now - stack[0][0] > float(self.window_s.value()):
            stack.popleft()
        self._info = info
        if seen(self) and now - self._last_draw > (0.05 if self.view_mode.currentData() == "live" else 0.25):
            self._redraw()

    def showEvent(self, ev):
        super().showEvent(ev)
        self._redraw()

    def _redraw(self):
        if self._roi is None:
            return
        self._last_draw = time.perf_counter()
        for image, stack in zip(self.images, self._stacks):
            if stack:
                self._project(image, stack)

    def _project(self, image, stack):
        mode = self.view_mode.currentData()
        frames = [f for _, f in stack]
        if mode == "live" or len(frames) == 1:
            img = frames[-1]
        else:
            img = projection(frames, mode)
        roi, binning, _ = self._roi
        image.show_frame(img, list(roi), binning, getattr(self, "_info", None))
        n = len(frames)
        self.stack_label.setText("live frame" if mode == "live" else
                                 f"{mode} of {n} frames, {stack[-1][0] - stack[0][0]:.1f} s")

    def clear_stack(self):
        for stack in self._stacks:
            if stack:
                last = stack[-1]
                stack.clear()
                stack.append(last)
        self._redraw()

    def set_running(self, running: bool):
        self.live_btn.blockSignals(True)
        self.live_btn.setChecked(running)
        self.live_btn.setText("Stop" if running else "Live")
        self.live_btn.blockSignals(False)

    # ------------------------------------------------------------ helpers
    @property
    def plan(self):
        return self.engine.opto_plan

    def selected_target(self):
        rows = sorted({i.row() for i in self.tt.selectedIndexes()})
        return rows[0] if rows else None

    def refresh(self):
        self._busy = True
        self.tt.setRowCount(len(self.plan.targets))
        for r, t in enumerate(self.plan.targets):
            d = asdict(t)
            for c, k in enumerate(T_COLS):
                v = d[k]
                item = QtWidgets.QTableWidgetItem(f"{v:.1f}" if isinstance(v, float) else str(v))
                if k == "name":
                    item.setForeground(pg.mkColor(TARGET_COLORS[r % len(TARGET_COLORS)]))
                self.tt.setItem(r, c, item)
        self.et.setRowCount(len(self.plan.events))
        for r, e in enumerate(self.plan.events):
            d = asdict(e)
            for c, k in enumerate(E_COLS):
                v = d[k]
                text = ", ".join(v) if k == "targets" else str(v)
                self.et.setItem(r, c, QtWidgets.QTableWidgetItem(text))
        self._busy = False
        self.changed.emit()

    def add_target(self, shape: str, x: float, y: float):
        n = 1
        names = {t.name for t in self.plan.targets}
        while f"T{n}" in names:
            n += 1
        t = opto_mod.OptoTarget(f"T{n}", shape, x, y, aspect=self.aspect)
        if shape == "circle":
            t.radius, t.fill = 60.0, "spiral"
        elif shape == "rect":
            t.width, t.height, t.fill = 120.0, 120.0 * self.aspect, "grid"
        self.plan.targets.append(t)
        self.refresh()
        self.tt.selectRow(len(self.plan.targets) - 1)

    def target_moved(self, i, x, y, size):
        t = self.plan.targets[i]
        t.x, t.y = float(x), float(y)
        if size is not None:
            if t.shape == "circle":
                t.radius = float(min(size[0], size[1] / t.aspect) / 2)
            else:
                t.width, t.height = float(size[0]), float(size[1])
        self.refresh()

    @staticmethod
    def _number(text: str) -> float:
        value = float(text)
        if not np.isfinite(value):
            raise ValueError(f"{text} is not a number that can be used here")
        return value

    def _targets_edited(self, item):
        if self._busy:
            return
        r, k = item.row(), T_COLS[item.column()]
        t = self.plan.targets[r]
        try:
            old = getattr(t, k)
            value = item.text().strip()
            if k == "name":
                if not value or any(o.name == value for o in self.plan.targets if o is not t):
                    raise ValueError(f"There is another target named {value}." if value else "A target needs a name.")
                for e in self.plan.events:
                    e.targets = [value if n == old else n for n in e.targets]
                setattr(t, k, value)
            elif k == "shape":
                if value not in opto_mod.SHAPES:
                    raise ValueError(f"shape is one of {opto_mod.SHAPES}")
                setattr(t, k, value)
            elif k == "fill":
                if value not in opto_mod.FILLS:
                    raise ValueError(f"fill is one of {opto_mod.FILLS}")
                setattr(t, k, value)
            else:
                setattr(t, k, self._number(value))
        except ValueError as error:
            self.result.set("error", str(error))
        self.refresh()

    def _delete_target(self):
        i = self.selected_target()
        if i is None:
            return
        name = self.plan.targets[i].name
        del self.plan.targets[i]
        for e in self.plan.events:
            e.targets = [n for n in e.targets if n != name]
        self.refresh()

    def _add_event(self):
        last = max([e.end_s() for e in self.plan.events], default=0.0)
        names = [] if not self.with_targets else [self.plan.targets[self.selected_target()].name] if self.selected_target() is not None else \
            [t.name for t in self.plan.targets[:1]]
        self.plan.events.append(opto_mod.StimEvent(start_s=round(last + 2.0, 3), targets=names))
        self.refresh()

    def _delete_events(self):
        rows = sorted({i.row() for i in self.et.selectedIndexes()}, reverse=True)
        for r in rows:
            del self.plan.events[r]
        self.refresh()

    def _events_edited(self, item):
        if self._busy:
            return
        r, k = item.row(), E_COLS[item.column()]
        e = self.plan.events[r]
        types = {f.name: f.type for f in fields(opto_mod.StimEvent)}
        try:
            text = item.text().strip()
            if k == "targets":
                e.targets = [s.strip() for s in text.split(",") if s.strip()]
            elif k == "label":
                e.label = text
            elif types[k] in ("int", int):
                setattr(e, k, int(self._number(text)))
            else:
                setattr(e, k, self._number(text))
        except ValueError as error:
            self.result.set("error", str(error))
        self.refresh()

    def _generate(self):
        dlg = SequenceDialog([t.name for t in self.plan.targets] if self.with_targets else None, self)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        v = dlg.values()
        evs = opto_mod.make_sequence(v.pop("targets"), v.pop("start_s"), v.pop("interval_s"), v.pop("repeats"),
                                     v.pop("order"), v.pop("seed"), v.pop("times"), **v)
        if dlg.replace.isChecked():
            self.plan.events = evs
        else:
            self.plan.events.extend(evs)
        self.refresh()
        self.check()

    def _load(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Load opto plan", "", "YAML (*.yaml *.yml)")
        if path:
            try:
                p = opto_mod.OptoPlan.load(path)
            except Exception as error:  # any file can be chosen
                self.result.set("error", f"{Path(path).name} is not a stimulation plan: {error}")
                return
            aimed = not self.with_targets and any(e.targets for e in p.events)
            if not self.with_targets:
                p.targets = []
                for e in p.events:
                    e.targets = []
            self.plan.name, self.plan.targets, self.plan.events = p.name, p.targets, p.events
            self.refresh()
            if aimed:
                self.result.set("warning", "The targets of this plan are left out: without a scan head every event lights the whole "
                                "field.")

    def _save(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save opto plan", f"{self.plan.name}.yaml",
                                                        "YAML (*.yaml)")
        if path:
            try:
                self.plan.save(path)
            except OSError as error:
                self.result.set("error", f"The plan could not be saved: {error}")

    def _aim(self):
        i = self.selected_target()
        if i is None:
            return
        t = self.plan.targets[i]
        try:
            v = self.engine.aim_pixel(t.x, t.y)
            self.result.setText(f"Galvos at {v[0]:.3f}, {v[1]:.3f} V (laser closed).")
        except Exception as error:
            self.result.set("error", str(error))

    def _test_pulse(self):
        i = self.selected_target()
        if i is None:
            return
        t = self.plan.targets[i]
        try:
            power = next((e.power_mw for e in self.plan.events if t.name in e.targets),
                         float(self.engine.cfg["calibration"]["laser_power_mw"]))
            self.engine.laser_pulse(t.x, t.y, 0.05, power)
            self.result.setText(f"Test pulse on {t.name}: 50 ms at {power:g} mW.")
        except Exception as error:
            self.result.set("error", str(error))

    def _whole(self):
        """All events and targets."""
        self.plot.enableAutoRange(axis="x")
        self.plot.setYRange(0, max(1, len(self.plan.targets) if self.with_targets else 1))

    def check(self, duration_s=None):
        rows, rate, errors, words = self._expand(duration_s)
        self.plot.clear()
        names = [t.name for t in self.plan.targets] if self.with_targets else [""]
        self.plot.getAxis("left").setTicks([[(k + 0.4, n) for k, n in enumerate(names)]])
        if not self.reset.changed:  # a zoom stays while the events are edited
            self._whole()
        nm = None if self.with_targets else source_nm(self.engine.cfg, "opto")  # with targets the colours say which one it is, as in the image
        for k, name in enumerate(names):
            color = wavelength_color(nm) if nm else TARGET_COLORS[k % len(TARGET_COLORS)]
            segs = [(a, b) for a, b, target in rows if target == name]
            if not segs:
                continue
            xs, ys = [], []
            for a, b in segs:
                xs += [a / rate, a / rate, b / rate, b / rate, np.nan]
                ys += [k, k + 0.8, k + 0.8, k, np.nan]
            self.plot.plot(xs, ys, pen=pg.mkPen(color, width=1.5), connect="finite")
        if errors:
            self.result.set("error", "<br>".join(errors))
        elif self.plan.events:
            self.result.set("ok", f"OK: {len(self.plan.events)} events, {words}.")
        else:
            self.result.setText("No stimulation planned.")
        return errors


class SequenceDialog(QtWidgets.QDialog):
    def __init__(self, names, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Generate a stimulation sequence")
        form = self.form = QtWidgets.QFormLayout(self)
        self.targets = QtWidgets.QListWidget()
        self.targets.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.MultiSelection)
        for n in names or []:
            self.targets.addItem(n)
            self.targets.item(self.targets.count() - 1).setSelected(True)
        self.order = QtWidgets.QComboBox()
        self.order.setToolTip("Sequential: as in the list. Random: another order in each block")
        self.order.addItems(["sequential", "random"])
        if names is not None:
            form.addRow("Targets (one event each)", self.targets)
            form.addRow("Order in each block", self.order)

        def spin(v, lo, hi, tip, dec=3, step=1.0):
            s = QtWidgets.QDoubleSpinBox()
            s.setToolTip(tip)
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setSingleStep(step)
            s.setValue(v)
            return s

        self.start = spin(5.0, 0, 1e5, "Counted from the first frame of the recording")
        self.interval = spin(10.0, 0.01, 1e5, "From the start of one event to the start of the next")
        self.repeats = QtWidgets.QSpinBox()
        self.repeats.setToolTip("How many times all of this is given")
        self.repeats.setRange(1, 10000)
        self.repeats.setValue(5)
        self.seed = QtWidgets.QSpinBox()
        self.seed.setToolTip("The same number gives the same random order again")
        self.seed.setRange(0, 2 ** 31 - 1)
        self.pulse = spin(10.0, 0.01, 1e4, "How long the laser is on for each pulse")
        self.freq = spin(20.0, 0.01, 1000, "How fast the pulses of an event follow each other")
        self.npulses = QtWidgets.QSpinBox()
        self.npulses.setToolTip("How many pulses each event has")
        self.npulses.setRange(1, 100000)
        self.npulses.setValue(20)
        self.power = spin(5.0, 0, 1000, "Power of the laser during a pulse. More than the limit in Settings is refused")
        self.at = QtWidgets.QLineEdit()
        self.at.setPlaceholderText("for example 5, 12.5, 40")
        self.at.setToolTip("Start of every event, in seconds from the first frame. Empty: at a regular interval, as below."
                           + (" The targets take turns." if names else ""))
        self.at.textChanged.connect(self._times_changed)
        for label, w in (("Events at these times (s)", self.at), ("or first event at (s)", self.start),
                         ("Interval between events (s)", self.interval),
                         ("Blocks (each target once per block)" if names is not None else "Number of events", self.repeats),
                         *([("Random seed", self.seed)] if names is not None else []),
                         ("Pulse width (ms)", self.pulse), ("Pulse frequency (Hz)", self.freq),
                         ("Pulses per event", self.npulses), ("Power (mW)", self.power)):
            form.addRow(label, w)
        self.replace = QtWidgets.QCheckBox("Replace the current events")
        self.replace.setToolTip("Off: the new events are added to those that are there")
        self.replace.setChecked(True)
        form.addRow(self.replace)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                        | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        self.ok = bb.button(QtWidgets.QDialogButtonBox.StandardButton.Ok)
        self.ok.setToolTip("Puts these events into the table")
        bb.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setToolTip(theme.LEAVE)
        form.addRow(bb)

    def times(self) -> list[float] | None:
        """None: something in the list is not a time."""
        try:
            out = sorted(float(t) for t in self.at.text().replace(";", " ").replace(",", " ").split())
        except ValueError:
            return None
        return out if all(0 <= t < 1e6 for t in out) else None

    def _times_changed(self):
        t = self.times()
        theme.set_error(self.at, t is None)
        self.ok.setEnabled(t is not None)
        for w in (self.start, self.interval, self.repeats):
            w.setEnabled(t == [])

    def values(self) -> dict:
        return {"targets": [i.text() for i in self.targets.selectedItems()], "start_s": self.start.value(),
                "interval_s": self.interval.value(), "repeats": self.repeats.value(),
                "order": self.order.currentText(), "seed": self.seed.value(), "times": self.times(),
                "pulse_ms": self.pulse.value(),
                "freq_hz": self.freq.value(), "n_pulses": self.npulses.value(), "power_mw": self.power.value()}
