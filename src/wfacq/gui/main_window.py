"""Main window in the lab's Scope Control layout: header with underline page tabs and the state,
pages (Acquire, Opto stimulation, Calibration, Optics, Session, Devices, Settings), status footer.

Colours: Graphite (default) and Carbon, see theme.py.
"""

from __future__ import annotations

import shutil
import time
from collections import deque
from pathlib import Path

import numpy as np

import pyqtgraph as pg
from PyQt6 import QtCore, QtGui, QtWidgets

from ..engine.config import resolve_path
from ..engine.timing import MODES, Roi, channels_from_config, diagram, full_roi
from .calib_tab import CalibTab
from .devices_page import DevicesPage, StopDialog
from .image_panel import ImagePanel
from .optics_tab import OpticsTab
from .opto_tab import OptoTab
from .session_page import SessionPage
from .settings_page import SettingsPage
from . import theme

CHANNEL_LABELS = {"separate": "Separate cameras (one channel per camera)", "single": "Single channel",
                  "multiplexed": "One camera, LEDs multiplexed"}
MODE_LABELS = {"simultaneous": "Simultaneous",
               "minimal_crosstalk": "Minimal crosstalk (alternating + guard)"}
LED_COLORS = theme.SET2
PAGES = ("Acquire", "Opto stimulation", "Calibration", "Optics", "Session", "Devices", "Settings")
TRACE_WINDOW_S = 60.0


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
        self.pages = QtWidgets.QStackedWidget()
        body = QtWidgets.QWidget()
        bl = QtWidgets.QVBoxLayout(body)
        bl.setContentsMargins(10, 10, 10, 10)
        bl.addWidget(self.pages)
        outer.addWidget(body, 1)

        # ---- Acquire: settings panels on the left, toolbar, images and traces on the right
        split = QtWidgets.QSplitter()
        self.pages.addWidget(split)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        left = QtWidgets.QWidget()
        scroll.setWidget(left)
        scroll.setMinimumWidth(420)
        split.addWidget(scroll)
        self.left = QtWidgets.QVBoxLayout(left)
        self.left.setContentsMargins(0, 0, 4, 0)
        self.left.setSpacing(8)
        self._build_timing()
        self._build_channels()
        self._build_roi()
        self._build_recording()
        self.left.addStretch(1)

        right = QtWidgets.QWidget()
        rl = QtWidgets.QVBoxLayout(right)
        rl.setContentsMargins(4, 0, 0, 0)
        rl.setSpacing(8)
        rl.addWidget(self._build_toolbar())
        split.addWidget(right)
        split.setStretchFactor(1, 3)
        split.setSizes([440, 1400])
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
        rl.addWidget(cams, 1)
        rl.addWidget(self._build_traces())
        self.opto = OptoTab(engine)
        self.opto.changed.connect(self._draw_targets)
        self.opto.place_requested.connect(self._start_placing)
        self.opto.image.clicked.connect(self._image_clicked)
        self.opto.live_requested.connect(lambda on: self._live() if on else self._stop())
        self.pages.addWidget(self.opto)
        self.calib = CalibTab(engine)
        self.pages.addWidget(self.calib)
        self.optics = OpticsTab(engine)
        self.pages.addWidget(self.optics)
        self.session = SessionPage(engine)
        self.pages.addWidget(self.session)
        self.devices = DevicesPage(engine)
        self.pages.addWidget(self.devices)
        self.settings = SettingsPage(engine, on_display=self._display_settings_changed,
                                     on_storage=self._storage_settings_changed)
        self.pages.addWidget(self.settings)
        self.nav.currentChanged.connect(self._page_changed)
        outer.addWidget(self._build_footer())

        theme.on_change(self._theme_changed)
        self._set_colormap(self.cfg["display"].get("colormap", "grey"))
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)
        self._n_msgs = 0
        self._last_frames = {}
        self._dev_t = 0.0
        self._update_timing()
        self._draw_targets()

    # ------------------------------------------------------------------ header, toolbar, footer
    def _build_header(self):
        h = QtWidgets.QWidget(objectName="header")
        h.setAttribute(QtCore.Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QtWidgets.QHBoxLayout(h)
        lay.setContentsMargins(12, 0, 12, 0)
        lay.setSpacing(12)
        lay.addWidget(QtWidgets.QLabel("Widefield Acquisition", objectName="appTitle"))
        self.nav = QtWidgets.QTabBar()
        self.nav.setDrawBase(False)
        self.nav.setExpanding(False)
        self.nav.setUsesScrollButtons(False)
        self.nav.setElideMode(QtCore.Qt.TextElideMode.ElideNone)
        for name in PAGES:
            self.nav.addTab(name)
        lay.addWidget(self.nav)
        lay.addStretch(1)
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
        self.live_btn.setToolTip("Live view with the real timing (board triggers, LEDs); nothing is saved")
        self.stop_btn = QtWidgets.QPushButton("Stop")
        self.snap_btn = QtWidgets.QPushButton("Snapshot")
        self.snap_btn.setToolTip("Save the frames on screen as 16-bit PNG (save folder / snapshots)")
        self.rec_btn.clicked.connect(self._record)
        self.live_btn.clicked.connect(self._live)
        self.stop_btn.clicked.connect(self._stop)
        self.snap_btn.clicked.connect(self._snapshot)
        for b in (self.rec_btn, self.live_btn, self.stop_btn, self.snap_btn):
            lay.addWidget(b)
        self.state_label = QtWidgets.QLabel("")
        self.state_label.setTextFormat(QtCore.Qt.TextFormat.RichText)
        lay.addWidget(self.state_label, 1)
        self.show_boxes = {}
        self.show_row = QtWidgets.QHBoxLayout()
        self.show_row.setSpacing(14)
        lay.addLayout(self.show_row)
        self._set_icons(theme.current())
        return w

    def _build_traces(self):
        """Mean intensity of each channel over the last minute (display only, from the preview frames)."""
        self.traces = pg.PlotWidget()
        theme.register_plot(self.traces, background="#0D0D0D")
        self.traces.setFixedHeight(130)
        self.traces.hideAxis("bottom")
        self.traces.getPlotItem().getAxis("left").setWidth(48)
        self.traces.setMouseEnabled(x=False, y=False)
        self.traces.setMenuEnabled(False)
        self.traces.hideButtons()
        self._trace = {}
        self._trace_curves = {}
        self._trace_t = 0.0
        return self.traces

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
        return f

    def _set_icons(self, t):
        self.rec_btn.setIcon(theme.icon("record", t.on_accent))
        self.live_btn.setIcon(theme.icon("crosshair", t.text))
        self.stop_btn.setIcon(theme.icon("stop", t.text))
        self.snap_btn.setIcon(theme.icon("camera", t.text))
        for b in (self.rec_btn, self.live_btn, self.stop_btn, self.snap_btn):
            b.setIconSize(QtCore.QSize(16, 16))

    def _set_theme(self, key):
        self.cfg["display"]["theme"] = key
        theme.apply(key)

    def _display_settings_changed(self):
        d = self.cfg["display"]
        if d.get("theme") != theme.current().key:
            theme.apply(d.get("theme", theme.DEFAULT))
        self._set_colormap(d.get("colormap", "grey"))

    def _storage_settings_changed(self):
        st = self.cfg["storage"]
        self.online.setChecked(bool(st["online_compression"]))
        self.codec.setCurrentIndex(0 if st["codec"] == "zstd" else 1)
        self.delete_raw.setChecked(bool(st["delete_raw_after_verify"]))

    def _page_changed(self, i):
        self.pages.setCurrentIndex(i)
        if PAGES[i] == "Devices":
            self.devices.update_status()
            self.devices.update_log()
        elif PAGES[i] == "Session":
            self.session.refresh()

    def _theme_changed(self, t):
        self._set_icons(t)
        self._update_timing()
        self._draw_targets()

    def _set_colormap(self, name):
        self.cfg["display"]["colormap"] = name
        for p in self.panels + [self.opto.image]:
            p.set_colormap(theme.colormap(name))

    def _flash(self, msg, ms=8000):
        """A short note next to the toolbar buttons (everything is also in Devices → Log)."""
        self.state_label.setText(theme.secondary(msg))
        QtCore.QTimer.singleShot(ms, lambda m=msg: self.state_label.text() == theme.secondary(m)
                                 and self.state_label.clear())

    # ------------------------------------------------------------------ left panel
    def _group(self, title):
        g = theme.Panel(title)
        self.left.addWidget(g)
        return g

    def _build_timing(self):
        a = self.cfg["acquisition"]
        g = self._group("Imaging timing")
        f = theme.body_layout(g, QtWidgets.QFormLayout)
        self.mode = QtWidgets.QComboBox()
        for m in MODES:
            self.mode.addItem(MODE_LABELS[m], m)
        self.mode.setCurrentIndex(MODES.index(a["mode"]) if a["mode"] in MODES else MODES.index("minimal_crosstalk"))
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
        f.addRow("Exposure (LED on)", self.exp)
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
        self.illum = QtWidgets.QComboBox()
        self.illum.addItem("LED on = exposure (while all rows expose)", "global")
        self.illum.addItem("Camera exposure = exposure (LED on first row to last row)", "full")
        self.illum.setCurrentIndex(1 if a.get("illumination", "auto") == "full" else 0)
        self.illum.setToolTip(
            "Minimal crosstalk, rolling shutter. Either way every row integrates the exposure of LED light, "
            "the same for all rows, and no row sees the other LED.\n"
            "LED on = exposure: the LED is on for exactly the exposure, while all rows expose. The camera "
            "exposure is set to exposure + readout so that this window exists.\n"
            "Camera exposure = exposure: the LED is on from the first row starting to the last row finishing "
            "(exposure + readout), so the sample is lit longer than a row integrates.")
        f.addRow("LED illumination", self.illum)
        self.binning = QtWidgets.QComboBox()
        for b in (1, 2, 4):
            self.binning.addItem(f"{b} x {b}", b)
        self.binning.setCurrentIndex([1, 2, 4].index(int(a["binning"])))
        f.addRow("Binning", self.binning)
        self._timing_form = f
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
        for w in (self.mode, self.sim_led, self.illum, self.binning):
            w.currentIndexChanged.connect(self._update_timing)
        for w in (self.exp, self.fps, self.guard):
            w.editingFinished.connect(self._update_timing)
        for w in (self.enforce_exp, self.enforce_fps):
            w.toggled.connect(self._update_timing)

    def _build_channels(self):
        a = self.cfg["acquisition"]
        g = self._group("Channels")
        f = theme.body_layout(g, QtWidgets.QFormLayout)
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
        for w in (self.ch_mode, self.ch_cam, self.ch_led):
            w.currentIndexChanged.connect(self._channels_changed)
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
        self.notes.setPlaceholderText("saved with this recording")
        f.addRow("Note", self.notes)

    # ------------------------------------------------------------------ settings → params
    def _params(self):
        a = self.cfg["acquisition"]
        a["mode"] = self.mode.currentData()
        a["enforce"] = "fps" if self.enforce_fps.isChecked() else "exposure"
        a["exposure_ms"] = self.exp.value()
        a["fps"] = self.fps.value()
        a["guard_ms"] = self.guard.value()
        a["simultaneous_led"] = self.sim_led.currentData()
        a["illumination"] = self.illum.currentData()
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
            self.exp.setValue(sched.light_s * 1e3)
        else:
            self.fps.setValue(sched.fps)
        self.exp.blockSignals(False)
        self.fps.blockSignals(False)
        for w, ro in ((self.exp, params.enforce == "fps"), (self.fps, params.enforce == "exposure")):
            w.setReadOnly(ro)
            w.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons if ro
                               else QtWidgets.QAbstractSpinBox.ButtonSymbols.UpDownArrows)
            tip = ("LED light every row integrates per frame. In minimal crosstalk the LED is on for exactly "
                   "this long; the camera exposure is derived from it.") if w is self.exp else ""
            w.setToolTip("Computed maximum (the other value is enforced)" if ro else tip)
            theme.repolish(w)
        cm = self.ch_mode.currentData()
        f = self._ch_form
        f.setRowVisible(self.ch_cam, cm in ("single", "multiplexed"))
        f.setRowVisible(self.ch_led, cm == "single")
        f.setRowVisible(self._row_of(self.ch_leds[0]), cm == "multiplexed")
        self._label_panels(sched)
        self.guard.setEnabled(params.mode == "minimal_crosstalk")
        self.sim_led.setEnabled(params.mode == "simultaneous")
        self.illum.setEnabled(params.mode == "minimal_crosstalk")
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
        self._slot_names = {i: e["suffix"] for i, e in by_slot.items()}
        # channel checkboxes in the toolbar (display only: hiding a channel does not stop its recording)
        names = [(i, by_slot[i]["suffix"]) for i in sorted(by_slot)]
        if names != getattr(self, "_show_names", None):
            self._show_names = names
            for cb in self.show_boxes.values():
                cb.deleteLater()
            self.show_boxes = {}
            for i, suffix in names:
                cb = QtWidgets.QCheckBox(suffix)
                cb.setChecked(True)
                cb.setToolTip("Show this channel (display only, the recording keeps every channel)")
                cb.toggled.connect(lambda _on: self._apply_show())
                self.show_row.addWidget(cb)
                self.show_boxes[i] = cb
        for i, p in enumerate(self.panels):
            e = by_slot.get(i)
            if e is not None:
                multi = sum(1 for x in chans if x["camera"] == e["camera"]) > 1
                p.title.setText(f"{e['suffix']}  ·  camera {e['camera']}, {e['led_name']}"
                                + ("  ·  multiplexed" if multi else ""))
        self._by_slot = by_slot
        self._apply_show()

    def _apply_show(self):
        by_slot = getattr(self, "_by_slot", {})
        for i, p in enumerate(self.panels):
            cb = self.show_boxes.get(i)
            p.setVisible((i in by_slot or not by_slot) and (cb is None or cb.isChecked()))
        for i, c in list(self._trace_curves.items()):
            cb = self.show_boxes.get(i)
            c.setVisible(i in by_slot and (cb is None or cb.isChecked()))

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
        """Place with the next click, on the Opto page image (or on the first camera on Acquire)."""
        self._placing = shape
        self.opto.hint.setText(theme.span("accent", f"Click on the image to place the {shape}."))

    def _image_clicked(self, x, y):
        if self._placing:
            self.opto.add_target(self._placing, x, y)
            self._placing = None
            self.opto.hint.setText("Drag targets to move them; select a row to highlight it.")
        elif self.calib.click_aim.isChecked():
            self.calib.aim_at(x, y)
            self.panels[0].set_aim((x, y))

    def _draw_targets(self):
        for panel in (self.panels[0], self.opto.image):
            panel.set_targets(self.engine.opto_plan.targets, self.opto.selected_target(), editable=True,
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
            if not self.engine.session.get("mouse_id"):
                box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, "No session",
                                            "No session is saved, so this recording will have no animal ID. "
                                            "Record anyway?", parent=self)
                go = box.addButton("Record anyway", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
                box.addButton("Open Session", QtWidgets.QMessageBox.ButtonRole.RejectRole)
                box.exec()
                if box.clickedButton() is not go:
                    self.nav.setCurrentIndex(PAGES.index("Session"))
                    return
            info = self.engine.start_recording(self._params(), self.duration.value(), self.notes.text())
            self.state_label.setText(f"Recording {info['names']['base']}…")
            self.progress.setMaximum(info["frames"])
            self.progress.setValue(0)
            self._rec_t0 = time.time()
        except Exception as error:
            if self.engine.state == "idle":
                self.session.add_failed(str(error))
            self._error(error)

    def _stop(self):
        if self.engine.state == "recording" and self.engine.job:
            done = min((self.engine.cam_progress[c].get("written", 0) for c in self.engine.job.get("cams", [])),
                       default=0)
            if StopDialog(int(done), self).exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return
        self.engine.stop()
        self.engine.make_safe()

    def _snapshot(self):
        """Frames on screen as 16-bit PNG, one per visible channel; display only, the recording is not touched."""
        if not self._last_frames:
            self._flash("No frame yet: start Live or a recording.")
            return
        folder = resolve_path(self.cfg, self.folder.text() or self.cfg["save_folder"]) / "snapshots"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            saved = []
            for i, frame in self._last_frames.items():
                cb = self.show_boxes.get(i)
                if cb is not None and not cb.isChecked():
                    continue
                a = np.ascontiguousarray(frame, dtype=np.uint16)
                img = QtGui.QImage(a.data, a.shape[1], a.shape[0], a.strides[0], QtGui.QImage.Format.Format_Grayscale16)
                name = folder / f"{stamp}_{self._slot_names.get(i, f'slot{i}')}.png"
                if not img.copy().save(str(name)):
                    raise OSError(f"could not write {name}")
                saved.append(name.name)
            self.engine._msg(f"Snapshot: {', '.join(saved)} in {folder}")
            self._flash(f"Snapshot saved: {', '.join(saved)}")
        except Exception as error:
            self._error(error)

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
        now = time.time()
        running = state in ("live", "recording")
        if running != getattr(self, "_opto_running", None):
            self._opto_running = running
            self.opto.set_running(running)
        if running and (not getattr(self, "_trace_running", False) or state != getattr(self, "_trace_kind", "")):
            self._trace = {}  # a new run starts a new trace (start_live / start_recording switch state at once)
            self._trace_t0 = now
            self._trace_kind = state
        self._trace_running = running
        for i, p in enumerate(self.panels):
            got = self.engine.latest_frame(i)
            if got is not None:
                frame, info = got
                self._last_frames[i] = frame
                roi = self.cfg["acquisition"].get("roi") or full_roi(self.engine.sensor).as_list()
                p.show_frame(frame, roi, self.cfg["acquisition"]["binning"], info)
                if i == 0:  # targets are in camera 0 coordinates
                    self.opto.add_frame(frame, roi, self.cfg["acquisition"]["binning"], info,
                                        state in ("live", "recording"))
                if state in ("live", "recording"):
                    d = self._trace.setdefault(i, deque())
                    d.append((now - self._trace_t0, float(frame[::8, ::8].mean())))
                    while d and d[-1][0] - d[0][0] > TRACE_WINDOW_S:
                        d.popleft()
        if now - self._trace_t > 0.2:
            self._trace_t = now
            self._draw_traces()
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
            self.session.refresh()
            self._rec_t0 = None
            self.state_label.setText(theme.span("warning", "; ".join(probs)) if probs
                                     else theme.span("ok", "Saved, all frames complete."))
        elif state == "live":
            self.state_label.setText(theme.secondary("Live, nothing is saved"))
        elif before == "live" and state == "idle":
            self.state_label.setText(theme.secondary("Stopped."))
        self._update_header(state)
        if len(self.engine.log) != self._n_msgs:
            new = self.engine.log[self._n_msgs:]
            self._n_msgs = len(self.engine.log)
            worst = next((x for x in reversed(new) if x[1] == "ERROR"), None)
            if worst is not None:
                self.state_label.setText(theme.span("error", worst[2].split("\n")[0]))
            if self.pages.currentIndex() == PAGES.index("Devices"):
                self.devices.update_log()
        if self.pages.currentIndex() == PAGES.index("Devices") and now - self._dev_t > 1.0:
            self._dev_t = now
            self.devices.update_status()
        if state == "idle" and before == "starting":
            self._update_timing()

    def _draw_traces(self):
        t = theme.current()
        by_slot = getattr(self, "_by_slot", {})
        k = 0
        for i in sorted(by_slot):
            d = self._trace.get(i)
            color = theme.SET2[k % len(theme.SET2)]
            k += 1
            c = self._trace_curves.get(i)
            if c is None:
                c = self.traces.plot(pen=pg.mkPen(color, width=1.5))
                self._trace_curves[i] = c
            c.setPen(pg.mkPen(color, width=1.5))
            if d:
                x = np.fromiter((p[0] for p in d), float, len(d))
                y = np.fromiter((p[1] for p in d), float, len(d))
                c.setData(x, y)
            else:
                c.setData([], [])
        for i, c in self._trace_curves.items():
            cb = self.show_boxes.get(i)
            c.setVisible(i in by_slot and (cb is None or cb.isChecked()))
        self.traces.getPlotItem().getAxis("left").setTextPen(t.text2)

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
