"""Opto tab: targets drawn on the live image, and the stimulation sequence."""

from __future__ import annotations

from dataclasses import asdict, fields

import numpy as np
import pyqtgraph as pg
from PyQt6 import QtCore, QtWidgets

from ..engine import opto as opto_mod
from .image_panel import TARGET_COLORS

T_COLS = ["name", "shape", "x", "y", "radius", "width", "height", "fill", "spacing_px"]
E_COLS = ["start_s", "targets", "pulse_ms", "freq_hz", "n_pulses", "power_mw", "repeats", "repeat_interval_s",
          "dwell_us", "label"]


class OptoTab(QtWidgets.QWidget):
    changed = QtCore.pyqtSignal()  # targets changed (redraw overlays)
    place_requested = QtCore.pyqtSignal(str)  # shape to place with the next click on camera 1

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self._busy = False
        lay = QtWidgets.QVBoxLayout(self)

        # --- targets
        tg = QtWidgets.QGroupBox("Targets (click on the camera image to place; drag to move)")
        tl = QtWidgets.QVBoxLayout(tg)
        row = QtWidgets.QHBoxLayout()
        for shape, text in (("point", "Add point"), ("circle", "Add circle"), ("rect", "Add rectangle")):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _, s=shape: self.place_requested.emit(s))
            row.addWidget(b)
        self.del_target = QtWidgets.QPushButton("Delete target")
        self.del_target.clicked.connect(self._delete_target)
        self.aim_btn = QtWidgets.QPushButton("Aim galvos here")
        self.aim_btn.clicked.connect(self._aim)
        self.test_btn = QtWidgets.QPushButton("Test pulse 50 ms")
        self.test_btn.clicked.connect(self._test_pulse)
        row.addWidget(self.del_target)
        row.addWidget(self.aim_btn)
        row.addWidget(self.test_btn)
        tl.addLayout(row)
        self.tt = QtWidgets.QTableWidget(0, len(T_COLS))
        self.tt.setHorizontalHeaderLabels(T_COLS)
        self.tt.itemChanged.connect(self._targets_edited)
        self.tt.itemSelectionChanged.connect(self.changed.emit)
        tl.addWidget(self.tt)
        lay.addWidget(tg, 2)

        # --- events
        eg = QtWidgets.QGroupBox("Stimulation sequence (times from the first frame)")
        el = QtWidgets.QVBoxLayout(eg)
        row = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton("Add event")
        add.clicked.connect(self._add_event)
        dele = QtWidgets.QPushButton("Delete events")
        dele.clicked.connect(self._delete_events)
        gen = QtWidgets.QPushButton("Generate sequence…")
        gen.clicked.connect(self._generate)
        load = QtWidgets.QPushButton("Load plan…")
        load.clicked.connect(self._load)
        save = QtWidgets.QPushButton("Save plan…")
        save.clicked.connect(self._save)
        check = QtWidgets.QPushButton("Check plan")
        check.clicked.connect(self.check)
        for b in (add, dele, gen, load, save, check):
            row.addWidget(b)
        el.addLayout(row)
        self.et = QtWidgets.QTableWidget(0, len(E_COLS))
        self.et.setHorizontalHeaderLabels(E_COLS)
        self.et.itemChanged.connect(self._events_edited)
        el.addWidget(self.et)
        self.result = QtWidgets.QLabel("")
        self.result.setWordWrap(True)
        el.addWidget(self.result)
        self.plot = pg.PlotWidget()
        self.plot.setLabel("bottom", "time from first frame (s)")
        self.plot.setLabel("left", "target")
        self.plot.setMaximumHeight(170)
        el.addWidget(self.plot)
        lay.addWidget(eg, 3)
        self.refresh()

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
        t = opto_mod.OptoTarget(f"T{n}", shape, x, y)
        if shape == "circle":
            t.radius, t.fill = 60.0, "spiral"
        elif shape == "rect":
            t.width, t.height, t.fill = 120.0, 120.0, "grid"
        self.plan.targets.append(t)
        self.refresh()
        self.tt.selectRow(len(self.plan.targets) - 1)

    def target_moved(self, i, x, y, size):
        t = self.plan.targets[i]
        t.x, t.y = float(x), float(y)
        if size is not None:
            if t.shape == "circle":
                t.radius = float(min(size) / 2)
            else:
                t.width, t.height = float(size[0]), float(size[1])
        self.refresh()

    def _targets_edited(self, item):
        if self._busy:
            return
        r, k = item.row(), T_COLS[item.column()]
        t = self.plan.targets[r]
        try:
            old = getattr(t, k)
            value = item.text().strip()
            if k == "name":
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
                setattr(t, k, float(value))
        except ValueError as error:
            self.result.setText(f"<span style='color:#e53935'>{error}</span>")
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
        names = [self.plan.targets[self.selected_target()].name] if self.selected_target() is not None else \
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
                setattr(e, k, int(float(text)))
            else:
                setattr(e, k, float(text))
        except ValueError as error:
            self.result.setText(f"<span style='color:#e53935'>{error}</span>")
        self.refresh()

    def _generate(self):
        dlg = SequenceDialog([t.name for t in self.plan.targets], self)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        v = dlg.values()
        evs = opto_mod.make_sequence(v.pop("targets"), v.pop("start_s"), v.pop("interval_s"), v.pop("repeats"),
                                     v.pop("order"), v.pop("seed"), **v)
        if dlg.replace.isChecked():
            self.plan.events = evs
        else:
            self.plan.events.extend(evs)
        self.refresh()
        self.check()

    def _load(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Load opto plan", "", "YAML (*.yaml *.yml)")
        if path:
            p = opto_mod.OptoPlan.load(path)
            self.plan.name, self.plan.targets, self.plan.events = p.name, p.targets, p.events
            self.refresh()

    def _save(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save opto plan", f"{self.plan.name}.yaml",
                                                        "YAML (*.yaml)")
        if path:
            self.plan.save(path)

    def _aim(self):
        i = self.selected_target()
        if i is None:
            return
        t = self.plan.targets[i]
        try:
            v = self.engine.aim_pixel(t.x, t.y)
            self.result.setText(f"Galvos at {v[0]:.3f}, {v[1]:.3f} V (laser closed).")
        except Exception as error:
            self.result.setText(f"<span style='color:#e53935'>{error}</span>")

    def _test_pulse(self):
        i = self.selected_target()
        if i is None:
            return
        t = self.plan.targets[i]
        try:
            self.engine.aim_pixel(t.x, t.y, laser=True)
            QtCore.QTimer.singleShot(50, lambda: self.engine.set_static(laser=False))
        except Exception as error:
            self.result.setText(f"<span style='color:#e53935'>{error}</span>")

    def check(self, duration_s=None):
        sched = self.engine.plan()
        if duration_s is None:
            duration_s = float(self.engine.cfg["acquisition"]["duration_s"])
        table, errors = self.engine.expand_opto(sched, duration_s)
        self.plot.clear()
        names = [t.name for t in self.plan.targets]
        rate = sched.sample_rate_hz
        for k, name in enumerate(names):
            segs = [(row[0], row[1]) for row in table.log if row[5] == name]
            if not segs:
                continue
            xs, ys = [], []
            for a, b in segs:
                xs += [a / rate, a / rate, b / rate, b / rate, np.nan]
                ys += [k, k + 0.8, k + 0.8, k, np.nan]
            self.plot.plot(xs, ys, pen=pg.mkPen(TARGET_COLORS[k % len(TARGET_COLORS)], width=1.5), connect="finite")
        if errors:
            self.result.setText("<span style='color:#e53935'>" + "<br>".join(errors) + "</span>")
        elif self.plan.events:
            self.result.setText(
                f"<span style='color:#43a047'>OK: {len(self.plan.events)} events, {len(table.log)} laser segments, "
                f"power {table.powers_used} mW, last pulse at "
                f"{(table.laser_off.max() / rate if len(table.laser_off) else 0):.2f} s "
                f"(recording {duration_s:.1f} s at {sched.fps:.2f} Hz).</span>")
        else:
            self.result.setText("No stimulation planned.")
        return errors


class SequenceDialog(QtWidgets.QDialog):
    def __init__(self, names, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Generate a stimulation sequence")
        form = QtWidgets.QFormLayout(self)
        self.targets = QtWidgets.QListWidget()
        self.targets.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.MultiSelection)
        for n in names:
            self.targets.addItem(n)
            self.targets.item(self.targets.count() - 1).setSelected(True)
        form.addRow("Targets (one event each)", self.targets)
        self.order = QtWidgets.QComboBox()
        self.order.addItems(["sequential", "random"])
        form.addRow("Order in each block", self.order)

        def spin(v, lo, hi, dec=3, step=1.0):
            s = QtWidgets.QDoubleSpinBox()
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setSingleStep(step)
            s.setValue(v)
            return s

        self.start = spin(5.0, 0, 1e5)
        self.interval = spin(10.0, 0.01, 1e5)
        self.repeats = QtWidgets.QSpinBox()
        self.repeats.setRange(1, 10000)
        self.repeats.setValue(5)
        self.seed = QtWidgets.QSpinBox()
        self.seed.setRange(0, 2 ** 31 - 1)
        self.pulse = spin(10.0, 0.01, 1e4)
        self.freq = spin(20.0, 0.01, 1000)
        self.npulses = QtWidgets.QSpinBox()
        self.npulses.setRange(1, 100000)
        self.npulses.setValue(20)
        self.power = spin(5.0, 0, 1000)
        for label, w in (("First event at (s)", self.start), ("Interval between events (s)", self.interval),
                         ("Blocks (each target once per block)", self.repeats), ("Random seed", self.seed),
                         ("Pulse width (ms)", self.pulse), ("Pulse frequency (Hz)", self.freq),
                         ("Pulses per event", self.npulses), ("Power (mW)", self.power)):
            form.addRow(label, w)
        self.replace = QtWidgets.QCheckBox("Replace the current events")
        self.replace.setChecked(True)
        form.addRow(self.replace)
        bb = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                        | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def values(self) -> dict:
        return {"targets": [i.text() for i in self.targets.selectedItems()], "start_s": self.start.value(),
                "interval_s": self.interval.value(), "repeats": self.repeats.value(),
                "order": self.order.currentText(), "seed": self.seed.value(), "pulse_ms": self.pulse.value(),
                "freq_hz": self.freq.value(), "n_pulses": self.npulses.value(), "power_mw": self.power.value()}
