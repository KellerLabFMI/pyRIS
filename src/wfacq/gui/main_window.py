"""Main window: header with page tabs, settings panels on the left, toolbar and pages on the right, status footer.

Layout and colours follow the lab's Scope Control design (Carbon and Graphite themes, see theme.py).
"""

from __future__ import annotations

import shutil
import time
from dataclasses import replace

import pyqtgraph as pg
from PyQt6 import QtCore, QtGui, QtWidgets

from ..engine.config import resolve_path
from ..engine.timing import MODES, Roi, channels_from_config, diagram, full_roi
from .calib_tab import CalibTab
from .image_panel import ImagePanel
from .optics_tab import OpticsTab
from .opto_tab import OptoTab
from . import theme

CHANNEL_LABELS = {"separate": "Separate cameras (one channel per camera)", "single": "Single channel",
                  "multiplexed": "One camera, LEDs multiplexed"}
MODE_LABELS = {"simultaneous": "Simultaneous", "sequential": "Sequential (alternating)",
               "minimal_crosstalk": "Minimal crosstalk (alternating + guard)"}
LED_COLORS = theme.SET2


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self.cfg = engine.cfg
        self.setWindowTitle("Widefield acquisition")
        self.resize(1700, 1000)
        self._placing = None
        self._sched = None
        self._rec_t0 = None
        self._disk_t = 0.0
        self._last_dropped = None
        self.cfg.setdefault("display", {"theme": theme.DEFAULT, "colormap": "grey"})

        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer = QtWidgets.QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_header())

        split = QtWidgets.QSplitter()
        split.setContentsMargins(8, 8, 8, 8)
        body = QtWidgets.QWidget()
        bl = QtWidgets.QVBoxLayout(body)
        bl.setContentsMargins(8, 8, 8, 8)
        bl.addWidget(split)
        outer.addWidget(body, 1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        left = QtWidgets.QWidget()
        scroll.setWidget(left)
        scroll.setMinimumWidth(440)
        split.addWidget(scroll)
        self.left = QtWidgets.QVBoxLayout(left)
        self.left.setContentsMargins(0, 0, 4, 0)
        self.left.setSpacing(8)
        self._build_hardware()
        self._build_timing()
        self._build_roi()
        self._build_recording()
        self.left.addStretch(1)

        right = QtWidgets.QWidget()
        rl = QtWidgets.QVBoxLayout(right)
        rl.setContentsMargins(4, 0, 0, 0)
        rl.setSpacing(8)
        rl.addWidget(self._build_toolbar())
        self.pages = QtWidgets.QStackedWidget()
        rl.addWidget(self.pages, 1)
        split.addWidget(right)
        split.setStretchFactor(1, 3)
        split.setSizes([480, 1400])
        cams = QtWidgets.QWidget()
        cl = QtWidgets.QHBoxLayout(cams)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(8)
        sensor = (self.engine.sensor.width, self.engine.sensor.height)
        self.panels = [ImagePanel(f"{c['suffix']} ({self.cfg['leds'][c['led']]['name']})", sensor)
                       for c in self.cfg["cameras"]]
        for p in self.panels:
            cl.addWidget(p)
        self.panels[0].clicked.connect(self._image_clicked)
        self.pages.addWidget(cams)
        self.opto = OptoTab(engine)
        self.opto.changed.connect(self._draw_targets)
        self.opto.place_requested.connect(self._start_placing)
        self.pages.addWidget(self.opto)
        self.calib = CalibTab(engine)
        self.pages.addWidget(self.calib)
        self.optics = OpticsTab(engine)
        self.pages.addWidget(self.optics)
        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.pages.addWidget(self.log)
        self.nav.currentChanged.connect(self.pages.setCurrentIndex)
        outer.addWidget(self._build_footer())

        theme.on_change(self._theme_changed)
        self._set_colormap(self.cfg["display"].get("colormap", "grey"))
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)
        self._n_msgs = 0
        self._update_timing()
        self._draw_targets()

    # ------------------------------------------------------------------ header, toolbar, footer
    def _build_header(self):
        h = QtWidgets.QWidget(objectName="header")
        h.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QtWidgets.QHBoxLayout(h)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(12)
        lay.addWidget(QtWidgets.QLabel("Widefield acquisition", objectName="appTitle"))
        self.nav = QtWidgets.QTabBar()
        self.nav.setDrawBase(False)
        self.nav.setExpanding(False)
        self.nav.setUsesScrollButtons(False)
        self.nav.setElideMode(QtCore.Qt.TextElideMode.ElideNone)
        for name in ("Cameras", "Opto stimulation", "Galvo calibration", "Optics", "Messages"):
            self.nav.addTab(name)
        lay.addWidget(self.nav)
        lay.addStretch(1)
        lay.addWidget(self._secondary("Theme"))
        self.theme_box = QtWidgets.QComboBox()
        for key, t in theme.THEMES.items():
            self.theme_box.addItem(t.name, key)
        self.theme_box.setCurrentIndex(max(0, self.theme_box.findData(theme.current().key)))
        self.theme_box.currentIndexChanged.connect(lambda: self._set_theme(self.theme_box.currentData()))
        lay.addWidget(self.theme_box)
        self.state_dot = QtWidgets.QLabel("")
        self.state_dot.setTextFormat(QtCore.Qt.TextFormat.RichText)
        lay.addWidget(self.state_dot)
        self.clock = QtWidgets.QLabel("00:00:00", objectName="clock")
        lay.addWidget(self.clock)
        return h

    @staticmethod
    def _secondary(text):
        lab = QtWidgets.QLabel(text)
        lab.setProperty("role", "secondary")
        return lab

    def _build_toolbar(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.rec_btn = QtWidgets.QPushButton("Record")
        self.rec_btn.setProperty("kind", "primary")
        self.live_btn = QtWidgets.QPushButton("Live")
        self.stop_btn = QtWidgets.QPushButton("Stop")
        self.rec_btn.clicked.connect(self._record)
        self.live_btn.clicked.connect(self._live)
        self.stop_btn.clicked.connect(self._stop)
        for b in (self.rec_btn, self.live_btn, self.stop_btn):
            lay.addWidget(b)
        self.state_label = QtWidgets.QLabel("")
        self.state_label.setTextFormat(QtCore.Qt.TextFormat.RichText)
        lay.addWidget(self.state_label, 1)
        lay.addWidget(self._secondary("Colour map"))
        self.cmap_box = QtWidgets.QComboBox()
        for key, name in theme.COLORMAPS.items():
            self.cmap_box.addItem(name, key)
        self.cmap_box.setCurrentIndex(max(0, self.cmap_box.findData(self.cfg["display"].get("colormap", "grey"))))
        self.cmap_box.currentIndexChanged.connect(lambda: self._set_colormap(self.cmap_box.currentData()))
        lay.addWidget(self.cmap_box)
        self._set_icons(theme.current())
        return w

    def _build_footer(self):
        f = QtWidgets.QWidget(objectName="footer")
        f.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QtWidgets.QHBoxLayout(f)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(18)

        def pair(name):
            box = QtWidgets.QHBoxLayout()
            box.setSpacing(5)
            box.addWidget(QtWidgets.QLabel(name))
            val = QtWidgets.QLabel("–")
            val.setProperty("role", "value")
            box.addWidget(val)
            lay.addLayout(box)
            return val

        self.f_frames = pair("Frame")
        self.progress = QtWidgets.QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setMinimumWidth(160)
        lay.addWidget(self.progress, 1)
        self.f_rate = pair("Rate")
        self.f_queue = pair("Write queue")
        self.f_dropped = pair("Dropped")
        self.f_disk = pair("Disk free")
        self.f_msg = QtWidgets.QLabel("")
        self.f_msg.setMaximumWidth(520)
        lay.addWidget(self.f_msg)
        return f

    def _set_icons(self, t):
        self.rec_btn.setIcon(theme.icon("record", t.on_accent))
        self.live_btn.setIcon(theme.icon("play", t.text))
        self.stop_btn.setIcon(theme.icon("stop", t.text))
        for b in (self.rec_btn, self.live_btn, self.stop_btn):
            b.setIconSize(QtCore.QSize(16, 16))

    def _set_theme(self, key):
        self.cfg["display"]["theme"] = key
        theme.apply(key)

    def _theme_changed(self, t):
        self._set_icons(t)
        self._update_timing()
        self._draw_targets()

    def _set_colormap(self, name):
        self.cfg["display"]["colormap"] = name
        for p in self.panels:
            p.set_colormap(theme.colormap(name))

    def _flash(self, msg, ms=8000):
        self.f_msg.setText(msg)
        QtCore.QTimer.singleShot(ms, lambda m=msg: self.f_msg.text() == m and self.f_msg.clear())

    # ------------------------------------------------------------------ left panel
    def _group(self, title):
        g = theme.Panel(title)
        self.left.addWidget(g)
        return g

    def _build_hardware(self):
        g = self._group("Hardware")
        f = theme.body_layout(g, QtWidgets.QFormLayout)
        hw = self.cfg["hardware"]
        self.hw_cams = QtWidgets.QLabel("starting…")
        self.hw_board = QtWidgets.QLabel("starting…")
        self.hw_laser = QtWidgets.QLabel("")
        for lab in (self.hw_cams, self.hw_board, self.hw_laser):
            lab.setTextFormat(QtCore.Qt.TextFormat.RichText)
            lab.setWordWrap(True)
        f.addRow("Cameras", self.hw_cams)
        f.addRow("Board", self.hw_board)
        f.addRow("Laser", self.hw_laser)
        if "simulated" in hw.values():
            note = self._secondary("Simulated devices: " + ", ".join(k for k, v in hw.items() if v == "simulated")
                                   + " (config/widefield.yaml → hardware)")
            note.setWordWrap(True)
            f.addRow(note)

    def _build_timing(self):
        a = self.cfg["acquisition"]
        g = self._group("Imaging timing")
        f = theme.body_layout(g, QtWidgets.QFormLayout)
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
        self.ch_mode = QtWidgets.QComboBox()
        for key, label in CHANNEL_LABELS.items():
            self.ch_mode.addItem(label, key)
        self.ch_mode.setCurrentIndex(max(0, self.ch_mode.findData(a.get("channel_mode", "separate"))))
        f.addRow("Channels", self.ch_mode)
        self.ch_cam = QtWidgets.QComboBox()
        for i, c in enumerate(self.cfg["cameras"]):
            self.ch_cam.addItem(f"Camera {i} ({c['suffix']})", i)
        self.ch_led = QtWidgets.QComboBox()
        for j, led in enumerate(self.cfg["leds"]):
            self.ch_led.addItem(led["name"], j)
        sc = a.get("single", {})
        mc = a.get("multiplexed", {})
        cam0 = int(sc.get("camera", 0)) if a.get("channel_mode") == "single" else int(mc.get("camera", 0))
        self.ch_cam.setCurrentIndex(max(0, self.ch_cam.findData(cam0)))
        self.ch_led.setCurrentIndex(max(0, self.ch_led.findData(int(sc.get("led", 0)))))
        f.addRow("Camera", self.ch_cam)
        f.addRow("LED", self.ch_led)
        row = QtWidgets.QHBoxLayout()
        self.ch_leds = []
        for j, led in enumerate(self.cfg["leds"]):
            cb = QtWidgets.QCheckBox(led["name"])
            cb.setChecked(j in [int(x) for x in mc.get("leds", [0, 1])])
            row.addWidget(cb)
            self.ch_leds.append(cb)
        f.addRow("LEDs", row)
        self._ch_form = f
        self.timing_text = QtWidgets.QLabel("")
        self.timing_text.setWordWrap(True)
        self.timing_text.setTextFormat(QtCore.Qt.TextFormat.RichText)
        f.addRow(self.timing_text)
        self.diag = pg.PlotWidget()
        theme.register_plot(self.diag)
        self.diag.setMaximumHeight(150)
        self.diag.setLabel("bottom", "ms")
        self.diag.hideAxis("left")
        self.diag.setMouseEnabled(x=True, y=False)
        f.addRow(self.diag)
        for w in (self.mode, self.sim_led, self.binning):
            w.currentIndexChanged.connect(self._update_timing)
        for w in (self.ch_mode, self.ch_cam, self.ch_led):
            w.currentIndexChanged.connect(self._channels_changed)
        for w in (self.exp, self.fps, self.guard):
            w.editingFinished.connect(self._update_timing)
        for w in (self.enforce_exp, self.enforce_fps):
            w.toggled.connect(self._update_timing)
        for w in self.ch_leds:
            w.toggled.connect(self._channels_changed)

    def _channels_changed(self, *_):
        self._update_timing()
        if hasattr(self, "optics"):
            self.optics.channels_changed()

    def _build_roi(self):
        g = self._group("Recording region")
        v = theme.body_layout(g, QtWidgets.QVBoxLayout)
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
        hint = self._secondary("Drawn on the first camera. Drag the box, then press the button again to use it. "
                               "The region grows to steps the camera accepts and is kept symmetric about the "
                               "sensor middle (dual readout). A shorter region reads out faster.")
        hint.setWordWrap(True)
        v.addWidget(hint)

    def _build_recording(self):
        a = self.cfg["acquisition"]
        st = self.cfg["storage"]
        g = self._group("Recording")
        f = theme.body_layout(g, QtWidgets.QFormLayout)
        self.folder = QtWidgets.QLineEdit(str(resolve_path(self.cfg, self.cfg["save_folder"])))
        browse = QtWidgets.QPushButton()
        browse.setIcon(theme.icon("folder", theme.current().text))
        browse.setToolTip("Choose folder")
        browse.setMaximumWidth(40)
        self._browse_btn = browse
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
        cm = self.ch_mode.currentData()
        a["channel_mode"] = cm
        a["cameras_enabled"] = [True] * len(self.cfg["cameras"])
        if cm == "single":
            a["single"] = {"camera": self.ch_cam.currentData(), "led": self.ch_led.currentData()}
        elif cm == "multiplexed":
            a["multiplexed"] = {"camera": self.ch_cam.currentData(),
                                "leds": [j for j, cb in enumerate(self.ch_leds) if cb.isChecked()]}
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
        for w, ro in ((self.exp, params.enforce == "fps"), (self.fps, params.enforce == "exposure")):
            w.setReadOnly(ro)
            w.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons if ro
                               else QtWidgets.QAbstractSpinBox.ButtonSymbols.UpDownArrows)
            w.setToolTip("Computed maximum (the other value is enforced)" if ro else "")
            theme.repolish(w)
        cm = self.ch_mode.currentData()
        f = self._ch_form
        f.setRowVisible(self.ch_cam, cm in ("single", "multiplexed"))
        f.setRowVisible(self.ch_led, cm == "single")
        f.setRowVisible(self._row_of(self.ch_leds[0]), cm == "multiplexed")
        self._label_panels(sched)
        self.guard.setEnabled(params.mode == "minimal_crosstalk")
        self.sim_led.setEnabled(params.mode == "simultaneous")
        html = theme.secondary(sched.describe().replace("\n", "<br>"))
        if sched.errors:
            html += "<br>" + theme.span("error", "<br>".join(sched.errors))
        if sched.warnings:
            html += "<br>" + theme.span("warning", "<br>".join(sched.warnings))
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
        self.size_label.setText(f"{n} frames per channel, {ncam} channel{'s' if ncam != 1 else ''}, "
                                f"{frame_b * n * ncam / 1e9:.1f} GB, "
                                f"{frame_b * sched.fps * ncam / 1e6:.0f} MB/s")
        self.rec_btn.setEnabled(sched.ok and self.engine.state == "idle")
        self.live_btn.setEnabled(sched.ok and self.engine.state == "idle")

    def _row_of(self, widget):
        f = self._ch_form
        for r in range(f.rowCount()):
            it = f.itemAt(r, QtWidgets.QFormLayout.ItemRole.FieldRole)
            lay = it.layout() if it is not None else None
            if lay is not None and lay.indexOf(widget) >= 0:
                return r
        return 0

    def _label_panels(self, sched):
        """Each image panel shows one channel (multiplexed channels use the idle camera's panel)."""
        try:
            chans = self.engine.channel_list(sched)
        except Exception:
            return
        by_slot = {e["slot"]: e for e in chans if e.get("slot") is not None}
        for i, p in enumerate(self.panels):
            e = by_slot.get(i)
            p.setVisible(e is not None or not chans)
            if e is not None:
                multi = sum(1 for x in chans if x["camera"] == e["camera"]) > 1
                p.title.setText(f"{e['suffix']}  ·  camera {e['camera']}, {e['led_name']}"
                                + ("  ·  multiplexed" if multi else ""))

    def _draw_diagram(self, sched):
        self.diag.clear()
        t = theme.current()
        if not sched.cameras:
            return
        d = diagram(sched, 2)
        try:
            suffixes = [e["suffix"] for e in self.engine.channel_list(sched)]
        except Exception:
            suffixes = []
        y = 0
        for cam in d["cameras"]:
            for (t0, t_all, t_first_end, t_end) in cam["spans"]:
                # first row exposing .. last row finished, with the all-rows window filled
                poly = pg.QtWidgets.QGraphicsPolygonItem(QtGui.QPolygonF([
                    QtCore.QPointF(t0, y), QtCore.QPointF(t_first_end, y), QtCore.QPointF(t_end, y + 0.7),
                    QtCore.QPointF(t_all, y + 0.7)]))
                poly.setPen(pg.mkPen(t.text2))
                c = QtGui.QColor(t.text2)
                c.setAlpha(50)
                poly.setBrush(pg.mkBrush(c))
                self.diag.addItem(poly)
            k = cam.get("channel", 0)
            name = suffixes[k] if k < len(suffixes) else f"ch{k}"
            label = pg.TextItem(f"{name} (cam {cam['camera']})", color=t.text2, anchor=(1, 0))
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
        self.nav.setCurrentIndex(0)
        self._flash(f"Click on the {self.cfg['cameras'][0]['suffix']} image to place a {shape}.", 60000)

    def _image_clicked(self, x, y):
        if self._placing:
            self.opto.add_target(self._placing, x, y)
            self._placing = None
            self.f_msg.clear()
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
            self.progress.setValue(0)
            self._rec_t0 = time.time()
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
        # The light path is refreshed only when the configuration changes: acquisition starts or
        # stops, or a light source or shutter is switched by hand. Never per frame.
        static = self.engine.board_static or {}
        key = (state, len(self.engine.channels), repr(static.get("leds")), bool(static.get("laser")),
               repr(sorted((static.get("shutters") or {}).items())))
        if key != getattr(self, "_light_key", None):
            self._light_key = key
            try:
                self.optics.update_live(self.engine.light_state())
            except Exception as error:  # the display must never stop the acquisition loop
                self._flash(f"Light path: {error}")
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
                n = self.engine.job["n_frames"]
                self.progress.setMaximum(n)
                self.progress.setValue(min(prog))
                q = max(self.engine.cam_progress[c].get("queue", 0) for c in self.engine.job["cams"])
                self.f_frames.setText(f"{min(prog):,} / {n:,}")
                self.f_queue.setText(str(q))
                self.state_label.setText(f"Recording {self.engine.job['names']['base']}")
        elif before == "recording" and state == "idle":
            r = self.engine.last_result or {}
            probs = r.get("problems")
            self._last_dropped = sum(int(c.get("gaps", 0)) + int(c.get("missing", 0))
                                     for c in (r.get("cameras") or {}).values())
            written = [int(c.get("written", 0)) for c in (r.get("channels") or {}).values()]
            if written:
                self.progress.setValue(min(min(written), self.progress.maximum()))
                self.f_frames.setText(f"{min(written):,} / {int(r.get('frames_planned', min(written))):,}")
            self.f_dropped.setText(str(self._last_dropped))
            self.f_queue.setText("0")
            self._rec_t0 = None
            self.state_label.setText(theme.span("warning", "; ".join(probs)) if probs
                                     else theme.span("ok", "Saved, all frames complete."))
        elif state == "live":
            self.state_label.setText(theme.secondary("Live, nothing is saved"))
        elif before == "live" and state == "idle":
            self.state_label.setText(theme.secondary("Stopped."))
        self._update_header(state)
        cams = [c for c in self.engine.cam_info if c]
        self._set_hw(self.hw_cams, ("ok", "Connected") if cams else ("idle", "Starting"),
                     ", ".join(c["model"] for c in cams))
        self._set_hw(self.hw_board, ("ok", "Connected") if self.engine.board_label else ("idle", "Starting"),
                     self.engine.board_label or "")
        ls = self.engine.laser.status()
        status = ("warning", "Emission on") if ls["emission"] else \
            (("ok", "Connected") if ls["connected"] else ("error", "Not connected"))
        self._set_hw(self.hw_laser, status, f"{ls['label']}, {ls['power_mw']:.1f} mW (max {ls['max_mw']:.0f})")
        if len(self.engine.messages) != self._n_msgs:
            for m in self.engine.messages[self._n_msgs:]:
                self.log.appendPlainText(time.strftime("%H:%M:%S  ") + m)
                self._flash(m.split("\n")[0])
            self._n_msgs = len(self.engine.messages)
        if state == "idle" and before == "starting":
            self._update_timing()

    def _set_hw(self, label, status, detail):
        text = theme.dot(*status) + (f"&nbsp;&nbsp;{theme.secondary(detail)}" if detail else "")
        if label.text() != text:
            label.setText(text)

    def _update_header(self, state):
        kinds = {"recording": ("ok", "Recording"), "live": ("accent", "Live"), "calibrating": ("warning", "Calibrating"),
                 "starting": ("idle", "Starting"), "idle": ("idle", "Idle")}
        kind, word = kinds.get(state, ("idle", state.capitalize()))
        text = theme.dot(kind, word)
        if self.state_dot.text() != text:
            self.state_dot.setText(text)
        el = int(time.time() - self._rec_t0) if (self._rec_t0 and state == "recording") else 0
        self.clock.setText(f"{el // 3600:02d}:{el // 60 % 60:02d}:{el % 60:02d}")
        if self._sched is not None:
            self.f_rate.setText(f"{self._sched.fps:.1f} Hz")
        if state != "recording" and self._last_dropped is None:
            self.f_dropped.setText("–")
        now = time.time()
        if now - self._disk_t > 2:
            self._disk_t = now
            try:
                free = shutil.disk_usage(self.folder.text()).free
                self.f_disk.setText(f"{free / 1e9:,.0f} GB")
            except OSError:
                self.f_disk.setText("–")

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
