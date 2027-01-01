"""The window of a two-photon setup, laid out like the one of the widefield setups (base_window.py).

Acquire has two views. Viewer: light, next recording and place on the left, then the images with their colour scales, and the traces below; the stage with its
saved locations opens on the right. Settings: what is chosen before an experiment, in one list (system_settings.py). Then data viewer, stimulation, Optics,
Laser power, Recordings, Devices and Program settings.
"""

from __future__ import annotations

import time
from collections import deque

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, set_kind

from ...engine.config import resolve_path
from ...engine.ephys.drawing import FULL
from ...engine.endings import raw_ending
from ...engine.files import SPACE, FolderWatch
from ...engine.optics import load_optics
from ...engine.twophoton.devices import locked
from ...engine.twophoton.scan import layer_names
from ...engine.twophoton.settings import check_channels, pmt_name
from .. import computers, filters_part, lab_lock, pages_part, shared_part, theme
from ..auxrec.page import AuxRecPage
from ..behaviour.page import BehaviourPage
from ..base_window import BaseWindow
from ..borders import SIDE, UP, Borders
from ..detach import mark, seen
from ..filters_part import FiltersPart
from ..image_panel import ImagePanel, RoiThumbnail, view_flip
from ..later import Later
from ..live_view import NoView, RegisterTick
from ..pages import Views
from ..playback_page import PlaybackPage
from ..quests.place import Finished, QuestsPlace
from ..sensory_page import SensoryPage
from ..session_page import SessionPage, details_on
from ..settings_page import LiveFields, SettingsPage
from ..triggers import share
from .acquisition_panel import AcquisitionPanel
from .devices_page import DevicesPage
from .distortion_page import DistortionPage
from .find_panel import CalibrationPart
from .flicker_panel import FlickerPanel
from .laser_panel import LaserPanel
from .locations_panel import LocationsPanel
from .optics_page import OpticsPage
from .opto_page import OptoPage
from .phase_panel import PhasePanel
from .piezo_panel import PiezoPanel
from .place_panel import PlacePanel
from .power_page import PowerPage
from .psf_page import PsfPage
from .resonance_part import ResonancePart
from .roi_bar import LiveTraces, RoiBar
from .settings import sections
from .stage_panel import StagePanel
from .stage_values import StageValuesPart
from .system_settings import SystemSettings, group
from .tour_panel import TourPanel

HERE = {"Averaging": "averaging", "Z series": "zseries", "Image view": "display"}  # sections of settings.py that stand on the settings of this system
STAGE_MOVED = 1.0  # µm or degrees: farther, and registered images get a new reference
PAGES = ("Acquire", "Ephys", "Record", "Behaviour", "Stim", "VR", "Playback", "Quests", "Optics", "Laser power", "Recordings", "Devices", "Settings")
PAGE_ICONS = ("camera", "ephys", "channels", "mouse", "lightning", "virtual-reality", "film-strip", "quests", "prism", "power-meter", "clipboard", "plug", "gear")


def clock(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


class ScanPanel(ImagePanel):
    """One channel. live: (frame, region) that came last; the reference image can be shown in its place."""

    PLAIN = True
    live = None
    registered = None  # the image that is drawn in its place, with the lines of the flyback, if they are registered
    _whole = None  # that frame with the lines of the flyback, its region, and how many lines these are
    _over = None  # item with the reference image
    correction = None  # of the distortion of a MEMS mirror (engine/twophoton/distortion.py), for the image that is drawn

    def lay_reference(self, image, roi=None):
        """A reference image over the live one, see theme.over_colors. None: away with it."""
        if image is None:
            if self._over is not None:
                self.vb.removeItem(self._over)
                self._over = None
            self.color_btn.setEnabled(True)
            return
        if self._over is None:
            self._over = pg.ImageItem()
            self._over.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Plus)
            self._over.setZValue(-1)  # under what is drawn on the image
            self.vb.addItem(self._over)
            self.img.setZValue(-2)
        low, high = np.percentile(image[::4, ::4], (20, 99.7))
        self._over.setImage(np.asarray(image, np.float32), levels=(float(low), float(max(high, low + 1))))
        self._over.setRect(QtCore.QRectF(*roi))
        self.color_btn.setEnabled(False)

    def show_color(self, name: str):
        """The colour of the channel, also of what lies over it."""
        if self._over is not None:
            name, over = theme.over_colors(name)
            self._over.setColorMap(theme.colormap(over))
        self.set_color(name)

    def show_live(self, frame, scan, info, shown=True):
        """frame: as recorded, with the lines of the flyback. They are drawn only while their button is on."""
        self.live = (frame[scan.flyback_lines:], scan.shown)
        self._whole = (frame, scan.roi, scan.flyback_lines)
        self.registered = None
        if shown:
            self.draw_live(info)

    def show_registered(self, frame, info, shown=True):
        self.registered = frame
        if shown:
            self.draw_live(info)

    def draw_live(self, info=None):
        frame, roi, skip = self._whole
        if self.registered is not None:
            frame = self.registered
        if self.flyback_btn.isChecked():
            self.show_frame(frame, roi, 1, info, skip)
        elif self.correction is not None:
            self.show_frame(*self.correction.image(frame[skip:], self.live[1]), 1, info)
        else:
            self.show_frame(frame[skip:], self.live[1], 1, info)

    def place(self, scan):
        """Where the images of this scan lie. All places count from the first line of the scan, with or without the flyback on the screen."""
        on = self.flyback_btn.isChecked()
        skip = 0 if on else scan.flyback_lines
        c = None if on else self.correction
        self.set_aspect(scan.aspect if c is None else c.um[0] / c.um[1])
        self.set_field((0, skip, scan.full[0], scan.full[1] - skip))
        self.set_region(scan.roi if on else scan.shown if c is None else c.place(scan.shown), keep_view=True)

    def forget_live(self, shown=True):
        """The last frame is not kept; shown=False: the reference is on screen and stays."""
        self.live = self._whole = self.registered = None
        if shown:
            self.clear_frame()


