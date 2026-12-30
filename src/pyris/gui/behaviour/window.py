"""The window of the behaviour camera: the image with the body parts in it, their course, and whether it is being saved.

It listens as soon as camera and start signal are there. A recording starts and ends with the start signal, or by hand. What follows the
body parts can be changed here; that never touches a recording (engine/behaviour/engine.py).
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, icon, plot_pen, set_kind

from ...drivers import choices
from ...engine import labformats
from ...engine.auxrec.settings import START_IN
from ...engine.behaviour.engine import FREE
from ...engine.behaviour.settings import ANIMALS, FOLDER, FORMATS, LOOKS, METHODS, NETWORKS, format_of, offered
from ...engine.behaviour.small import part_of
from ...engine.behaviour.trackers import PUPIL, SHAPE
from ...engine.behaviour.training import set_name
from .. import lab_lock, pages_part, shared_part, tables, theme
from ..auxrec.page import as_page
from ..borders import SIDE, UP, Borders
from ..detach import seen
from ..image_panel import ImagePanel
from ..listening import ListeningWindow
from ..log_panel import LogPanel
from ..plots import Axis, name_beside
from ..quests.place import Finished
from ..settings_page import LIVE, RESTART, SettingsPage, _Field as F, file_limit, nwb_file
from ..stim_trace import StimStrip, StimSwitch
from ..system import System, SystemSettings
from ..triggers import share
from .marks import Marks, mark_icon, words_of
from .points import PointsWindow, TrainingState

PAGES = ("Behaviour", "Log", "Settings")
PAGE_ICONS = ("mouse", "log", "gear")
CHANNEL = "behaviour camera"  # in display.channel_colors
STIMULATION = "Stimulation"  # section of the settings
WITH_SIGNAL = "With the start signal, the files are as long as those of the Main computer."
VALUES = {SHAPE[0]: "Pupil diameter (px)", "speed": "Speed (cm/s)"}  # that have a plot of their own
REGIONS = {"save": ("Saved part", "Whole image"), "look": ("Tracked part", "Whole image"), "pad": ("Whisker pad", "Not followed")}  # words, and without a region


def sections(cfg: dict) -> list[tuple]:
    return [
        ("General", ("file_prefix", "nwb", "min_free_disk_gb"), RESTART, [
            F(("file_prefix",), "File name prefix"), *nwb_file(cfg),
            F(("min_free_disk_gb",), "Tell when less is free on disk", "float", lo=0, hi=100000, decimals=0, suffix=" GB")]),
        ("Storage", ("storage",), LIVE,
         file_limit(f"No limit: a recording by hand is one file, however long it is. {WITH_SIGNAL}",
                    f"A longer recording by hand goes on in a new file, without a gap. {WITH_SIGNAL}")),
        ("Camera", ("hardware", "camera"), RESTART, [
            F(("hardware", "behaviour_camera"), "Camera", "choice", choices("behaviour_camera")),
            F(("camera", "name"), "Name or serial number", tip="With NI-IMAQdx its name in NI MAX, such as cam0. With GenICam its serial number"),
            F(("camera", "exposure_attribute"), "Attribute of the exposure time", tip="NI MAX, Camera Attributes"),
            F(("camera", "exposure_unit_ms"), "One unit of it", "float", lo=1e-6, hi=1e6, decimals=6, suffix=" ms"),
            F(("camera", "buffers"), "Memory of the driver", "int", lo=2, hi=10000, suffix=" images")]),
        ("GenICam camera", ("genicam",), RESTART, [
            F(("genicam", "fps"), "Images per second", "float", lo=0, hi=2000, decimals=2, tip="0: left as it is in the camera"),
            F(("genicam", "line"), "Output for the exposure pulses",
              tip="Name of the output in the software of the maker, such as Line2. It is then on while an image is exposed. Empty: no output is changed"),
            F(("genicam", "ptp"), "Clock follows the network (PTP)", "bool",
              tip="For cameras with a network plug. The time stamps of all cameras and devices that do the same have one clock"),
            F(("genicam", "settings"), "Other settings", "list", tip="By the names in the software of the maker, for example Width=1280, Gain=6")]),
        ("Start signal", ("hardware", "trigger"), RESTART, [
            F(("hardware", "trigger_in"), "Read by", "choice", choices("trigger_in"),
              tip="The trigger channel of the auxiliary recorder needs no wire here, but the recorder has to be listening on this computer"),
            F(("trigger", "device"), "Board, name in NI MAX"),
            F(("trigger", "line"), "Digital input", tip="Not used with the trigger channel of the auxiliary recorder")]),
        ("Exposure pulses", ("exposures",), RESTART, [
            F(("exposures", "channel"), "Channel of the auxiliary recorder",
              tip="The recorded channel with the exposure (strobe) output of this camera, on this computer. It gives the true time of each image "
                  "and finds lost ones. Empty: not used"),
            F(("exposures", "low"), "The line is low during the exposure", "bool")]),
        (STIMULATION, ("hardware", "stimulation"), RESTART, [
            F(("hardware", "pulse_in"), "Read by", "choice", choices("pulse_in")),
            F(("stimulation", "device"), "Board, name in NI MAX", tip="Empty: the board with the start signal"),
            *(f for k in range(len(cfg["stimulation"]["inputs"])) for f in (
                F(("stimulation", "inputs", k, "name"), f"Stimulation {k + 1}: name", tip="With a wavelength in it, as in Opto 473 nm, its pulses have that colour"),
                F(("stimulation", "inputs", k, "line"), "Digital input with a copy of its pulses",
                  tip="For example port0/line2, behind a T junction at the line that the Main computer drives. Empty: not used")))])]


class PulseSwitch(StimSwitch):
    WORDS = "Stimulation in line with the plots: its pulses as they arrive at this computer"


class TickMenu(QtWidgets.QMenu):
    """Names with ticks. It stays open, so that several can be ticked."""

    ticked = QtCore.Signal(list)  # all names that have a tick now

    def __init__(self, parent):
        super().__init__(parent)
        self.boxes: dict[str, QtWidgets.QCheckBox] = {}

    def set_names(self, names: list[str], on: list[str]) -> None:
        if names != list(self.boxes):
            self.clear()
            self.boxes = {}
            for name in names:
                box = self.boxes[name] = QtWidgets.QCheckBox(words_of(name))
                box.setToolTip("With the tick this body part lies on the edge of the pupil")
                box.clicked.connect(lambda: self.ticked.emit([n for n, b in self.boxes.items() if b.isChecked()]))
                line = QtWidgets.QWidget()
                lay = QtWidgets.QHBoxLayout(line)
                lay.setContentsMargins(SIZE["gap"], 2, SIZE["gap"], 2)
                lay.addWidget(box)
                action = QtWidgets.QWidgetAction(self)
                action.setDefaultWidget(line)
                self.addAction(action)
        for name, box in self.boxes.items():
            box.setChecked(name in on)


class PartsTable(QtWidgets.QTableWidget):
    """One line for each point: its mark in the image, its place, and how sure the tracker is. The tick shows and hides it."""

    ticked = QtCore.Signal(str, bool)
    HEADERS = ("Body part", "x (px)", "y (px)", "Likelihood")

    def __init__(self):
        super().__init__()
        tables.set_up(self, self.HEADERS, self.HEADERS[1:], read_only=True)
        self.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)
        self.setToolTip("Untick a body part to hide it in the image and in the plots. It is followed and saved all the same.")
        head = self.horizontalHeader()
        head.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for c in (1, 2, 3):
            head.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.boxes: list[QtWidgets.QCheckBox] = []

    def set_parts(self, names: list[str], shown: list[bool]) -> None:
        self.setRowCount(0)
        self.setRowCount(len(names))
        self.boxes = []
        for k, name in enumerate(names):
            box = QtWidgets.QCheckBox(words_of(name))
            box.setToolTip("Draws this body part on the image. It is followed and saved in any case")
            box.setIcon(mark_icon(k))
            box.setChecked(shown[k])
            box.toggled.connect(lambda on, name=name: self.ticked.emit(name, on))
            cell = QtWidgets.QWidget()
            lay = QtWidgets.QHBoxLayout(cell)
            lay.setContentsMargins(tables.SPACE + 3, 0, 0, 0)  # under the header
            lay.addWidget(box)
            self.setCellWidget(k, 0, cell)
            self.boxes.append(box)
            for c in (1, 2, 3):
                self.setItem(k, c, QtWidgets.QTableWidgetItem("–"))

    def shown(self) -> list[bool]:
        return [box.isChecked() for box in self.boxes]

    def set_values(self, points) -> None:
        for k, values in enumerate(points if points is not None else [(np.nan,) * 3] * len(self.boxes)):
            for c, (v, words) in enumerate(zip(values, ("{:.1f}", "{:.1f}", "{:.2f}")), 1):
                self.item(k, c).setText(words.format(v) if np.isfinite(v) else "–")


class LowAxis(Axis):
    """Of a low plot: only as many numbers as have room."""
    ROW = 14  # pixels for one

    def tickSpacing(self, lo, hi, size):
        steps = super().tickSpacing(lo, hi, size)
        if not steps:
            return steps
        step, first = steps[0]
        while self.ROW * abs(hi - lo) / step > size and 2 * step <= abs(hi - lo):  # at least one
            step *= 2
        return [(step, first)]


class BehaviourWindow(ListeningWindow):
    PAGES, PAGE_ICONS = PAGES, PAGE_ICONS
    DRAWN_S = 0.05  # what the inputs and the lines with a state show; the image as often as the recording leaves room for it (engine/behaviour/room.py)
    TRACES_S = 0.15  # the plots and the numbers beside them

    tile, told = None, None  # with several cameras on this computer: its image beside those of the others, and what is called after each look (together.py)
    said = ("busy", "Connecting")  # what it does, as shown last

    def __init__(self, engine, host=None):
        """host: the window with the page Behaviour camera (page.py) that shows this one."""
        self.split = getattr(host, "HERE", "") == "aux"  # on the auxiliary computer: a viewer, and settings apart from it (system.py)
        if self.split:
            self.PAGES, self.PAGE_ICONS = PAGES[:1], PAGE_ICONS[:1]
        if host is None:  # the log is on the page Devices (all_pages.py)
            self.PAGES, self.PAGE_ICONS = zip(*((p, i) for p, i in zip(PAGES, PAGE_ICONS) if p != "Log"))
        super().__init__(engine, host)
        self.resize(1600, 1000)
        self._auto = True  # listen as soon as the devices are connected
        self._drawn = self._imaged = self._traced = 0.0
        self.finished = Finished(engine, set_name(engine.cfg))
        self._count = -1  # of the image on the screen
        self._drawing = ""  # the region that is being drawn, a key of REGIONS
        self._parts: list[str] = []
        self._size = None  # of the camera image
        self.points_window: PointsWindow | None = None
        self.regions: dict[str, tuple] = {}
        self.log = LogPanel(engine)
        self.settings = SettingsPage(engine, sections=[*sections(self.cfg),
                                                       *([shared_part.SECTION, share.section(), pages_part.SECTION] if host is None else [])],
                                     check=engine.check, parts={shared_part.NAME: shared_part.SharedPart(self.cfg), "Pages": pages_part.PagesPart(self),
                                                                "Triggers": share.State(self.link_state)} if host is None else None)
        if self.split:
            self.record_page = self._build_system()
            self.pages.addWidget(self.record_page)
        else:
            self.record_page = self._build_page()
            for w in (self.record_page, *([self.log] if host is not None else []), self.settings):
                self.pages.addWidget(w)
        self.page_list.opened.connect(self._page_changed)
        self.outer.addWidget(self._build_footer())
        self._show_saving()
        self._show_method()
        self._show_regions()
        self._start()

    def _build_page(self) -> QtWidgets.QWidget:
        """All in one: recording and tracking at the left of the image."""
        page = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        scroll = QtWidgets.QScrollArea()  # only a low window scrolls
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedWidth(440)
        side = QtWidgets.QWidget()
        scroll.setWidget(side)
        self.left = QtWidgets.QVBoxLayout(side)
        self.left.setContentsMargins(0, 0, 4, 0)
        self.left.setSpacing(SIZE["gap"])
        self._build_recording()
        self._build_tracking()
        self.left.addWidget(self._recordings_panel(), 1)
        self.table.setMinimumHeight(100)
        row.addWidget(scroll)
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(SIZE["gap"])
        right.addWidget(self._build_image(), 3)
        right.addWidget(self._build_traces(), 2)
        row.addLayout(right, 1)
        return page

    def _build_system(self) -> System:
        """Viewer: the image with what is tracked in it, and its course. Settings: the rest."""
        settings, column = SystemSettings("Behaviour camera"), QtWidgets.QWidget()
        self.left = QtWidgets.QVBoxLayout(column)  # where the groups are put as they are made
        self.camera_panel = theme.Panel(self.called)
        self.camera_panel.body.addWidget(self.toolbar)
        self._build_recording()
        self._build_tracking()
        for name in ("Recording", "Live tracking"):
            settings.add(name, self.left.takeAt(0).widget())
        self.settings.setParent(self)  # they stand on the page Devices of the window around this one (setup_devices.py)
        self.settings.hide()
        settings.add("Log", self.log, wide=True)
        self._unseen = self._recordings_panel()  # its files belong to the recordings on the page AuxRec

        view, side = Borders(SIDE, "columns"), QtWidgets.QWidget()
        left = QtWidgets.QVBoxLayout(side)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(SIZE["gap"])
        image, traces = self._build_image(), self._build_traces()
        self.tracked_panel = theme.Panel("Tracked live")
        self.follow_here = QtWidgets.QCheckBox("Tracking")
        self.follow_here.setToolTip(self.follow.toolTip())
        self.follow_here.clicked.connect(lambda on: self._tracking(on=on))
        self.tracked_panel.body.addWidget(self.follow_here)
        self.tracked_panel.body.addWidget(self.tracking_state)
        self.tracked_panel.body.addWidget(self.parts_side, 1)
        left.addWidget(self.camera_panel)
        left.addWidget(self.tracked_panel, 1)
        view.add(side, 360)
        right = Borders(UP, "rows")
        right.add(image, share=3)
        right.add(traces, share=2)
        view.add(right, share=1)
        return System(view, settings)

    def as_page(self) -> None:
        """Into the page Behaviour camera of another window."""
        if self.split:
            self.setWindowFlags(QtCore.Qt.WindowType.Widget)
            for x in (self.resources, self.header, self.page_list):
                x.hide()
            self.body.setContentsMargins(0, 0, 0, SIZE["gap"])
            row = theme.side_by_side((self.rec_name, 1), (self.counter, 0))
            self.camera_panel.body.insertWidget(1, self.state_dot)
            self.camera_panel.body.insertLayout(2, row)
            return
        as_page(self)

    @property
    def called(self) -> str:
        """The name of this camera where there are several."""
        return str(self.cfg["rig"].get("called") or "").strip() or f"Camera {self.cfg['save']['ending']}"

    @property
    def words(self) -> tuple[str, str]:
        return "Behaviour", f"Behaviour camera{f', {self.called}' if self.engine.others else ''}"

    def _show_state(self, kind: str, words: str) -> None:
        super()._show_state(kind, words)
        self.said = kind, words

    # ------------------------------------------------------------------ parts of the window
    def _build_toolbar(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.listen_btn = QtWidgets.QPushButton("Listen")
        set_kind(self.listen_btn, "primary")
        self.listen_btn.setIcon(icon("play", "on_accent"))
        self.listen_btn.setToolTip(f"Start the camera, watch {START_IN} and record whenever it is high")
        self.listen_btn.clicked.connect(self._listen)
        self.stop_btn = QtWidgets.QPushButton("Stop listening")
        self.stop_btn.setToolTip("Ends the waiting for the start trigger and stops the camera. A recording that runs is ended and saved")
        self.stop_btn.setIcon(icon("stop"))
        self.stop_btn.clicked.connect(self._stop)
        self.hand_btn = QtWidgets.QPushButton("Record by hand")
        theme.show_icon(self.hand_btn, "record")
        self.hand_btn.setToolTip("A recording without the start signal, for example to have images for the training of a network. It gets no stack ID.\n"
                                 "If the signal rises meanwhile, this recording ends and that of the signal begins.")
        self.hand_btn.clicked.connect(lambda: self._try(self.engine.record_by_hand, not (self.engine.current() or {}).get("by_hand")))  # as its words say
        for b in (self.listen_btn, self.stop_btn, self.hand_btn):
            lay.addWidget(b, int(self.split))
        self.state_label = theme.label("")
        if self.split:  # a narrow panel, and the state is beside it
            self.state_label.setParent(w)
            self.state_label.hide()
            self.listen_btn.setIcon(QtGui.QIcon())
            self.stop_btn.setText("Stop")
        else:
            lay.addWidget(self.state_label, 1)
        return w

    def _region_row(self, key: str) -> QtWidgets.QWidget:
        words, none = REGIONS[key]
        value = theme.ElidedLabel("", "")
        draw = QtWidgets.QPushButton("Draw")
        draw.setToolTip(f"{words}: drag a rectangle on the image")
        draw.clicked.connect(lambda: self._draw_region(key))
        clear = theme.icon_button("x", f"Remove the rectangle: {none.lower()}", lambda: self._set_region(key, None), own=False)
        self.regions[key] = value, draw, clear
        return self._value_row(words, value, clear, draw)

    @staticmethod
    def _value_row(words: str, value: QtWidgets.QWidget, *buttons) -> QtWidgets.QWidget:
        """What is chosen now, and the buttons to change it."""
        w = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        row.addWidget(theme.label(words))
        row.addWidget(value, 1)
        for b in buttons:
            row.addWidget(b)
        return w

    def _build_recording(self):
        g = self._group("Recording")
        self.trigger_state = theme.Status("idle", "")
        self.stack_id_state = theme.Status("idle", "", short=True)
        self.stim_state = theme.Status("idle", "", short=True)
        self.exposure_state = theme.Status("idle", "", short=True)
        self.clock_state = theme.Status("idle", "", short=True)
        self.room_state = theme.Status("warning", "")
        self.room_state.setToolTip("Images waited until they were saved. They are all kept in the memory meanwhile; what is on the screen gives way.\n"
                                   "It comes back step by step when the recording has caught up.")
        self.room_state.hide()
        for w in (self.room_state, self.trigger_state, self.stack_id_state, self.stim_state, self.exposure_state, self.clock_state):
            (self.camera_panel if self.split else g).body.addWidget(w)
        save = self.cfg["save"]
        self.what = QtWidgets.QComboBox()
        self.what.addItem("All images", "all")
        self.what.addItem("A few images", "some")
        self.what.addItem("Only the values", "none")
        self.what.setToolTip("What is saved while body parts or the pupil are followed: all images, a few, or only the values. The values are "
                             "always saved. While nothing is followed, all images are")
        self.what.setCurrentIndex(self.what.findData(save["images"]))
        self.what.activated.connect(lambda _i: self._saving(images=self.what.currentData()))
        self.every = QtWidgets.QDoubleSpinBox()
        self.every.setToolTip("Only one image in so much time is saved, uncompressed. The values of all others are saved")
        self.every.setRange(0.1, 3600)
        self.every.setDecimals(1)
        self.every.setSuffix(" s")
        self.every.setKeyboardTracking(False)
        self.every.setValue(float(save["some_every_s"]))
        self.every.valueChanged.connect(lambda v: self._saving(some_every_s=v))
        self.exposure = QtWidgets.QDoubleSpinBox()
        self.exposure.setToolTip("How long each image collects light. Longer is brighter, but fast movement blurs. As in the camera: pyRIS does "
                                 "not change it")
        self.exposure.setRange(0, 10000)
        self.exposure.setSuffix(" ms")
        theme.word_at_lowest(self.exposure, "As in the camera")
        self.exposure.setKeyboardTracking(False)
        self.exposure.setValue(float(self.cfg["exposure_ms"]))
        self.exposure.valueChanged.connect(self._exposure_changed)
        self.every_field = theme.form_field("One every", self.every)
        self.format = theme.ShortCombo()
        self.format.help = ("How much the video is compressed. Finest keeps very faint whiskers, Coarse is enough for the pupil and paws. "
                            "The live tracking gets the uncompressed images")
        for key, words in FORMATS.items():
            self.format.addItem(words, key)
        if format_of(save) not in FORMATS:  # another quality, from the rig.yaml
            self.format.addItem(f"Motion JPEG (.avi), quality {save['quality']}", format_of(save))
        self.format.activated.connect(self._format_chosen)
        if labformats.fixed(self.cfg, "save", "format"):
            self.format.help = lab_lock.WORDS
        g.body.addLayout(theme.side_by_side(theme.form_field("Saved are", self.what), self.every_field, theme.form_field("Exposure", self.exposure)))
        self.few_note = theme.Status()
        g.body.addWidget(self.few_note)
        self.format_field = theme.form_field("File format", self.format)
        g.body.addWidget(self.format_field)
        g.body.addWidget(self._region_row("save"))
        self._word = str(save["ending"])  # as it is shown
        self.word_edit = QtWidgets.QLineEdit(self._word)
        self.word_edit.setMaxLength(20)
        self.word_edit.setToolTip("The end of the file names, S1-T350000_eye.avi, for example eye, or eyeR for the right eye. Each camera needs "
                                  "its own; its clicked images and networks belong to it")
        self.word_edit.editingFinished.connect(self._ending_changed)
        g.body.addWidget(theme.form_field("Word in the names of the files", self.word_edit))
        self._add_folder(g.body, str(self.cfg["save_folder"]))

    def _build_tracking(self):
        g = self._group("Live tracking")
        t = self.cfg["tracking"]
        self.follow = QtWidgets.QCheckBox("Follow body parts while the camera runs")
        self.follow.setToolTip("It never holds up the recording. When it is not fast enough, it leaves images out. If not all images are saved, those are saved then.")
        self.follow.setChecked(bool(t["on"]))
        self.follow.clicked.connect(lambda on: self._tracking(on=on))
        g.body.addWidget(self.follow)
        self.tracking_state = theme.Status("idle", "")
        g.body.addWidget(self.tracking_state)
        self.training = TrainingState(self.engine, self._try)
        g.body.addWidget(self.training)
        self.method = QtWidgets.QComboBox()
        self.method.setToolTip("How the animal is followed: by its pupil, by a trained network for body parts, or as a dark or bright shape on the "
                               "floor")
        for key, words in METHODS.items():
            self.method.addItem(words, key)
        self.method.activated.connect(lambda _i: self._tracking(method=self.method.currentData()))
        g.body.addWidget(theme.form_field("Method", self.method))
        self.model = theme.ShortCombo()
        self.model.help = "The trained network that finds the body parts in the images"
        self.model.addItem("None", "")
        for file, words in offered().items():
            self.model.addItem(words, file)
        self.model.activated.connect(lambda _i: self._use_network(self.model.currentData()))
        pick = theme.icon_button("folder-open", "Choose the file of a network of your own. It is made from one that was trained in DeepLabCut.",
                                 self._choose_model, own=False)
        self.model_field = theme.form_field("Network", theme.side_by_side((self.model, 1), (pick, 0)))
        g.body.addWidget(self.model_field)
        g.body.addWidget(self._region_row("look"))
        self.edge_value = theme.ElidedLabel("", "")
        self.edge_btn = QtWidgets.QPushButton("Choose")
        self.edge_btn.setToolTip("Tick the body parts of this network that lie on the edge of the pupil.\n"
                                 "An ellipse through them gives the place and the diameter of the pupil.")
        self.edge_menu = TickMenu(self.edge_btn)
        self.edge_menu.ticked.connect(lambda names: self._tracking(pupil_points=names))
        self.edge_btn.setMenu(self.edge_menu)
        self.edge_field = self._value_row("Pupil", self.edge_value, self.edge_btn)
        g.body.addWidget(self.edge_field)
        self.pad_field = self._region_row("pad")
        g.body.addWidget(self.pad_field)
        self.looks = QtWidgets.QComboBox()
        for key, words in LOOKS.items():
            self.looks.addItem(words, key)
        self.looks.setToolTip("During two-photon imaging the light of the laser comes out of the pupil. An infrared lamp beside the camera makes it dark:\n"
                              "then the contrast is lower, 5 is a good start.")
        self.looks.activated.connect(lambda _i: self._tracking(pupil={"looks": self.looks.currentData()}))
        self.numbers: dict[str, QtWidgets.QAbstractSpinBox] = {}
        binning = self._number("binning", 1, 16, 0, "", "So many pixels in each direction become one for the tracking. The images are saved at full size.\n"
                                                      "More: faster, and the body parts look smaller to the network. It has to be as in the training.")
        rate = self._number("max_rate_hz", 0, 1000, 0, " per s", "How many images per second are followed at most. Lower helps if a large network can hardly "
                            "follow the camera. The others have no values")
        theme.word_at_lowest(rate, "No limit")
        cores = self._number("cores", 0, 128, 0, "", "How many cores of the processor the network may use. All spare: all but two. A recording always goes first")
        theme.word_at_lowest(cores, "All spare")
        sure = self._number("min_likelihood", 0, 1, 2, "", "Points that are less likely are not drawn, and not used for the pupil.\n"
                                                           "They are saved all the same, with their likelihood.")
        sure.setSingleStep(0.05)
        small, large = (self._number(key, 4, 2000, 0, " px", tip) for key, tip in (
            ("min_diameter", "Set it above the size of the reflections of lamps in the eye"), ("max_diameter", "What is wider is not taken for the pupil, for example the shadow of the eyelid")))
        contrast = self._number("min_contrast", 1, 255, 0, "", "Difference in brightness between the pupil and what is around it, in grey levels")
        self.cores_field, self.sure_field = theme.form_field("Cores", cores), theme.form_field("Likelihood", sure)
        g.body.addLayout(theme.side_by_side(theme.form_field("Binning", binning), theme.form_field("Highest rate", rate), self.cores_field, self.sure_field))
        self.pupil_row = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(self.pupil_row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.form_field("The pupil is", self.looks))
        lay.addLayout(theme.side_by_side(*(theme.form_field(words, box) for words, box in (
            ("Smallest pupil", small), ("Largest pupil", large), ("Contrast", contrast)))))
        g.body.addWidget(self.pupil_row)
        g.body.addWidget(self._build_arena())
        self.sees = theme.ElidedLabel("")
        g.body.addWidget(self.sees)

    def _build_arena(self) -> QtWidgets.QWidget:
        """What the method for an animal seen from above has to know."""
        self.animal = QtWidgets.QComboBox()
        self.animal.setToolTip("Whether the animal is darker or brighter than the floor")
        for key, words in ANIMALS.items():
            self.animal.addItem(words, key)
        self.animal.activated.connect(lambda _i: self._tracking(arena={"looks": self.animal.currentData()}))
        wide = self._number("width_cm", 1, 1000, 1, " cm", "Measure on the floor what the region for the tracking spans from left to right, or the whole image if\n"
                            "there is none. All centimetres come from it. The camera should look straight down.", of="arena")
        long = self._number("length_cm", 0.5, 100, 1, " cm", "Of the body, without the tail. What is much smaller or larger is not taken for the animal", of="arena")
        contrast = self._number("min_contrast", 1, 255, 0, "", "Difference in brightness between the animal and the floor, in grey levels", of="arena")
        self.arena_row = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(self.arena_row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.form_field("The animal is", self.animal))
        lay.addLayout(theme.side_by_side(*(theme.form_field(words, box) for words, box in (
            ("Width of the region", wide), ("Length of the animal", long), ("Contrast", contrast)))))
        return self.arena_row

    def _number(self, key, lo, hi, decimals, suffix, tip, of=""):
        """of: the part of cfg["tracking"] that it is in, if it is not that of the pupil."""
        of = of or ("pupil" if key in self.cfg["tracking"]["pupil"] else "")
        box = QtWidgets.QDoubleSpinBox() if decimals else QtWidgets.QSpinBox()
        box.setRange(lo, hi)
        if decimals:
            box.setDecimals(decimals)
        box.setSuffix(suffix)
        box.setToolTip(tip)
        box.setKeyboardTracking(False)
        box.setValue((float if decimals else round)((self.cfg["tracking"][of] if of else self.cfg["tracking"])[key]))
        box.valueChanged.connect(lambda v: self._tracking(**({of: {key: v}} if of else {key: v})))
        self.numbers[f"arena.{key}" if of == "arena" else key] = box
        return box

    def _build_image(self):
        g = theme.Panel("Behaviour camera")
        self.image = ImagePanel("Image", (640, 480), vertical_lut=True, kind="bytes")
        self.image.detachable = False  # the whole panel is
        self.image.roi_drawn.connect(self._region_drawn)
        self.image.set_channel(CHANNEL, theme.channel_color(self.cfg, CHANNEL))
        self.image.color_chosen.connect(self._color_chosen)
        g.body.addWidget(self.image)
        self.boxes = {}
        for key, (words, _none) in REGIONS.items():
            box, name = QtWidgets.QGraphicsRectItem(), pg.TextItem(words, color=theme.current().text, anchor=(0, 1))
            box.setPen(pg.mkPen(theme.current().text2 if key == "save" else theme.current().accent, width=1.5, style=QtCore.Qt.PenStyle.DashLine))
            for item in (box, name):
                item.hide()
                self.image.vb.addItem(item, ignoreBounds=True)
            self.boxes[key] = box, name
        self.marks = Marks(self.image.vb, int(self.cfg["display"]["marker_px"]))
        self.pupil, self.points = self.marks.pupil, self.marks.points
        return g

    def _build_traces(self):
        g = theme.Panel("Body parts")
        self.seconds = QtWidgets.QDoubleSpinBox()
        self.seconds.setRange(1, 120)
        self.seconds.setDecimals(0)
        self.seconds.setSuffix(" s")
        self.seconds.setValue(float(self.cfg["display"]["seconds"]))
        self.seconds.valueChanged.connect(lambda v: self.cfg["display"].update(seconds=v))
        self.seconds.setToolTip("Time that the plots show")
        self.parts_table = PartsTable()
        self.parts_table.ticked.connect(self._part_ticked)
        side = self.parts_side = QtWidgets.QWidget()
        if not self.split:
            side.setFixedWidth(330)
        column = QtWidgets.QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(SIZE["gap"])
        self.add_btn = theme.icon_button("plus", "Add body parts: click them in a still image", self._click_parts)
        column.addLayout(theme.side_by_side((theme.label("Add body parts in a still image"), 1), (self.add_btn, 0)))
        column.addWidget(self.parts_table, 1)
        self.marker = QtWidgets.QSpinBox()
        self.marker.setRange(3, 60)
        self.marker.setSuffix(" px")
        self.marker.setValue(int(self.cfg["display"]["marker_px"]))
        self.marker.setToolTip("How large the marks of the body parts are, here and in the still images")
        self.marker.valueChanged.connect(self._marker_changed)
        column.addWidget(theme.label("Pixels of the camera image. The plots show how\nfar a body part is from its middle place."))
        self.stim_switch = PulseSwitch(self.cfg, self)
        self.stim_btn = self.stim_switch.button() if self.engine.pulses.names else theme.icon_button(
            StimSwitch.ICON, "Stimulation in line with the plots. Enter first at which digital input this computer gets a copy of its pulses", self._enter_input)
        column.addLayout(theme.side_by_side(theme.form_field("Size of the markers", self.marker), theme.form_field("Plots show the last", self.seconds), (self.stim_btn, 0)))
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        if not self.split:
            row.addWidget(side)
        self.graphs = pg.GraphicsLayoutWidget()
        self.graphs.ci.layout.setSpacing(2)
        self.graphs.ci.layout.setContentsMargins(0, 0, 0, 0)  # in line with the strip below
        below = QtWidgets.QVBoxLayout()
        below.setSpacing(2)
        below.addWidget(self.graphs, 1)
        row.addLayout(below, 1)
        g.body.addLayout(row, 1)
        self.stim_strip: StimStrip | None = None
        self.plots: list[tuple] = []  # (what is in it, plot, its lines)
        self._make_plots([], [])
        below.addWidget(self.stim_strip)
        return g

    def _make_plots(self, parts: list, others: list):
        """The diameter of the pupil or the speed of the animal if it is measured, and x and y of each body part. The points on the edge of the pupil are there only if they are
        ticked: the pupil says it all."""
        self._parts, self._others = list(parts), list(others)
        ticks, edge = self.cfg["display"]["parts"], self.engine.tracker.get("pupil_points", ())
        self.parts_table.set_parts(parts, [ticks.get(name, name not in edge) for name in parts])
        self.graphs.clear()
        self.plots = []
        rows = [*((k, VALUES[name]) for k, name in enumerate(others) if name in VALUES), ("x", "To the right (px)"), ("y", "Down (px)")]
        names = max([48, *(min(100, self.fontMetrics().horizontalAdvance(name) + 10) for name in self.engine.pulses.names)])  # those of the strip below
        self._rows = rows
        for n, (what, title) in enumerate(rows):
            name_beside(self.graphs, 2 * n, title)
            p = self.graphs.addPlot(row=2 * n + 1, col=0, axisItems={"left": LowAxis("left")})
            p.setMouseEnabled(x=False, y=False)
            p.setMenuEnabled(False)
            p.hideButtons()
            p.getAxis("left").setWidth(names)
            p.getAxis("left").setStyle(maxTickLevel=0)
            if n < len(rows) - 1:
                p.hideAxis("bottom")
            else:
                p.setLabel("bottom", "Time (s)")
            self.plots.append((what, p, [theme.add_trace(p, plot_pen(k)) for k in (range(len(parts)) if what in ("x", "y") else [self._pupil_at()])]))
        if self.stim_strip is None:
            self.stim_strip = StimStrip(p, self.stim_switch, always=True)
        else:
            self.stim_strip.put_below(p)
        self._hide_and_show()

    def _pupil_at(self) -> int:
        """Which of the body parts is the pupil: its values have the same colour."""
        return self._parts.index(PUPIL) if PUPIL in self._parts else 0

    def _marker_changed(self, px: int):
        self.cfg["display"]["marker_px"] = px  # kept with the other settings
        self.points.setSize(px)
        if self.points_window is not None:
            self.points_window.show_marks()

    def _part_ticked(self, name: str, on: bool):
        self.cfg["display"]["parts"][name] = on  # kept with the other settings
        self._hide_and_show()

    def _hide_and_show(self):
        for what, _plot, lines in self.plots:
            for line, on in zip(lines, self.parts_table.shown() if what in ("x", "y") else [True]):
                line.setVisible(on)
        self._count = -1  # draw the points again

    def _build_footer(self):
        self.f_camera, self.f_rate, self.f_queue, self.f_dropped, self.f_size, self.f_disk = (theme.label("–", "numbers") for _ in range(6))
        self.f_size.setToolTip("From the newest recording")
        return self._numbers_bar({"Camera": self.f_camera, "Images": self.f_rate, "Write queue": self.f_queue, "Lost": self.f_dropped,
                                  "Files": self.f_size, "Disk free": self.f_disk})[0]

    # ------------------------------------------------------------------ what the user does
    def _params(self):
        """Every input writes its setting at once."""

    def _try(self, do, *args, **kw) -> bool:
        """An input that cannot be used is a short note, and everything stays as it was."""
        try:
            do(*args, **kw)
            return True
        except (ValueError, RuntimeError) as error:
            self._flash(str(error))
        except Exception as error:
            self._problem(error)
        return False

    def _format_chosen(self, _i):
        name, *quality = self.format.currentData().split()
        self._saving(format=name, **({"quality": int(quality[0])} if quality else {}))

    def _saving(self, **settings):
        self._try(self.engine.set_saving, **settings)
        self._show_saving()

    def _ending_changed(self):
        if (word := self.word_edit.text().strip()) != self.cfg["save"]["ending"]:
            self._word = None  # shown again as it counts, also if it was refused
            self._saving(ending=word)

    def _enter_input(self):
        """Where the copy of the stimulation comes in."""
        if self.split:
            self.host.show_page("Devices")
            self.host.added_pages["Devices"].page.open_entry("cameras")
        else:
            self.show_page("Settings")
        self.settings.show_field(("stimulation", "inputs", 0, "line"))

    def _show_saving(self):
        images, e = self.cfg["save"]["images"], self.engine
        nothing = e.ready and e.tracking_status != "loading" and not e.gives_values
        self.format.setCurrentIndex(self.format.findData(format_of(self.cfg["save"])))
        self.what.setCurrentIndex(self.what.findData(images))
        self.every_field.setVisible(images == "some")
        self.format_field.setVisible(images == "all" or nothing)
        self.few_note.setVisible(images != "all")
        if (word := str(self.cfg["save"]["ending"])) != self._word:  # this comes with every image: what is being typed stays
            self._word = word
            self.word_edit.setText(word)
        self.finished.view = set_name(self.cfg)
        if nothing:
            self.few_note.setText("Nothing is followed now, so all images are saved.")
        elif images == "none":
            self.few_note.setText("No images are saved: body parts cannot be followed again.")
        else:
            self.few_note.setText("Of the others only the values are saved: body parts cannot be followed in them again.")

    def _tracking(self, **settings):
        self._try(self.engine.set_tracking, **settings)
        self._show_method()

    def _show_method(self):
        """The inputs of the method that is chosen, with the settings that are in use."""
        t = self.cfg["tracking"]
        network = t["method"] == "network"
        self.follow.setChecked(bool(t["on"]))
        if self.split:
            self.follow_here.setChecked(bool(t["on"]))
        self.method.setCurrentIndex(self.method.findData(t["method"]))
        self._show_network(str(t["model"]))
        self.looks.setCurrentIndex(self.looks.findData(t["pupil"]["looks"]))
        for w in (self.model_field, self.edge_field, self.cores_field):
            w.setVisible(network)
        self.sure_field.setVisible(network or bool(t["clicked"]))
        for w in (self.pad_field, self.pupil_row):
            w.setVisible(t["method"] == "pupil")
        self.arena_row.setVisible(t["method"] == "arena")
        self.animal.setCurrentIndex(self.animal.findData(t["arena"]["looks"]))
        for name, box in self.numbers.items():
            key = name.removeprefix("arena.")
            of = "arena" if key != name else "pupil" if key in t["pupil"] else ""
            box.blockSignals(True)
            v = (t[of] if of else t)[key]
            box.setValue(float(v) if isinstance(box, QtWidgets.QDoubleSpinBox) else round(v))
            box.blockSignals(False)
        self._show_edge()
        self._show_size()

    def _click_parts(self):
        """Beside this window, which goes on."""
        if self.points_window is None:
            self.points_window = PointsWindow(self.engine, self.image, self)
        self.points_window.open_new()

    def _least(self) -> np.ndarray:
        """Of each body part the likelihood from which on it is shown. The method without a network says itself what it has not found."""
        least = float(self.cfg["tracking"]["min_likelihood"])
        clicked = self.engine.tracker.get("clicked", ())
        return np.array([least if self.cfg["tracking"]["method"] == "network" or p in clicked else 0.0 for p in self._parts])

    def _show_edge(self):
        """Which body parts of the network give the pupil."""
        t, tracker = self.cfg["tracking"], self.engine.tracker
        names = [name for name in tracker.get("parts", ()) if name != PUPIL] if t["method"] == "network" else []
        used = [name for name in tracker.get("pupil_points", ()) if name in names]
        self.edge_menu.set_names(names, used if t["pupil_points"] is None else t["pupil_points"])
        self.edge_btn.setEnabled(len(names) > 2 and self.engine.state != "recording")
        self.edge_value.setText(f"Ellipse through {len(used)} points" if used else "Not measured", ", ".join(used))

    def _show_size(self):
        """How large the image is that the tracking sees: for a network it has to be about as in its training."""
        camera, t = self.engine.camera, self.cfg["tracking"]
        if not camera:
            return
        n = int(t["binning"])
        _, _, w, h = part_of(t["region"], camera["width"], camera["height"], n)
        words = f"The tracking sees {w // n} x {h // n} pixels"
        trained = self.engine.tracker.get("trained_on") if t["method"] == "network" and self.engine.tracking_status == "ready" else None
        if t["method"] == "arena":
            words += f", {w / n / float(t['arena']['width_cm']):.1f} for a centimetre"
        self.sees.setText(f"{words}, trained on {trained[0]} x {trained[1]}" if trained else words,
                          "For a network, the body parts have to be about as large as in the images of its training." if t["method"] == "network" else "")

    def _show_network(self, path: str):
        """One's own networks have the names of their files, and stay in the list while the window is open."""
        if self.model.findData(path) < 0:
            self.model.addItem(Path(path).name, path)
        self.model.setCurrentIndex(self.model.findData(path))
        self.model.help = "" if path in NETWORKS else path
        self.model._tip()

    def _use_network(self, path: str):
        if path != str(self.cfg["tracking"]["model"]):
            self._tracking(model=path, pupil_points=None)  # its body parts have other names

    def _choose_model(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Network", str(self.cfg["tracking"]["model"]) or str(FOLDER), "Networks for pyRIS (*.onnx)")
        if path:
            self._use_network(path)

    def _exposure_changed(self, ms):
        self.cfg["exposure_ms"] = ms  # 0: at the next start, as it is in the camera then
        if ms:
            self.engine.set_exposure(ms)

    def _listen(self):
        if not self.engine.ready:
            self._auto = True
            self.engine.connect()
            return
        try:
            self.engine.listen()
        except Exception as error:
            self._problem(error)

    # ------------------------------------------------------------------ regions
    def _region(self, key):
        t = self.cfg["tracking"]
        return self.cfg["save"]["region"] if key == "save" else t["region"] if key == "look" else t["pupil"]["pad"]

    def _draw_region(self, key):
        again = self._drawing == key
        self._stop_drawing()
        if not again:
            self._drawing = key
            self.regions[key][1].setText("Cancel")
            if self.split:  # the image is on the other view
                self.record_page.show_view("Viewer")
            self.image.start_drawing("rect")
            self._flash("Drag a rectangle on the image.")

    def _stop_drawing(self):
        if self._drawing:
            self.regions[self._drawing][1].setText("Draw")
        self._drawing = ""
        self.image.stop_drawing()

    def _region_drawn(self, _shape, x0, y0, x1, y1):
        key = self._drawing
        self._stop_drawing()
        if self.split:
            self.record_page.show_view("Settings")
        if not key or not self._size:
            return
        w, h = self._size
        x0, x1, y0, y1 = max(0, min(x0, x1)), min(w, max(x0, x1)), max(0, min(y0, y1)), min(h, max(y0, y1))
        self._set_region(key, [x0, y0, x1 - x0, y1 - y0])

    def _set_region(self, key, region):
        if key == "save":
            self._try(self.engine.set_saving, region=region)
        else:
            self._try(self.engine.set_tracking, **({"region": region} if key == "look" else {"pupil": {"pad": region}}))
        self._show_regions()
        self._show_size()

    def _show_regions(self):
        pupil = self.cfg["tracking"]["method"] == "pupil"
        for key, (value, _draw, clear) in self.regions.items():
            region = self._region(key)
            value.setText("{2} x {3} px at {0}, {1}".format(*region) if region else REGIONS[key][1])
            clear.setVisible(region is not None)
            for item in self.boxes[key]:
                item.setVisible(region is not None and (key != "pad" or pupil))
            if region:
                self.boxes[key][0].setRect(*region)
                self.boxes[key][1].setPos(region[0], region[1])

    # ------------------------------------------------------------------ display
    def _tick(self):
        e, now = self.engine, time.monotonic()
        state = e.state
        self.finished.look()
        if self._auto and not e.starting:
            self._auto = False
            if e.ready:
                self._listen()
        busy, recording = state in ("live", "recording"), state == "recording"
        self.listen_btn.setEnabled(state == "idle")
        self.listen_btn.setText("Listen" if e.ready or e.starting else "Connect")
        self.stop_btn.setEnabled(busy)
        current = e.current() if recording else None
        by_hand = bool(current and current["by_hand"])
        self.hand_btn.setText("End recording by hand" if by_hand else "Record by hand")
        theme.show_icon(self.hand_btn, "stop" if by_hand else "record")
        self.hand_btn.setEnabled(e.ready and (by_hand or not recording))
        for w in (self.folder_edit, self.folder_edit.browse, self.word_edit):
            w.setEnabled(not recording)
        if self._new_log_entries():
            self.log.refresh()
        self._show_list()
        words = {"starting": ("busy", "Connecting"), "live": ("idle", "Listening, not saving"),
                 "recording": ("active", "Recording by hand" if by_hand else "Recording")}
        self._show_state(*words.get(state, ("idle", "Not listening") if e.ready else ("error", "Camera or start signal not connected")))
        last = e.recordings[-1] if e.recordings else None
        if current:
            number, name, saved = current["stack_id"], current["name"], f"{current['images']:,} images"
            if current["saved"] != "all":
                saved += f", {current['instead']:,} without values in time" if current["instead"] else ", as values"
        elif last:
            number, name, saved = last["stack_id"], f"Last: {last['base']}", f"{last['images']:,} images"
        else:
            number, name, saved = None, "", ""
        self.rec_name.set(name, () if number is None else (number,))
        self.counter.setText(saved)
        self._show_clock(current["seconds"] if current else 0)
        if now - self._drawn > self.DRAWN_S:
            self._drawn = now
            self._draw(busy, recording)
        if now - self._disk_t > 2:
            self._disk_t = now
            self._show_slow()
        if self.tile is not None:
            self.tile.show_state(self.called, *self.said, saved if recording else "")
            self.told()

    def _draw(self, busy: bool, recording: bool):
        e = self.engine
        self.trigger_state.set(*(("error", f"{START_IN}: not known, {e.signal_lost}") if busy and e.signal_lost else ("active", f"{START_IN}: high") if e.now["high"] else ("idle", f"{START_IN}: low")) if busy
                               else ("idle", f"{START_IN}: not watched"))
        self.tracking_state.set(*e.tracking_state())
        self.room_state.setVisible(e.room.level > 0)
        self.room_state.set("warning", f"The recording goes first. {e.room.step.words}")
        self.exposure_state.set(*e.exposure_state())
        self.exposure_state.setVisible(e.exposures is not None)
        self.clock_state.set(*(clock := e.clock_state()))
        self.clock_state.setVisible(bool(clock[1]))
        self.stim_state.set(*e.stimulation_state())
        self.stim_state.setVisible(bool(e.pulses.names))
        if recording and self._drawing:
            self._stop_drawing()
        for key, (_value, draw, clear) in self.regions.items():
            draw.setEnabled(self._size is not None and not recording)
            clear.setEnabled(not recording)
        for w in (self.format, self.what, self.every, self.method, self.looks, self.animal, self.model_field, *(box for key, box in self.numbers.items() if key not in FREE)):
            w.setEnabled(not recording)
        if labformats.fixed(self.cfg, "save", "format"):
            self.format.setEnabled(False)
        if e.tracker and (e.tracker["parts"], e.tracker["others"]) != (self._parts, self._others):
            self._make_plots(e.tracker["parts"], e.tracker["others"])
        self._show_edge()
        self._show_saving()
        self._show_training(recording)
        here, beside = seen(self.record_page), self.tile is not None and seen(self.tile)
        if not here and not beside:
            return
        step, now = e.room.step, time.monotonic()
        if not step.view_hz or now - self._imaged < 0.8 / step.view_hz:  # 0.8: this comes at a little more than DRAWN_S
            return
        self._imaged = now
        frame = e.latest()
        if frame is not None and (new := (frame.count, frame.points is None, here, beside)) != self._count:
            self._count = new
            marks = self._marks_of(frame)
            if here:
                self._show_image(frame, step.pixels, marks)
            if beside:
                self.tile.show_image(frame, step.pixels, self._parts, *marks, self.cfg["display"]["marker_px"])
        if here and now - self._traced > self.TRACES_S:
            self._traced = now
            followed = frame is not None and frame.points is not None and len(frame.points) == len(self._parts)
            self.parts_table.set_values(frame.points if followed else None)
            self._draw_traces(*e.values(self.seconds.value()))
            self.stim_strip.set_rows(e.stimulation(self.seconds.value()))

    def _show_training(self, recording: bool):
        training = self.engine.training
        if training.fetched is not None and not recording:
            self._try(self.engine.use_network)
            training.fetched = None  # also if it cannot be used
            self._show_method()
            self._show_regions()
        self.training.setVisible(training.state()[0] != "idle")
        self.training.refresh()

    def _color_chosen(self, _channel, color):
        """Kept with the other settings, as in the windows of the imaging."""
        self.cfg["display"].setdefault("channel_colors", {})[CHANNEL] = color
        for panel in (self.image, *([self.points_window.image] if self.points_window else []), *([self.tile.image] if self.tile else [])):
            panel.set_color(color)

    def _marks_of(self, frame) -> tuple:
        """(places of the body parts that are shown, outline of the pupil) in this image, for Marks."""
        places, outline = np.zeros((0, 3)), None
        if frame.points is not None and len(frame.points) == len(self._parts):
            shown = np.array(self.parts_table.shown(), dtype=bool)
            places = np.where((shown & (frame.points[:, 2] >= self._least()))[:, None], frame.points, np.nan)
            if SHAPE[0] in self._others and shown[self._pupil_at()] and np.isfinite(frame.others[0]):
                outline = *frame.points[self._pupil_at()][:2], *frame.others[1:len(SHAPE)]
        return places, outline

    def _show_image(self, frame, every: int, marks: tuple):
        """every: only one of so many pixels, in x and in y. marks: of _marks_of."""
        h, w = frame.image.shape
        if (w, h) != self._size:
            self._size = w, h
            self.image.set_sensor_size(w, h)
            self.image.info.setText(f"{w} x {h} pixels")
            self._show_size()
        self.image.show_frame(frame.image[::every, ::every], (0, 0, w, h), every)
        self.marks.show(self._parts, *marks)

    def _draw_traces(self, t, points, others):
        if len(t) and points.shape[1] != len(self._parts):
            return  # of another network, a moment ago
        least = self._least()
        for what, plot, lines in self.plots:
            y = points[:, :, "xy".index(what)] if what in ("x", "y") else others[:, what:what + 1]
            if what in ("x", "y") and len(t):
                y = np.where(points[:, :, 2] >= least, y, np.nan)
                there = np.isfinite(y).any(0)
                y[:, there] -= np.nanmedian(y[:, there], axis=0)
            for k, line in enumerate(lines):
                line.setData(t, y[:, k] if len(t) else ())
            plot.setXRange(-self.seconds.value(), 0, padding=0)
            shown = y[:, [k for k, line in enumerate(lines) if line.isVisible()]] if len(t) else np.zeros(0)
            if np.isfinite(shown).any():
                low, top = float(np.nanmin(shown)), float(np.nanmax(shown))
                room = max(0.05 * (top - low), 0.5)
                plot.setYRange(low - room, top + room, padding=0)

    def _show_slow(self):
        e = self.engine
        self.stack_id_state.set(*e.stack_id_state())
        self.f_camera.setText(e.camera.get("camera", "–"))
        self.f_rate.setText(f"{e.now['fps']:.1f} per s" if e.listening else "–")
        self.f_queue.setText(str(e.now["waiting"]))
        self.f_dropped.setText(str(e.now["lost"]))
        newest = e.current() or (e.recordings[-1] if e.recordings else None)
        if newest and newest["seconds"] > 1 and newest["bytes"]:
            self.f_size.setText(f"{newest['bytes'] / newest['seconds'] * 3.6e-6:,.1f} GB per hour")
        if e.camera and not self.exposure.hasFocus():
            self.exposure.blockSignals(True)
            self.exposure.setValue(float(self.cfg["exposure_ms"]))
            self.exposure.setEnabled(e.camera["exposure_range"] is not None)
            self.exposure.blockSignals(False)
        self._show_size()
        self._show_room(bool(self.cfg["save_folder"]))
        self._show_profile()

