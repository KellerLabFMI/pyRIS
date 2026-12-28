"""Opto stimulation of a two-photon setup: the page of the widefield setups (opto_tab.py) with the two-photon image.

Without a scan head the opto laser lights the whole field: the table has only times and pulses. With one
(hardware.opto_scan_head) there are targets as well, drawn on the image or taken from the ROIs, and sequences of them. With a light modulator
(hardware.slm) all targets of an event get their light at the same time."""

from __future__ import annotations

from dataclasses import replace

import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from ...engine.frap import LABEL
from ...engine.laser import shutter_ms
from ...engine.opto import OptoPlan, OptoTarget
from ...engine.twophoton import slm
from ...engine.twophoton.settings import many_photons, pmt_name
from .. import theme
from ..image_panel import ImagePanel
from ..opto_tab import E_COLS, T_COLS, OptoTab


def targets_from(regions, aspect: float, taken=()) -> list[OptoTarget]:
    """One target per ROI, with its name and place. A polygon becomes the circle of the same area."""
    out, taken = [], set(taken)
    for r in regions:
        name, n = r.name, 2
        while name in taken:
            name, n = f"{r.name} ({n})", n + 1
        taken.add(name)
        t = OptoTarget(name, "circle", float(r.x), float(r.y), fill="spiral", spacing_px=6.0, aspect=aspect)
        if r.shape == "rect":
            t.shape, t.width, t.height, t.fill = "rect", r.width, r.height, "grid"
        elif r.shape == "polygon":
            c = list(r.corners)
            cross = [(x0 * y1 - x1 * y0, x0 + x1, y0 + y1) for (x0, y0), (x1, y1) in zip(c, c[1:] + c[:1])]
            area = sum(a for a, _, _ in cross) / 2
            if area:
                t.x, t.y = (sum(q[0] * q[i] for q in cross) / (6 * area) for i in (1, 2))
            t.radius = (abs(area) / aspect / 3.14159) ** 0.5
        else:
            t.radius, t.aspect = r.radius, r.aspect
        out.append(t)
    return out


