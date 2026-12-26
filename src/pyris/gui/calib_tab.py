"""Calibration tab: map galvo volts to camera pixels with a fluorescent target."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtWidgets

from ..drivers import is_simulated
from ..engine.calibration import apply_map
from . import theme
from .borders import SIDE, Borders
from .detach import mark
from .reset_view import ResetView


class CalibTab(QtWidgets.QWidget):
    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        cc = engine.cfg["calibration"]
        lay = QtWidgets.QHBoxLayout(self)
        holder = QtWidgets.QWidget()
        left = QtWidgets.QVBoxLayout(holder)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns)
        columns.add(holder, 560, least=440)

        g = theme.TextPanel("Automatic calibration")
        f = theme.body_layout(g, QtWidgets.QFormLayout)
        f.addRow(theme.label(
            "Put a thin fluorescent slide in the imaging plane and focus on it. The galvos step over a grid, the "
            "laser flashes once per frame, and the cameras find the spot. Positions are stored in sensor pixels, "
            "so the calibration holds for any ROI and binning.", wrap=True))
        self.camera = QtWidgets.QComboBox()
        for i in engine.installed:
            self.camera.addItem(engine.cfg["cameras"][i]["suffix"], i)
        self.camera.setCurrentIndex(max(0, self.camera.findData(int(cc["camera"]))))
        self.cx = self._spin(cc["center_v"][0], -10, 10, " V")
        self.cy = self._spin(cc["center_v"][1], -10, 10, " V")
        self.half = self._spin(cc["half_range_v"], 0.01, 10, " V")
        self.n = QtWidgets.QSpinBox()
        self.n.setRange(3, 41)
        self.n.setValue(int(cc["grid_points"]))
        self.power = self._spin(cc["laser_power_mw"], 0, 1000, " mW")
        self.exp = self._spin(cc["exposure_ms"], 0.1, 1000, " ms")
        self.model = QtWidgets.QComboBox()
        self.model.addItems(["poly2", "affine"])
        self.model.setCurrentText(cc["model"])
        f.addRow("Reference camera", self.camera)
        f.addRow(theme.side_by_side(theme.form_field("Grid centre x", self.cx), theme.form_field("Grid centre y", self.cy)))
        f.addRow(theme.side_by_side(theme.form_field("Half range", self.half), theme.form_field("Points per axis", self.n)))
        f.addRow(theme.side_by_side(theme.form_field("Laser power", self.power), theme.form_field("Exposure", self.exp)))
        f.addRow("Fit model", self.model)
        self.slide = QtWidgets.QCheckBox("Simulator: show a fluorescent slide")
        self.slide.toggled.connect(engine.set_target_mode)
        if is_simulated(engine.cfg, "camera"):
            f.addRow(self.slide)
        self.run = QtWidgets.QPushButton("Run calibration")
        self.run.clicked.connect(self._run)
        f.addRow(self.run)
        left.addWidget(g)

        m = theme.Panel("Galvos by hand")
        mf = theme.body_layout(m, QtWidgets.QFormLayout)
        self.gx = self._spin(0, -10, 10, " V")
        self.gy = self._spin(0, -10, 10, " V")
        self.laser_on = QtWidgets.QCheckBox("Laser on at the power above (CAUTION)")
        move = QtWidgets.QPushButton("Move")
        move.clicked.connect(self._move)
        park = QtWidgets.QPushButton("Park and close")
        park.clicked.connect(self._park)
        self.click_aim = QtWidgets.QCheckBox("Click on the camera image to aim there")
        mf.addRow(theme.side_by_side(theme.form_field("Galvo x", self.gx), theme.form_field("Galvo y", self.gy)))
        mf.addRow(self.laser_on)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(move)
        row.addWidget(park)
        mf.addRow(row)
        mf.addRow(self.click_aim)
        left.addWidget(m)
        self.status = theme.Status()
        left.addWidget(self.status)
        left.addStretch(1)

        self.plot = mark(pg.PlotWidget(title="Spots (sensor px): measured o, fit +"), "Spots")
        self.plot.invertY(True)
        self.plot.setAspectLocked(True)
        self.reset = ResetView(self.plot.enableAutoRange)
        self.reset.add(self.plot)
        columns.add(self.plot, share=1)
        self.show_calibration()

    @staticmethod
    def _spin(v, lo, hi, unit=""):
        s = QtWidgets.QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(3)
        s.setSuffix(unit)
        s.setSingleStep(0.1)
        s.setValue(float(v))
        return s

    def _run(self):
        try:
            self.engine.cfg["calibration"]["model"] = self.model.currentText()
            info = self.engine.run_calibration(camera=self.camera.currentData(), center_v=[self.cx.value(), self.cy.value()],
                                               half_range_v=self.half.value(), n=self.n.value(),
                                               exposure_ms=self.exp.value(), power_mw=self.power.value())
            self.status.set("busy", f"Calibrating: {info['points']} points, about {info['seconds']:.1f} s")
        except Exception as error:
            self.status.set("error", str(error))

    def _move(self):
        try:
            self.engine.set_static(galvo=(self.gx.value(), self.gy.value()), laser=self.laser_on.isChecked(),
                                   power_mw=self.power.value())
        except Exception as error:
            self.status.set("error", str(error))

    def _park(self):
        self.laser_on.setChecked(False)
        self.engine.make_safe()

    def aim_at(self, sx, sy):
        try:
            v = self.engine.aim_pixel(sx, sy, laser=self.laser_on.isChecked(), power_mw=self.power.value())
            self.gx.setValue(v[0])
            self.gy.setValue(v[1])
            self.status.setText(f"Aimed at sensor px {sx:.0f}, {sy:.0f}: {v[0]:.3f}, {v[1]:.3f} V")
        except Exception as error:
            self.status.set("error", str(error))

    def calibration_finished(self, result):
        if result is None:
            return
        if result.get("calibration") is None:
            self.status.set("error", f"Calibration failed: {result.get('error')}")
        self.show_calibration(result)

    def show_calibration(self, result=None):
        self.plot.clear()
        cal = self.engine.calibration
        if result and result.get("spots"):
            ref = cal.camera if cal is not None else 0
            for c, spots in enumerate(result["spots"]):
                if c != ref:  # other camera is mirrored; its spots only feed the channel registration
                    continue
                pts = [s for s in spots if s]
                if pts:
                    self.plot.plot([s["sx"] for s in pts], [s["sy"] for s in pts], pen=None, symbol="o", symbolSize=6,
                                   symbolBrush=None, symbolPen=theme.SET2[c % 2])
        if cal is not None:
            pts = np.array(cal.points)
            if len(pts):
                fit = apply_map(cal.volts_to_px, pts[:, :2])
                self.plot.plot(pts[:, 2], pts[:, 3], pen=None, symbol="o", symbolSize=8, symbolBrush=None,
                               symbolPen=theme.SET2[0])
                self.plot.plot(fit[:, 0], fit[:, 1], pen=None, symbol="+", symbolSize=10, symbolPen=theme.current().text)
            if not (result and result.get("error")):
                self.status.setText(cal.summary())
        elif not result:
            self.status.setText("No calibration yet.")
