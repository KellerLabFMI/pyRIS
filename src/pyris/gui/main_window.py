"""Main window, laid out as the Keller lab GUI guidelines ask: top bar with the state in words,
problem strip, main buttons, then the pages (Imaging, Data viewer, Stimulation, Calibration, Optics,
Session, Devices, Settings) chosen in a side list, and a status footer.

The look comes from labstyle (see theme.py); this file has no colours, fonts or style sheets.
"""

from __future__ import annotations

import copy
import time
from collections import deque
from dataclasses import replace

import numpy as np

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from ..engine import channel_light, focus
from ..engine.config import resolve_path, top_count, unusual_modes
from ..engine.ephys.drawing import FULL
from ..engine.endings import raw_ending
from ..engine.files import drive_use, file_minutes, recording_folders
from ..engine.optics import load_optics, wavelength_color
from ..engine.stim.rows import rows_of_run
from ..engine.timing import MODES, Roi, diagram, full_roi
from . import computers, filters_part
from .auxrec.page import AuxRecPage
from .behaviour.page import BehaviourPage
from .base_window import BaseWindow
from .borders import SIDE, UP, Borders
from .detach import mark, seen
from .devices_page import DevicesPage, StopDialog  # noqa: F401
from ..engine.files import SPACE, FolderWatch
from .filters_part import FiltersPart
from .image_panel import ImagePanel, RoiThumbnail
from .later import Later
from .live_view import NoView, RegisterButton
from .optics_tab import OpticsTab
from .playback_page import PlaybackPage
from .sensory_page import SensoryPage
from .session_page import MouseField, SessionPage, details_on
from .device_menu import DeviceMenu
from .settings_page import SettingsPage, default_sections
from .quests.place import Finished, QuestsPlace
from .stim_trace import StimStrip, StimSwitch
from .triggers import share
from labstyle import SIZE, plot_pen

from . import lab_lock, pages_part, shared_part, theme
from .reset_view import ResetView

CHANNEL_LABELS = {"separate": "Separate cameras (one channel per camera)", "single": "Single channel",
                  "multiplexed": "LEDs multiplexed (one camera)"}
MODE_LABELS = {"simultaneous": "Simultaneous",
               "minimal_crosstalk": "Minimal crosstalk (alternating + guard)",
               "sequential": "Sequential (LED from before the first row to after the last)"}
PAGE_ICONS = ("camera", "ephys", "channels", "mouse", "lightning", "virtual-reality", "film-strip", "quests", "crosshair", "prism", "clipboard", "plug", "gear")
PAGES = ("Acquire", "Ephys", "Record", "Behaviour", "Stim", "VR", "Playback", "Quests", "Calibration", "Optics", "Recordings", "Devices", "Settings")
FPS_TIP = "Frames per second of each channel. Set by hand if Frame rate above is chosen, else calculated from the exposure"
TRACE_WINDOW_S = 60.0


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

    DIAGRAM = (62, 130)  # px, lowest and full height
    ROW = 16  # px for each camera and LED, so that their names are below each other
    diagram = None
    rows = 4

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
        low, full = (max(px, self.ROW * self.rows + 26) for px in self.DIAGRAM)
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


