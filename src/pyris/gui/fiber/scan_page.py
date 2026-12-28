"""Fiber scan page: the laser finds every fiber, and the mirrors are moved by hand."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, icon

from ...engine.config import top_count
from .. import theme
from ..borders import SIDE, Borders
from ..detach import mark, seen
from ..image_panel import ImagePanel
from ..reset_view import ResetView
from .roi_table import color_of, square


class ScanPage(QtWidgets.QWidget):
    find_wanted = QtCore.Signal()  # Find fibers was pressed
    problem = QtCore.Signal(str)

    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self._drawn = self._listed = self._state = None
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns)
        t = theme.current()
        self.image = ImagePanel("", (engine.sensor.width, engine.sensor.height))
        self.image.set_top_count(top_count(engine.cfg))
        self.cross = [pg.InfiniteLine(angle=a, pen=pg.mkPen(t.text2, width=1, style=QtCore.Qt.PenStyle.DashLine)) for a in (90, 0)]
        for line in self.cross:
            self.image.vb.addItem(line, ignoreBounds=True)
        columns.add(self.image, share=1)
        self.map = pg.PlotWidget()
        self.map.setAspectLocked(True)
        self.map.setMenuEnabled(False)
        self.map.setLabel("bottom", "Galvo x (V)")
        self.map.setLabel("left", "Galvo y (V)")
        for side in ("bottom", "left"):
            self.map.getAxis(side).enableAutoSIPrefix(False)  # always volts
        self.map_img = pg.ImageItem()
        self.map.addItem(self.map_img)
        self.crosses = pg.ScatterPlotItem(symbol="+", size=14, pen=pg.mkPen(t.text, width=2))
        self.now = pg.ScatterPlotItem(symbol="o", size=12, brush=None, pen=pg.mkPen(t.accent, width=2))
        self.map.addItem(self.crosses)
        self.map.addItem(self.now)
        self.names: list = []
        self.reset = ResetView(self._whole)
        self.reset.add(self.map)
        self._whole()
        columns.add(mark(self.map, "Map of the fiber scan"), share=1)
        side = QtWidgets.QWidget()
        sl = QtWidgets.QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(SIZE["gap"])
        sl.addWidget(self._build_scan())
        sl.addWidget(self._build_by_hand())
        sl.addStretch(1)
        columns.add(side, 340)

    def _build_scan(self):
        p = theme.Panel("Fiber scan")
        self.find_btn = QtWidgets.QPushButton("Find fibers")
        self.find_btn.setIcon(icon("crosshair"))
        self.find_btn.setToolTip("Step the laser over a square and find where each fiber lights up. The laser uses the power that is set: "
                                 "choose a low one. The range is in Settings, Fibers.")
        self.find_btn.clicked.connect(lambda _=False: self.engine.stop() if self.engine.state == "calibrating" else self.find_wanted.emit())
        p.body.addWidget(self.find_btn)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setTextVisible(False)
        self.progress_words = theme.label("", "numbers")
        p.body.addLayout(theme.side_by_side((self.progress, 1), (self.progress_words, 0)))
        self.status = theme.Status("idle", "No scan yet. Draw a circle on every fiber, set a low laser power, then press Find fibers.")
        p.body.addWidget(self.status)
        self.moved = theme.Status("warning")
        self.moved.hide()
        p.body.addWidget(self.moved)
        self.rows = QtWidgets.QGridLayout()
        self.rows.setHorizontalSpacing(SIZE["gap"])
        self.rows.setColumnStretch(1, 1)
        p.body.addLayout(self.rows)
        self.go_btns = []
        return p

    def _build_by_hand(self):
        p = theme.Panel("Galvos by hand")
        limit = float(self.engine.cfg["galvo"]["limit_v"])
        self.at = theme.label("", "numbers")
        p.body.addWidget(theme.form_field("Now (x, y)", self.at))
        self.target = []
        for axis in "XY":
            w = QtWidgets.QDoubleSpinBox()
            w.setRange(-limit, limit)
            w.setDecimals(3)
            w.setSingleStep(0.05)
            w.setSuffix(" V")
            w.setAccessibleName(f"Target {axis}")
            w.setToolTip(f"Voltage for the {axis} mirror. It moves with Move")
            self.target.append(w)
        p.body.addLayout(theme.side_by_side(*(theme.form_field(f"Target {a}", w) for a, w in zip("xy", self.target))))
        self.move_btn = QtWidgets.QPushButton("Move")
        self.move_btn.setIcon(theme.own_icon("arrows-out-cardinal"))
        self.move_btn.setToolTip("Move the mirrors to the target. The laser light stays as it is.")
        self.move_btn.clicked.connect(lambda _=False: self._do(self.engine.aim, *(w.value() for w in self.target)))
        self.park_btn = QtWidgets.QPushButton("Park")
        self.park_btn.setIcon(theme.own_icon("letter-circle-p"))
        self.park_btn.setToolTip("Send the mirrors to the park position")
        self.park_btn.clicked.connect(lambda _=False: self._do(self.engine.park))
        p.body.addLayout(theme.side_by_side(self.move_btn, self.park_btn))
        return p

    def _do(self, what, *args):
        try:
            what(*args)
        except Exception as error:
            self.problem.emit(f"Mirrors: {error}")

    # ------------------------------------------------------------------ from the window
    def show_frame(self, frame, roi, binning, info) -> None:
        if seen(self):
            self.image.set_region(roi)
            self.image.show_frame(frame, roi, binning, info)
            for line, at in zip(self.cross, (roi[0] + roi[2] / 2, roi[1] + roi[3] / 2)):
                line.setPos(at)

    def update_state(self) -> None:
        """Called a few times a second."""
        e, scan = self.engine, self.engine.scan
        running = e.state == "calibrating"
        self.at.setText("{:.3f}, {:.3f} V".format(*e.hand_volts))
        self.now.setData([e.hand_volts[0]], [e.hand_volts[1]])
        by_hand = not running and e.state in ("idle", "live", "recording") and not (e.job or {}).get("protocol")
        for w in (self.move_btn, self.park_btn, *self.go_btns):
            w.setEnabled(by_hand)
        self.find_btn.setEnabled(e.state in ("idle", "live", "calibrating"))
        state = running, id(scan), scan and scan.phase, scan and scan.done, scan and scan.total
        if state != self._state:
            self._state = state
            self.find_btn.setText("Stop the scan" if running else "Find fibers")
            self.find_btn.setIcon(icon("stop" if running else "crosshair"))
            if scan is not None:
                self._show_scan(scan, running)
        moved = e.scan_moved() if e.scan_result and not running else []
        self.moved.setVisible(bool(moved))
        if moved:
            self.moved.set("warning", f"Moved since the scan: {', '.join(moved)}. Run Find fibers again.")

    def _show_scan(self, scan, running):
        self.progress.setMaximum(max(1, scan.total))
        self.progress.setValue(scan.done)
        self.progress_words.setText(f"{scan.phase}  {scan.done} / {scan.total}")
        r = scan.result
        if running:
            self.status.set("busy", "Scanning, the laser is on" if scan.done else "Waiting for the emission of the laser")
        elif r["finished"]:
            every = all(f["found"] for f in scan.fibers)
            self.status.set("ok" if every else "warning", r["message"].capitalize() + ".")
        else:
            self.status.set("error", r["message"].capitalize() + ". The result of an earlier scan is still used."
                            if self.engine.scan_result else r["message"].capitalize() + ".")
        self._draw_map(scan)
        if not running:
            self._list_fibers(self.engine.scan_result or r)

    def _draw_map(self, scan):
        """Every fiber in its colour, brighter where it lit up."""
        r, picture = scan.result, np.zeros((*scan.maps.shape[1:], 3))
        for i, f in enumerate(scan.fibers):
            m = scan.maps[i]
            if not np.isfinite(m).any():
                continue
            base = np.nanmedian(m)
            top = np.nanmax(m) - base
            if top > 0:
                part = np.clip(np.nan_to_num((m - base) / top), 0, 1)
                picture += part[:, :, None] * np.array(QtGui.QColor(self._color(f, i)).getRgbF()[:3])
        self.map_img.setImage((np.clip(picture, 0, 1) * 255).astype(np.uint8), levels=(0, 255))
        xs, ys = r["x_values"], r["y_values"]
        dx, dy = (v[1] - v[0] if len(v) > 1 else 0.1 for v in (xs, ys))
        self.map_img.setRect(QtCore.QRectF(xs[0] - dx / 2, ys[0] - dy / 2, dx * len(xs), dy * len(ys)))
        for item in self.names:
            self.map.removeItem(item)
        found = [f for f in scan.fibers if f["found"] and "x_v" in f]
        self.crosses.setData([f["x_v"] for f in found], [f["y_v"] for f in found])
        self.names = []
        for f in found:
            item = pg.TextItem(str(f["number"]), color=theme.current().text, anchor=(0, 1))
            item.setPos(f["x_v"], f["y_v"])
            self.map.addItem(item, ignoreBounds=True)
            self.names.append(item)
        if self._drawn is not scan:
            self._drawn = scan
            self.reset.reset()

    def _whole(self):
        if self._drawn is None:
            self.map.setRange(xRange=(-1, 1), yRange=(-1, 1))
        else:
            self.map.autoRange()

    def _color(self, f, i) -> str:
        return next((color_of(r, k) for k, r in enumerate(self.engine.fibers) if r.number == f["number"]), theme.SET2[i % len(theme.SET2)])

    def _list_fibers(self, result):
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        self.go_btns = []
        for row, f in enumerate(result["fibers"]):
            mark_ = QtWidgets.QLabel()
            mark_.setPixmap(square(self._color(f, row)).pixmap(SIZE["icon"], SIZE["icon"]))
            self.rows.addWidget(mark_, row, 0)
            self.rows.addWidget(theme.ElidedLabel(f"{f['number']} {f['name']}", ""), row, 1)
            if not f["found"]:
                self.rows.addWidget(theme.Status("warning", "Not found"), row, 2, 1, 2)
                continue
            self.rows.addWidget(theme.label(f"{f['x_v']:.3f}, {f['y_v']:.3f} V", "numbers"), row, 2)
            go = QtWidgets.QPushButton("Go to")
            go.setToolTip("Point the mirrors at this fiber. The laser light stays as it is.")
            go.clicked.connect(lambda _=False, at=(f["x_v"], f["y_v"]): self._do(self.engine.aim, *at))
            self.rows.addWidget(go, row, 3)
            self.go_btns.append(go)
