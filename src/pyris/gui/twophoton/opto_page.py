"""Opto stimulation of a two-photon setup: the page of the widefield setups (opto_tab.py) with the two-photon image.

Without a scan head the opto laser lights the whole field: the table has only times and pulses. With one
(hardware.opto_scan_head) there are targets as well, drawn on the image or taken from the ROIs, and sequences of them."""

from __future__ import annotations

from dataclasses import replace

from PyQt6 import QtCore, QtWidgets

from ...engine.opto import OptoPlan, OptoTarget
from ...engine.twophoton.settings import pmt_name
from .. import theme
from ..image_panel import ImagePanel
from ..opto_tab import OptoTab


def targets_from(regions, aspect: float, taken=()) -> list[OptoTarget]:
    """One target per ROI, with its name and place. A polygon becomes the circle of the same area."""
    out, taken = [], set(taken)
    for r in regions:
        name, n = r.name, 2
        while name in taken:
            name, n = f"{r.name} ({n})", n + 1
        taken.add(name)
        t = OptoTarget(name, "circle", r.x, r.y, fill="spiral", spacing_px=6.0, aspect=aspect)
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


class OptoPage(OptoTab):
    IMAGE = "Two-photon image"
    settings_changed = QtCore.pyqtSignal()  # the plan of the recording has to be looked at again

    def __init__(self, engine, problem):
        self.problem = problem
        self._placing = None
        super().__init__(engine, targets=engine.has_scan_head)
        self.channel = QtWidgets.QComboBox()
        self.channel.addItem("Both channels", None)
        for k in range(len(engine.channels)):
            self.channel.addItem(pmt_name(engine.cfg, k), k)
        self.channel.setToolTip("Both channels on top of each other, each in its own colour, or one of them")
        self.channel.currentIndexChanged.connect(self._other_channel)
        self.image_bar.insertWidget(1, self.channel)
        self.live_btn.setToolTip("Start or stop Live view (the same as Live on the Acquire page). Nothing is saved.")

        # ---- targets: what needs the galvos right now is not possible while the scanner is parked
        for b in (self.aim_btn, self.test_btn):
            b.hide()
        self.from_rois = QtWidgets.QPushButton("From ROIs")
        self.from_rois.setToolTip("Make a target of every ROI on the Acquire page")
        self.from_rois.clicked.connect(self._from_rois)
        self.target_row.insertWidget(3, self.from_rois)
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
        self.laser = theme.Status(short=True)
        self.turn = QtWidgets.QCheckBox("Light only while the scanner turns round")
        self.turn.setChecked(bool(cfg["acquisition"]["opto_turn_round"]))
        self.turn.setToolTip("In every line the opto laser is on only between the last pixel and the first pixel of the next line, where "
                             "nothing is recorded. The images stay free of its light, and the mean power during a pulse is lower.")
        self.turn.toggled.connect(self._turn)
        self.event_body.insertLayout(1, theme.side_by_side((self.turn, 0), (self.laser, 1)))
        self.laser_name = f"{cfg['laser']['name']}" + (f", {nm:g} nm" if nm else "")
        self.plot.setLabel("bottom", "time from the first frame (s)")
        self.changed.connect(self._changed)
        self._changed()

    def _make_images(self):
        """One image view; below it colour and contrast of each channel."""
        e, out = self.engine, []
        for k, suffix in enumerate(e.channels):
            p = ImagePanel(pmt_name(e.cfg, k), (e.sensor.width, e.sensor.height), corner_thumbnail=not out, kind="int16")
            p.set_channel(suffix, theme.channel_color(e.cfg, suffix))
            if out:
                p.lay_over(out[0])
            out.append(p)
        return out

    # ------------------------------------------------------------ plan
    def _expand(self, duration_s):
        scan, plan = self.engine.plan()
        self.plot.setXRange(0, max(1.0, plan.seconds))
        if scan is None or not self.plan.events or plan.uses_z:
            return [], 1.0, plan.errors, ""
        pulses, errors, warnings = self.engine.opto_pulses(scan, self.plan, plan.seconds)
        if pulses is None:
            return [], 1.0, errors, ""
        power = f"{pulses.power_mw:g} mW" + (f" in the turn-round, {pulses.mean_mw:.3g} mW mean during a pulse"
                                             if pulses.turn_us is not None else "")
        words = (f"{len(pulses.on)} {'points' if pulses.spots else 'pulses'}, {power}, last pulse ends at "
                 f"{pulses.lines / pulses.line_rate_hz:.2f} s (recording {plan.seconds:.1f} s at {scan.frame_rate_hz:.1f} Hz)")
        names = [s[0] for s in pulses.spots] or [""] * len(pulses.on)
        return list(zip(pulses.on.tolist(), pulses.off.tolist(), names)), pulses.line_rate_hz, [], words + "".join(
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
            self.problem("There are no ROIs. Draw them on the Acquire page first.")
            return
        self.plan.targets += targets_from(self.engine.regions, self.aspect, [t.name for t in self.plan.targets])
        self.refresh()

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
        free = state != "recording"
        for w in (self.target_panel, self.et, self.turn, self.live_btn):
            w.setEnabled(free)
        for i in range(self.event_row.count()):
            self.event_row.itemAt(i).widget().setEnabled(free)
        self.try_btn.setEnabled(state == "idle" and link.connected)
        self.set_running(state == "live")
        if not link.connected:
            shown = ("error" if link.answered else "idle", "Opto laser: " + ("not connected" if link.answered else "connecting"))
        elif link.state.get("emission"):
            shown = ("active", f"{self.laser_name}: on, {float(link.state.get('power_mw') or 0):g} mW, light with the pulses only")
        else:
            shown = ("idle", f"{self.laser_name}: off")
        if shown != getattr(self, "_shown", None):
            self._shown = shown
            self.laser.set(*shown)
