"""Main window: acquisition settings on the left, cameras / opto / calibration on the right."""

from __future__ import annotations

import time
from dataclasses import replace

import pyqtgraph as pg
from PyQt6 import QtCore, QtGui, QtWidgets

from ..engine.config import resolve_path
from ..engine.timing import MODES, Roi, diagram, full_roi
from .calib_tab import CalibTab
from .image_panel import ImagePanel
from .opto_tab import OptoTab

MODE_LABELS = {"simultaneous": "Simultaneous", "sequential": "Sequential (alternating)",
               "minimal_crosstalk": "Minimal crosstalk (alternating + guard)"}
LED_COLORS = ["#29b6f6", "#c0ca33", "#ef5350", "#ab47bc"]


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self.cfg = engine.cfg
        self.setWindowTitle("Widefield acquisition")
        self.resize(1700, 1000)
        self._placing = None
        self._sched = None

        split = QtWidgets.QSplitter()
        self.setCentralWidget(split)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        left = QtWidgets.QWidget()
        scroll.setWidget(left)
        scroll.setMinimumWidth(480)
        split.addWidget(scroll)
        self.left = QtWidgets.QVBoxLayout(left)
        self._build_hardware()
        self._build_timing()
        self._build_roi()
        self._build_recording()
        self.left.addStretch(1)

        self.tabs = QtWidgets.QTabWidget()
        split.addWidget(self.tabs)
        split.setStretchFactor(1, 3)
        split.setSizes([520, 1400])
        cams = QtWidgets.QWidget()
        cl = QtWidgets.QHBoxLayout(cams)
        sensor = (self.engine.sensor.width, self.engine.sensor.height)
        self.panels = [ImagePanel(f"{c['suffix']} ({self.cfg['leds'][c['led']]['name']})", sensor)
                       for c in self.cfg["cameras"]]
        for p in self.panels:
            cl.addWidget(p)
        self.panels[0].clicked.connect(self._image_clicked)
        self.tabs.addTab(cams, "Cameras")
        self.opto = OptoTab(engine)
        self.opto.changed.connect(self._draw_targets)
        self.opto.place_requested.connect(self._start_placing)
        self.tabs.addTab(self.opto, "Opto stimulation")
        self.calib = CalibTab(engine)
        self.tabs.addTab(self.calib, "Galvo calibration")
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.tabs.addTab(self.log, "Messages")

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)
        self._n_msgs = 0
        self._update_timing()
        self._draw_targets()

    # ------------------------------------------------------------------ left panel
    def _group(self, title):
        g = QtWidgets.QGroupBox(title)
        self.left.addWidget(g)
        return g

    def _build_hardware(self):
        g = self._group("Hardware")
        f = QtWidgets.QFormLayout(g)
        hw = self.cfg["hardware"]
        self.hw_cams = QtWidgets.QLabel("starting…")
        self.hw_board = QtWidgets.QLabel("starting…")
        self.hw_laser = QtWidgets.QLabel("")
        f.addRow("Cameras", self.hw_cams)
        f.addRow("Board", self.hw_board)
        f.addRow("Laser", self.hw_laser)
        if "simulated" in hw.values():
            note = QtWidgets.QLabel("<i>Simulated devices: " + ", ".join(k for k, v in hw.items() if v == "simulated")
                                    + " (config/widefield.yaml → hardware)</i>")
            note.setWordWrap(True)
            f.addRow(note)

    def _build_timing(self):
        a = self.cfg["acquisition"]
        g = self._group("Imaging timing")
        f = QtWidgets.QFormLayout(g)
        self.mode = QtWidgets.QComboBox()
        for m in MODES:
            self.mode.addItem(MODE_LABELS[m], m)
        self.mode.setCurrentIndex(MODES.index(a["mode"]))
        f.addRow("Mode", self.mode)
        en = QtWidgets.QHBoxLayout()
        self.enforce_exp = QtWidgets.QRadioButton("Exposure")
        self.enforce_fps = QtWidgets.QRadioButton("Frame rate")
        (self.enforce_fps if a["enforce"] == "fps" else self.enforce_exp).setChecked(True)
        en.addWidget(self.enforce_exp)
        en.addWidget(self.enforce_fps)
        f.addRow("Enforce", en)
        self.exp = QtWidgets.QDoubleSpinBox()
        self.exp.setRange(0.01, 2000)
        self.exp.setDecimals(3)
        self.exp.setSuffix(" ms")
        self.exp.setValue(a["exposure_ms"])
        self.fps = QtWidgets.QDoubleSpinBox()
        self.fps.setRange(0.1, 5000)
        self.fps.setDecimals(3)
        self.fps.setSuffix(" Hz")
        self.fps.setValue(a["fps"])
        f.addRow("Exposure per camera", self.exp)
        f.addRow("Frame rate per channel", self.fps)
        self.guard = QtWidgets.QDoubleSpinBox()
        self.guard.setRange(0, 100)
        self.guard.setDecimals(3)
        self.guard.setSuffix(" ms")
        self.guard.setValue(a["guard_ms"])
        f.addRow("LED switch guard", self.guard)
        self.sim_led = QtWidgets.QComboBox()
        self.sim_led.addItem("LEDs on continuously", "continuous")
        self.sim_led.addItem("LEDs only while all rows expose", "global")
        self.sim_led.setCurrentIndex(0 if a["simultaneous_led"] == "continuous" else 1)
        f.addRow("Simultaneous LEDs", self.sim_led)
        self.binning = QtWidgets.QComboBox()
        for b in (1, 2, 4):
            self.binning.addItem(f"{b} x {b}", b)
        self.binning.setCurrentIndex([1, 2, 4].index(int(a["binning"])))
        f.addRow("Binning", self.binning)
        row = QtWidgets.QHBoxLayout()
        self.cam_enable = []
        for i, c in enumerate(self.cfg["cameras"]):
            cb = QtWidgets.QCheckBox(c["suffix"])
            cb.setChecked(bool(a["cameras_enabled"][i]))
            row.addWidget(cb)
            self.cam_enable.append(cb)
        f.addRow("Cameras", row)
        self.timing_text = QtWidgets.QLabel("")
        self.timing_text.setWordWrap(True)
        self.timing_text.setTextFormat(QtCore.Qt.TextFormat.RichText)
        f.addRow(self.timing_text)
        self.diag = pg.PlotWidget()
        self.diag.setMaximumHeight(150)
        self.diag.setLabel("bottom", "ms")
        self.diag.hideAxis("left")
        self.diag.setMouseEnabled(x=True, y=False)
        f.addRow(self.diag)
        for w in (self.mode, self.sim_led, self.binning):
            w.currentIndexChanged.connect(self._update_timing)
        for w in (self.exp, self.fps, self.guard):
            w.editingFinished.connect(self._update_timing)
        for w in (self.enforce_exp, self.enforce_fps, *self.cam_enable):
            w.toggled.connect(self._update_timing)

    def _build_roi(self):
        g = self._group("Recording region (drawn on the first camera)")
        v = QtWidgets.QVBoxLayout(g)
        self.roi_label = QtWidgets.QLabel("")
        v.addWidget(self.roi_label)
        row = QtWidgets.QHBoxLayout()
        self.draw_btn = QtWidgets.QPushButton("Draw ROI")
        self.draw_btn.setCheckable(True)
        self.draw_btn.toggled.connect(self._toggle_draw)
        full = QtWidgets.QPushButton("Full frame")
        full.clicked.connect(self._full_frame)
        row.addWidget(self.draw_btn)
        row.addWidget(full)
        v.addLayout(row)
        hint = QtWidgets.QLabel("<i>Drag the green box, then press the button again to use it. The region grows to "
                                "steps the camera accepts and is kept symmetric about the sensor middle "
                                "(dual readout). A shorter region reads out faster.</i>")
        hint.setWordWrap(True)
        v.addWidget(hint)

    def _build_recording(self):
        a = self.cfg["acquisition"]
        st = self.cfg["storage"]
        g = self._group("Recording")
        f = QtWidgets.QFormLayout(g)
        self.folder = QtWidgets.QLineEdit(str(resolve_path(self.cfg, self.cfg["save_folder"])))
        browse = QtWidgets.QPushButton("…")
        browse.setMaximumWidth(30)
        browse.clicked.connect(self._browse)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.folder)
        row.addWidget(browse)
        f.addRow("Save folder", row)
        self.duration = QtWidgets.QDoubleSpinBox()
        self.duration.setRange(0.1, 86400)
        self.duration.setDecimals(1)
        self.duration.setSuffix(" s")
        self.duration.setValue(a["duration_s"])
        self.duration.editingFinished.connect(self._update_timing)
        f.addRow("Duration", self.duration)
        self.size_label = QtWidgets.QLabel("")
        f.addRow("Data", self.size_label)
        self.online = QtWidgets.QCheckBox("Compress online (background, from the raw file)")
        self.online.setChecked(bool(st["online_compression"]))
        self.codec = QtWidgets.QComboBox()
        self.codec.addItem("zstd (fast, needs HDF5 plugin in MATLAB)", "zstd")
        self.codec.addItem("gzip (plain MATLAB h5read)", "gzip")
        self.codec.setCurrentIndex(0 if st["codec"] == "zstd" else 1)
        self.delete_raw = QtWidgets.QCheckBox("Delete raw .wid after a verified copy")
        self.delete_raw.setChecked(bool(st["delete_raw_after_verify"]))
        f.addRow(self.online)
        f.addRow("Codec", self.codec)
        f.addRow(self.delete_raw)
        self.notes = QtWidgets.QLineEdit()
        f.addRow("Notes", self.notes)
        row = QtWidgets.QHBoxLayout()
        self.live_btn = QtWidgets.QPushButton("Live")
        self.rec_btn = QtWidgets.QPushButton("Record")
        self.stop_btn = QtWidgets.QPushButton("Stop")
        self.live_btn.setStyleSheet("background:#2e7d32;color:white;font-weight:bold;padding:6px")
        self.rec_btn.setStyleSheet("background:#c62828;color:white;font-weight:bold;padding:6px")
        self.stop_btn.setStyleSheet("font-weight:bold;padding:6px")
        self.live_btn.clicked.connect(self._live)
        self.rec_btn.clicked.connect(self._record)
        self.stop_btn.clicked.connect(self._stop)
        for b in (self.live_btn, self.rec_btn, self.stop_btn):
            row.addWidget(b)
        f.addRow(row)
        self.state_label = QtWidgets.QLabel("")
        self.state_label.setWordWrap(True)
        f.addRow(self.state_label)
        self.progress = QtWidgets.QProgressBar()
        f.addRow(self.progress)

    # ------------------------------------------------------------------ settings → params
    def _params(self):
        a = self.cfg["acquisition"]
        a["mode"] = self.mode.currentData()
        a["enforce"] = "fps" if self.enforce_fps.isChecked() else "exposure"
        a["exposure_ms"] = self.exp.value()
        a["fps"] = self.fps.value()
        a["guard_ms"] = self.guard.value()
        a["simultaneous_led"] = self.sim_led.currentData()
        a["binning"] = self.binning.currentData()
        a["cameras_enabled"] = [cb.isChecked() for cb in self.cam_enable]
        a["duration_s"] = self.duration.value()
        if a.get("roi"):
            # binning may need a coarser ROI step
            r = self.engine.roi_from_drawing(*a["roi"], binning=a["binning"])
            a["roi"] = r.as_list()
        self.cfg["save_folder"] = self.folder.text()
        st = self.cfg["storage"]
        st["online_compression"] = self.online.isChecked()
        st["codec"] = self.codec.currentData()
        st["delete_raw_after_verify"] = self.delete_raw.isChecked()
        return self.engine.params()

    def _update_timing(self):
        params = self._params()
        sched = self.engine.plan(params)
        self._sched = sched
        # the field that is not enforced shows the computed maximum
        self.exp.blockSignals(True)
        self.fps.blockSignals(True)
        if params.enforce == "fps":
            self.exp.setValue(sched.exposure_s * 1e3)
        else:
            self.fps.setValue(sched.fps)
        self.exp.blockSignals(False)
        self.fps.blockSignals(False)
        self.exp.setReadOnly(params.enforce == "fps")
        self.fps.setReadOnly(params.enforce == "exposure")
        for w, ro in ((self.exp, params.enforce == "fps"), (self.fps, params.enforce == "exposure")):
            w.setStyleSheet("color:#9e9e9e" if ro else "")
        self.guard.setEnabled(params.mode == "minimal_crosstalk")
        self.sim_led.setEnabled(params.mode == "simultaneous")
        html = sched.describe().replace("\n", "<br>")
        if sched.errors:
            html += "<br><span style='color:#e53935'>" + "<br>".join(sched.errors) + "</span>"
        if sched.warnings:
            html += "<br><span style='color:#ffa000'>" + "<br>".join(sched.warnings) + "</span>"
        self.timing_text.setText(html)
        self._draw_diagram(sched)
        roi = params.roi or full_roi(self.engine.sensor)
        b = params.binning
        self.roi_label.setText(f"x {roi.x0}, y {roi.y0}, {roi.width} x {roi.height} sensor px → "
                               f"frames {roi.width // b} x {roi.height // b} px")
        self.panels[0].show_roi(roi.as_list() if params.roi else None)
        n = int(round(self.duration.value() * sched.fps))
        frame_b = (roi.width // b) * (roi.height // b) * 2 + 4
        ncam = len(sched.cameras)
        self.size_label.setText(f"{n} frames per camera, {frame_b * n * ncam / 1e9:.1f} GB, "
                                f"{frame_b * sched.fps * ncam / 1e6:.0f} MB/s")
        self.rec_btn.setEnabled(sched.ok and self.engine.state == "idle")
        self.live_btn.setEnabled(sched.ok and self.engine.state == "idle")

    def _draw_diagram(self, sched):
        self.diag.clear()
        if not sched.cameras:
            return
        d = diagram(sched, 2)
        y = 0
        for cam in d["cameras"]:
            for (t0, t_all, t_first_end, t_end) in cam["spans"]:
                # first row exposing .. last row finished, with the all-rows window filled
                poly = pg.QtWidgets.QGraphicsPolygonItem(QtGui.QPolygonF([
                    QtCore.QPointF(t0, y), QtCore.QPointF(t_first_end, y), QtCore.QPointF(t_end, y + 0.7),
                    QtCore.QPointF(t_all, y + 0.7)]))
                poly.setPen(pg.mkPen("#bdbdbd"))
                poly.setBrush(pg.mkBrush(150, 150, 150, 60))
                self.diag.addItem(poly)
            label = pg.TextItem(f"cam {self.cfg['cameras'][cam['camera']]['suffix']}", color="#bdbdbd", anchor=(1, 0))
            label.setPos(0, y)
            self.diag.addItem(label)
            y += 1
        for led, spans in d["leds"].items():
            color = LED_COLORS[led % len(LED_COLORS)]
            for a, b in spans:
                r = QtWidgets.QGraphicsRectItem(a, y + 0.1, b - a, 0.6)
                r.setBrush(pg.mkBrush(color))
                r.setPen(pg.mkPen(None))
                self.diag.addItem(r)
            label = pg.TextItem(self.cfg["leds"][led]["name"], color=color, anchor=(1, 0))
            label.setPos(0, y)
            self.diag.addItem(label)
            y += 1
        self.diag.setXRange(-0.25 * d["cycle_ms"], 2 * d["cycle_ms"])
        self.diag.setYRange(-0.2, y + 0.2)
        self.diag.invertY(True)

    # ------------------------------------------------------------------ ROI and targets
    def _toggle_draw(self, on):
        p = self.panels[0]
        if on:
            roi = self.cfg["acquisition"].get("roi")
            p.start_roi_drawing(roi)
            self.draw_btn.setText("Use this ROI")
        else:
            drawn = p.drawn_roi()
            p.stop_roi_drawing()
            self.draw_btn.setText("Draw ROI")
            if drawn:
                r = self.engine.roi_from_drawing(*drawn, binning=self.binning.currentData())
                self.cfg["acquisition"]["roi"] = r.as_list()
                self._restart_live_if_running()
            self._update_timing()

    def _full_frame(self):
        self.cfg["acquisition"]["roi"] = None
        self._update_timing()
        self._restart_live_if_running()

    def _restart_live_if_running(self):
        if self.engine.state == "live":
            self.engine.stop()
            QtCore.QTimer.singleShot(300, self._live)

    def _start_placing(self, shape):
        self._placing = shape
        self.tabs.setCurrentIndex(0)
        self.statusBar().showMessage(f"Click on the {self.cfg['cameras'][0]['suffix']} image to place a {shape}.")

    def _image_clicked(self, x, y):
        if self._placing:
            self.opto.add_target(self._placing, x, y)
            self._placing = None
            self.statusBar().clearMessage()
        elif self.calib.click_aim.isChecked():
            self.calib.aim_at(x, y)
            self.panels[0].set_aim((x, y))

    def _draw_targets(self):
        self.panels[0].set_targets(self.engine.opto_plan.targets, self.opto.selected_target(), editable=True,
                                   on_moved=self.opto.target_moved)

    # ------------------------------------------------------------------ run
    def _browse(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Save folder", self.folder.text())
        if d:
            self.folder.setText(d)

    def _live(self):
        try:
            self._update_timing()
            self.engine.start_live(self._params())
        except Exception as error:
            self._error(error)

    def _record(self):
        try:
            self._update_timing()
            errors = self.opto.check(self.duration.value()) if self.engine.opto_plan.events else []
            if errors:
                raise ValueError("Stimulation plan:\n" + "\n".join(errors))
            if self.engine.state == "live":
                self.engine.stop()
                t = time.time()
                while self.engine.state != "idle" and time.time() - t < 3:
                    self.engine.poll()
                time.sleep(0.3)
            info = self.engine.start_recording(self._params(), self.duration.value(), self.notes.text())
            self.state_label.setText(f"Recording {info['names']['base']}…")
            self.progress.setMaximum(info["frames"])
        except Exception as error:
            self._error(error)

    def _stop(self):
        self.engine.stop()
        self.engine.make_safe()

    def _error(self, error):
        QtWidgets.QMessageBox.warning(self, "Cannot do that", str(error))

    # ------------------------------------------------------------------ timer
    def _tick(self):
        before = self.engine.state
        self.engine.poll()
        state = self.engine.state
        for i, p in enumerate(self.panels):
            got = self.engine.latest_frame(i)
            if got is not None:
                frame, info = got
                roi = self.cfg["acquisition"].get("roi") or full_roi(self.engine.sensor).as_list()
                p.show_frame(frame, roi, self.cfg["acquisition"]["binning"], info)
        if True:  # cheap: keep the buttons in step with the engine state
            busy = state != "idle"
            self.live_btn.setEnabled(not busy and bool(self._sched and self._sched.ok))
            self.rec_btn.setEnabled(not busy and bool(self._sched and self._sched.ok))
            self.calib.run.setEnabled(not busy)
            for w in (self.mode, self.binning, self.draw_btn, self.duration, self.online, self.codec):
                w.setEnabled(state in ("idle", "live"))
        if before == "calibrating" and state == "idle":
            self.calib.calibration_finished(self.engine.last_result)
            self._draw_targets()
        if state == "recording":
            prog = [self.engine.cam_progress[c].get("written", 0) for c in self.engine.job.get("cams", [])] \
                if self.engine.job else []
            if prog:
                self.progress.setValue(min(prog))
                q = max(self.engine.cam_progress[c].get("queue", 0) for c in self.engine.job["cams"])
                self.state_label.setText(f"Recording {self.engine.job['names']['base']}: {min(prog)} of "
                                         f"{self.engine.job['n_frames']} frames written, write queue {q}")
        elif before == "recording" and state == "idle":
            r = self.engine.last_result or {}
            probs = r.get("problems")
            self.state_label.setText("<span style='color:%s'>%s</span>" % (
                "#ffa000" if probs else "#43a047", "; ".join(probs) if probs else "Saved, all frames complete."))
        elif state == "live":
            self.state_label.setText("Live (nothing is saved)")
        elif before == "live" and state == "idle":
            self.state_label.setText("Stopped.")
        cams = [c for c in self.engine.cam_info if c]
        self.hw_cams.setText(", ".join(c["model"] for c in cams) if cams else "starting…")
        self.hw_board.setText(self.engine.board_label or "starting…")
        ls = self.engine.laser.status()
        self.hw_laser.setText(f"{ls['label']}: {'connected' if ls['connected'] else 'not connected'}, "
                              f"{'EMISSION ON' if ls['emission'] else 'emission off'}, {ls['power_mw']:.1f} mW "
                              f"(max {ls['max_mw']:.0f})")
        if len(self.engine.messages) != self._n_msgs:
            for m in self.engine.messages[self._n_msgs:]:
                self.log.appendPlainText(m)
                self.statusBar().showMessage(m.split("\n")[0], 8000)
            self._n_msgs = len(self.engine.messages)
        if state == "idle" and before == "starting":
            self._update_timing()

    def closeEvent(self, ev):
        if self.engine.state == "recording":
            if QtWidgets.QMessageBox.question(self, "Recording", "A recording is running. Stop it and quit?") != \
                    QtWidgets.QMessageBox.StandardButton.Yes:
                ev.ignore()
                return
        self.timer.stop()
        try:
            self._params()
            self.engine.save_settings()
        except Exception:
            pass
        self.engine.shutdown()
        ev.accept()
