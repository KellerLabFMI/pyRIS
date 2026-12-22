"""Main window, laid out as the Keller lab GUI guidelines ask: top bar with the state in words,
problem strip, main buttons, then the pages (Acquire, Playback, Opto stimulation, Calibration, Optics,
Session, Devices, Settings) chosen in a side list, and a status footer.

The look comes from labstyle (see theme.py); this file has no colours, fonts or style sheets.
"""

from __future__ import annotations

import copy
import shutil
import time
from collections import deque
from dataclasses import replace

import numpy as np

import pyqtgraph as pg
from PyQt6 import QtCore, QtGui, QtWidgets

from ..drivers import fixed_settings
from ..engine import profiles
from ..engine.config import resolve_path, rig_name
from ..engine.files import drive_use, recording_folders
from ..engine.timing import MODES, Roi, diagram, full_roi
from .devices_page import DevicesPage, StopDialog
from .image_panel import ImagePanel, RoiThumbnail
from .optics_tab import OpticsTab
from .playback_page import PlaybackPage
from .profile_dialog import ProfileDialog, ask_name
from .session_page import SessionPage
from .settings_page import SettingsPage
from labstyle import SIZE, ProblemStrip, StatusDot, icon, plot_pen, set_kind

from . import theme

CHANNEL_LABELS = {"separate": "Separate cameras (one channel per camera)", "single": "Single channel",
                  "multiplexed": "One camera, LEDs multiplexed"}
MODE_LABELS = {"simultaneous": "Simultaneous",
               "minimal_crosstalk": "Minimal crosstalk (alternating + guard)",
               "sequential": "Sequential (LED from before the first row to after the last)"}
LED_COLORS = theme.SET2
PAGE_ICONS = ("camera", "play", "lightning", "crosshair", "prism", "clipboard", "plug", "gear")
PAGES = ("Acquire", "Playback", "Opto stimulation", "Calibration", "Optics", "Session", "Devices", "Settings")
TRACE_WINDOW_S = 60.0


class PageList(QtWidgets.QFrame):
    """The list of pages: icons only, or icons with names. The button on top switches between the two."""

    switched = QtCore.pyqtSignal(bool)  # names shown

    def __init__(self, names_shown: bool):
        super().__init__()
        set_kind(self, "panel")
        self.list = QtWidgets.QListWidget()
        set_kind(self.list, "sidelist")
        self.list.setIconSize(QtCore.QSize(20, 20))
        self.list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for name, icon_name in zip(PAGES, PAGE_ICONS):
            item = QtWidgets.QListWidgetItem(theme.page_icon(icon_name), name)
            item.setData(QtCore.Qt.ItemDataRole.AccessibleTextRole, name)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.button = QtWidgets.QPushButton()
        set_kind(self.button, "quiet")
        self.button.setIcon(theme.page_icon("sidebar"))
        self.button.setIconSize(QtCore.QSize(20, 20))
        self.button.setShortcut("Ctrl+B")
        self.button.clicked.connect(lambda: self._switch(not self.names_shown))
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, SIZE["gap"], 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.button, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.list, 1)
        self.show_names(names_shown)

    def _switch(self, on):
        self.show_names(on)
        self.switched.emit(on)

    def show_names(self, on: bool) -> None:
        self.names_shown = on
        for i, name in enumerate(PAGES):
            item = self.list.item(i)
            item.setText(name if on else "")
            item.setToolTip("" if on else name)
        self.setFixedWidth(186 if on else 68)
        self.button.setFixedWidth(68)  # in line with the icons below
        text = "Show icons only" if on else "Show the page names"
        self.button.setToolTip(f"{text} (Ctrl+B)")
        self.button.setAccessibleName(text)


class _MsAxis(pg.AxisItem):
    """Time axis with the unit on each tick, so that no line is needed for an axis label."""

    def __init__(self):
        super().__init__("bottom")
        self.enableAutoSIPrefix(False)

    def tickStrings(self, values, scale, spacing):
        return [f"{v:g} ms" for v in np.round(np.asarray(values, float), 6)]


class _SettingsColumn(QtWidgets.QScrollArea):
    """The settings of the Acquire page. The timing diagram gives way first when the window is low or a
    message needs lines, so that every setting stays in view; only a very low window scrolls."""

    DIAGRAM = (72, 130)  # px, lowest and full height
    diagram = None

    def __init__(self):
        super().__init__()
        self._later = QtCore.QTimer(self)  # owned: stops with the window
        self._later.setSingleShot(True)
        self._later.timeout.connect(self.fit)

    def fit(self):
        w = self.widget()
        if self.diagram is None or w is None or self.diagram.isHidden():
            return
        lay = w.layout()
        width = self.viewport().width()
        need = lay.heightForWidth(width) if lay.hasHeightForWidth() else lay.sizeHint().height()
        low, full = self.DIAGRAM
        height = max(low, min(full, self.viewport().height() - (need - self.diagram.height())))
        if height != self.diagram.height():
            self.diagram.setFixedHeight(height)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self.fit()

    def eventFilter(self, obj, ev):
        if obj is self.widget() and ev.type() == QtCore.QEvent.Type.LayoutRequest:  # a row appeared or grew
            self._later.start(0)
        return super().eventFilter(obj, ev)


