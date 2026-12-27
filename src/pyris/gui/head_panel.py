"""How the head of a freely moving animal is held: the last minute of heading, pitch and roll. For every kind of miniscope with an orientation sensor.

The window gives it what is new, add(times, angles), with the angles of engine/miniscope/orientation.py. Display only: the files have the quaternions."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from ..engine.miniscope import orientation
from . import theme

WINDOW_S = 60.0
LEAST_SPAN = 20.0  # degrees on the axis: a head that is held still does not look restless


class HeadPanel(theme.Panel):
    level_wanted = QtCore.Signal(bool)  # True: count from the pose of now. False: as the sensor gives it

    nose_wanted = QtCore.Signal()  # the nose points down now

    def __init__(self):
        super().__init__("Head orientation")
        self.now = theme.label("", kind="numbers")
        self.body.addWidget(self.now)
        self.state = theme.Status(short=True)
        self.state.hide()
        self.body.addWidget(self.state)
        self.plots, self.lines = [], []
        for k, name in enumerate(orientation.NAMES):
            plot = pg.PlotWidget(enableMenu=False)
            plot.setMinimumHeight(50)
            plot.setMouseEnabled(x=False, y=False)
            plot.hideButtons()
            plot.setLabel("left", name.capitalize(), units=None)
            plot.getAxis("left").setWidth(56)
            if k < 2:
                plot.hideAxis("bottom")
            else:
                plot.setLabel("bottom", "Time (s)")
            self.lines.append(theme.add_trace(plot, theme.signal_pen(k)))
            self.plots.append(plot)
            self.body.addWidget(plot, 1)
        self.level_btn = QtWidgets.QPushButton("Head is level now")
        self.level_btn.setToolTip("Press while the head is held level, nose straight ahead: heading, pitch and roll count from there, so that it does not matter how\n"
                                  "the miniscope is tilted on the head. Kept for the next start. The files keep what the sensor gave.")
        self.level_btn.clicked.connect(lambda _=False: self.level_wanted.emit(True))
        self.sensor_btn = QtWidgets.QPushButton("Undo")
        self.sensor_btn.setToolTip("Show the angles as the sensor gives them")
        self.sensor_btn.clicked.connect(lambda _=False: self.level_wanted.emit(False))
        self.nose_btn = QtWidgets.QPushButton("Nose is down now")
        self.nose_btn.setToolTip("Then tilt the head with its nose down by 30° or more and press this: pyRIS sees from it which way the nose points in the sensor.\n"
                                 "Without it pitch and roll can be mixed up, because the sensor does not say how it was built in.")
        self.nose_btn.clicked.connect(lambda _=False: self.nose_wanted.emit())
        self.body.addLayout(theme.side_by_side((self.level_btn, 1), (self.sensor_btn, 0)))
        self.body.addWidget(self.nose_btn)
        self.nose_state = theme.Status(short=True)
        self.body.addWidget(self.nose_state)
        self.clear()

    def clear(self) -> None:
        self.times, self.angles = np.zeros(0), np.zeros((0, 3))
        self.now.setText("No orientation yet")
        self.state.hide()
        self.draw()

    def set_held(self, on: bool, nose: bool = False) -> None:
        """on: a pose was held level. nose: it is known which way the nose points."""
        self.sensor_btn.setVisible(on)
        self.nose_btn.setEnabled(on)
        self.nose_state.set("ok" if nose else "idle", "Pitch and roll are those of the head" if nose else "Pitch and roll may be mixed up")

    def add(self, times, angles) -> None:
        """times in s since the start of the run; angles (n, 3) in degrees, NaN where there is none."""
        if not len(times):
            return
        if len(self.times) and times[0] < self.times[-1]:  # a new run
            self.times, self.angles = np.zeros(0), np.zeros((0, 3))
        t, a = np.concatenate([self.times, times]), np.concatenate([self.angles, angles])
        keep = t > t[-1] - WINDOW_S
        self.times, self.angles = t[keep], a[keep]
        there = np.isfinite(self.angles[:, 0])
        if there.any():
            heading, pitch, roll = self.angles[there][-1]
            self.now.setText(f"Heading {round(heading) % 360}°, pitch {pitch:+.0f}°, roll {roll:+.0f}°")
        lost = 1 - float(there[-50:].mean())
        self.state.set("warning", "The sensor gives nothing that can be right" if lost == 1 else f"{100 * lost:.0f} % of the last readings are missing")
        self.state.setVisible(lost > 0.1)
        self.draw()

    def draw(self) -> None:
        for k, (plot, line) in enumerate(zip(self.plots, self.lines)):
            y = orientation.unwrapped(self.angles[:, 0]) if k == 0 else self.angles[:, k]
            line.setData(self.times, y)
            end = self.times[-1] if len(self.times) else 0
            plot.setXRange(max(0, end - WINDOW_S), max(end, WINDOW_S), padding=0)
            good = y[np.isfinite(y)]
            if len(good):
                middle, half = (good.min() + good.max()) / 2, max(LEAST_SPAN, good.max() - good.min()) * 0.55
                plot.setYRange(middle - half, middle + half, padding=0)