class MainWindow(BaseWindow):
    """One engine. In a setup with several units it is a page of their window (units_window.py)."""

    HERE = "imaging"
    PAGES, PAGE_ICONS = PAGES, PAGE_ICONS
    LOST_TEXT = "The _frames.csv files in {folder} show where: a blank frame, or a gap in the numbers of the camera counter."
    LIVE_TIP = "Live view with the real timing (board triggers, LEDs); nothing is saved"
    BRAIN = True  # the window Brain areas
    REGISTER = True  # the button that takes the movement of the animal out of the images on screen
    CHOOSE_SAVED = True  # ticks for the channels that a recording saves

    def __init__(self, engine):
        super().__init__(engine)
        self._placing = None
        self._sched = None
        self._rec_t0 = None
        self._ran_s = 0.0  # of a recording without images
        self._last_dropped = None
        self.recording = ""  # name of the recording that the footer is about
        self._rec_base = "Recording"
        self._files_done = 0  # finished files of the running recording
        self._record_pending = None  # Record was pressed during Live: with these arguments, once Live has stopped
        self._live_pending = False  # Live starts again in a moment, with the new region
        self._after_live_s = QtCore.QTimer(self, singleShot=True, interval=300)
        self._after_live_s.timeout.connect(self._record_again)
        self._optics_then = load_optics(self.cfg)  # read now: the profile can be deleted or damaged before the page is opened
        self.optics_place, self.settings_place = Later(lambda: OpticsTab(engine, optics=self._optics_then)), Later(self._settings_page)

        # ---- Acquire: settings panels on the left, toolbar, images and traces on the right
        split = Borders(SIDE, "columns")
        self.pages.addWidget(split)
        scroll = _SettingsColumn()
        scroll.setWidgetResizable(True)
        left = QtWidgets.QWidget()
        scroll.setWidget(left)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.left_scroll = scroll
        split.add(scroll, 490)
        self.left = QtWidgets.QVBoxLayout(left)
        self.left.setContentsMargins(0, 0, 4, 0)
        self.left.setSpacing(8)
        self._build_timing()
        self.confocal = None
        if engine.confocal is not None:
            from .confocal_panel import ConfocalPanel
            self.confocal = ConfocalPanel(engine)
            self.confocal.changed.connect(self._disk_changed)
            self.confocal.exposure_wanted.connect(self._take_exposure)
            self.left.addWidget(self.confocal)
        self.focus_steps = None
        if focus.present(self.cfg):
            from .focus_panel import FocusPanel
            self.focus_steps = FocusPanel(engine)
            self.focus_steps.changed.connect(self._focus_changed)
            self.left.addWidget(self.focus_steps)
        self._build_channels()
        self._build_roi()
        self._build_recording()
        self.left.addStretch(1)

        right = split.add(QtWidgets.QWidget(), share=1)
        rl = QtWidgets.QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rows = Borders(UP, "rows")
        rl.addWidget(rows)
        images = rows.add(Borders(SIDE, "images"), share=1)
        sensor = (self.engine.sensor.width, self.engine.sensor.height)
        self.panels = [ImagePanel("", sensor) for _ in range(self.engine.n_slots)]  # see _label_panels
        self.ref = self.engine.installed[0]  # the camera on which regions and targets are drawn
        rows_ = [images]
        if len(self.panels) > 3:  # two rows
            both = images.add(Borders(UP, "image rows"), share=1)
            rows_ = [both.add(Borders(SIDE, f"images {k}"), share=1) for k in (1, 2)]
        for i, p in enumerate(self.panels):
            rows_[i * len(rows_) // len(self.panels)].add(p, share=1)
            p.color_chosen.connect(self._color_chosen)
            p.set_top_count(top_count(self.cfg))
        self._build_beside_images(images)
        self.panels[self.ref].clicked.connect(self._image_clicked)
        below = QtWidgets.QWidget()
        strip = QtWidgets.QHBoxLayout(below)
        strip.setContentsMargins(0, 0, 0, 0)
        strip.setSpacing(8)
        traces = QtWidgets.QWidget()
        col = QtWidgets.QGridLayout(traces)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        col.addWidget(self._build_traces(), 0, 0)
        self.stim_switch = StimSwitch(self.cfg, self)
        self.stim_strip = StimStrip(self.traces, self.stim_switch)
        col.addWidget(self.stim_strip, 1, 0)
        col.addWidget(self.stim_switch.button(), 0, 1, QtCore.Qt.AlignmentFlag.AlignTop)
        strip.addWidget(mark(traces, "Traces"), 1)
        self.thumb = RoiThumbnail(sensor)  # the recording region is the same for all channels: shown once
        strip.addWidget(mark(self.thumb, "Region on the sensor", stretch=False))
        rows.add(below, 130, least=80)
        self.live_view.cover = NoView(right, (images, traces, self.thumb))
        self._build_more_pages()
        self.playback = PlaybackPage(engine, self.guests)
        self.playback.problem.connect(self._problem)
        self.playback.color_chosen.connect(self._color_chosen)
        self.playback.opened.connect(self.detach.restore)
        self.opto = self.calib = None  # only if this computer controls laser and galvos
        opto = self._opto_view()
        self.stim = self.ephys.stim_page({"opto": opto})
        self.stim.parts_made.connect(self.detach.restore)
        self.auxrec, self.behaviour = AuxRecPage(self), BehaviourPage(self)
        self.sensory, self.quests, self.finished = SensoryPage(self, self.stim, self.auxrec.guest), QuestsPlace(self), Finished(engine)
        self.vr = self.sensory.vr
        for w in (self.ephys, self.auxrec, self.behaviour, self.stim, self.sensory, self.playback, self.quests):
            self.pages.addWidget(w)
        if opto is not None:
            self._build_calibration()
        else:
            self.pages.addWidget(QtWidgets.QWidget())  # an empty page keeps the numbers of the others
            self.page_list.hide_page(self.PAGES[self.pages.count() - 1], True, "no opto")
        self.optics_place.built.connect(self._show_light)
        self.pages.addWidget(self.optics_place)
        self.session = SessionPage(engine)
        self.pages.addWidget(self.session)
        self.devices = DevicesPage(engine)
        self.pages.addWidget(self.devices)
        self.pages.addWidget(self.settings_place)
        for place in (self.optics_place, self.settings_place):
            place.built.connect(self.detach.restore)  # its panels may have been in windows of their own
        self._tests_out = False
        self.page_list.opened.connect(self._page_changed)
        self.detach.changed.connect(self._parts_changed)
        self.outer.addWidget(self._build_footer())

        self._update_colors()
        self._last_frames = {}
        self._offered = {}  # number of a panel: (key, info) of the newest image that was given to the registration
        self.register_btn = RegisterButton(self.cfg, "Not on an image on which opto targets are placed")
        self.register_btn.toggled.connect(self._register_switched)
        self.show_row.addWidget(self.register_btn)
        self.register_btn.setVisible(self.REGISTER)
        self._moving = None  # the region while it is being moved in the overview of several setups
        self._dev_t = 0.0
        self._update_timing()
        self._draw_targets()
        self._start()

    def planned_s(self) -> float:
        return float(self._duration_s())

    def _build_beside_images(self, images) -> None:
        """For what a subclass has at the right of the images of the Acquire page (Borders)."""

    def _build_more_pages(self) -> None:
        """For pages that a subclass has between Acquire and ephys in its PAGES."""

    def _settings_page(self, sections=None, **more) -> SettingsPage:
        below = {}
        if channel_light.applies(self.cfg):
            sections, below[filters_part.NAME] = sections or default_sections(self.cfg), FiltersPart(self.engine)
            at = next(i for i, s in enumerate(sections) if s[0] == "LEDs") + 1
            sections = [*sections[:at], filters_part.SECTION, *sections[at:]]
            below[filters_part.NAME].confirmed.connect(self.filters_notice.refresh)
        return SettingsPage(self.engine, on_display=self._display_settings_changed, on_storage=self._storage_settings_changed,
                            sections=[*(sections or default_sections(self.cfg)), shared_part.SECTION, computers.SECTION, share.section(), pages_part.SECTION],
                            parts={shared_part.NAME: shared_part.SharedPart(self.cfg), "Computers": computers.ComputersPart(self.cfg, self.HERE),
                                   "Pages": pages_part.PagesPart(self), "Triggers": share.State(self.link_state), **below}, **more)

    @property
    def optics(self) -> OpticsTab:
        """Asking for it builds it."""
        return self.optics_place.page

    @property
    def settings(self) -> SettingsPage:
        """Asking for it builds it."""
        return self.settings_place.page

    def _profile_optics(self):
        return self.optics.optics if self.optics_place.made else self._optics_then

    def _show_light(self) -> None:
        """The light path as it is lit now, on the page Optics."""
        if not self.optics_place.made:
            return
        try:
            self.optics.update_live(self.engine.light_state())
        except Exception as error:  # the display must never stop the acquisition loop
            self._problem(f"Light path: {error}")

    def _opto_view(self) -> QtWidgets.QWidget | None:
        """What the Stim page shows for the module opto; none if this computer does not control it."""
        if not self.engine.has_opto:
            return None
        from .opto_tab import OptoTab
        self.opto = OptoTab(self.engine)
        self.opto.changed.connect(self._draw_targets)
        self.opto.place_requested.connect(self._start_placing)
        self.opto.image.clicked.connect(self._image_clicked)
        self.opto.image.color_chosen.connect(self._color_chosen)
        self.opto.live_requested.connect(lambda on: self._live() if on else self._stop())
        return self.opto

    def _build_calibration(self) -> None:
        """The page after Stim: where the laser goes. Only if this computer controls it."""
        from .calib_tab import CalibTab
        self.calib = CalibTab(self.engine)
        page = QtWidgets.QScrollArea()  # taller than a low screen: must not make the whole window that high
        page.setWidgetResizable(True)
        page.setWidget(self.calib)
        self.pages.addWidget(page)

    # ------------------------------------------------------------------ header, toolbar, footer
    def _build_traces(self):
        """Mean intensity of each channel over the last minute (display only, from the preview frames)."""
        self.traces = pg.PlotWidget(enableMenu=False)
        self.traces.setMinimumHeight(80)
        self.traces.hideAxis("bottom")
        self.traces.getPlotItem().getAxis("left").setWidth(48)
        self.traces.setMouseEnabled(x=False, y=False)
        self.traces.hideButtons()
        self._trace = {}
        self._trace_curves = {}
        self._trace_t = 0.0
        return self.traces

    def _display_settings_changed(self):
        self._update_colors()
        self.live_rec.setChecked(bool(self.cfg["display"].get("live_during_recording", True)))
        self._show_details()

    def _storage_settings_changed(self):
        self._show_compression()
        self._update_timing()  # number of files

    def _show_compression(self):
        """Switched on and off in Settings, Storage; here only that it is on."""
        st = self.cfg["storage"]
        on = self.engine.compresses
        if on:
            self.compression_note.set("warning" if st["delete_raw_after_verify"] else "active", "Compressed copy (.h5) is on" + (
                ", then the .wid is deleted" if st["delete_raw_after_verify"] else ""))
            self.compression_note.setToolTip(f"Made while recording, beside the .wid, with {st['codec']}. Change it in Settings, Storage." + (
                "\nThe .wid is deleted once the copy was verified byte for byte." if st["delete_raw_after_verify"] else ""))
        self.compression_note.setVisible(on)

    def _page_changed(self, i):
        at = self.PAGES.index("Channels")  # with the test outputs
        if self.pages.currentIndex() == at and i != at and not self._tests_out and not self.detach.is_out(self.devices.tests):
            self.devices.tests.all_off()  # nothing stays lit behind the user's back
        super()._page_changed(i)

    def _parts_changed(self):
        """The same when the Channels page goes back from its own window while another page is open."""
        page = self.added_pages["Channels"]
        was, self._tests_out = self._tests_out, self.detach.is_out(page)
        if was and not self._tests_out and self.pages.currentWidget() is not page:
            self.devices.tests.all_off()

    def page_opened(self, i):
        if self.PAGES[i] == "Devices":
            self.devices.update_status()
            self.devices.log.refresh()
        elif self.PAGES[i] == "Recordings":
            self.session.refresh(look=True)
        elif self.PAGES[i] == "Playback" and self.detach.is_out(self.playback):  # otherwise it sees that it is shown
            self.playback.look()

    def _update_colors(self):
        for p in self.panels + ([self.opto.image] if self.opto else []):
            p.set_color(theme.channel_color(self.cfg, p.channel))
        self.playback.update_colors()

    def _color_chosen(self, suffix, color):
        """One colour per channel, the same on every page; kept for the next start."""
        self.cfg["display"].setdefault("channel_colors", {})[suffix] = color
        self._update_colors()

    def frames_saved(self) -> int:
        """Per channel, of the running recording."""
        return int(min((self.engine.cam_progress[c].get("written", 0)
                        for c in (self.engine.job or {}).get("cams", [])), default=0))

    # ------------------------------------------------------------------ left panel
    def _build_timing(self):
        a = self.cfg["acquisition"]
        v = self._group("Imaging timing").body
        self.mode = theme.ShortCombo()
        self.mode.help = ("How the LEDs and the exposures of the cameras take turns. Minimal crosstalk keeps the light of one channel out of the "
                          "other")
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
        self.fps.setToolTip(FPS_TIP)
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
        self.sim_led.help = "Continuously gives the most light. Only while all rows expose: fast movement is not skewed, but there is less light"
        self.sim_led.addItem("LEDs on continuously", "continuous")
        self.sim_led.addItem("LEDs only while all rows expose", "global")
        self.sim_led.setCurrentIndex(0 if a["simultaneous_led"] == "continuous" else 1)
        self.binning = QtWidgets.QComboBox()
        self.binning.setToolTip("2 x 2 joins four pixels to one: brighter, faster and smaller files, but less sharp")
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
        self.left_scroll.rows = len(self.engine.installed) + len(self.cfg["leds"])
        self.diag.hideAxis("left")
        self.diag.setMouseEnabled(x=True, y=False)
        self.reset_diag = ResetView(self._whole_diagram)
        self.reset_diag.add(self.diag)
        v.addWidget(self.diag)
        for w in (self.mode, self.sim_led, self.binning):
            w.currentIndexChanged.connect(self._update_timing)
        self.binning.currentIndexChanged.connect(self._restart_live_if_running)  # the running one has the old size
        for w in (self.exp, self.fps, self.guard):
            w.editingFinished.connect(self._update_timing)
        for w in (self.enforce_exp, self.enforce_fps):
            w.toggled.connect(self._update_timing)

    def _focus_changed(self):
        self._update_timing()
        self._restart_live_if_running()

    def _disk_changed(self):
        if self.engine.state != "recording":
            self._update_timing()

    def _take_exposure(self, ms: float):
        """An exposure that fits the disk."""
        self.enforce_exp.setChecked(True)
        self.exp.setValue(ms)
        self._update_timing()

    def _build_channels(self):
        a = self.cfg["acquisition"]
        v = self._group("Channels").body
        self.ch_mode = theme.ShortCombo()
        self.ch_mode.help = "What is recorded: each camera with its own LED, one channel alone, or several LEDs in turn at one camera"
        cams = self.engine.installed
        for key, label in CHANNEL_LABELS.items():
            if not (key == "separate" and len(cams) < 2 or key == "multiplexed" and len(self.cfg["leds"]) < 2):
                self.ch_mode.addItem(label, key)
        self.ch_mode.setCurrentIndex(max(0, self.ch_mode.findData(a.get("channel_mode", "separate"))))
        self.ch_cam = theme.ShortCombo()
        self.ch_cam.help = "The camera that records"
        for i in cams:
            self.ch_cam.addItem(f"{i} ({self.cfg['cameras'][i]['suffix']})", i)
        self.ch_led = theme.ShortCombo()
        self.ch_led.help = "The LED that is on while this camera records"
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
            cb.setToolTip("With the tick this LED takes turns with the others, frame by frame")
            cb.setChecked(j in [int(x) for x in mc.get("leds", [0, 1])])
            cb.setFixedHeight(SIZE["control_height"])
            row.addWidget(cb)
            self.ch_leds.append(cb)
        # which of them are shown depends on the channel mode
        self._cam_cell = theme.form_field("Camera", self.ch_cam)
        self._led_cell = theme.form_field("LED", self.ch_led)
        self._leds_cell = theme.form_field("LEDs", row)
        v.addLayout(theme.side_by_side((theme.form_field("Recorded", self.ch_mode), 5), (self._cam_cell, 3),
                                       (self._led_cell, 3), (self._leds_cell, 4),
                                       (self._device_menu(), 0)))
        for w in (self.ch_mode, self.ch_cam, self.ch_led):
            w.currentIndexChanged.connect(self._channels_changed)
        for w in self.ch_leds:
            w.toggled.connect(self._channels_changed)

    def _device_menu(self) -> DeviceMenu:
        self.device_menu = DeviceMenu(self.engine)
        self.device_menu.wanted.connect(self._choose_device)
        return self.device_menu

    def _choose_device(self, path):
        self.show_page("Settings")
        self.settings.show_field(path)

    def _channels_changed(self, *_):
        self._update_timing()
        if self.optics_place.made:
            self.optics.channels_changed()

    def _build_roi(self):
        g = self._group("Recording region")
        v = theme.body_layout(g, QtWidgets.QVBoxLayout)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        v.addLayout(row)
        self.roi_label = theme.ElidedLabel(kind="numbers")
        row.addWidget(self.roi_label, 1)
        self.draw_btn = QtWidgets.QPushButton("Region")
        self.draw_btn.setCheckable(True)
        self.draw_btn.toggled.connect(self._toggle_draw)
        full = QtWidgets.QPushButton("Full frame")
        full.setToolTip("Records the whole sensor again")
        full.clicked.connect(self._full_frame)
        self.draw_btn.setToolTip("Draw the recording region: drag the box on the first camera's image, then press again to use it. It grows to "
                                 "what the camera accepts. A shorter region is read out faster")
        row.addWidget(self.draw_btn)
        row.addWidget(full)
        self.brain_window, self._brain_overlays = None, []
        if self.BRAIN:
            brain = QtWidgets.QPushButton("Brain areas")
            brain.setToolTip("The map of the cortex and regions at known places of the brain, on the image. They are saved with every recording, and\n"
                             "found again on later days with the image of the first day")
            brain.clicked.connect(self._show_brain)
            row.addWidget(brain)

    def _show_brain(self):
        """Made at the first use: with what it needs the program would start more slowly."""
        if self.brain_window is None:
            from .brain_window import BrainOverlay, BrainWindow
            self._brain_overlays = [BrainOverlay(p) for p in self.panels]
            self.brain_window = BrainWindow(self)
            self.brain_window.changed.connect(self._draw_brain)
        self.brain_window.show()
        self.brain_window.raise_()

    def _draw_brain(self):
        """What the recordings get, on the images of this page."""
        if self.brain_window is not None:
            at = self.engine.brain.placement if self.engine.brain.applies else None
            for overlay in self._brain_overlays:
                overlay.show(at, *self.brain_window.shown())

    def _build_recording(self):
        a = self.cfg["acquisition"]
        v = self._group("Recording").body

        def folder_row(edit):
            edit.editingFinished.connect(self._folders_changed)
            return theme.folder_row(edit, lambda: self._browse(edit))

        self.folder = theme.PathEdit(str(resolve_path(self.cfg, self.cfg["save_folder"])))
        own = [str(x or "") for x in self.cfg.get("camera_folders") or []]
        own += [""] * (len(self.cfg["cameras"]) - len(own))
        two = len(self.engine.installed) > 1
        self.split_folders = QtWidgets.QCheckBox("Own folder for each camera")
        self.split_folders.setChecked(any(own) and two)
        if not two:
            self.split_folders.hide()
        self.split_folders.setToolTip("Movies of each camera go to its own folder, for example on two drives")
        self.folder.setToolTip(self._save_folder_tip(raw_ending(self.cfg, ".wid"), ".wii"))
        v.addLayout(theme.side_by_side((theme.label("Save folder"), 1), (self.split_folders, 0)))
        v.addLayout(folder_row(self.folder))
        if lab_lock.folder(self.cfg, self.folder):
            self.split_folders.setChecked(False)
            self.split_folders.hide()
        self.folder_watch = FolderWatch()
        self.folder_free = theme.Status(short=True)  # when every camera uses this folder
        v.addWidget(self.folder_free)
        self.cam_folder_box = QtWidgets.QWidget()
        box = QtWidgets.QGridLayout(self.cam_folder_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(SIZE["gap"])
        self.cam_folders, self.cam_free = [], []
        for i, cam in enumerate(self.cfg["cameras"]):
            edit = theme.PathEdit(str(resolve_path(self.cfg, own[i])) if own[i] else "")
            edit.explain("Only for this camera. Empty: the same folder as the others")
            edit.setPlaceholderText("same as above")
            self.cam_folders.append(edit)
            self.cam_free.append(theme.Status(short=True))
            cell = theme.form_field(f"Folder of camera {i} ({cam['suffix']})", folder_row(edit), self.cam_free[-1])
            box.addWidget(cell, i // 2, i % 2, QtCore.Qt.AlignmentFlag.AlignTop)
            box.setColumnStretch(i % 2, 1)
            cell.setVisible(i in self.engine.installed)
        self.cam_folder_box.setVisible(self.split_folders.isChecked())
        self.split_folders.toggled.connect(self.cam_folder_box.setVisible)
        self.split_folders.toggled.connect(self._folders_changed)
        v.addWidget(self.cam_folder_box)
        self.duration = QtWidgets.QDoubleSpinBox()
        self.duration.setToolTip("The recording ends by itself after this time")
        self.duration.setRange(0.1, 86400)
        self.duration.setDecimals(1)
        self.duration.setSuffix(" s")
        self.duration.setFixedHeight(SIZE["control_height"])
        self.duration.setValue(a["duration_s"])
        self.duration.editingFinished.connect(self._update_timing)
        self.notes = QtWidgets.QLineEdit()
        self.notes.setPlaceholderText("saved with it")
        self.notes.setToolTip("A note that is saved with this recording")
        self.mouse = MouseField(self.engine)
        self.mouse.changed.connect(self._draw_brain)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        for w in (theme.form_field("Duration", self.duration), self.mouse):
            row.addWidget(w, 1, QtCore.Qt.AlignmentFlag.AlignTop)  # a message under the subject ID leaves the inputs in line
        v.addLayout(row)
        self.note_field = theme.form_field("Note", self.notes)
        self.note_field.setVisible(details_on(self.cfg))
        v.addWidget(self.note_field)
        self.size_label = theme.ElidedLabel()
        v.addWidget(self.size_label)
        self.compression_note = theme.Status(short=True)
        v.addWidget(self.compression_note)
        self._show_compression()
        if modes := unusual_modes(self.cfg):  # changed only by a restart
            self.mode_note = theme.Status("active", f"Camera: {', '.join(modes.values())}", short=True)
            self.mode_note.setToolTip("\n".join([*(f"{what}: {mode}" for what, mode in modes.items()),
                                                 f"A pixel is full at {top_count(self.cfg):,} counts. Change it in Settings, Cameras."]))
            v.addWidget(self.mode_note)
        self.live_rec = QtWidgets.QCheckBox("Live view")
        self.live_rec.setChecked(bool(self.cfg["display"].get("live_during_recording", True)))
        self.live_rec.setToolTip("Update the images while recording. The files are the same either way. The live view slows down or pauses by "
                                 "itself while the recording is behind")
        self.live_rec.toggled.connect(self.engine.set_live_during_recording)
        self.live_rec.toggled.connect(lambda _: self.engine.state != "recording" and self._update_timing())
        v.addWidget(self.live_rec)
        self.numbers_note = theme.Status(short=True)
        if self.engine.test_numbers:
            self.numbers_note.set("warning", "Test stack IDs" + (
                "" if self.cfg.get("_simulate") else ": the lab's folder is not entered in Settings, General"))
        v.addWidget(self.numbers_note)
        self.numbers_note.setVisible(self.engine.test_numbers)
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
        return self.engine.params()

    def acquire_settings(self) -> dict:
        """What is set on the Acquire page, without the save folder and the note: for the other setups in this window."""
        self._params()
        a = self.cfg["acquisition"]
        return copy.deepcopy({
            "acquisition": {k: a.get(k) for k in ("mode", "enforce", "exposure_ms", "fps", "guard_ms", "simultaneous_led",
                                                  "binning", "channel_mode", "single", "multiplexed", "roi", "duration_s")},
            "live_during_recording": self.live_rec.isChecked()})

    def same_hardware(self, other: MainWindow) -> bool:
        """Do the settings of the Acquire page mean the same on both?"""
        def facts(w):
            s = w.engine.sensor
            return (s.width, s.height, w.engine.installed, [c["suffix"] for c in w.cfg["cameras"]],
                    [led["name"] for led in w.cfg["leds"]])
        return facts(self) == facts(other)

    def use_acquire_settings(self, settings: dict) -> None:
        a = settings["acquisition"]
        self.draw_btn.setChecked(False)  # a region that is being drawn is replaced as well
        choices = [(self.mode, a["mode"]), (self.sim_led, a["simultaneous_led"]), (self.binning, a["binning"]),
                   (self.ch_mode, a["channel_mode"])]
        chosen = a.get(a["channel_mode"]) or {}
        if "camera" in chosen:
            choices.append((self.ch_cam, chosen["camera"]))
        if "led" in chosen:
            choices.append((self.ch_led, chosen["led"]))
        numbers = [(self.exp, a["exposure_ms"]), (self.fps, a["fps"]), (self.guard, a["guard_ms"]),
                   (self.duration, a["duration_s"])]
        ticks = [(self.enforce_exp, a["enforce"] != "fps"), (self.enforce_fps, a["enforce"] == "fps")]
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
        self._show_timing_fields(params, sched)
        self._label_panels(sched)
        if self.focus_steps is not None:
            self.focus_steps.update_state(sched)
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
        n = int(round(self._duration_s() * sched.fps))
        frame_b = (roi.width // b) * (roi.height // b) * 2 + 4
        saved = [e for e in self._by_slot.values() if e["suffix"] not in self.engine.unsaved]
        ncam = len(saved)
        self._loads = {}  # camera: (bytes of the recording, bytes per second)
        for e in saved:
            size, rate = self._loads.get(e["camera"], (0, 0))
            self._loads[e["camera"]] = (size + frame_b * n, rate + frame_b * sched.fps)
        self._disk_t = 0.0
        minutes = file_minutes(self.cfg)
        per_file = int(round(minutes * 60 * sched.fps))
        files = -(-n // per_file) if per_file > 0 else 1
        in_files = f" in {files} files" if files > 1 else ""
        size = (f"{frame_b * n * ncam / 1e9:.1f} GB{in_files}, {n:,} frames per channel, "
                f"{frame_b * sched.fps * ncam / 1e6:.0f} MB/s")
        if saved:
            self.size_label.setText(size, detail=f"{size}, {ncam} channel{'s' if ncam != 1 else ''}"
                                    + (f"\nEach file holds up to {minutes:g} min; there is no gap between them."
                                       if files > 1 else ""))
        else:
            self.size_label.setText(f"No images are saved. Cameras and LEDs {'run for the live view' if self.live_rec.isChecked() else 'stay off'}",
                                    detail="No channel is ticked. The start trigger, the stack ID, ephys, the auxiliary recorder and the "
                                           "stimulation are the same as with images. With the live view the cameras and LEDs run and the "
                                           "images are shown; without it they stay off.")
        self._show_record()
        self.live_btn.setEnabled(sched.ok and self.engine.state == "idle")

    def _show_timing_fields(self, params, sched) -> None:
        """What was computed, and only the fields that count in this mode."""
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
            tip = ("How long each frame collects light. In minimal crosstalk the LED is on for exactly this long; in sequential it is the exposure "
                   "of the camera, and the LED is on longer") if w is self.exp else FPS_TIP
            w.setToolTip("Computed maximum (the other value is enforced)" if ro else tip)
        cm = self.ch_mode.currentData()
        self._cam_cell.setVisible(cm in ("single", "multiplexed"))
        self._led_cell.setVisible(cm == "single")
        self._leds_cell.setVisible(cm == "multiplexed")
        self.guard.setEnabled(params.mode != "simultaneous")
        self._sim_cell.setVisible(params.mode == "simultaneous")

    def _duration_s(self) -> float:
        """Of the next recording."""
        return self.duration.value()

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
        # ticks in the toolbar: which channels a recording saves
        names = [(i, by_slot[i]["suffix"]) for i in sorted(by_slot)] if self.CHOOSE_SAVED else []
        if names != getattr(self, "_show_names", None):
            self._show_names = names
            for cb in self.save_boxes.values():
                cb.hide()
                cb.deleteLater()
            self.save_boxes = {}
            self.engine.unsaved = set()
            for i, suffix in names:
                cb = QtWidgets.QCheckBox(f"Record {suffix}")
                cb.setChecked(True)  # at every start and for other channels, so that none is missed by accident
                cb.setToolTip("Save this channel when you record. Without the tick it is only shown. Without any tick Record starts everything "
                              "else: ephys, auxiliary recorder, stimulation")
                cb.toggled.connect(self._saving_changed)
                self.show_row.insertWidget(len(self.save_boxes), cb)
                self.save_boxes[i] = cb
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

    def _saving_changed(self, *_):
        """Which channels the next recording saves."""
        self.engine.unsaved = {self._slot_names[i] for i in self._unsaved_slots()}
        self._update_timing()  # size and data rate, and what stands above the images
        self._clear_unsaved()

    def _unsaved_slots(self) -> list[int]:
        return [i for i, cb in self.save_boxes.items() if not cb.isChecked()]

    def _clear_unsaved(self):
        """A channel that is not saved shows what comes from its camera now, never an older image or trace."""
        if self.engine.state in ("live", "calibrating") or self.engine.state == "recording" and self.live_rec.isChecked():
            return
        for i in self._unsaved_slots():
            if self._last_frames.pop(i, None) is not None:
                self.panels[i].clear_frame()
                self._trace.pop(i, None)
                self._draw_traces()

    def mark_of(self, i: int) -> str | None:
        """What stands above the image of a channel: that it is not saved. None: every channel is saved."""
        off = self._unsaved_slots()
        return f"Not saving: {self._slot_names[i]}" if i in off else "" if off else None

    def _main_panel(self) -> ImagePanel:
        """The first image that is recorded."""
        off = self._unsaved_slots()
        on = [p for i, p in enumerate(self.panels) if not p.isHidden()]
        return next((p for p in on if self.panels.index(p) not in off), on[0] if on else self.panels[0])

    def _apply_show(self):
        by_slot = getattr(self, "_by_slot", {})
        for i, p in enumerate(self.panels):
            p.setVisible(i in by_slot or not by_slot)
            p.set_mark(self.mark_of(i))
        self.thumb.feed_from(self._main_panel(), self.panels)
        for i, c in list(self._trace_curves.items()):
            c.setVisible(i in by_slot)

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
            label = pg.TextItem(f"{name} (cam {cam['camera']})", color=t.text2, anchor=(1, 0.5))
            label.setPos(-d["lead_ms"], y + 0.35)
            self.diag.addItem(label)
            y += 1
        for led, spans in d["leds"].items():
            nm = self.cfg["leds"][led].get("center_nm")
            color = wavelength_color(nm) if nm else t.text2
            for a, b in spans:
                r = QtWidgets.QGraphicsRectItem(a, y + 0.1, b - a, 0.6)
                r.setBrush(pg.mkBrush(color))
                r.setPen(pg.mkPen(None))
                self.diag.addItem(r)
            label = pg.TextItem(self.cfg["leds"][led]["name"], color=color, anchor=(1, 0.5))
            label.setPos(-d["lead_ms"], y + 0.35)
            self.diag.addItem(label)
            y += 1
        if y != self.left_scroll.rows:
            self.left_scroll.rows = y
            self.left_scroll.fit()
        self._diag_range = (-0.5 * d["cycle_ms"], 2 * d["cycle_ms"]), (-0.2, y + 0.2)
        self.diag.invertY(True)
        self.reset_diag.reset()

    _diag_range = (0, 1), (0, 1)

    def _whole_diagram(self):
        x, y = self._diag_range
        self.diag.setXRange(*x)
        self.diag.setYRange(*y)

    # ------------------------------------------------------------------ ROI and targets
    def _toggle_draw(self, on):
        if on:  # the region is the same for all cameras: draw it on an image that is shown
            self._roi_panel = self._main_panel()
        p = getattr(self, "_roi_panel", self.panels[self.ref])
        if on:
            roi = self.cfg["acquisition"].get("roi")
            p.start_roi_drawing(roi)
            self.draw_btn.setText("Use it")
        else:
            drawn = p.drawn_roi()
            p.stop_roi_drawing()
            self.draw_btn.setText("Region")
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
            self._live_pending = True
            QtCore.QTimer.singleShot(300, self, self._live_again)

    def _record_again(self):
        again, self._record_pending = self._record_pending, None  # none: Stop was pressed meanwhile
        if again and not self.ending and not self.ended:
            self._record(**again)

    def _live_again(self):
        again, self._live_pending = self._live_pending, False  # not: Stop was pressed meanwhile
        if again and self.engine.state == "idle" and not self._record_pending and not self.ending and not self.ended:  # a recording may have been started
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

    # ---- registered images
    def _registers(self, i: int) -> bool:
        """Not where the user has to see which place of the sensor something is on."""
        if not self.REGISTER or not self.register_btn.isChecked() or self.engine.state not in ("live", "recording"):
            return False
        aims = bool(i == self.ref and self.opto and (self._placing or self.engine.opto_plan.targets or self.calib.click_aim.isChecked()))
        images = self.register_btn.images
        return not aims and not self.draw_btn.isChecked() and self.live_view.level == FULL and not images.error and images.ready()

    def _show_registered(self) -> None:
        """What the registration has ready."""
        images = self.register_btn.images
        if images.error and self.register_btn.isChecked():
            self.register_btn.failed(self._problem)
        for i, (key, info) in list(self._offered.items()):
            got = images.take(i)
            if got is not None and got.key == key and i in self._last_frames:
                roi, binning = self._live_region()
                if got.images[0].shape == (roi[3] // binning, roi[2] // binning):
                    self.panels[i].show_frame(got.images[0], roi, binning, {**info, "frame": got.number, **self._moved(got, binning)})

    def _moved(self, got, binning: int) -> dict:
        """For the words below the image."""
        return {"moved": got.clear and (-got.by[1] * binning, -got.by[0] * binning)}

    def _register_switched(self, on: bool) -> None:
        if not on:  # the images as they come
            self._offered = {}
            roi, binning = self._live_region()
            for i, frame in self._last_frames.items():
                if frame.shape == (roi[3] // binning, roi[2] // binning):
                    self.panels[i].show_frame(frame, roi, binning)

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
        if self.folder.isReadOnly():
            return
        self.cfg["save_folder"] = self.folder.text()
        split = self.split_folders.isChecked()
        self.cfg["camera_folders"] = [e.text().strip() if split else "" for e in self.cam_folders]
        self._disk_t = 0.0  # show the free space of the new folders now

    def _live(self):
        self._clear_name()  # nothing of the last recording beside "Live, not saving"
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

    def _can_record(self) -> bool:
        """From the live view, too: it stops, then the recording starts."""
        return self.engine.state == "idle" or (self.engine.state == "live" and not self._moving and not self._record_pending)

    def _saves_images(self) -> bool:
        return any(e["suffix"] not in self.engine.unsaved for e in getattr(self, "_by_slot", {}).values())

    def _show_record(self):
        saved = self._saves_images()
        self.starter.show_record("Record" if saved else "Record without images", saved, self._can_record() and bool(self._sched and self._sched.ok))

    def starter_changed(self) -> None:
        self._show_record()

    def _record(self, _checked=False, *, asked=False, stack=None):
        """asked: the missing subject ID was accepted elsewhere (several setups started together). stack: the ephys on the other computer has started
        with this stack ID."""
        try:
            if stack is None and self.starter.record(self._saves_images()):
                return
            self._update_timing()
            errors = self.opto.check(self.duration.value()) if self.engine.opto_plan.events else []
            if errors:
                raise ValueError("Stimulation plan:\n" + "\n".join(errors))
            if self.engine.state == "live":
                # nothing waits in the GUI thread: the recording starts from _tick once Live has stopped
                self.engine.stop()
                self._record_pending = {"asked": asked, "stack": stack}
                return
            if not asked and not self.engine.session.get("subject_id"):
                box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, "No subject",
                                            "No subject ID is entered: nothing in this recording will say whose it is. "
                                            "Record anyway?", parent=self)
                go = box.addButton("Record anyway", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
                box.addButton("Enter the subject ID", QtWidgets.QMessageBox.ButtonRole.RejectRole)
                box.exec()
                if box.clickedButton() is not go:
                    self.show_page("Acquire")
                    self.mouse.id.setFocus()
                    return
            self._recording_begins()
            info = self._start_recording(stack)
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

    def _start_recording(self, stack: int | None) -> dict:
        return self.engine.start_recording(self._params(), self._duration_s(), self.note(), stack=stack)

    def _snapshot(self):
        """Frames on screen as 16-bit PNG, one per visible channel; display only, the recording is not touched."""
        if not self._last_frames:
            self._flash("No frame yet: start Live or a recording.")
            return
        frames = {}
        for i, frame in self._last_frames.items():
            if not self.panels[i].isHidden():
                frames[self._slot_names.get(i, f"slot{i}")] = np.array(frame, dtype=np.uint16)  # the display's copy
        try:
            saved = self.engine.save_snapshot(frames)
            self._flash(f"Snapshot saved: {', '.join(saved)}")
        except Exception as error:
            self._error(error)

    # ------------------------------------------------------------------ timer
    def _live_region(self) -> tuple:
        """(region, binning) that the frames have now."""
        a = self.cfg["acquisition"]
        return a.get("roi") or full_roi(self.engine.sensor).as_list(), a["binning"]

    def _frame_shown(self, i, frame, roi, binning, info) -> None:
        """A new frame is on the Acquire page: for the images of other pages."""
        if self.opto and i == self.ref:  # targets are in this camera's coordinates
            self.opto.add_frame(frame, roi, binning, info, self.engine.state in ("live", "recording"))

    def _calibration_ended(self) -> None:
        self.calib.calibration_finished(self.engine.last_result)
        self._draw_targets()

    def _fixed_while_recording(self) -> tuple:
        return self.mode, self.binning, self.draw_btn, self.duration, *(self.focus_steps.fixed() if self.focus_steps is not None else ())

    def _tick(self):
        before = self.engine.state
        self.engine.poll()
        self.finished.look()
        state = self.engine.state
        # The light path is refreshed only when the configuration changes: acquisition starts or
        # stops, or a light source or shutter is switched by hand. Never per frame.
        static = self.engine.board_static or {}
        key = (state, len(self.engine.channels), repr(static.get("leds")), bool(static.get("laser")), repr(static.get("waves")),
               repr(sorted((static.get("shutters") or {}).items())))
        if key != getattr(self, "_light_key", None):
            self._light_key = key
            self._show_light()
        now = time.time()
        running = state in ("live", "recording")
        if running != getattr(self, "_opto_running", None):
            self._opto_running = running
            if self.opto:
                self.opto.set_running(running)
        if running and (not getattr(self, "_trace_running", False) or state != getattr(self, "_trace_kind", "")):
            self._trace = {}  # a new run starts a new trace (start_live / start_recording switch state at once)
            self._trace_kind = state
            self._stim_rows_changed()
        self._trace_running = running
        self.live_view.limit_images()
        for i, p in enumerate(self.panels):
            if state == "recording" and not self.live_view.due(i):
                continue
            got = self.engine.latest_frame(i)
            if got is not None:
                frame, info = got
                roi, binning = self._live_region()
                if frame.shape != (roi[3] // binning, roi[2] // binning):
                    continue  # from before the region or binning was changed
                self._last_frames[i] = frame
                if self._registers(i):
                    key = (self.engine.job or {}).get("run"), tuple(roi), binning, p.channel
                    self.register_btn.images.offer(i, key, {0: frame}, info["frame"])
                    self._offered[i] = key, info
                else:
                    self._offered.pop(i, None)
                    p.show_frame(frame, roi, binning, info)
                self._frame_shown(i, frame, roi, binning, info)
                if state in ("live", "recording"):
                    d = self._trace.setdefault(i, deque())
                    d.append(((info["frame"] - 1) * self._frame_s(), float(frame[::8, ::8].mean())))
                    while d and d[-1][0] - d[0][0] > TRACE_WINDOW_S:
                        d.popleft()
        self._show_registered()
        self._clear_unsaved()
        if now - self._trace_t > 0.2:
            self._trace_t = now
            if state != "recording" or self.live_view.due("traces"):
                self._draw_traces()
            self.live_view.instead(state == "recording", self.done_share(), self.counter.text())
            self.stim.update_state()
            self.sensory.update_state()
            if self.confocal is not None:
                self.confocal.update_state(self._sched)
        busy = state != "idle"
        self.live_btn.setEnabled(not busy and bool(self._sched and self._sched.ok))
        self._show_record()
        if self.calib:
            self.calib.run.setEnabled(not busy)
        for w in self._fixed_while_recording():
            w.setEnabled(state in ("idle", "live"))
        for cb in self.save_boxes.values():
            cb.setEnabled(state != "recording")
        if self._record_pending and state == "idle" and not self._after_live_s.isActive():
            self._after_live_s.start()
        if before == "calibrating" and state == "idle":
            self._calibration_ended()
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
                self._show_running(part)
                self.counter.setText(f"{min(prog):,} of {n:,} frames saved")
                done = sum(bool(p["saved"]) for p in job["parts"])
                if done != self._files_done:  # a file of this recording is finished: into the day's list
                    self._files_done = done
                    self.session.refresh()
            elif self.engine.job:  # no images are saved
                job = self.engine.job
                self._ran_s = min(job["duration_s"], time.time() - job["running_since"]) if job.get("running_since") else 0.0
                self.progress.setValue(int(job["n_frames"] * self._ran_s / job["duration_s"]))
                self.recording = job["names"]["base"]
                self._show_running("")
                self.counter.setText(f"{self._ran_s:.1f} of {job['duration_s']:.1f} s, no images")
        elif before == "recording" and state == "idle":
            r = self.engine.last_result or {}
            probs = r.get("problems")
            files = r.get("files") or [self._rec_base]
            self._rec_base = files[-1]
            self.recording = self._rec_base
            self._show_name(self._rec_base, files[-1:])
            self._last_dropped = sum(int(c.get("lost", 0)) for c in (r.get("cameras") or {}).values())
            written = [int(c.get("written", 0)) for c in (r.get("channels") or {}).values()]
            if written:
                self.progress.setValue(min(min(written), self.progress.maximum()))
                planned = int(r.get("frames_planned", min(written)))
                self.f_frames.setText(f"{min(written):,} / {planned:,}")
                self.counter.setText(f"{min(written):,} of {planned:,} frames saved")
            else:
                self.counter.setText(f"{self._ran_s:.1f} s, no images")
            self.f_dropped.setText(f"{self._last_dropped:,} frames")
            self.f_queue.setText("0 frames")
            self.session.refresh()
            self._rec_t0 = None
            for problem in probs or []:
                self._problem(f"{self._rec_base}: {problem}")
            if r.get("lost_in"):
                self._warn_lost(r["lost_in"])
            if self._last_dropped:
                self._final = ("error", f"Saved with {self._last_dropped} frames lost")
            elif probs:
                self._final = ("error", "Saved with problems" if written else "Ended with problems")
            elif not written:
                self._final = ("ok", "Ended, no images")
            else:
                self._final = ("ok", "Saved")
            if self.cfg["display"].get("playback_after_recording"):
                self.show_page("Playback")  # opens the newest recording
        elif before == "live" and state == "idle":
            self._final = None
            self._clear_name()
            self.recording = ""
        self._look_for_a_start()
        self._update_header(state)
        if self._new_log_entries() and seen(self.devices):
            self.devices.log.refresh()
        if self.devices.tests.isVisible():  # on the page Channels, or in a window of its own
            self.devices.tests.update_state()
        if seen(self.devices):
            self.devices.cooling.update_state()
            if now - self._dev_t > 1.0:
                self._dev_t = now
                self.devices.update_status()
        if state == "idle" and before == "starting":
            self._update_timing()

    def _frame_s(self) -> float:
        """Time from one frame of a channel to the next: the traces count from the first frame, as the stimulation does."""
        return ((self.engine.job or {}).get("schedule") or self._sched).cycle_s

    def _stim_rows(self) -> list:
        """The stimulation of this run, on the time axis of the traces."""
        return rows_of_run(self.engine)

    def _stim_rows_changed(self):
        try:
            self.stim_strip.set_rows(self._stim_rows())
        except Exception as error:  # the display must never stop the acquisition loop
            self._problem(f"Stimulation below the traces: {error}")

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
            c.setVisible(i in by_slot)

    def _update_header(self, state):
        # the state in words (guidelines 4.3): the user can always see whether data is being saved
        kinds = {"recording": ("active", "Recording"), "live": ("idle", "Live, not saving"),
                 "calibrating": ("busy", "Calibrating, not saving"),
                 "testing": ("active", "Test pulse, not saving"), "starting": ("busy", "Starting"),
                 "idle": self._final or ("idle", "Idle")}
        job = self.engine.job or {}
        if state == "recording" and job.get("board_done"):  # may take a while after a fast recording
            kinds["recording"] = ("busy", "Writing to disk")
        self._show_state(*kinds.get(state, ("idle", state.capitalize())))
        self._show_clock(time.time() - self._rec_t0 if (self._rec_t0 and state == "recording") else 0)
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
            there, left, _ = SPACE.of(folder)
            free[there.drive or str(there)] = left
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
        if problem := self.folder_watch.problem(d["folder"]):
            line.set("error", problem)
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