class CalibrationDialog(QtWidgets.QDialog):
    """What the calibration of the scan head or of the holograms does, and its settings."""

    WIDTH = 420  # of the text

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        g, self.cfg, holograms = cfg["galvo"], cfg, slm.present(cfg)
        self.setWindowTitle("Calibrate the holograms" if holograms else "Calibrate the scan head")
        form = QtWidgets.QFormLayout(self)
        about = self.about = theme.label(
            "Put a slide with a thin, even fluorescent layer that the opto laser can bleach under the objective, and focus on it in live "
            "view. The opto laser then bleaches a grid of spots, one after the other. Each is found in the image, and the "
            + ("places of the hologram are fitted to them. At the end four more spots show how exactly it hits.\n\n" if holograms else
               "volts of the scan head are fitted to these places. At the end five more spots show how exactly it hits.\n\n") +
            "Not on tissue. Repeat it after a change of the objective, the scan settings or the wavelength.", wrap=True)
        about.ensurePolished()
        about.setFixedWidth(self.WIDTH)  # a form asks a wrapped text for its height at another width, and cuts it off
        about.setMinimumHeight(about.heightForWidth(self.WIDTH))
        form.addRow(about)

        def spin(value, low, high, decimals, unit, tip):
            s = QtWidgets.QDoubleSpinBox()
            s.setRange(low, high)
            s.setDecimals(decimals)
            s.setValue(float(value))
            s.setSuffix(unit)
            s.setToolTip(tip)
            return s
        self.fields = {
            "grid": spin(g["grid"], 3, 9, 0, "", "Along each axis"),
            "half_range_v": spin(g["half_range_v"], 0.01, float(g["limit_v"]), 2, " V", "From the centre to the outer spots. Spots that "
                                 "are outside the image or cut by its edge are left out."),
            "half_range_um": spin(cfg["slm"]["half_range_um"], 1, 2000, 0, " µm", "From the centre to the outer spots. Spots that are outside the image, "
                                  "cut by its edge or too near to the light that is not bent are left out."),
            "mark_power_mw": spin(g["mark_power_mw"], 0.1, float(cfg["laser"]["max_power_mw"]), 1, " mW", "At each spot" if holograms else "Of the opto laser"),
            "mark_ms": spin(g["mark_ms"], 1, 10000, 0, " ms", "Light for each spot"),
            "mark_average": spin(g["mark_average"], 2, 500, 0, " frames", "Averaged for the image after each spot")}
        for key, words in (("grid", "Spots per axis"), ("half_range_um" if holograms else "half_range_v", "Range ±"), ("mark_power_mw", "Power"), ("mark_ms", "Light per spot"),
                           ("mark_average", "Images")):
            form.addRow(words, self.fields[key])
        box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.go = box.addButton("Calibrate", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.go.setToolTip("Bleaches the spots and calculates the calibration. The laser is switched on")
        box.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setToolTip(theme.LEAVE)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def accept(self):
        for key, w in self.fields.items():
            self.cfg["slm" if key == "half_range_um" else "galvo"][key] = int(w.value()) if w.decimals() == 0 and key != "mark_ms" else w.value()
        super().accept()


class OptoPage(OptoTab):
    settings_changed = QtCore.Signal()  # the plan of the recording has to be looked at again
    frap_planned = QtCore.Signal(float)  # s: the length of the recording that it needs

    def __init__(self, engine, problem):
        self.problem = problem
        self._placing, self._seconds = None, 0.0
        self.IMAGE = f"{many_photons(engine.cfg)} image"
        super().__init__(engine, targets=engine.has_scan_head)
        self.channel = QtWidgets.QComboBox()
        self.channel.addItem("Both channels", None)
        for k in range(len(engine.channels)):
            self.channel.addItem(pmt_name(engine.cfg, k), k)
        self.channel.setToolTip("Both channels on top of each other, each in its own colour, or one of them")
        self.channel.currentIndexChanged.connect(self._other_channel)
        self.image_bar.insertWidget(1, self.channel)
        self.live_btn.setToolTip("Start or stop Live view (the same as Live on the Imaging page). Nothing is saved.")

        # ---- targets: what needs the galvos right now is not possible while the scanner is parked
        for b in (self.aim_btn, self.test_btn):
            b.hide()
        self.from_rois = QtWidgets.QPushButton("From ROIs")
        self.from_rois.setToolTip("Make a target of every ROI on the Imaging page")
        self.from_rois.clicked.connect(self._from_rois)
        self.target_row.insertWidget(3, self.from_rois)
        self.calib_btn = QtWidgets.QPushButton("Calibrate…")
        self.calib_btn.setToolTip("Find out which place of the hologram is which place of the image, with a fluorescent slide" if engine.holograms else
                                  "Find out which volts of the scan head hit which place of the image, with a fluorescent slide")
        self.calib_btn.clicked.connect(self._calibrate)
        self.check_btn = QtWidgets.QPushButton("Check aim")
        self.check_btn.setToolTip("Bleach a spot at the centre of every target (without targets: at five places) and measure how far off it is. "
                                  "Only on the slide, not on tissue.")
        self.check_btn.clicked.connect(self._check_aim)
        self.head_state = theme.Status(short=True)
        if engine.same_beam:  # it goes to the place that it images
            self.calib_btn.hide()
            self.check_btn.hide()
        self.target_body.insertLayout(0, theme.side_by_side((self.head_state, 1), (self.calib_btn, 0), (self.check_btn, 0)))
        if engine.holograms:
            self.tt.setColumnHidden(T_COLS.index("z_um"), False)
            for k in ("shape", "radius", "width", "height", "fill", "spacing_px"):  # each target is one spot, at its middle
                self.tt.setColumnHidden(T_COLS.index(k), True)
            self.et.setColumnHidden(E_COLS.index("dwell_us"), True)
            self.et.horizontalHeaderItem(E_COLS.index("power_mw")).setText("Power per target (mW)")
            self.hint.setText("All targets of an event get their light at the same time, each as one spot at its middle.")
        self.hits = pg.ScatterPlotItem(size=14, symbol="x", pen=pg.mkPen(theme.current().text, width=2), brush=None)
        self.image.vb.addItem(self.hits)
        self.place_requested.connect(self._place)
        self.image.clicked.connect(self._clicked)

        # ---- light
        cfg = engine.cfg
        nm = float(cfg["laser"].get("wavelength_nm") or 0)
        self.try_btn = QtWidgets.QPushButton("Test event")
        self.try_btn.setToolTip("Live view with the selected event (the first one if none is selected), 1 s after the start. "
                                "Nothing is saved. Switches the opto laser on.")
        self.try_btn.clicked.connect(self._test)
        self.event_row.addWidget(self.try_btn)
        if cfg["frap"]["offered"] and engine.has_scan_head:
            self.frap_btn = QtWidgets.QPushButton("FRAP…")
            self.frap_btn.setToolTip("Plan a recording in which the selected targets (all, if none is selected) are bleached once, and their recovery is imaged")
            self.frap_btn.clicked.connect(self._plan_frap)
            self.event_row.addWidget(self.frap_btn)
        self.laser = theme.Status(short=True)
        self.turn = QtWidgets.QCheckBox("Light only while the scanner turns round")
        self.turn.setChecked(bool(cfg["acquisition"]["opto_turn_round"]))
        self.turn.setToolTip("The opto laser is on only between two lines, where nothing is recorded. The images stay free of its light, and the "
                             "mean power during a pulse is lower")
        self.turn.toggled.connect(self._turn)
        self.event_body.insertLayout(1, theme.side_by_side((self.turn, 0), (self.laser, 1)))
        if engine.same_beam:  # it is always off while lines are recorded: then it is not in the image
            self.turn.hide()
            self.try_btn.setToolTip("Live view with the selected event (the first one if none is selected), 1 s after the start. Nothing is saved. "
                                    "The imaging beam goes to the targets with the power of the event.")
        self.laser_name = "Imaging laser" if engine.same_beam else f"{cfg['laser']['name']}" + (f", {nm:g} nm" if nm else "")
        self.plot.setLabel("bottom", "Time from the first frame (s)")
        self.changed.connect(self._changed)
        self._changed()

    def _make_images(self):
        """One image view; below it colour and contrast of each channel."""
        e, out = self.engine, []
        for k, suffix in enumerate(e.channels):
            p = ImagePanel(pmt_name(e.cfg, k), (e.sensor.width, e.sensor.height), corner_thumbnail=not out, kind="int16")
            p.set_channel(suffix, theme.together_color(e.cfg, suffix))
            if out:
                p.lay_over(out[0])
            out.append(p)
        return out

    def show_colors(self):
        of = theme.together_color if self.channel.currentData() is None else theme.channel_color
        for p in self.images:
            p.set_color(of(self.engine.cfg, p.channel))

    # ------------------------------------------------------------ plan
    def _whole(self):
        super()._whole()
        self.plot.setXRange(0, max(1.0, self._seconds))  # the recording

    def _expand(self, duration_s):
        scan, plan = self.engine.plan()
        self._seconds = plan.seconds
        if scan is None or not self.plan.events or plan.uses_z:
            return [], 1.0, plan.errors, ""
        pulses, errors, warnings = self.engine.opto_pulses(scan, self.plan, plan.seconds)
        if pulses is None:
            return [], 1.0, errors, ""
        each = [pulses.power_mw] if pulses.mw is None else sorted(set(pulses.mw.tolist()))
        power = f"{each[0]:.4g}" + (f" to {each[-1]:.4g}" if len(each) > 1 else "") + " mW" + (f" in the turn-round, {pulses.mean_mw:.3g} mW mean during a pulse"
                                             if pulses.turn_us is not None else "")
        if pulses.patterns:
            most = max(len(p.names) for p in pulses.patterns)
            power = f"up to {most} targets at a time, " + power.replace(" mW", " mW of the laser", 1)
        words = (f"{len(pulses.on)} {'points' if pulses.spots else 'pulses'}, {power}, last pulse ends at "
                 f"{pulses.lines / pulses.line_rate_hz:.2f} s (recording {plan.seconds:.1f} s at {scan.frame_rate_hz:.1f} Hz)")
        on, off = pulses.on.tolist(), pulses.off.tolist()
        if pulses.patterns:
            rows = [(on[k], off[k], name) for k, which in enumerate(pulses.which) for name in pulses.patterns[which].names]
        else:
            rows = list(zip(on, off, [s[0] for s in pulses.spots] or [""] * len(on)))
        return rows, pulses.line_rate_hz, [], words + "".join(
            f". {w.rstrip('.')}" for w in warnings)

    def _changed(self):
        self.image.set_targets(self.plan.targets if self.with_targets else [], self.selected_target(), editable=self.with_targets,
                               on_moved=self.target_moved)
        self.check()
        self.settings_changed.emit()

    def _turn(self, on):
        self.engine.cfg["acquisition"]["opto_turn_round"] = on
        self._changed()

    def show_scan(self, scan):
        """The region and proportions of the Acquire page."""
        x, y, w, h = scan.shown
        skip = scan.flyback_lines
        self.aspect = scan.aspect  # as of the ROIs: height / width in pixels of something round
        self.image.set_aspect(scan.aspect)
        self.image.set_field((0, skip, scan.full[0], scan.full[1] - skip))
        self.image.set_region(scan.shown)

    # ------------------------------------------------------------ image and targets
    def _other_channel(self):
        only = self.channel.currentData()
        for k, p in enumerate(self.images):
            p.img.setVisible(only in (None, k))
        self.show_colors()

    def _place(self, shape):
        self._placing = shape
        self.hint.setText(f"Click on the image to place the {shape}.")

    def _clicked(self, x, y):
        if self._placing and self.with_targets:
            shape, self._placing = self._placing, None
            self.add_target(shape, x, y)
            self.hint.setText("Drag targets to move them; select a row to highlight it.")

    def _from_rois(self):
        if not self.engine.regions:
            self.problem("There are no ROIs. Draw them on the Imaging page first.")
            return
        self.plan.targets += targets_from(self.engine.regions_now(), self.aspect, [t.name for t in self.plan.targets])
        self.refresh()

    # ------------------------------------------------------------ calibration of the scan head
    def _calibrate(self):
        if CalibrationDialog(self.engine.cfg, self).exec():
            self._aim_job(self.engine.head.calibrate)

    def _check_aim(self):
        self._aim_job(self.engine.head.check, [(t.x, t.y) for t in self.plan.targets])

    def _aim_job(self, do, *args):
        self.hits.clear()
        try:
            do(*args)
        except Exception as error:
            self.problem(str(error))

    def _show_head(self):
        """The state of the calibration, and where the spots of the last check were."""
        e, h = self.engine, self.engine.head
        r, cal = h.result, e.calibration
        if h.busy:
            shown = ("busy", h.busy)
        elif h.error:
            shown = ("warning" if h.error == "Stopped." else "error", h.error)
        elif e.same_beam:
            shown = ("ok", "The imaging beam goes to the targets itself")
        elif cal is None:
            shown = ("warning", f"{e.head.what.capitalize()} not calibrated: it cannot aim yet")
        elif e.calibration_outdated:
            shown = ("warning", "The scan settings have changed: calibrate again")
        elif r is not None and r["what"] == "checked":
            shown = ("ok", f"{r['mean_um']:.1f} µm off on average, {r['max_um']:.1f} µm at most ({r['marks']} of {r['of']} spots seen)")
        else:
            shown = ("ok", f"Calibrated {cal.time[:16].replace('T', ' ')} with {len(cal.points)} spots")
        places = r["places"] if r else []
        state = (*shown, id(r))
        if state != getattr(self, "_head_shown", None):
            self._head_shown = state
            self.head_state.set(*shown)
            self.hits.setData([p[1][0] for p in places], [p[1][1] for p in places])
            if not h.busy:
                self.check()  # targets can be played once it is calibrated
                self.settings_changed.emit()

    # ------------------------------------------------------------ FRAP
    def _plan_frap(self):
        from .frap_window import FrapDialog, event_of
        rows = sorted({i.row() for i in self.tt.selectedIndexes()}) or range(len(self.plan.targets))
        names = [self.plan.targets[r].name for r in rows]
        if not names:
            self.problem("Add a target on the place to bleach first.")
            return
        cfg = self.engine.cfg
        dialog = FrapDialog(cfg, names, self)
        if not dialog.exec():
            return
        event = event_of(cfg["frap"], names, float(cfg["galvo"]["settle_us"]), shutter_ms(cfg["laser"])[1], self.engine.holograms)
        self.plan.events = [e for e in self.plan.events if e.label != LABEL] + [event]
        self.refresh()
        self.frap_planned.emit(event.end_s() + float(cfg["frap"]["after_s"]))

    # ------------------------------------------------------------ run
    def _test(self):
        rows = sorted({i.row() for i in self.et.selectedIndexes()})
        if not self.plan.events:
            self.problem("Add an event first.")
            return
        event = replace(self.plan.events[rows[0] if rows else 0], start_s=1.0, repeats=1)
        try:
            self.engine.start_live(OptoPlan("test", self.plan.targets, [event]))
        except Exception as error:
            self.problem(str(error))

    def update_state(self):
        state, link = self.engine.state, self.engine.links["laser"]
        free = state != "recording" and not self.engine.tour.busy
        for w in (self.target_panel, self.et, self.turn, self.live_btn):
            w.setEnabled(free)
        for i in range(self.event_row.count()):
            self.event_row.itemAt(i).widget().setEnabled(free)
        self.try_btn.setEnabled(state == "idle" and link.connected)
        self.set_running(state == "live")
        if self.with_targets:
            self._show_head()
            for w in (self.calib_btn, self.check_btn):
                w.setEnabled(state == "idle" and link.connected and not self.engine.head.busy)
            self.check_btn.setEnabled(self.check_btn.isEnabled() and self.engine.calibration is not None)
        if not link.connected:
            shown = ("error" if link.answered else "busy", "Opto laser: " + ("not connected" if link.answered else "connecting"))
        elif self.engine.same_beam:
            shown = ("idle", "Imaging laser: its light goes to the targets only during the events")
        elif link.state.get("emission"):
            shown = ("active", f"{self.laser_name}: on, {float(link.state.get('power_mw') or 0):g} mW, light with the pulses only")
        else:
            shown = ("idle", f"{self.laser_name}: off")
        if shown != getattr(self, "_shown", None):
            self._shown = shown
            self.laser.set(*shown)