class MainWindow(QtWidgets.QMainWindow):
    """One engine. In a setup with several units it is a page of their window (units_window.py)."""

    closed = QtCore.pyqtSignal()  # the engine has ended

    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self.cfg = engine.cfg
        self.setWindowTitle(f"pyRIS {rig_name(self.cfg)}".strip())
        self.resize(1700, 1000)
        self._placing = None
        self._sched = None
        self._rec_t0 = None
        self._disk_t = 0.0
        self._last_dropped = None
        self.recording = ""  # name of the recording that the footer is about
        self._final = None            # (status, words) of the last finished recording, for the top bar
        self._rec_base = "Recording"
        self._files_done = 0             # finished files of the running recording
        self._record_asked = False  # the pending one: everything has been asked
        self._may_close = False  # everything has been asked before closing
        self._record_pending = False  # Record was pressed during Live: start once Live has stopped
        self._problems_shown = set()
        self.cfg.setdefault("display", {})

        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer = QtWidgets.QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        gap = SIZE["gap"]
        outer.addWidget(self._build_header())
        self.pages = QtWidgets.QStackedWidget()
        self.problems = ProblemStrip()  # errors and data problems stay here until acknowledged
        self.page_list = PageList(bool(self.cfg["display"].get("page_names", False)))
        self.page_list.switched.connect(lambda on: self.cfg["display"].update(page_names=on))
        self.nav = self.page_list.list
        body = QtWidgets.QWidget()
        bl = QtWidgets.QVBoxLayout(body)
        bl.setContentsMargins(gap, gap, gap, gap)
        bl.setSpacing(gap)
        bl.addWidget(self.problems)
        bl.addWidget(self._build_toolbar())
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(gap)
        row.addWidget(self.page_list)
        row.addWidget(self.pages, 1)
        bl.addLayout(row, 1)
        outer.addWidget(body, 1)

        # ---- Acquire: settings panels on the left, toolbar, images and traces on the right
        split = QtWidgets.QSplitter()
        self.pages.addWidget(split)
        scroll = _SettingsColumn()
        scroll.setWidgetResizable(True)
        left = QtWidgets.QWidget()
        scroll.setWidget(left)
        scroll.setMinimumWidth(490)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.left_scroll = scroll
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
        split.addWidget(right)
        split.setStretchFactor(1, 3)
        split.setSizes([490, 1350])
        cams = QtWidgets.QWidget()
        cl = QtWidgets.QHBoxLayout(cams)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(8)
        sensor = (self.engine.sensor.width, self.engine.sensor.height)
        self.panels = [ImagePanel("", sensor) for _ in range(self.engine.n_slots)]  # see _label_panels
        self.ref = self.engine.installed[0]  # the camera on which regions and targets are drawn
        for p in self.panels:
            cl.addWidget(p)
            p.color_chosen.connect(self._color_chosen)
        self.panels[self.ref].clicked.connect(self._image_clicked)
        rl.addWidget(cams, 1)
        strip = QtWidgets.QHBoxLayout()
        strip.setSpacing(8)
        strip.addWidget(self._build_traces(), 1)
        self.thumb = RoiThumbnail(sensor)  # the recording region is the same for all channels: shown once
        strip.addWidget(self.thumb)
        rl.addLayout(strip)
        self.playback = PlaybackPage(engine)
        self.playback.problem.connect(self._problem)
        self.playback.color_chosen.connect(self._color_chosen)
        self.pages.addWidget(self.playback)
        self.opto = self.calib = None  # only on setups with laser and galvos
        if engine.has_opto:
            self._build_opto()
        else:
            for name in ("Opto stimulation", "Calibration"):  # an empty page keeps the numbers of the others
                self.pages.addWidget(QtWidgets.QWidget())
                self.nav.item(PAGES.index(name)).setHidden(True)
        self.optics = OpticsTab(engine)
        self.pages.addWidget(self.optics)
        self.session = SessionPage(engine)
        self.pages.addWidget(self.session)
        self.devices = DevicesPage(engine)
        self.pages.addWidget(self.devices)
        self.settings = SettingsPage(engine, on_display=self._display_settings_changed,
                                     on_storage=self._storage_settings_changed)
        self.pages.addWidget(self.settings)
        self.nav.currentRowChanged.connect(self._page_changed)
        outer.addWidget(self._build_footer())

        self._update_colors()
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)
        self._n_msgs = 0
        self._last_frames = {}
        self._moving = None  # the region while it is being moved in the overview of several setups
        self._dev_t = 0.0
        self._flash_timer = QtCore.QTimer(self, singleShot=True)  # goes with the window when a profile is changed
        self._flash_timer.timeout.connect(self.state_label.clear)
        self.next_profile = None  # set when the program is to start again with another profile
        self._update_timing()
        self._draw_targets()
        self._params()
        self._kept = profiles.comparable(profiles.snapshot(self.cfg))  # to see what was changed since
        self._show_profile()

    def _build_opto(self):
        from .calib_tab import CalibTab
        from .opto_tab import OptoTab
        self.opto = OptoTab(self.engine)
        self.opto.changed.connect(self._draw_targets)
        self.opto.place_requested.connect(self._start_placing)
        self.opto.image.clicked.connect(self._image_clicked)
        self.opto.image.color_chosen.connect(self._color_chosen)
        self.opto.live_requested.connect(lambda on: self._live() if on else self._stop())
        self.pages.addWidget(self.opto)
        self.calib = CalibTab(self.engine)
        page = QtWidgets.QScrollArea()  # taller than a low screen: must not make the whole window that high
        page.setWidgetResizable(True)
        page.setWidget(self.calib)
        self.pages.addWidget(page)

    # ------------------------------------------------------------------ header, toolbar, footer
    def _build_header(self):
        """Top bar: what the program is doing, in words, with the file and the saved-frame counter."""
        h = QtWidgets.QFrame()
        h.setProperty("kind", "bar")
        lay = QtWidgets.QHBoxLayout(h)
        simulated = " (simulated)" if self.cfg.get("_simulate") else ""
        lay.addWidget(QtWidgets.QLabel(f"pyRIS {rig_name(self.cfg)}".strip() + simulated))
        self.state_dot = StatusDot("idle", "Idle")
        lay.addWidget(self.state_dot)
        self.counter = theme.label("", "numbers")
        lay.addWidget(self.counter)
        lay.addStretch(1)
        lay.addWidget(theme.label("Profile"))
        self.profile_btn = QtWidgets.QPushButton()
        self.profile_btn.setToolTip("Save all settings under a name, or change to the settings of another profile")
        menu = QtWidgets.QMenu(self.profile_btn)
        self.update_action = menu.addAction(icon("floppy-disk"), "", self._update_profile)
        menu.addAction("Save as new profile…", self._save_as_profile)
        menu.addSeparator()
        self.switch_action = menu.addAction("Open another profile…", self._switch_profile)
        self.profile_btn.setMenu(menu)
        lay.addWidget(self.profile_btn)
        self.clock = theme.label("00:00:00", "numbers")
        lay.addWidget(self.clock)
        return h

    def _build_toolbar(self):
        """The main buttons. Record is the only primary button of the window."""
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.rec_btn = QtWidgets.QPushButton("Record")
        set_kind(self.rec_btn, "primary")
        self.rec_btn.setIcon(icon("record", "on_accent"))
        self.live_btn = QtWidgets.QPushButton("Live")
        self.live_btn.setIcon(icon("crosshair"))
        self.live_btn.setToolTip("Live view with the real timing (board triggers, LEDs); nothing is saved")
        self.stop_btn = QtWidgets.QPushButton("Stop")
        self.stop_btn.setIcon(icon("stop"))
        self.snap_btn = QtWidgets.QPushButton("Snapshot")
        self.snap_btn.setIcon(icon("camera"))
        self.snap_btn.setToolTip("Save the frames on screen as 16-bit PNG (save folder / snapshots)")
        self.rec_btn.clicked.connect(self._record)
        self.live_btn.clicked.connect(self._live)
        self.stop_btn.clicked.connect(self._stop)
        self.snap_btn.clicked.connect(self._snapshot)
        for b in (self.rec_btn, self.live_btn, self.stop_btn, self.snap_btn):
            lay.addWidget(b)
        self.state_label = theme.label("")  # short notes that are not problems
        lay.addWidget(self.state_label, 1)
        self.show_boxes = {}
        self.show_row = QtWidgets.QHBoxLayout()
        self.show_row.setSpacing(SIZE["padding"])
        lay.addLayout(self.show_row)
        return w

    def _build_traces(self):
        """Mean intensity of each channel over the last minute (display only, from the preview frames)."""
        self.traces = pg.PlotWidget()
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
        f = QtWidgets.QFrame()
        f.setProperty("kind", "bar")
        lay = QtWidgets.QHBoxLayout(f)
        lay.setSpacing(2 * SIZE["gap"])

        def pair(name):
            box = QtWidgets.QHBoxLayout()
            box.setSpacing(5)
            box.addWidget(theme.label(name))
            val = theme.label("–", "numbers")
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

    def _display_settings_changed(self):
        self._update_colors()
        self.live_rec.setChecked(bool(self.cfg["display"].get("live_during_recording", True)))

    def _storage_settings_changed(self):
        st = self.cfg["storage"]
        self.online.setChecked(bool(st["online_compression"]))
        self.codec.setCurrentIndex(0 if st["codec"] == "zstd" else 1)
        self.delete_raw.setChecked(bool(st["delete_raw_after_verify"]))
        self._update_timing()  # number of files

    def _page_changed(self, i):
        if self.pages.currentIndex() == PAGES.index("Devices") and PAGES[i] != "Devices":
            self.devices.tests.all_off()  # nothing stays lit behind the user's back
        self.pages.setCurrentIndex(i)
        if PAGES[i] == "Devices":
            self.devices.update_status()
            self.devices.update_log()
        elif PAGES[i] == "Session":
            self.session.refresh()

    def _update_colors(self):
        for p in self.panels + ([self.opto.image] if self.opto else []):
            p.set_color(theme.channel_color(self.cfg, p.channel))
        self.playback.update_colors()

    def _color_chosen(self, suffix, color):
        """One colour per channel, the same on every page; kept for the next start."""
        self.cfg["display"].setdefault("channel_colors", {})[suffix] = color
        self._update_colors()

    def _flash(self, msg, ms=8000):
        """A short note next to the buttons, for things that are not problems (also in Devices, Log)."""
        self.state_label.setText(msg)
        self._flash_timer.start(ms)

    def state_shown(self) -> tuple[str, str]:
        """(status kind, words) as in the top bar."""
        return getattr(self, "_state_shown", None) or ("idle", "Starting")

    def problem_text(self) -> str:
        """The newest problem that nobody has acknowledged, or an empty text."""
        return self._last_problem if not self.problems.isHidden() else ""

    def frames_saved(self) -> int:
        """Per channel, of the running recording."""
        return int(min((self.engine.cam_progress[c].get("written", 0)
                        for c in (self.engine.job or {}).get("cams", [])), default=0))

    def _problem(self, message):
        """An error or a data problem: shown in the problem strip until the user acknowledges it."""
        if self.problems.isHidden():
            self._problems_shown = set()
        message = str(message)
        if message not in self._problems_shown:
            self._problems_shown.add(message)
            self._last_problem = message
            self.problems.add(message)

    # ------------------------------------------------------------------ left panel
    def _group(self, title):
        g = theme.Panel(title)
        g.body.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.left.addWidget(g)
        return g

    def _build_timing(self):
        a = self.cfg["acquisition"]
        v = self._group("Imaging timing").body
        self.mode = theme.ShortCombo()
        for m in MODES:
            self.mode.addItem(MODE_LABELS[m], m)
        self.mode.setCurrentIndex(MODES.index(a["mode"]) if a["mode"] in MODES else MODES.index("minimal_crosstalk"))
        # the button above a field chooses which of the two is set by hand; the other is computed
        self.enforce_exp = QtWidgets.QRadioButton("Exposure")
        self.enforce_exp.setToolTip("Set the exposure (LED light per frame); the frame rate is the highest possible")
        self.enforce_fps = QtWidgets.QRadioButton("Frame rate")
        self.enforce_fps.setToolTip("Set the frame rate per channel; the exposure is the longest possible")
        self._enforce = QtWidgets.QButtonGroup(self)  # they have different parents
        self._enforce.addButton(self.enforce_exp)
        self._enforce.addButton(self.enforce_fps)
        (self.enforce_fps if a["enforce"] == "fps" else self.enforce_exp).setChecked(True)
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
        self.guard = QtWidgets.QDoubleSpinBox()
        self.guard.setRange(0, 100)
        self.guard.setDecimals(3)
        self.guard.setSuffix(" ms")
        self.guard.setValue(a["guard_ms"])
        self.guard.setToolTip("Minimal crosstalk: dark time between one LED and the other camera's exposure.\n"
                              "Sequential: how long an LED is on before its camera starts (at least "
                              f"{self.cfg['led_limits'].get('settle_us', 100):g} µs).")
        self.sim_led = theme.ShortCombo()
        self.sim_led.addItem("LEDs on continuously", "continuous")
        self.sim_led.addItem("LEDs only while all rows expose", "global")
        self.sim_led.setCurrentIndex(0 if a["simultaneous_led"] == "continuous" else 1)
        self.binning = QtWidgets.QComboBox()
        for b in (1, 2, 4):
            self.binning.addItem(f"{b} x {b}", b)
        self.binning.setCurrentIndex([1, 2, 4].index(int(a["binning"])))
        self._sim_cell = theme.form_field("LED light", self.sim_led)  # only in simultaneous mode
        v.addLayout(theme.side_by_side((theme.form_field("Mode", self.mode), 5), (self._sim_cell, 5),
                                       (theme.form_field("Binning", self.binning), 3)))
        v.addLayout(theme.side_by_side(theme.form_field(self.enforce_exp, self.exp),
                                       theme.form_field(self.enforce_fps, self.fps),
                                       theme.form_field("LED guard", self.guard)))
        for w in (self.exp, self.fps, self.guard):
            w.setFixedHeight(SIZE["control_height"])
        self.timing_text = theme.ElidedLabel()
        v.addWidget(self.timing_text)
        self.timing_status = theme.StatusList(short=True)  # why a schedule is refused, and what to watch
        v.addWidget(self.timing_status)
        self.diag = pg.PlotWidget(axisItems={"bottom": _MsAxis()})
        self.diag.setFixedHeight(_SettingsColumn.DIAGRAM[1])
        self.left_scroll.diagram = self.diag
        self.diag.hideAxis("left")
        self.diag.setMouseEnabled(x=True, y=False)
        v.addWidget(self.diag)
        for w in (self.mode, self.sim_led, self.binning):
            w.currentIndexChanged.connect(self._update_timing)
        self.binning.currentIndexChanged.connect(self._restart_live_if_running)  # the running one has the old size
        for w in (self.exp, self.fps, self.guard):
            w.editingFinished.connect(self._update_timing)
        for w in (self.enforce_exp, self.enforce_fps):
            w.toggled.connect(self._update_timing)

    def _build_channels(self):
        a = self.cfg["acquisition"]
        v = self._group("Channels").body
        self.ch_mode = theme.ShortCombo()
        cams = self.engine.installed
        for key, label in CHANNEL_LABELS.items():
            if not (key == "separate" and len(cams) < 2 or key == "multiplexed" and len(self.cfg["leds"]) < 2):
                self.ch_mode.addItem(label, key)
        self.ch_mode.setCurrentIndex(max(0, self.ch_mode.findData(a.get("channel_mode", "separate"))))
        self.ch_cam = theme.ShortCombo()
        for i in cams:
            self.ch_cam.addItem(f"Camera {i} ({self.cfg['cameras'][i]['suffix']})", i)
        self.ch_led = theme.ShortCombo()
        for j, led in enumerate(self.cfg["leds"]):
            self.ch_led.addItem(led["name"], j)
        sc = a.get("single", {})
        mc = a.get("multiplexed", {})
        cam0 = int(sc.get("camera", 0)) if a.get("channel_mode") == "single" else int(mc.get("camera", 0))
        self.ch_cam.setCurrentIndex(max(0, self.ch_cam.findData(cam0)))
        led = int(sc.get("led", 0))
        if self.ch_mode.currentData() != a.get("channel_mode") or int(sc.get("camera", 0)) not in cams:
            led = int(self.cfg["cameras"][self.ch_cam.currentData()]["led"])  # changed here: the camera's own LED
        self.ch_led.setCurrentIndex(max(0, self.ch_led.findData(led)))
        row = QtWidgets.QHBoxLayout()
        self.ch_leds = []
        for j, led in enumerate(self.cfg["leds"]):
            cb = QtWidgets.QCheckBox(led["name"])
            cb.setChecked(j in [int(x) for x in mc.get("leds", [0, 1])])
            cb.setFixedHeight(SIZE["control_height"])
            row.addWidget(cb)
            self.ch_leds.append(cb)
        # which of them are shown depends on the channel mode
        self._cam_cell = theme.form_field("Camera", self.ch_cam)
        self._led_cell = theme.form_field("LED", self.ch_led)
        self._leds_cell = theme.form_field("LEDs", row)
        v.addLayout(theme.side_by_side((theme.form_field("Recorded", self.ch_mode), 3), (self._cam_cell, 3),
                                       (self._led_cell, 3), (self._leds_cell, 4)))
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
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        v.addLayout(row)
        self.roi_label = theme.ElidedLabel(kind="numbers")
        row.addWidget(self.roi_label, 1)
        self.draw_btn = QtWidgets.QPushButton("Draw ROI")
        self.draw_btn.setCheckable(True)
        self.draw_btn.toggled.connect(self._toggle_draw)
        full = QtWidgets.QPushButton("Full frame")
        full.clicked.connect(self._full_frame)
        self.draw_btn.setToolTip("Drag the box on the first camera's image, then press the button again to use it.\n"
                                 "The region grows to steps the camera accepts and is kept symmetric about the "
                                 "sensor middle (dual readout).\nA shorter region reads out faster.")
        row.addWidget(self.draw_btn)
        row.addWidget(full)

    def _build_recording(self):
        a = self.cfg["acquisition"]
        st = self.cfg["storage"]
        v = self._group("Recording").body

        def folder_row(edit):
            browse = QtWidgets.QPushButton()
            browse.setIcon(icon("folder-open"))
            browse.setToolTip("Choose the folder")
            browse.setAccessibleName("Browse")
            browse.clicked.connect(lambda: self._browse(edit))
            edit.editingFinished.connect(self._folders_changed)
            return theme.side_by_side((edit, 1), (browse, 0))

        self.folder = theme.PathEdit(str(resolve_path(self.cfg, self.cfg["save_folder"])))
        own = [str(x or "") for x in self.cfg.get("camera_folders") or []]
        own += [""] * (len(self.cfg["cameras"]) - len(own))
        two = len(self.engine.installed) > 1
        self.split_folders = QtWidgets.QCheckBox("Own folder for each camera")
        self.split_folders.setChecked(any(own) and two)
        self.split_folders.setVisible(two)
        self.split_folders.setToolTip("Movies of each camera go to its own folder, for example on two drives. The "
                                      "_acq.json with the settings stays in the save folder.")
        v.addLayout(theme.side_by_side((theme.label("Save folder"), 1), (self.split_folders, 0)))
        v.addLayout(folder_row(self.folder))
        self.folder_free = theme.Status(short=True)  # when every camera uses this folder
        v.addWidget(self.folder_free)
        self.cam_folder_box = QtWidgets.QWidget()
        box = QtWidgets.QHBoxLayout(self.cam_folder_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(SIZE["gap"])
        self.cam_folders, self.cam_free = [], []
        for i, cam in enumerate(self.cfg["cameras"]):
            edit = theme.PathEdit(str(resolve_path(self.cfg, own[i])) if own[i] else "")
            edit.setPlaceholderText("same as above")
            self.cam_folders.append(edit)
            self.cam_free.append(theme.Status(short=True))
            cell = theme.form_field(f"Folder of camera {i} ({cam['suffix']})", folder_row(edit), self.cam_free[-1])
            box.addWidget(cell, 1, QtCore.Qt.AlignmentFlag.AlignTop)
            cell.setVisible(i in self.engine.installed)
        self.cam_folder_box.setVisible(self.split_folders.isChecked())
        self.split_folders.toggled.connect(self.cam_folder_box.setVisible)
        self.split_folders.toggled.connect(self._folders_changed)
        v.addWidget(self.cam_folder_box)
        self.duration = QtWidgets.QDoubleSpinBox()
        self.duration.setRange(0.1, 86400)
        self.duration.setDecimals(1)
        self.duration.setSuffix(" s")
        self.duration.setFixedHeight(SIZE["control_height"])
        self.duration.setValue(a["duration_s"])
        self.duration.editingFinished.connect(self._update_timing)
        self.codec = theme.ShortCombo()
        self.codec.addItem("zstd (fast, needs HDF5 plugin in MATLAB)", "zstd")
        self.codec.addItem("gzip (plain MATLAB h5read)", "gzip")
        self.codec.setCurrentIndex(0 if st["codec"] == "zstd" else 1)
        self.notes = QtWidgets.QLineEdit()
        self.notes.setPlaceholderText("saved with it")
        self.notes.setToolTip("A note that is saved with this recording")
        v.addLayout(theme.side_by_side(theme.form_field("Duration", self.duration), theme.form_field("Note", self.notes),
                                       theme.form_field("Compression", self.codec)))
        self.size_label = theme.ElidedLabel()
        v.addWidget(self.size_label)
        self.online = QtWidgets.QCheckBox("Compress online")
        self.online.setToolTip("Lossless copy, made in the background from the raw file while recording")
        self.online.setChecked(bool(st["online_compression"]))
        self.delete_raw = QtWidgets.QCheckBox("Delete raw")
        self.delete_raw.setToolTip("Delete the raw .wid after its compressed copy was verified byte for byte")
        self.delete_raw.setChecked(bool(st["delete_raw_after_verify"]))
        self.live_rec = QtWidgets.QCheckBox("Live view")
        self.live_rec.setChecked(bool(self.cfg["display"].get("live_during_recording", True)))
        self.live_rec.setToolTip("Update the images while recording. They are copies for the display; the files are "
                                 "the same either way. The live view slows down or pauses by itself while the "
                                 "recording is behind. Can be changed during a recording.")
        self.live_rec.toggled.connect(self.engine.set_live_during_recording)
        row = theme.side_by_side((self.online, 0), (self.delete_raw, 0), (self.live_rec, 0))
        row.addStretch(1)
        v.addLayout(row)
        self.numbers_note = theme.Status(short=True)
        if self.engine.test_numbers:
            self.numbers_note.set("warning", "Test stack IDs" + (
                "" if self.cfg.get("_simulate") else ": the lab's folder is not entered in Settings, General"))
        self.numbers_note.setVisible(self.engine.test_numbers)
        v.addWidget(self.numbers_note)
        self.live_note = theme.ElidedLabel()
        self.live_note.hide()
        v.addWidget(self.live_note)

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
        self._folders_changed()
        st = self.cfg["storage"]
        st["online_compression"] = self.online.isChecked()
        st["codec"] = self.codec.currentData()
        st["delete_raw_after_verify"] = self.delete_raw.isChecked()
        return self.engine.params()

    def acquire_settings(self) -> dict:
        """What is set on the Acquire page, without the save folder and the note: for the other setups in this window."""
        self._params()
        a, st = self.cfg["acquisition"], self.cfg["storage"]
        return copy.deepcopy({
            "acquisition": {k: a.get(k) for k in ("mode", "enforce", "exposure_ms", "fps", "guard_ms", "simultaneous_led",
                                                  "binning", "channel_mode", "single", "multiplexed", "roi", "duration_s")},
            "storage": {k: st[k] for k in ("online_compression", "codec", "delete_raw_after_verify")},
            "live_during_recording": self.live_rec.isChecked()})

    def same_hardware(self, other: MainWindow) -> bool:
        """Do the settings of the Acquire page mean the same on both?"""
        def facts(w):
            s = w.engine.sensor
            return (s.width, s.height, w.engine.installed, [c["suffix"] for c in w.cfg["cameras"]],
                    [led["name"] for led in w.cfg["leds"]])
        return facts(self) == facts(other)

    def use_acquire_settings(self, settings: dict) -> None:
        a, st = settings["acquisition"], settings["storage"]
        self.draw_btn.setChecked(False)  # a region that is being drawn is replaced as well
        choices = [(self.mode, a["mode"]), (self.sim_led, a["simultaneous_led"]), (self.binning, a["binning"]),
                   (self.ch_mode, a["channel_mode"]), (self.codec, st["codec"])]
        chosen = a.get(a["channel_mode"]) or {}
        if "camera" in chosen:
            choices.append((self.ch_cam, chosen["camera"]))
        if "led" in chosen:
            choices.append((self.ch_led, chosen["led"]))
        numbers = [(self.exp, a["exposure_ms"]), (self.fps, a["fps"]), (self.guard, a["guard_ms"]),
                   (self.duration, a["duration_s"])]
        ticks = [(self.enforce_exp, a["enforce"] != "fps"), (self.enforce_fps, a["enforce"] == "fps"),
                 (self.online, st["online_compression"]), (self.delete_raw, st["delete_raw_after_verify"])]
        if "leds" in chosen:
            ticks += [(cb, j in chosen["leds"]) for j, cb in enumerate(self.ch_leds)]
        widgets = [w for w, _ in choices + numbers + ticks]
        for w in widgets:
            w.blockSignals(True)  # the timing is computed once, when all are set
        try:
            for w, value in choices:
                w.setCurrentIndex(w.findData(value))
            for w, value in numbers:
                w.setValue(value)
            for w, on in ticks:
                w.setChecked(bool(on))
        finally:
            for w in widgets:
                w.blockSignals(False)
        self.cfg["acquisition"]["roi"] = copy.deepcopy(a["roi"])
        self.live_rec.setChecked(settings["live_during_recording"])
        self._channels_changed()
        self._restart_live_if_running()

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
                   "this long; the camera exposure is derived from it. In sequential it is the camera exposure; "
                   "the LED is on longer.") if w is self.exp else ""
            w.setToolTip("Computed maximum (the other value is enforced)" if ro else tip)
        cm = self.ch_mode.currentData()
        self._cam_cell.setVisible(cm in ("single", "multiplexed"))
        self._led_cell.setVisible(cm == "single")
        self._leds_cell.setVisible(cm == "multiplexed")
        self._label_panels(sched)
        self.guard.setEnabled(params.mode != "simultaneous")
        self._sim_cell.setVisible(params.mode == "simultaneous")
        ms = 1e3 / sched.sample_rate_hz
        self.timing_text.setText(f"Cycle {sched.cycle_ticks * ms:.2f} ms, camera exposure "
                                 f"{sched.exposure_ticks * ms:.2f} ms, readout {sched.readout_ticks * ms:.2f} ms",
                                 detail=sched.describe())
        self.timing_status.set_rows([("error", e) for e in sched.errors] + [("warning", w) for w in sched.warnings]
                                    + self._faster_with_one_channel(params, sched))
        self.diag.setVisible(not sched.errors)  # a refused schedule has no timing to show
        self._draw_diagram(sched)
        roi = params.roi or full_roi(self.engine.sensor)
        b = params.binning
        self.roi_label.setText(f"{roi.width} x {roi.height} at {roi.x0}, {roi.y0}",
                               detail=f"x {roi.x0}, y {roi.y0}, {roi.width} x {roi.height} sensor px → "
                                      f"frames {roi.width // b} x {roi.height // b} px")
        for p in self.panels:
            p.set_region(roi.as_list())
        self.thumb.set_roi(roi.as_list(), (self.engine.sensor.width, self.engine.sensor.height))
        n = int(round(self.duration.value() * sched.fps))
        frame_b = (roi.width // b) * (roi.height // b) * 2 + 4
        ncam = len(sched.cameras)
        self._loads = {}  # camera: (bytes of the recording, bytes per second)
        for e in self._by_slot.values():
            size, rate = self._loads.get(e["camera"], (0, 0))
            self._loads[e["camera"]] = (size + frame_b * n, rate + frame_b * sched.fps)
        self._disk_t = 0.0
        minutes = float(self.cfg["storage"].get("max_file_min", 5.0))
        per_file = int(round(minutes * 60 * sched.fps))
        files = -(-n // per_file) if per_file > 0 else 1
        in_files = f" in {files} files" if files > 1 else ""
        size = (f"{frame_b * n * ncam / 1e9:.1f} GB{in_files}, {n:,} frames per channel, "
                f"{frame_b * sched.fps * ncam / 1e6:.0f} MB/s")
        self.size_label.setText(size, detail=f"{size}, {ncam} channel{'s' if ncam != 1 else ''}"
                                + (f"\nEach file holds up to {minutes:g} min; there is no gap between them."
                                   if files > 1 else ""))
        self.rec_btn.setEnabled(sched.ok and self.engine.state == "idle")
        self.live_btn.setEnabled(sched.ok and self.engine.state == "idle")

    def _faster_with_one_channel(self, params, sched) -> list:
        """With one channel there is no other LED to keep out: say what the LED pauses cost."""
        if len(sched.cameras) != 1 or params.mode == "simultaneous" or params.enforce == "fps" or sched.errors:
            return []
        best = self.engine.plan(replace(params, mode="simultaneous", simultaneous_led="continuous"))
        if best.errors or best.fps < 1.1 * sched.fps:
            return []
        return [("idle", f"One channel: Simultaneous, LEDs on continuously, reaches {best.fps:.1f} Hz.")]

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
                cb.hide()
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
                p.set_channel(e["suffix"], theme.channel_color(self.cfg, e["suffix"]))
                if self.opto and i == self.ref:  # the Opto page shows the same frames
                    self.opto.image.set_channel(p.channel, p.color)
        self._by_slot = by_slot
        self._apply_show()

    def _apply_show(self):
        by_slot = getattr(self, "_by_slot", {})
        for i, p in enumerate(self.panels):
            cb = self.show_boxes.get(i)
            p.setVisible((i in by_slot or not by_slot) and (cb is None or cb.isChecked()))
        self.thumb.feed_from(next((p for p in self.panels if not p.isHidden()), self.panels[0]), self.panels)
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
            label.setPos(-d["lead_ms"], y)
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
            label.setPos(-d["lead_ms"], y)
            self.diag.addItem(label)
            y += 1
        self.diag.setXRange(-0.5 * d["cycle_ms"], 2 * d["cycle_ms"])
        self.diag.setYRange(-0.2, y + 0.2)
        self.diag.invertY(True)

    # ------------------------------------------------------------------ ROI and targets
    def _toggle_draw(self, on):
        if on:  # the region is the same for all cameras: draw it on an image that is shown
            self._roi_panel = next((x for x in self.panels if not x.isHidden()), self.panels[self.ref])
        p = getattr(self, "_roi_panel", self.panels[self.ref])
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
            QtCore.QTimer.singleShot(300, self._live_again)

    def _live_again(self):
        if self.engine.state == "idle" and not self._record_pending:  # a recording may have been started meanwhile
            self._live()

    # ---- the overview of several setups: move the region while Live shows the whole sensor
    def begin_region_move(self) -> Roi | None:
        """Until end_region_move the region is the whole sensor. Returns the region, None if there is none."""
        self._params()
        roi = self.cfg["acquisition"].get("roi")
        if not roi:
            return None
        self._moving = {"roi": Roi(*roi), "light_ms": self.exp.value()}
        self.cfg["acquisition"]["roi"] = None
        self._restart_live_if_running()
        return self._moving["roi"]

    def end_region_move(self, roi: Roi, live_again: bool = True) -> None:
        self._moving = None
        self.cfg["acquisition"]["roi"] = roi.as_list()
        self._update_timing()
        if live_again:
            self._restart_live_if_running()

    def _start_placing(self, shape):
        """Place with the next click, on the Opto page image (or on the first camera on Acquire)."""
        self._placing = shape
        self.opto.hint.setText(f"Click on the image to place the {shape}.")

    def _image_clicked(self, x, y):
        if not self.opto:
            return
        if self._placing:
            self.opto.add_target(self._placing, x, y)
            self._placing = None
            self.opto.hint.setText("Drag targets to move them; select a row to highlight it.")
        elif self.calib.click_aim.isChecked():
            self.calib.aim_at(x, y)
            self.panels[self.ref].set_aim((x, y))

    def _draw_targets(self):
        if not self.opto:
            return
        for panel in (self.panels[self.ref], self.opto.image):
            panel.set_targets(self.engine.opto_plan.targets, self.opto.selected_target(), editable=True,
                              on_moved=self.opto.target_moved)

    # ------------------------------------------------------------------ run
    def _browse(self, edit):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Save folder", edit.text() or self.folder.text())
        if d:
            edit.setText(d)
            self._folders_changed()

    def _folders_changed(self):
        self.cfg["save_folder"] = self.folder.text()
        split = self.split_folders.isChecked()
        self.cfg["camera_folders"] = [e.text().strip() if split else "" for e in self.cam_folders]
        self._disk_t = 0.0  # show the free space of the new folders now

    def _live(self):
        self.counter.clear()  # nothing of the last recording beside "Live, not saving"
        self.recording = ""
        try:
            if self._moving:  # the whole sensor, with the same light; the frame rate is what is then possible
                self.engine.start_live(replace(self._params(), enforce="exposure",
                                               exposure_s=self._moving["light_ms"] / 1e3))
                return
            self._update_timing()
            self.engine.start_live(self._params())
        except Exception as error:
            self._error(error)

    def _record(self, _checked=False, *, asked=False):
        """asked: the missing session was accepted elsewhere (several setups started together)."""
        try:
            self._update_timing()
            errors = self.opto.check(self.duration.value()) if self.engine.opto_plan.events else []
            if errors:
                raise ValueError("Stimulation plan:\n" + "\n".join(errors))
            if self.engine.state == "live":
                # nothing waits in the GUI thread: the recording starts from _tick once Live has stopped
                self.engine.stop()
                self._record_pending, self._record_asked = True, asked
                return
            if not asked and not self.engine.session.get("mouse_id"):
                box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, "No session",
                                            "No session is saved, so this recording will have no animal ID. "
                                            "Record anyway?", parent=self)
                go = box.addButton("Record anyway", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
                box.addButton("Open Session", QtWidgets.QMessageBox.ButtonRole.RejectRole)
                box.exec()
                if box.clickedButton() is not go:
                    self.nav.setCurrentRow(PAGES.index("Session"))
                    return
            info = self.engine.start_recording(self._params(), self.duration.value(), self.notes.text())
            self._final = None
            self._files_done = 0
            self._rec_base = info["names"]["base"]
            self.progress.setMaximum(info["frames"])
            self.progress.setValue(0)
            self._rec_t0 = time.time()
        except Exception as error:
            if self.engine.state == "idle":
                self.session.add_failed(str(error))
            self._error(error)

    def _stop(self):
        if self.engine.state == "recording" and self.engine.job:
            if StopDialog(self.frames_saved(), self).exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return
        self.engine.stop()
        self.engine.make_safe()

    def _snapshot(self):
        """Frames on screen as 16-bit PNG, one per visible channel; display only, the recording is not touched."""
        if not self._last_frames:
            self._flash("No frame yet: start Live or a recording.")
            return
        frames = {}
        for i, frame in self._last_frames.items():
            cb = self.show_boxes.get(i)
            if cb is None or cb.isChecked():
                frames[self._slot_names.get(i, f"slot{i}")] = np.array(frame, dtype=np.uint16)  # the display's copy
        try:
            saved = self.engine.save_snapshot(frames, self.folder.text() or self.cfg["save_folder"])
            self._flash(f"Snapshot saved: {', '.join(saved)}")
        except Exception as error:
            self._error(error)

    def _error(self, error):
        self._problem(error)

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
                self._problem(f"Light path: {error}")
        now = time.time()
        running = state in ("live", "recording")
        if running != getattr(self, "_opto_running", None):
            self._opto_running = running
            if self.opto:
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
                roi = self.cfg["acquisition"].get("roi") or full_roi(self.engine.sensor).as_list()
                binning = self.cfg["acquisition"]["binning"]
                if frame.shape != (roi[3] // binning, roi[2] // binning):
                    continue  # from before the region or binning was changed
                self._last_frames[i] = frame
                p.show_frame(frame, roi, binning, info)
                if self.opto and i == self.ref:  # targets are in this camera's coordinates
                    self.opto.add_frame(frame, roi, binning, info,
                                        state in ("live", "recording"))
                if state in ("live", "recording"):
                    d = self._trace.setdefault(i, deque())
                    d.append((now - self._trace_t0, float(frame[::8, ::8].mean())))
                    while d and d[-1][0] - d[0][0] > TRACE_WINDOW_S:
                        d.popleft()
        if now - self._trace_t > 0.2:
            self._trace_t = now
            self._draw_traces()
        busy = state != "idle"
        self.live_btn.setEnabled(not busy and bool(self._sched and self._sched.ok))
        self.rec_btn.setEnabled(not busy and bool(self._sched and self._sched.ok))
        if self.calib:
            self.calib.run.setEnabled(not busy)
        for w in (self.mode, self.binning, self.draw_btn, self.duration, self.online, self.codec):
            w.setEnabled(state in ("idle", "live"))
        if self._record_pending and state == "idle":
            self._record_pending = False
            QtCore.QTimer.singleShot(300, lambda: self._record(asked=self._record_asked))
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
                self.f_queue.setText(f"{q} frames")
                lost = sum(self.engine.cam_progress[c].get("lost", 0) for c in self.engine.job["cams"])
                self.f_dropped.setText(f"{lost:,} frames")
                # the counter goes up while frames are written: the proof that data is being saved
                job = self.engine.job
                part = f" (file {sum(p['started'] for p in job['parts'])} of {job['n_files']})" \
                    if job["n_files"] > 1 else ""
                self.recording = f"{job['names']['base']}{part}"
                self.counter.setText(f"{self.recording}   {min(prog):,} of {n:,} frames saved")
                done = sum(bool(p["saved"]) for p in job["parts"])
                if done != self._files_done:  # a file of this recording is finished: into the day's list
                    self._files_done = done
                    self.session.refresh()
        elif before == "recording" and state == "idle":
            r = self.engine.last_result or {}
            probs = r.get("problems")
            files = r.get("files") or [self._rec_base]
            self._rec_base = files[0] + (f" to {files[-1]}" if len(files) > 1 else "")
            self.recording = self._rec_base
            self._last_dropped = sum(int(c.get("lost", 0)) for c in (r.get("cameras") or {}).values())
            written = [int(c.get("written", 0)) for c in (r.get("channels") or {}).values()]
            if written:
                self.progress.setValue(min(min(written), self.progress.maximum()))
                planned = int(r.get("frames_planned", min(written)))
                self.f_frames.setText(f"{min(written):,} / {planned:,}")
                self.counter.setText(f"{self._rec_base}   {min(written):,} of {planned:,} frames saved")
            self.f_dropped.setText(f"{self._last_dropped:,} frames")
            self.f_queue.setText("0 frames")
            self.session.refresh()
            self._rec_t0 = None
            for problem in probs or []:
                self._problem(f"{self._rec_base}: {problem}")
            if self._last_dropped:
                self._final = ("error", f"Saved with {self._last_dropped} frames lost")
            elif probs:
                self._final = ("error", "Saved with problems")
            else:
                self._final = ("ok", "Saved")
            if self.cfg["display"].get("playback_after_recording"):
                self.nav.setCurrentRow(PAGES.index("Playback"))  # opens the newest recording
        elif before == "live" and state == "idle":
            self._final = None
            self.counter.clear()
            self.recording = ""
        self._update_header(state)
        if len(self.engine.log) != self._n_msgs:
            new = self.engine.log[self._n_msgs:]
            self._n_msgs = len(self.engine.log)
            for _when, level, text in new:
                if level == "ERROR":
                    self._problem(text)
            if self.pages.currentIndex() == PAGES.index("Devices"):
                self.devices.update_log()
        if self.pages.currentIndex() == PAGES.index("Devices"):
            self.devices.tests.update_state()
            if now - self._dev_t > 1.0:
                self._dev_t = now
                self.devices.update_status()
        if state == "idle" and before == "starting":
            self._update_timing()

    def _draw_traces(self):
        by_slot = getattr(self, "_by_slot", {})
        for k, i in enumerate(sorted(by_slot)):
            d = self._trace.get(i)
            c = self._trace_curves.get(i)
            if c is None:
                c = self.traces.plot(pen=plot_pen(k))
                self._trace_curves[i] = c
            c.setPen(plot_pen(k))
            if d:
                x = np.fromiter((p[0] for p in d), float, len(d))
                y = np.fromiter((p[1] for p in d), float, len(d))
                c.setData(x, y)
            else:
                c.setData([], [])
        for i, c in self._trace_curves.items():
            cb = self.show_boxes.get(i)
            c.setVisible(i in by_slot and (cb is None or cb.isChecked()))

    def _update_header(self, state):
        # the state in words (guidelines 4.3): the user can always see whether data is being saved
        kinds = {"recording": ("active", "Recording"), "live": ("idle", "Live, not saving"),
                 "calibrating": ("active", "Calibrating, not saving"),
                 "testing": ("active", "Test pulse, not saving"), "starting": ("idle", "Starting"),
                 "idle": self._final or ("idle", "Idle")}
        job = self.engine.job or {}
        if state == "recording" and job.get("board_done"):  # may take a while after a fast recording
            kinds["recording"] = ("active", "Writing to disk")
        shown = kinds.get(state, ("idle", state.capitalize()))
        if shown != getattr(self, "_state_shown", None):
            self._state_shown = shown
            self.state_dot.set_status(*shown)
        el = int(time.time() - self._rec_t0) if (self._rec_t0 and state == "recording") else 0
        self.clock.setText(f"{el // 3600:02d}:{el // 60 % 60:02d}:{el % 60:02d}")
        if self._sched is not None:
            self.f_rate.setText(f"{self._sched.fps:.1f} Hz")
        if state != "recording" and self._last_dropped is None:
            self.f_dropped.setText("–")
        now = time.time()
        if now - self._disk_t > 2:
            self._disk_t = now
            self.f_disk.setText(self._disk_text())
            self._show_free()
            self._show_live_rate()
            self._show_profile()

    def _disk_text(self):
        """Free space, for each drive when the cameras save to different drives."""
        free = {}
        for folder in recording_folders(self.cfg):
            while not folder.exists() and folder != folder.parent:
                folder = folder.parent  # is made when the recording starts
            try:
                free[folder.drive or str(folder)] = shutil.disk_usage(folder).free
            except OSError:
                free[folder.drive or str(folder)] = None
        texts = {d: "–" if v is None else f"{v / 1e9:,.0f} GB" for d, v in free.items()}
        return next(iter(texts.values())) if len(texts) == 1 else "  ".join(f"{d} {t}" for d, t in texts.items())

    def _show_free(self):
        """Under each folder: free space on its drive, and how long it lasts at this data rate."""
        split = self.split_folders.isChecked()
        use = drive_use(self.cfg, getattr(self, "_loads", {}))
        self.folder_free.setVisible(not split)
        if not split:
            self._free_line(self.folder_free, next(iter(use.values()), None), False)
        for c, line in enumerate(self.cam_free):
            line.setVisible(split)
            if split:
                self._free_line(line, use.get(c), True)

    def _free_line(self, line, d, name_others):
        if d is None:
            line.set("idle", "Not used with these channels.")
            return
        if d["free"] is None:
            line.set("error", f"{d['drive']} cannot be reached.")
            return
        text = f"{d['drive']} {d['free'] / 1e9:,.0f} GB free"
        # during a recording its own files already use the space
        full = (self.engine.state != "recording"
                and d["free"] - d["need"] < float(self.cfg["min_free_disk_gb"]) * 1e9)
        if d["rate"] > 0 and not full:
            left = max(0.0, d["free"] - float(self.cfg["min_free_disk_gb"]) * 1e9) / d["rate"]
            text += (f", lasts {left / 3600:,.1f} h" if left >= 5400 else f", lasts {left / 60:.1f} min")
            text += f" at {d['rate'] / 1e6:,.0f} MB/s"
        if name_others and d["shared"]:
            text += " (same drive as camera " + ", ".join(map(str, d["shared"])) + ", rates added)"
        if full:
            line.set("error", text + f". Not enough for this recording: {d['need'] / 1e9:,.1f} GB plus "
                                     f"{float(self.cfg['min_free_disk_gb']):.0f} GB reserve.")
        elif d["waits"] > 10e9:  # a little in memory is normal and harmless
            line.set("warning", f"{d['rate'] / 1e6:,.0f} MB/s is more than {d['drive']} writes "
                                f"({float(self.cfg['storage'].get('disk_mb_per_s', 1000)):,.0f} MB/s): up to "
                                f"{d['waits'] / 1e9:,.0f} GB wait in memory, and frames are lost when it is full. Use a "
                                f"smaller region, a lower rate, or a drive for each camera. {text}")
        else:
            line.set("ok", text)

    def _show_live_rate(self):
        """Say it in words when the live view gives way to the recording."""
        text = ""
        if self.engine.state == "recording" and self.live_rec.isChecked():
            rates = [self.engine.cam_progress[c].get("live_hz") for c in (self.engine.job or {}).get("cams", [])]
            rates = [r for r in rates if r is not None]
            top = float(self.cfg["display"].get("live_rate_hz", 10))
            if rates and min(rates) == 0:
                text = "Live view paused: the recording needs the time."
            elif rates and min(rates) < top:
                text = f"Live view slowed to {min(rates):.2g} images per second: the recording comes first."
        self.live_note.setText(text)
        self.live_note.setVisible(bool(text))

    # ------------------------------------------------------------------ user profile
    def _profile_changed(self) -> bool:
        # settings that a device brings along (it may have been found after the start) are no change by the user
        fixed = fixed_settings(self.cfg)
        now, kept = profiles.comparable(profiles.snapshot(self.cfg)), copy.deepcopy(self._kept)
        for path in fixed:
            for settings in (now, kept):
                for k in path[:-1]:
                    settings = settings[k]
                settings.pop(path[-1], None)
        return now != kept

    def _show_profile(self):
        name = self.cfg.get("_profile")
        self.profile_btn.setText((name + (" (changed)" if self._profile_changed() else "")) if name else "None")
        self.update_action.setText(f"Update {name} with the present settings" if name else "Update profile")
        self.update_action.setEnabled(bool(name))
        self.switch_action.setEnabled(self.engine.state in ("idle", "live"))

    def _store_profile(self, name) -> bool:
        try:
            self._params()
            profiles.save(name, self.cfg, self.optics.optics)
        except Exception as error:
            self._problem(f"Profile {name} could not be saved: {error}")
            return False
        self.cfg["_profile"] = name
        self._kept = profiles.comparable(profiles.snapshot(self.cfg))
        self._show_profile()
        return True

    def _update_profile(self):
        name = self.cfg.get("_profile")
        if name and self._store_profile(name):
            self._flash(f"Profile {name} updated.")

    def _save_as_profile(self):
        name = ask_name(self, "Save as new profile", self.cfg.get("_path"))
        if name and self._store_profile(name):
            profiles.remember(name, self.cfg.get("_path"))
            self._flash(f"Profile {name} saved. It is open now.")

    def _switch_profile(self):
        """Devices are opened with the settings of the profile, so the program starts again with it."""
        now = self.cfg.get("_profile", "")
        d = ProfileDialog(self.cfg.get("_path"), now, self)
        if d.exec() != QtWidgets.QDialog.DialogCode.Accepted or d.chosen == now:
            return
        self.next_profile = d.chosen
        if not self.close():
            self.next_profile = None

    def _keep_changes(self) -> bool:
        """Before closing: ask what to do with settings that are not in the profile. False: stay open."""
        name = self.cfg["_profile"]
        self._params()
        if not self._profile_changed():
            return True
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, "Profile",
                                    f"Settings were changed since the profile {name} was opened.", parent=self)
        box.setInformativeText("Update the profile with them?")
        update = box.addButton("Update profile", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        leave = box.addButton("Leave it as it was", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        stay = box.addButton("Cancel", QtWidgets.QMessageBox.ButtonRole.RejectRole)
        box.setEscapeButton(stay)
        box.setDefaultButton(update)
        box.exec()
        if box.clickedButton() is update:
            return self._store_profile(name)
        return box.clickedButton() is leave

    def may_close(self, recording_asked=False) -> bool:
        """Ask what has to be asked before closing. False: stay open."""
        if self.engine.state == "recording" and not recording_asked:
            if QtWidgets.QMessageBox.question(self, "Recording", "A recording is running. Stop it and quit?") != \
                    QtWidgets.QMessageBox.StandardButton.Yes:
                return False
        self._may_close = not self.cfg.get("_profile") or self._keep_changes()
        return self._may_close

    def closeEvent(self, ev):
        if not (self._may_close or self.may_close()):
            ev.ignore()
            return
        self.timer.stop()
        if not self.cfg.get("_profile"):
            try:
                self._params()
                self.engine.save_settings()
            except Exception:
                pass
        self.engine.shutdown()
        ev.accept()
        self.closed.emit()