class TwoPhotonWindow(BaseWindow):
    HERE = "imaging"
    FILTERS = True
    PAGES, PAGE_ICONS = PAGES, PAGE_ICONS
    TITLES = {"Settings": "Program settings"}
    LOST_TEXT = ("A blank frame is in the place of each, so all others keep their time. The _frames.csv files in {folder} "
                 "say which ones.")
    # a pause between two updates (usually 0.03 s) that counts as late; LATE of them within WITHIN_S mean that the window cannot keep up; see _traces_may
    BEHIND_S, LATE, WITHIN_S, TRACES_AT_LEAST_S = 0.15, 3, 1.0, 2.0
    LIVE_TIP = "Live view: the scanner runs and the shutter opens; nothing is saved"

    def __init__(self, engine):
        if engine.distortion.there:
            at = PAGES.index("Laser power") + 1
            self.PAGES, self.PAGE_ICONS = (*PAGES[:at], "Image distortion", *PAGES[at:]), (*PAGE_ICONS[:at], "distortion", *PAGE_ICONS[at:])
        super().__init__(engine)
        self._record_pending = None  # Record was pressed during Live: with these arguments, once Live has stopped
        self._live_pending = False  # Live starts again with the new region
        self._scan = self._plan = None
        self._rec_t0 = None
        self._rec_base = "Recording"
        self._ticked = self._traces_t = 0.0  # the last update of the window, and the last drawing of the traces
        self._late = deque([0.0] * self.LATE, self.LATE)  # the last updates that came late
        self._files_done = 0
        self._slow_t = self._trace_t = 0.0

        # ---- the two views of the first page
        self.viewer, self.system = QtWidgets.QWidget(), SystemSettings()
        self.views = Views()
        self.views.addWidget(self.viewer)
        self.views.addWidget(self.system)
        page = QtWidgets.QWidget()
        outer = QtWidgets.QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.views)
        self.pages.addWidget(page)
        outer = QtWidgets.QVBoxLayout(self.viewer)
        outer.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        outer.addWidget(columns)

        # ---- left: what is needed while the animal waits
        self.left_scroll = QtWidgets.QScrollArea()
        self.left_scroll.setWidgetResizable(True)
        self.left_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left = QtWidgets.QWidget()
        self.left_scroll.setWidget(left)
        self.left = QtWidgets.QVBoxLayout(left)
        self.left.setContentsMargins(0, 0, 4, 0)
        self.left.setSpacing(SIZE["gap"])
        self.laser = LaserPanel(engine)
        self.laser.changed.connect(self._settings_changed)
        self.left.addWidget(self.laser)
        self.pinhole = None
        if "pinhole" in engine.kinds:
            from .pinhole_panel import PinholePanel
            self.pinhole = PinholePanel(engine)
            self.left.addWidget(self.pinhole)
        self.acq = AcquisitionPanel(engine, self._problem)
        self.acq.changed.connect(self._settings_changed)
        self.left.addWidget(self.acq)
        self.phase = PhasePanel(engine, self._live_images, self._problem)
        self.scan_box = PiezoPanel(engine)
        self.scan_box.changed.connect(self._settings_changed)
        self.acq.layers_row.addWidget(self.scan_box.layers_cell, 1)
        self.focus_finder = None
        if self.cfg["focus_finder"]["offered"]:
            from .focus_finder_panel import FocusFinderPanel
            self.focus_finder = FocusFinderPanel(engine, self._problem)
            self.focus_finder.changed.connect(self._settings_changed)
            self.left.addWidget(self.focus_finder)
        self.flicker = FlickerPanel(engine, self._problem)
        self.flicker.changed.connect(self._settings_changed)
        self._build_recording()
        columns.add(self.left_scroll, 330)

        # ---- middle: images, ROIs, traces
        rows = columns.add(Borders(UP, "rows"), share=1)
        middle = QtWidgets.QVBoxLayout(rows.add(QtWidgets.QWidget(), share=1))
        middle.setContentsMargins(0, 0, 0, 0)
        middle.setSpacing(SIZE["gap"])
        full = (engine.sensor.width, engine.sensor.height)
        self.panels = []
        self.over_box = QtWidgets.QVBoxLayout()  # the image of all channels on top of each other, see _apply_show
        self.region_bar = None
        if self.cfg["scan"]["regions"]:
            middle.addWidget(self._build_region_bar())
        middle.addLayout(self.over_box)
        images = Borders(SIDE, "images")  # side by side as in the data viewer: images as high as wide are largest so
        middle.addWidget(images, 1)
        self.middle, self.image_box = middle, images
        for k, suffix in enumerate(engine.channels):
            p = ScanPanel(pmt_name(self.cfg, k), full, kind="int16")
            p.set_channel(suffix, theme.channel_color(self.cfg, suffix))
            p.color_chosen.connect(self._color_chosen)
            p.offer_flyback(int(self.cfg["scan"]["flyback_lines"]))  # off at every start
            p.flyback_wanted.connect(self._show_flyback)
            self.panels.append(p)
            images.add(p, share=1)
        self.rois = RoiBar(engine, self.panels, self._flash)
        middle.addWidget(mark(self.rois, "ROIs"))
        self.acq.layers_row.addWidget(self.rois.layer_cell, 1)
        self.tour = TourPanel(engine, self._problem)
        self.tour.hide()
        rows.add(self.tour)
        self.acq.across.toggled.connect(self._across)
        self.tour.changed.connect(self._show_size)
        self.tour.traces.toggled.connect(lambda _: self._across(self.acq.across.isChecked()))
        strip = QtWidgets.QHBoxLayout()
        strip.setSpacing(SIZE["gap"])
        self.traces = LiveTraces(engine)
        strip.addWidget(mark(self.traces, "Traces"), 1)
        self.strip = QtWidgets.QWidget()
        strip.setContentsMargins(0, 0, 0, 0)
        self.strip.setLayout(strip)
        self.rois.traces_shown.connect(lambda _: self._show_strip())
        rows.add(self.strip, 172, least=80)

        self.live_view.cover = NoView(self.viewer, (*self.panels, self.rois, self.strip), above=(self.tour,))

        # ---- right: stage
        right = QtWidgets.QWidget()
        self.right_scroll = QtWidgets.QScrollArea()
        self.right_scroll.setWidgetResizable(True)
        self.right_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.right_scroll.setWidget(right)
        rl = QtWidgets.QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 4, 0)
        rl.setSpacing(SIZE["gap"])
        self.locations = LocationsPanel(engine, self._flash, self._problem)
        self.find, self.mouse = self.locations.find, self.locations.mouse
        self.stage = StagePanel(engine, self._problem, self.locations.with_image)
        self.stage.origin_changed.connect(self.locations.fill)
        self.stage.origin_changed.connect(self.acq.show_places)
        self.locations.edited.connect(self._locations_edited)
        self.stage.origin_changed.connect(self._locations_edited)
        self._laid = None  # which reference lies over the images
        self.find.lay_over.connect(self._lay_over)
        self.find.alone_switched.connect(self._show_reference)
        self.mouse.changed.connect(self._mouse_changed)
        rl.addWidget(self.stage)
        rl.addWidget(self.acq.across)
        rl.addWidget(self.locations, 1)
        columns.add(self.right_scroll, 368)
        self.acq.body.insertWidget(0, self.mouse)  # whose the next recording is
        self.place = PlacePanel(engine, self.stage, self.locations)
        self.place.more_shown.connect(self.right_scroll.setVisible)
        self.right_scroll.setVisible(self.place.more.isChecked())
        self.left.addWidget(self.place)
        self.left.addStretch(1)

        self.save_boxes = {}
        self._marked = None  # what the images say about channels that are not recorded
        for k, p in enumerate(self.panels):
            cb = self.save_boxes[p.channel] = QtWidgets.QCheckBox(f"Save {pmt_name(self.cfg, k)}")
            cb.setChecked(True)  # at every start, so that no channel is missed by accident
            cb.setToolTip("Save this channel when you record. Without the tick it is shown but gets no file. "
                          "It cannot be changed during a recording.")
            cb.toggled.connect(self._saving_changed)
        self.register_btn = RegisterTick(self.cfg, "The traces of ROIs follow slow movement")
        self.register_btn.toggled.connect(lambda _: self._register_ends())
        self.straight_btn = QtWidgets.QCheckBox("Undistort: without the distortion of the MEMS mirror")
        self.straight_btn.setToolTip("Shows the images without the distortion of the MEMS mirror")
        self.straight_btn.setChecked(bool(self.cfg["display"]["corrected"]))
        self.straight_btn.toggled.connect(lambda on: self.cfg["display"].update(corrected=on))
        self._stood = {}  # where the stage was when the reference was taken
        self._together = {}  # channel: the newest frame, until all channels of the same scan are there
        self.overlay_btn = QtWidgets.QCheckBox("Overlay: all channels in one image")
        self.overlay_btn.setChecked(bool(self.cfg["display"]["overlay"]))
        self.overlay_btn.setToolTip("Shows the channels on top of each other in one image, each in its own colour and contrast. Off: side by side. "
                                    "Display only. Needs two recorded channels")
        self.overlay_btn.toggled.connect(self._apply_show)
        theme.set_aside(self, *self.save_boxes.values(), self.register_btn, self.straight_btn, self.overlay_btn)
        self.straight_btn.setVisible(engine.distortion.there)
        self.overlay_btn.setVisible(len(self.panels) > 1)
        self.lifetimes = None  # its window, once it was opened
        if engine.flim:
            self.lifetime_btn = QtWidgets.QPushButton("Lifetimes")
            self.lifetime_btn.setToolTip("Fluorescence lifetimes from the photon timing unit: image, decays, phasors and ROIs, in a window of their own")
            self.lifetime_btn.clicked.connect(self._open_lifetimes)
            self.show_row.addWidget(self.lifetime_btn)
        self.fret = None  # as above
        if self.cfg["fret"]["offered"] and len(self.panels) > 1:
            self.fret_btn = QtWidgets.QPushButton("FRET")
            self.fret_btn.setToolTip("The ratio of two channels: image, traces of the ROIs, and what is taken off for the light of the other molecule, in a window of its own")
            self.fret_btn.clicked.connect(self._open_fret)
            self.show_row.addWidget(self.fret_btn)

        self._build_view_switch()

        # ---- the other pages
        self.playback = PlaybackPage(engine, self.guests)
        self.playback.problem.connect(self._problem)
        self.playback.color_chosen.connect(self._color_chosen)
        self.playback.opened.connect(self.detach.restore)
        self.opto = None  # only with an opto laser that this computer controls
        if engine.has_opto:
            self.opto = OptoPage(engine, self._problem)
            for p in self.opto.images:
                p.color_chosen.connect(self._color_chosen)
            self.opto.live_requested.connect(lambda on: self._live() if on else self._stop())
            self.opto.settings_changed.connect(self._settings_changed)
            self.opto.frap_planned.connect(self._frap_planned)
        self.stim = self.ephys.stim_page({"opto": self.opto})
        self.stim.parts_made.connect(self.detach.restore)
        self._optics_then = load_optics(self.cfg)  # read now: the profile can be deleted or damaged before the page is opened
        self.optics_place = Later(lambda: OpticsPage(engine, optics=self._optics_then))
        self.psf_place, self.settings_place = Later(self._psf_page), Later(self._settings_page)
        self.distortion_place = Later(self._distortion_page) if engine.distortion.there else None  # only with a MEMS mirror
        for place in filter(None, (self.optics_place, self.psf_place, self.distortion_place, self.settings_place)):
            place.built.connect(self.detach.restore)  # its panels may have been in windows of their own
        self.sample_power = PowerPage(engine, self._problem)
        self.sample_power.changed.connect(self._settings_changed)
        self.session = SessionPage(engine)
        self.devices = DevicesPage(engine)
        self.auxrec, self.behaviour = AuxRecPage(self), BehaviourPage(self)
        self.sensory, self.quests, self.finished = SensoryPage(self, self.stim, self.auxrec.guest), QuestsPlace(self), Finished(engine)
        self.vr = self.sensory.vr
        self._build_system(full)
        for w in filter(None, (self.ephys, self.auxrec, self.behaviour, self.stim, self.sensory, self.playback, self.quests, self.optics_place, self.sample_power,
                               self.distortion_place, self.session, self.devices, self.settings_place)):
            self.pages.addWidget(w)
        self.page_list.opened.connect(self._page_changed)
        self._build_numbers()
        self._apply_show()
        self._update_flip()
        self._settings_changed()
        self.detach.changed.connect(self._apply_show)
        self._start()

    def planned_s(self) -> float:
        return self._plan.rounds / self._scan.rate_hz if self._plan and not self._plan.errors else 0.0

    @property
    def optics(self) -> OpticsPage:
        """Asking for it builds it, as for the two pages below."""
        return self.optics_place.page

    @property
    def psf(self) -> PsfPage:
        return self.psf_place.page

    @property
    def settings(self) -> SettingsPage:
        return self.settings_place.page

    def _psf_page(self) -> PsfPage:
        page = PsfPage(self.engine, self._problem)
        page.image.color_chosen.connect(self._color_chosen)
        page.image.set_flip(*view_flip(self.cfg))
        page.stage.origin_changed.connect(self.stage.origin_changed)
        if self._scan is not None:
            page.show_scan(self._scan)
        return page

    def _distortion_page(self) -> DistortionPage:
        page = DistortionPage(self.engine, self._problem)
        for p in (page.raw, page.straight):
            p.color_chosen.connect(self._color_chosen)
        page.stage.origin_changed.connect(self.stage.origin_changed)
        if self._scan is not None:
            page.show_scan(self._scan)
        return page

    def _settings_page(self) -> SettingsPage:
        self.stage_values = [StageValuesPart(self.engine, axes, self._stage_values_entered) for axes in (("x", "y", "rotation"), ("z_fine", "z_coarse"))]
        below = {"Stage x, y, rotation": self.stage_values[0], "Stage z": self.stage_values[1],
                 shared_part.NAME: shared_part.SharedPart(self.cfg),
                 "Computers": computers.ComputersPart(self.cfg, self.HERE), "Pages": pages_part.PagesPart(self),
                 "Triggers": share.State(self.link_state)}
        return SettingsPage(self.engine, on_display=self._display_settings_changed, on_storage=self._storage_settings_changed,
                            sections=[*(s for s in sections(self.cfg) if s[0] not in HERE), shared_part.SECTION, computers.SECTION, share.section(), pages_part.SECTION],
                            check=check_channels, before_save=self._may_save, on_applied=self._applied, parts=below)

    def _profile_optics(self):
        return self.optics.optics if self.optics_place.made else self._optics_then

    # ------------------------------------------------------------------ the two views of the first page
    def _build_view_switch(self) -> None:
        """Above the first page: Viewer or Settings."""
        self.view_switch = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.view_switch)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        group_, self.view_btns = QtWidgets.QButtonGroup(self), {}
        for name, view, tip in (("Viewer", self.viewer, "The running experiment: light, images, traces"),
                                ("Settings", self.system, "What is chosen before an experiment")):
            b = self.view_btns[name] = QtWidgets.QPushButton(name)
            b.setCheckable(True)
            b.setToolTip(tip)
            group_.addButton(b)
            b.toggled.connect(lambda on, b=b, view=view: self._view_chosen(b, view, on))
            set_kind(b, "quiet")
            row.addWidget(b)
        self.view_btns["Viewer"].setChecked(True)
        self.show_row.addWidget(self.view_switch)

    def _view_chosen(self, button, view, on: bool) -> None:
        set_kind(button, "" if on else "quiet")  # only the chosen one has a frame
        if on:
            self.views.setCurrentWidget(view)
            self._section_opened(self.system.section if view is self.system and self.system.names else "")

    def show_settings(self, section: str) -> None:
        """Opens this section of the settings of the two-photon system."""
        self.show_page("Acquire")
        self.view_btns["Settings"].setChecked(True)
        self.system.show_section(section)

    def show_filters(self) -> None:
        self.show_settings(filters_part.NAME)

    def show_page(self, page: str) -> None:
        self.show_settings(page) if page == "PSF" else super().show_page(page)

    def _build_system(self, full) -> None:
        """What is chosen before an experiment, one section after the other."""
        live = self.live_fields = {name: LiveFields(self.cfg, key, next(s for s in sections(self.cfg) if s[0] == name)[3], self._live_setting, self._may_save)
                                   for name, key in HERE.items()}
        self.resonance = ResonancePart(self.engine, self._problem) if self.engine.resonant else None
        self.calibration = CalibrationPart(self.engine)
        self.thumb = self.draw_btn = self.full_btn = None  # only where a part of the field may be imaged
        half = theme.side_by_side((self.acq.file_box, 1), (QtWidgets.QWidget(), 1))
        saved = theme.side_by_side(*self.save_boxes.values())
        saved.addStretch(1)
        add = self.system.add
        add("Recording", group("Recording", self.laser.before, half, self.folder_box, saved, self.live_rec),
            group("Images on the screen", self.register_btn, self.overlay_btn, self.straight_btn, theme.label("Display only: the files stay as they are.")))
        scan = [group("Region", self._build_region(full))] if self.cfg["scan"]["regions"] else []
        if self.resonance:
            scan.append(group("Scanner", self.resonance))
        add("Scan", *scan, self.phase, group("Image view", live["Image view"]))
        add("Piezo layers" if not self.scan_box.lens else "Planes", self.scan_box)
        add("Z series", group("Z series", self.acq.z_more, live["Z series"]))
        shown = theme.side_by_side((theme.form_field("Images on the screen: mean of", self.rois.average), 1), (theme.form_field("Traces show", self.rois.kind), 1))
        add("Averaging", group("Averaging", self.acq.average_box, live["Averaging"]), group("On the screen only", shown))
        self.filters = FiltersPart(self.engine)
        self.filters.confirmed.connect(lambda: self.filters_notice.refresh())
        add(filters_part.NAME, group("Filters and illumination", theme.label(filters_part.SECTION[2], wrap=True), self.filters))
        colors = theme.side_by_side(*(theme.form_field(pmt_name(self.cfg, k), p.color_btn) for k, p in enumerate(self.panels)))
        colors.addStretch(1)
        for p in self.panels:
            p.color_btn.show()
        alone = [group("Switch one detector alone", self.laser.single)] if self.laser.pmts else []
        add("Detectors", *alone, group("Colours of the images", colors))
        add("Stage", group("Calibration for Find reference", self.calibration), group("Size of a pixel", self.stage.pixel))
        add("Monitor flicker", self.flicker)
        add("PSF", self.psf_place, wide=True)
        self.system.opened.connect(self._section_opened)

    def _section_opened(self, name: str) -> None:
        if name == "PSF":
            self.psf.refresh()

    def _live_setting(self, key: str) -> None:
        """One of HERE was changed."""
        self._display_settings_changed() if key == "display" else self._applied({key})

    def _build_numbers(self) -> None:
        """In the top bar: whether data was lost, with the other numbers of the recording when the mouse is over it."""
        self.footer = self._build_footer()  # its numbers also go into the log file
        self.footer.setParent(self)
        self.footer.hide()
        self.clock.hide()  # beside the name of the recording, with its whole length
        self.lost = theme.StateDot("ok", "No data lost")
        self.lost.hide()
        lay = self.header.layout()
        lay.insertWidget(lay.indexOf(self.resources), self.lost)

    def _show_lost(self, lost: int) -> None:
        paused = ", live view paused" if self.engine.state == "recording" and self.engine.progress.get("behind") else ""
        self.lost.set_status("error" if lost else "ok", (f"{lost:,} frame{'' if lost == 1 else 's'} lost" if lost else "No data lost") + paused)
        self.lost.setToolTip(f"Frames saved: {self.f_frames.text()}\nFrame rate: {self.f_rate.text()}\nWaiting to be written: {self.f_queue.text()}")
        self.lost.show()

    def _build_region_bar(self) -> QtWidgets.QWidget:
        """Above the images while a region is drawn."""
        self.region_bar = QtWidgets.QWidget()
        use, cancel = QtWidgets.QPushButton("Use it"), QtWidgets.QPushButton("Cancel")
        use.setToolTip("The next images have this region")
        cancel.setToolTip("The region stays as it was")
        use.clicked.connect(lambda: self.draw_btn.setChecked(False))
        cancel.clicked.connect(self._cancel_region)
        row = QtWidgets.QHBoxLayout(self.region_bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(theme.label("Region: drag the box on the image", ""), 1)
        row.addWidget(use)
        row.addWidget(cancel)
        self.region_bar.hide()
        return self.region_bar

    def _build_region(self, full):
        """The region in the full field, and the buttons that change it."""
        self.thumb = RoiThumbnail(full, words="The imaging region in the full field, the same for all channels")
        self.thumb.SIDE = 160
        self.thumb.set_roi(None, (1, 1))
        self.thumb.set_roi(None, full)
        box = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.roi_label = theme.ElidedLabel(kind="numbers")
        self.draw_btn = QtWidgets.QPushButton("Draw region")
        self.draw_btn.setCheckable(True)
        self.draw_btn.setToolTip("Draw the recording region: drag the box on the first image, then press Use it above the image. Fewer lines are "
                                 "faster; a narrower region only makes smaller files.")
        self.draw_btn.toggled.connect(self._toggle_draw)
        self.full_btn = QtWidgets.QPushButton("Full frame")
        self.full_btn.setToolTip("Image the full field")
        self.full_btn.clicked.connect(self._full_field)
        beside = QtWidgets.QVBoxLayout()
        beside.addWidget(self.roi_label)
        beside.addWidget(self.draw_btn)
        beside.addWidget(self.full_btn)
        beside.addStretch(1)
        lay.addWidget(self.thumb)
        lay.addLayout(beside, 1)
        return box

    def _build_recording(self):
        """Where it is saved to (for the settings), and below the next recording what is not as it should be for a real one."""
        self.folder_box = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(self.folder_box)
        v.setContentsMargins(0, 0, 0, 0)
        self.folder = theme.PathEdit(str(resolve_path(self.cfg, self.cfg["save_folder"])))
        self.folder.setToolTip(self._save_folder_tip(raw_ending(self.cfg, ".bin"), ".ini"))
        self.folder.editingFinished.connect(self._folder_changed)
        v.addWidget(theme.label("Save folder"))
        v.addLayout(theme.folder_row(self.folder, self._browse))
        lab_lock.folder(self.cfg, self.folder)
        self.folder_watch = FolderWatch()
        self.folder_free = theme.Status(short=True)
        self.notes = QtWidgets.QLineEdit()
        self.notes.setToolTip("A note that is saved with this recording")
        self.notes.setPlaceholderText("saved with it")
        self.live_rec = QtWidgets.QCheckBox("Live view during a recording")
        self.live_rec.setChecked(bool(self.cfg["display"]["live_during_recording"]))
        self.live_rec.setToolTip("Update the images while recording. They are copies for the display; the files are the same "
                                 "either way, and the images wait while the recording is behind. Can be changed during a "
                                 "recording.")
        self.live_rec.toggled.connect(self.engine.set_live_during_recording)
        self.note_field = theme.form_field("Note", self.notes)
        self.size_label = theme.ElidedLabel()
        self.power_note = theme.Status(short=True)
        for w in (self.note_field, self.size_label, self.folder_free, self.power_note, self.phase.notice):
            self.acq.body.addWidget(w)
        self.power_note.hide()
        self.note_field.setVisible(details_on(self.cfg))
        if self.engine.test_numbers:
            note = theme.Status(short=True)
            note.set("warning", "Test stack IDs" + ("" if self.engine.simulated else
                                                    ": the lab's folder is not entered in Program settings, General"))
            self.acq.body.addWidget(note)

    # ------------------------------------------------------------------ settings
    def _live_images(self):
        """Without the lines of the flyback."""
        return [p.live[0] for p in self.panels if p.live is not None and not p.isHidden()]

    def _params(self):
        self.scan_box.store()
        self.acq.store()
        self._store_folder()

    def _settings_changed(self):
        """Anything on the Acquire page: what it gives, and what is wrong with it."""
        self._scan, self._plan = scan, plan = self.engine.plan()
        self.acq.show_plan(scan, plan)
        self.scan_box.show_plan(scan)
        if scan is not None:
            x, y, w, h = scan.roi
            skip = scan.flyback_lines
            if self.thumb:
                self.roi_label.setText(f"{w} x {h} at {x}, {y}", detail=f"{w} x {h} pixels at {x}, {y}, as in the .bin files. In the first {skip} "
                                       "lines the galvo flies back; the image shows them only with the button above it.")
                self.thumb.set_roi((x, y, w, h - skip), (scan.full[0], scan.full[1] - skip), scan.aspect)  # it begins below the flyback
            self.f_rate.setText(f"{scan.frame_rate_hz:.1f} Hz" + (f", {scan.rate_hz:.1f} Hz per " + ("layer" if scan.lasers == 1 else "layer and laser" if scan.depths > 1 else "laser") if scan.layers > 1 else "")
                                + (", averaged" if scan.line_average * scan.frame_average > 1 else ""))
            for p in self.panels:
                p.offer_flyback(skip, p.flyback_btn.isChecked())
                p.place(scan)
            self.rois.set_layers(scan.layers, layer_names(scan.layers, scan.lasers, (self.engine.wavelength_nm, self.engine.cfg["second_laser"]["nm"])))
            if self.psf_place.made:
                self.psf.show_scan(scan)
            if self.distortion_place and self.distortion_place.made:
                self.distortion_place.page.show_scan(scan)
            if self.opto:
                self.opto.show_scan(scan)
            size = self.engine.bytes_of(scan, plan)
            rate = scan.frame_rate_hz * scan.frame_bytes * len(self.engine.saved_channels)
            self._load = (size, rate)
            self._show_size()
            running = (self.engine.job or {}).get("scan")
            if self.engine.state == "live" and running is not None and running != scan and running.zoom == 1 \
                    and not (self.draw_btn and self.draw_btn.isChecked()) and not self.engine.head.busy and not self.engine.focus_finder.busy:
                self._live_pending = True  # the running one has the old region
                self.engine.stop()
            if self.acq.across.isChecked():
                self.tour.check()  # another region or number of layers
        self._disk_t = 0.0

    # ---- several locations
    def _across(self, on):
        """The table takes the place of the traces, or shares it: the images stay large."""
        traces = self.tour.traces.isChecked()
        self.tour.setVisible(on)
        self.tour.show_table(not traces)
        self._show_strip()
        if on and not self.engine.tour.busy:
            self.tour.fill()
        self._settings_changed()

    def _show_strip(self) -> None:
        """The traces: not while they are hidden, or the table of the locations has their place."""
        self.strip.setVisible(not self.rois.hide_btn.isChecked() and (not self.acq.across.isChecked() or self.tour.traces.isChecked()))

    def _mouse_changed(self):
        """Its origin is shown first: with it the places are found again."""
        self.locations.show_own(select=0 if self.engine.mouse.mouse and self.engine.map.locations else None)
        self.acq.show_places()
        self.session.refresh()
        self._locations_edited()

    def _locations_edited(self):
        if self.acq.across.isChecked():
            self.tour.fill()

    def _show_size(self):
        size, rate = getattr(self, "_load", (0, 0))
        if self.acq.across.isChecked():
            size = self.tour.bytes
        saved = bool(self.engine.saved_channels)
        self.size_label.setText("No images are saved. The scanner runs" if not saved else f"{size / 1e9:.2f} GB, {rate / 1e6:.0f} MB/s" if size else "")
        self.size_label.setToolTip("" if saved else "No channel is ticked: everything but the images is recorded. The scanner has to run, because "
                                                    "its shutter line is the start signal. Laser and PMTs stay as you set them")
        self._show_record()

    def _show_record(self):
        n, saved = len(self.tour.chosen()) if self.acq.across.isChecked() else 0, bool(self.engine.saved_channels)
        ready = self.engine.state in ("idle", "live") and not self.engine.busy_with and \
            (self.tour.ready if self.acq.across.isChecked() else bool(self._plan and not self._plan.errors))
        self.starter.show_record(f"Record {n} location{'s' if n > 1 else ''}" if n else "Record" if saved else "Record without images", saved, ready)

    def starter_changed(self) -> None:
        self._show_record()

    def _toggle_draw(self, on):
        p = next((x for x in self.panels if not x.isHidden()), self.panels[0]) if on else self._roi_panel
        if on:
            self._roi_panel = p
            self.view_btns["Viewer"].setChecked(True)
            self.region_bar.show()
            self.rois.draw(None)
            p.start_roi_drawing(self._scan.shown if self._scan and self.cfg["acquisition"]["roi"] else None)
            return
        self.region_bar.hide()
        drawn = p.drawn_roi()
        p.stop_roi_drawing()
        if drawn:
            self.cfg["acquisition"]["roi"] = self.engine.roi_from_drawing(*drawn)
        self._settings_changed()

    def _cancel_region(self):
        if self.draw_btn.isChecked():
            self._roi_panel.stop_roi_drawing()  # nothing of it is used
            self.draw_btn.setChecked(False)

    def _full_field(self):
        self._cancel_region()
        self.cfg["acquisition"]["roi"] = None
        self._settings_changed()

    def _browse(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Save folder", self.folder.text())
        if d:
            self.folder.setText(d)
            self._folder_changed()

    def _store_folder(self):
        if not self.folder.isReadOnly():
            self.cfg["save_folder"] = self.folder.text()

    def _folder_changed(self):
        self._store_folder()
        self._disk_t = 0.0

    def _display_settings_changed(self):
        self._update_colors()
        self._update_flip()
        self.live_rec.setChecked(bool(self.cfg["display"]["live_during_recording"]))
        self._show_details()

    def _psf_images(self) -> list:
        page = self.distortion_place.page if self.distortion_place and self.distortion_place.made else None
        return ([self.psf.image] if self.psf_place.made else []) + ([page.raw, page.straight] if page else [])

    def _update_flip(self):
        """All images of the PMTs mirrored alike, or none; no file changes."""
        flip = view_flip(self.cfg)
        for p in (*self.panels, *self.playback.panels, *self._psf_images(), *(self.opto.images if self.opto else ())):
            p.set_flip(*flip)
        for thumb in filter(None, (self.thumb, self.playback.thumb)):
            thumb.set_flip(*flip)

    def _applied(self, changed: set):
        if "averaging" in changed:
            self.acq.show_averaging()
            self._settings_changed()

    def _storage_settings_changed(self):
        self.acq.show_file_limit()
        self._settings_changed()

    # ------------------------------------------------------------------ display
    def _saving_changed(self, *_):
        """Which channels the next recording has."""
        self.engine.saved_channels = [c for c, b in self.save_boxes.items() if b.isChecked()]
        self._apply_show()
        self._clear_unsaved()
        self._settings_changed()  # size and data rate

    # ---- without the distortion of a MEMS mirror
    def _correct(self, running) -> None:
        """The correction for the depth that is shown now. Not with the lines of the flyback, nor while a region is drawn: that is one of the scan."""
        if not self.engine.distortion.there or self._scan is None:
            return
        grid = self.engine.distortion
        theme.lock([self.straight_btn], "" if grid.usable else "Needs a measurement with a grid slide: page Image distortion" +
                   (". Scan voltages, frequency or the curve of the lens are not the same any more." if grid.outdated else ""))
        if grid.usable:
            self.straight_btn.setEnabled(True)
            self.straight_btn.setToolTip("Shows the images without the distortion of the MEMS mirror. The ROIs stay on their cells. Display only: "
                                         "the files stay as they are scanned, with the correction in their .ini")
        on = self.straight_btn.isChecked() and grid.usable and not self.panels[0].flyback_btn.isChecked() and not (self.draw_btn and self.draw_btn.isChecked())
        if on != grid.on:
            self.engine.set_corrected(on)
            self.rois.set_regions(self.engine.regions)
        scan = running if running is not None and running.zoom == 1 else self._scan
        new = grid.of(scan, self.engine.layer) if on else None
        if new is self.panels[0].correction:
            return
        for p in self.panels:
            p.correction = new
            p.place(scan)
            if p.live is not None and not self.find.alone.isChecked():
                p.draw_live()
        self._laid = None  # a reference over the images is corrected in the same way
        if self.find.alone.isChecked():
            self._show_reference(True)

    # ---- registered images
    def _registers(self, running) -> bool:
        """Not where the user has to see how the image moves with the stage, or its place in the field."""
        return self.register_btn.isChecked() and running is not None and running.zoom == 1 and not self.find.over.isChecked() \
            and not (self.draw_btn and self.draw_btn.isChecked()) and self.live_view.level == FULL \
            and not self.register_btn.images.error and self.register_btn.images.ready()

    def _register(self, running) -> None:
        """Gives the newest frames to the registration, and draws what it has ready."""
        on, images = self._registers(running), self.register_btn.images
        if images.error and self.register_btn.isChecked():
            self.register_btn.failed(self._problem)
        if not on:
            if self.engine.registering and running is not None:  # when the scan has ended, its last image stays as it is
                self._register_ends()
            return
        self.engine.set_registered(True, self.engine.drift)
        number = {info["frame"] for _, info in self._together.values()}
        if len(self._together) == len(self.panels) and len(number) == 1:
            now = {a: v for a, v in self.engine.position().items() if v is not None}
            if now.keys() != self._stood.keys() or any(abs(v - self._stood[a]) > STAGE_MOVED for a, v in now.items()):
                self._stood = now
            key = (self.engine.job["run"], self.engine.layer, tuple(self._stood.items()))
            self._info = {k: info for k, (_, info) in self._together.items()}
            images.offer(0, key, {k: frame for k, (frame, _) in self._together.items()}, number.pop(), int(self.cfg["acquisition"]["average"]),
                         running.flyback_lines)
            self._together = {}
        got = images.take(0)
        if got is None or got.key[:2] != (self.engine.job["run"], self.engine.layer):
            return
        for k, image in got.images.items():
            p = self.panels[k]
            if p.live is not None and p._whole[0].shape == image.shape:
                p.show_registered(image, {**self._info[k], "frame": got.number, "moved": got.clear and (-got.by[1], -got.by[0])},
                                  shown=not self.find.alone.isChecked())
        self.engine.set_registered(True, got.drift)

    def _register_ends(self) -> None:
        """The images as they come."""
        self._together = {}
        self.register_btn.images.forget()
        self.engine.set_registered(False)
        for p in self.panels:
            p.registered = None
            if p.live is not None and not self.find.alone.isChecked():
                p.draw_live()

    def _clear_unsaved(self):
        """A channel that is not saved shows what comes from the scanner now, never an older frame."""
        for p in self.panels:
            if p.live is not None and not self.save_boxes[p.channel].isChecked():
                p.forget_live(shown=not self.find.alone.isChecked())

    def _mark_unsaved(self):
        """Says above the image which channel is not saved."""
        off = [not b.isChecked() for b in self.save_boxes.values()]
        if off == self._marked:
            return
        self._marked = off
        for k, p in enumerate(self.panels):
            p.set_mark(f"Not saving: {pmt_name(self.cfg, k)}" if off[k] else "" if any(off) else None)

    def _over_each_other(self) -> bool:
        return self.overlay_btn.isChecked() and self.overlay_btn.isEnabled()

    def _show_colors(self) -> None:
        """Of the live images. Grey only while nothing else lies on them: neither another channel nor the reference."""
        of = theme.together_color if self._over_each_other() or self.find.over.isChecked() else theme.channel_color
        for p in self.panels:
            p.show_color(of(self.cfg, p.channel))

    def _apply_show(self, *_):
        """The channels side by side or in one image; side by side while fewer than two of them are recorded."""
        self.cfg["display"]["overlay"] = self.overlay_btn.isChecked()  # comes back with the second channel
        self.overlay_btn.setEnabled(len(self.engine.saved_channels) > 1 and not self.find.over.isChecked())
        over = self._over_each_other()
        for p in self.panels[1:]:
            p.lay_over(self.panels[0]) if over else p.take_back()
        self._show_colors()
        wide = over and not self.detach.is_out(self.panels[0])  # in its own window it has the space there
        self.panels[0].put_image(self.over_box if wide else None)  # below it colour and contrast of every channel
        self.middle.setStretchFactor(self.over_box, int(wide))
        self.middle.setStretchFactor(self.image_box, int(not wide))
        self._mark_unsaved()
        if self.thumb:
            self.thumb.feed_from(next((p for p in self.panels if self.save_boxes[p.channel].isChecked()), self.panels[0]), self.panels)

    def _update_colors(self):
        self._show_colors()
        if self.opto:
            self.opto.show_colors()
        for p in self._psf_images():
            p.set_color(theme.channel_color(self.cfg, p.channel))
        self.playback.update_colors()

    def _color_chosen(self, suffix, color):
        """One colour per channel, the same on every page; kept for the next start."""
        self.cfg["display"].setdefault("channel_colors", {})[suffix] = color
        self._update_colors()

    def _may_save(self, old, new) -> bool:
        if new["averaging"] != old["averaging"] and (self.engine.state == "recording" or self.engine.tour.busy):
            self._problem("Averaging cannot be changed during a recording.")
            return False
        return self._stage_control(old, new)

    def _stage_control(self, old, new) -> bool:
        """Before settings are saved: pyRIS moves the stage only if somebody has read why that is dangerous. Locked again: at once."""
        if locked(new) and not locked(old):
            self.engine.lock_stage()
        if locked(new) or not locked(old):
            return True
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, "Move the stage with pyRIS?", "The physical controller and pyRIS "
                                    "can both move the stage. What it does if both send at the same time is not known.", parent=self)
        box.setInformativeText(
            "A wrong move can drive the objective into the animal. pyRIS stops a "
            "stage that moves without its order, but it cannot prevent the movement.\n\nAllow this only if just one of the two can send, for "
            "example because the other one is unplugged. It also lets pyRIS ask for the position all the time, which is sending "
            "too.\n\nIt holds from the next start of the program, for all that moves the stage: arrows, Go to, Move there, Calibrate, z series and "
            "recordings at several locations.")
        yes = box.addButton("Only one can send: allow", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(box.addButton(QtWidgets.QMessageBox.StandardButton.Cancel))
        box.exec()
        return box.clickedButton() is yes

    def _stage_values_entered(self):
        """Found by moving the stage by hand: the fields above show it."""
        self.settings.load()
        self.settings.msg.set("warning", "Entered. Restart the program to use it.")

    def _show_flyback(self, on):
        """In the images of all channels alike."""
        for p in self.panels:
            p.flyback_btn.setChecked(on)
            if self._scan is not None:
                p.place(self._scan)
            if p.live is not None and not self.find.alone.isChecked():
                p.draw_live()

    def _lay_over(self, on):
        """The reference over the live images, each channel over its own: side by side meanwhile."""
        if on:
            self.find.alone.setChecked(False)
        self._apply_show()
        self._update_laid()

    def _update_laid(self):
        """Another reference or layer: that one lies over the images now."""
        ref = self.engine.reference
        if not (ref and ref["images"]):
            self.find.over.setChecked(False)
        key = (ref, self.engine.layer) if self.find.over.isChecked() else None
        if (key is None) == (self._laid is None) and (key is None or (key[0] is self._laid[0] and key[1] == self._laid[1])):
            return
        self._laid = key
        for p in self.panels:
            stack = ref["images"].get(p.channel) if key else None
            p.lay_reference(*self._as_shown(p, stack[min(self.engine.layer, len(stack) - 1)], ref["roi"])) if stack else p.lay_reference(None)
        self._update_colors()

    @staticmethod
    def _as_shown(panel, image, roi) -> tuple:
        """A reference image, corrected as the live images are."""
        return (image, roi) if panel.correction is None else panel.correction.image(np.asarray(image), tuple(roi))

    def _show_reference(self, on):
        if on:
            self.find.over.setChecked(False)
        ref = self.engine.reference
        for p in self.panels:
            stack = (ref or {}).get("images", {}).get(p.channel) if on else None
            if stack:
                image = np.clip(stack[min(self.engine.layer, len(stack) - 1)], 0, 32767).astype(np.int16)
                p.show_frame(*self._as_shown(p, image, ref["roi"]), 1)
                p.info.setText(f"reference of {ref['name']}")
            elif p.live is not None:
                p.draw_live()
                p.info.setText("")
            elif not on:
                p.clear_frame()

    def page_opened(self, i):
        self.view_switch.setVisible(self.PAGES[i] == "Acquire")
        if self.PAGES[i] == "Acquire":
            self._section_opened(self.system.section if self.view_btns["Settings"].isChecked() else "")
        elif self.PAGES[i] == "Devices":
            self.devices.update_status()
            self.devices.log.refresh()
        elif self.PAGES[i] == "Stim" and self.opto:
            self.opto.check()  # the length of the recording may have changed
        elif self.PAGES[i] == "Laser power":
            self.sample_power.refresh()
        elif self.PAGES[i] == "Recordings":
            self.session.refresh(look=True)
        elif self.PAGES[i] == "Playback" and self.detach.is_out(self.playback):  # otherwise it sees that it is shown
            self.playback.look()

    # ------------------------------------------------------------------ run
    def frames_saved(self) -> int:
        layers = self._scan.layers if self._scan else 1
        return int(self.engine.progress.get("saved", 0)) // layers

    def _live(self):
        self._clear_name()
        self.lost.hide()  # it was said of the recording before
        self._final = None
        try:
            self._params()
            self.engine.start_live()
            self.find.alone.setChecked(False)
        except Exception as error:
            self._error(error)

    def _needs_the_cores(self) -> bool:
        return super()._needs_the_cores() or bool(self.engine.tour.busy)  # on the way to a location the next recording is about to begin

    def _record(self, _checked=False, *, asked=False, stack=None):
        """asked: for a recording without a mouse. stack: the ephys on the other computer has started with this stack ID."""
        try:
            self._params()
            if stack is None:
                if self.starter.elsewhere and self.acq.across.isChecked():
                    raise ValueError("Several locations cannot be recorded while the ephys on the auxiliary computer is main: each of its recordings "
                                     "has one stack ID. Let the imaging start, or switch the locations off.")
                if self.starter.record(bool(self.engine.saved_channels)):
                    return
            if self.engine.state == "live":
                self.engine.stop()  # nothing waits in the GUI thread: _tick starts the recording once Live has stopped
                self._record_pending = {"asked": asked, "stack": stack}
                return
            if not asked and not self.engine.session.get("subject_id"):
                box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, "No mouse",
                                            "No mouse ID is entered: nothing in this recording will say whose it is. Record anyway?",
                                            parent=self)
                go = box.addButton("Record anyway", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
                box.addButton("Enter a mouse ID", QtWidgets.QMessageBox.ButtonRole.RejectRole)
                box.exec()
                if box.clickedButton() is not go:
                    self.mouse.id.setFocus()
                    return
            self._recording_begins()
            if self.acq.across.isChecked():
                self.engine.tour.start(self.tour.chosen(), self.tour.rounds.value(), self.note(), self.tour.follow.isChecked())  # _tick sees each recording begin
                self._final = None
            else:
                self._recording_started(self.engine.start_recording(self.note(), stack=stack))
        except Exception as error:
            if self.engine.state == "idle":
                self.session.add_failed(str(error))
            self._error(error)

    def _recording_started(self, info):
        self._final = None
        self._files_done = 0
        self._rec_base, self._rec_frames, self._rec_files = info["base"], info["frames"], info["files"]
        self.progress.setMaximum(info["frames"])
        self.progress.setValue(0)
        self._rec_t0 = time.time()

    def _snapshot(self):
        """Images on screen as 16-bit PNG, one per visible channel, as scanned: without a flip of the view. The recording is not touched."""
        frames = {p.channel: p.live[0] for p in self.panels if p.live is not None and not p.isHidden()}
        if not frames:
            self._flash("No image yet: start Live or a recording.")
            return
        try:
            names = ", ".join(self.engine.save_snapshot(frames))
            self._flash(f"Snapshot saved{' as scanned, not flipped' if any(view_flip(self.cfg)) else ''}: {names}")
        except Exception as error:
            self._error(error)

    # ------------------------------------------------------------------ timer
    def _open_lifetimes(self):
        if self.lifetimes is None:
            from .flim_window import FlimWindow
            self.lifetimes = FlimWindow(self.engine, self)
        self.lifetimes.open()

    def _open_fret(self):
        if self.fret is None:
            from .fret_window import FretWindow, LiveSource
            self.fret = FretWindow(LiveSource(self), self)
            self.closed.connect(self.fret.close)
        self.fret.open()

    def _frap_planned(self, seconds: float):
        """The recording that the bleach needs. The type and length can be changed before the start as always."""
        self.acq.duration.setValue(seconds)
        self.acq.set_type("time")

    def _traces_may(self, now: float) -> bool:
        """The traces are drawn after the images. While the window cannot keep up, only now and then. A single late update, as at the start of a scan, is no reason."""
        return now - self._late[0] > self.WITHIN_S or now - self._traces_t > self.TRACES_AT_LEAST_S

    def _tick(self):
        before = self.engine.state
        self.engine.poll()
        state, now = self.engine.state, time.time()
        if now - self._ticked > self.BEHIND_S:
            self._late.append(now)
        self._ticked = now
        running = (self.engine.job or {}).get("scan")
        self.live_view.limit_images()
        self.finished.look()
        for i, p in enumerate(self.panels):
            if state == "recording" and not self.live_view.due(i):
                continue
            got = self.engine.latest_frame(i)
            if got is None or running is None or got[0].shape != running.shape:
                continue
            info = {**got[1], "size": running.roi[2:]}
            if self.psf_place.made:
                self.psf.add_frame(got[0][running.flyback_lines:], running.shown, info, i)
            if self.distortion_place and self.distortion_place.made:
                self.distortion_place.page.add_frame(got[0][running.flyback_lines:], running.shown, info, i)
            if running.zoom == 1:  # the small field for beads is only for the section PSF
                registers = self._registers(running)
                kept = p.registered
                p.show_live(got[0], running, info, shown=not registers and not self.find.alone.isChecked())
                if registers:
                    p.registered = kept  # stays on screen until this one is moved
                    self._together[i] = got[0], info
                if self.opto:
                    self.opto.add_frame(*p.live, 1, info, True, k=i)
        self._register(running)
        self._correct(running)
        self.locations.image_taken()
        if now - self._trace_t > 0.2:
            self._trace_t = now
            if self._traces_may(now) and (state != "recording" or self.live_view.due("traces")):
                self._traces_t = now
                self.traces.draw(self.rois.kind.currentData(), [p.live is not None for p in self.panels])
            self.live_view.instead(state == "recording", self.done_share(), self.counter.text())
            for w in (self.laser, self.scan_box, self.phase, self.flicker, self.acq, self.stage, self.locations, self.place, self.tour):
                w.update_state()
            for w in filter(None, (self.pinhole, self.focus_finder)):
                w.update_state()
            self._update_laid()
            if self.opto:
                self.opto.update_state()
            self.stim.update_state()
            self.sensory.update_state()
            if self.psf_place.made:
                self.psf.update_state()
            if self.distortion_place and self.distortion_place.made:
                self.distortion_place.page.update_state()
            self.sample_power.update_state()
            if seen(self.calibration):
                self.calibration.update_state()
            for part in self.stage_values if self.settings_place.made else ():
                if seen(part):
                    part.update_state()
            if self.resonance and seen(self.resonance):
                self.resonance.update_state()
            if self.optics_place.made and seen(self.optics):
                self.optics.update_live(self.engine.light_state())
        touring = bool(self.engine.tour.busy or self.engine.sample_power.busy)
        if self.engine.tour.busy and state == "recording" and before != "recording":
            self._recording_started(self.engine.tour.info)
        possible = state == "idle" and self._scan is not None and not touring
        self.live_btn.setEnabled(possible)
        self._show_record()
        for w in filter(None, (self.draw_btn, self.full_btn, self.folder, *self.save_boxes.values())):
            w.setEnabled(state != "recording" and not touring)
        if state != "live" and not (state == "recording" and self.live_rec.isChecked()):  # no new frames come
            self._clear_unsaved()
        if state == "idle" and before in ("idle", "live"):
            if self._record_pending:
                again, self._record_pending, self._live_pending = self._record_pending, None, False
                self._record(**again)
            elif self._live_pending:
                self._live_pending = False
                self._live()
        if state == "recording":
            self._show_recording()
        elif before == "recording" and state == "idle":
            self._recording_ended()
        elif before == "live" and state == "idle":
            self._final = None
        if state == "idle" and before == "starting":
            self._settings_changed()
        self._look_for_a_start()
        self._update_header(state)
        on_devices = seen(self.devices)
        if self._new_log_entries() and on_devices:
            self.devices.log.refresh()
        if on_devices and now - self._slow_t > 1:
            self._slow_t = now
            self.devices.update_status()

    def _show_recording(self):
        n, saved = self._rec_frames, self.frames_saved()
        self.progress.setValue(saved)
        self.f_frames.setText(f"{saved:,} / {n:,}")
        self.f_queue.setText(f"{self.engine.progress.get('queue', 0)} frames" + (", live view paused" if self.engine.progress.get("behind") else ""))
        self.f_dropped.setText(f"{self.engine.progress.get('lost', 0):,} frames")
        job = self.engine.job
        part = f", file {sum(bool(p['started']) for p in job['parts'])} of {self._rec_files}" if self._rec_files > 1 else ""
        plan = job["plan"]
        s = plan.segments[min(job["segments_done"], len(plan.segments) - 1)]
        depth = f"depth {s.depth + 1} of {len(plan.depths)}" if plan.uses_z else ""
        if plan.segments[-1].stack:
            depth += f", stack {s.stack + 1} of {plan.segments[-1].stack + 1}"
        if depth:
            depth += "   "
        self._show_running("")  # the time is that of the saved frames: it stands still if saving does
        self.counter.setText(f"{depth}{clock(plan.seconds * min(saved / max(n, 1), 1))} of {clock(plan.seconds)}{part}" + ("" if job["channels"] else ", no images"))
        self._show_lost(int(self.engine.progress.get("lost", 0)))
        done = sum(bool(p["saved"]) for p in job["parts"])
        if done != self._files_done:
            self._files_done = done
            self.session.refresh()

    def _recording_ended(self):
        r = self.engine.last_result or {}
        files, problems, lost = r.get("files") or [self._rec_base], r.get("problems") or [], int(r.get("lost", 0))
        self._rec_base = files[-1]
        frames, planned = int(r.get("frames", 0)), int(r.get("frames_planned", 0))
        self.progress.setValue(min(frames, self.progress.maximum()))
        self.f_frames.setText(f"{frames:,} / {planned:,}")
        self.f_queue.setText("0 frames")
        self.f_dropped.setText(f"{lost:,} frames")
        self._show_lost(lost)
        self._show_name(self._rec_base, files[-1:])
        images = any(d["channels"] for d in self.engine.recordings[-1:])
        self.counter.setText(f"{frames:,} of {planned:,} frames {'saved' if images else 'scanned, no images'}")
        self.session.refresh()
        self._rec_t0 = None
        for p in problems:
            self._problem(p)
        if r.get("lost_in"):
            self._warn_lost(r["lost_in"])
        self._final = ("error", f"Saved with {lost} frames lost") if lost else ("error", "Saved with problems") if problems \
            else ("ok", "Saved") if images else ("ok", "Ended, no images")
        if self.cfg["display"].get("playback_after_recording") and not self.engine.tour.busy:
            self.show_page("Playback")

    def _update_header(self, state):
        kinds = {"recording": ("active", "Recording"), "live": ("idle", "Live, not saving"), "starting": ("busy", "Starting"),
                 "idle": self._final or ("idle", "Idle")}
        if self.engine.tour.busy:
            kinds["idle"] = ("busy", self.engine.tour.busy)
            kinds["recording"] = ("active", self.engine.tour.busy)
        if self.engine.psf.busy:
            kinds["live"] = ("busy", "Measuring the PSF")
        if self.engine.sample_power.busy:
            kinds["live"] = kinds["idle"] = ("busy", "Measuring the laser power")
        if state == "recording" and self.engine.job["plan"].uses_z and not self.engine.progress.get("saving"):
            kinds["recording"] = ("active", f"{kinds['recording'][1]}, moving to the next depth")
        self._show_state(*kinds[state])
        self._show_clock(time.time() - self._rec_t0 if self._rec_t0 and state == "recording" else 0)
        now = time.time()
        if now - self._disk_t > 2:
            self._disk_t = now
            self._show_free()
            self._show_profile()
            missing = self.engine.sample_power.missing_today()
            self.power_note.setVisible(bool(missing))
            if missing:
                self.power_note.set("warning", "Laser power not measured today")
                self.power_note.setToolTip(f"Last measured: {missing}. Do it on the Laser power page, usually once on a day of recordings.")

    def _show_free(self):
        folder = resolve_path(self.cfg, self.folder.text() or ".")
        size, rate = getattr(self, "_load", (0, 0))
        if self.acq.across.isChecked():
            size = self.tour.bytes
        there, free, _ = SPACE.of(folder)
        if free is None:
            self.f_disk.setText("–")
            self.folder_free.set("error", f"{there} cannot be reached.")
            return
        self.f_disk.setText(f"{free / 1e9:,.0f} GB")
        if problem := self.folder_watch.problem(folder):
            self.folder_free.set("error", problem)
            return
        reserve = float(self.cfg["min_free_disk_gb"]) * 1e9
        text = f"{free / 1e9:,.0f} GB free"
        if self.engine.state != "recording" and free - size < reserve:
            self.folder_free.set("error", f"{text}. Not enough for this recording: {size / 1e9:,.1f} GB plus "
                                          f"{reserve / 1e9:.0f} GB reserve.")
        else:
            if rate:
                left = max(0.0, free - reserve) / rate
                text += f", lasts {left / 3600:,.1f} h" if left >= 5400 else f", lasts {left / 60:.1f} min"
            self.folder_free.set("ok", text)
