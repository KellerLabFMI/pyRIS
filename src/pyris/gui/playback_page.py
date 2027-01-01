"""The page Data viewer (Playback in the code): play a finished recording and plot the mean activity of drawn regions, in line with everything else that was recorded: electrophysiology,
auxiliary recorder, fibers, behaviour camera, digital inputs, events and stimulation. A recording without images is shown with these alone.

All reading is done by engine.player (engine/playback.py) and by engine/recorded.py in background threads; this page asks
for frames and traces on a timer. While a recording runs, playback waits.
"""

from __future__ import annotations

import datetime
import time
from dataclasses import replace
from functools import cached_property, partial
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from ..engine.config import resolve_path
from ..engine.files import record_folder, recording_folders, stack_id_of
from ..engine import coregister, frap, orientation, viewing
from ..engine.aligned import OF
from ..engine.formats import KINDS as KINDS_OF_OTHERS, NAMES, OF_FOLDERS
from ..engine.formats import SCANS, kind_of
from ..engine.listing import MOST, Listing
from ..engine.playback import MEDIAN_FRAMES, Region, divide_by_median, find_recordings
from ..engine.twophoton import fret, stackcheck
from ..engine.twophoton.deconvolve import depths_in
from ..engine.twophoton.rois import moved
from ..engine.twophoton.settings import channel_words
from ..engine.twophoton.zlayout import keep_um, layout_of, um_for
from labstyle import SIZE, icon, plot_pen

from . import theme
from .behaviour.film import CameraImages
from .borders import SIDE, UP, Borders
from .deconvolve import Deconvolve, Question
from .aligned_copy import AlignedCopy
from .detach import join, mark, seen
from .downsample import KEEP_PERCENT
from .ephys_traces import DEVICES, EphysTraces
from .files_panel import FilesPanel
from .image_panel import MANY, ImagePanel, RoiThumbnail, view_flip
from .miniscope.corrected import CorrectedCopy
from .recording_list import Lister, RecordingsPanel
from .reset_view import ResetView
from .responses import Responses
from .regions import SHAPES, RoiHands, delete_buttons, dragged, next_name, reshaped, shape_buttons
from .spikes import KIND as SPIKES
from .spikes import Spikes
from .stim_trace import EventSwitch, StimStrip, StimSwitch

SPEEDS = (0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 50, 100)
EEG_TIP = "Spectrum, power over time, map of the electrodes, and the power of a band as a signal of its own"
BRAIN_TIP = "The brain as a solid surface with the map of the fMRI, the voltages of the EEG or its sources. Areas can be chosen with the mouse"
KINDS = {"mean": "mean", "dff": "ΔF/F", "spikes": "estimated spikes"}  # the plots of every channel, and their words. The last one is made when it is wanted
OTHERS = " ".join((*(f"*{ending}" for ending in KINDS_OF_OTHERS), *NAMES, *OF_FOLDERS))
FILTER = f"Recordings (*.wid *.h5 *.bin *.oebin *.dat *.lvd *.avi *.eye *.eyeR {OTHERS});;Of other programs: Zeiss, Nikon, Leica, Olympus, Femtonics, Imaris, Inscopix, Scanbox, Doric, OME-Zarr, DICOM, TIFF, NWB, lifetimes, electrodes, patch clamp, fMRI, fNIRS, EEG, videos ({OTHERS});;All files of a recording (*)"
FEW = 10  # images: of so few nothing is a time series
DEPTHS_PER_S = 5  # Play goes through the averaged depths so quickly, at speed 1
BELOW = 100  # row under the plots of all channels
HOLOGRAM_TIP = "Look at this z series in 3D, all channels together: turn it, cut it open, look through it"
SCALE_TIP = "Estimates it from this z series, or finds it from images with a known move of the stage. Also says what to record"
STACK_TIP = "Show this z series in 3D, and find its dendrites and spines"


AS_DEPTHS, AS_TIMES = "Show as z series", "Show as time series"
AS_DEPTHS_TIP = "This file names no frame rate. If its images are depths and not times, they can be deconvolved and seen in 3D"
ALIGN_TIP = "Cameras see the brain from different places. Put their images over each other, so that an ROI lies at the same place of the brain in every channel"
PLACE_TIP = "Lay a template of ROIs over the brain: by a network that your lab has trained in a quest, or by hand"
CELLS, CELLS_TIP = "Auto ROIs (experimental)", "Let a network look for the cells of this time series and make ROIs of them"
FRET_TIP = "Ratio of the acceptor and the donor of this recording: image and traces of the ROIs, with what was measured for its gains and wavelength"
FRAP_TIP = "How the light comes back after the bleach: half-time and mobile fraction of the ROIs, or the FRET efficiency from a bleached acceptor"
LIFETIMES_TIP = "Fluorescence lifetimes of these images and of the ROIs: colours, decays with a fit, phasors, and values over time or depth"
PICTURE_TIP = "The whole recording in one image in which cells stand out: mean, maximum and activity together, or the frames as they were recorded. Display only."


def _switch(off: str, on: str) -> QtWidgets.QPushButton:
    """A button that says what a click does now."""
    b = QtWidgets.QPushButton(off)
    b.setCheckable(True)
    b.toggled.connect(lambda checked: b.setText(on if checked else off))
    return b


def _was_found(region) -> bool:
    """By the search for cells (C1, C2, ...), not drawn."""
    return region.name.startswith("C") and region.name[1:].isdigit()


def _is_series(rec, layout) -> bool:
    """A two-photon recording that is no z series, or that of another microscope."""
    return layout is None and bool(rec.movies) and (rec.movies[0].format == ".bin" or rec.other is not None and rec.n > FEW)


class PlaybackPage(QtWidgets.QWidget):
    RESPONSES = len(KINDS)  # column of their plots, right of the traces
    COLUMNS = ("name", "folder", "saved", "channels")  # of the list
    WHICH, WHICH_IN = "Newest first. Only the stack ID that you click is loaded", "In the chosen folder, newest first"
    NO_FOLDER = "the folders of this setup"  # what is listed while no folder is chosen
    LOOKING = "Looking on other computers"
    problem = QtCore.Signal(str)
    color_chosen = QtCore.Signal(str, str)  # channel, colour
    opened = QtCore.Signal()  # a recording is shown; there may be new images and plots

    def __init__(self, engine, guests=(), parent=None):
        """guests: windows whose programs record on this computer too (the page ephys)."""
        super().__init__(parent)
        self.engine = engine
        viewing.take(engine.cfg)
        self.player = engine.player
        self.folder, self.below_too = "", True  # chosen by the user in place of those of the setup, until the program ends; also what is below it
        usual = self.player.folders
        self.player.folders = lambda: [*([self.folder] if self.folder else ()), *usual()]
        self.listing = Listing(lambda: self.player.busy() or self.player.gentle())
        self.player.beside.append(self.listing)
        self._in_folder, self._told = [], None  # in the chosen folder; what is said about it
        gentle = self.player.gentle
        self.player.gentle = lambda: gentle() or any(g.engine.state == "recording" for g in guests) or self._reads_from_recorder()
        self.player.hold = self._reads_from_recorder
        self._held = False
        self._elsewhere, self._far = Lister(partial(find_recordings, signals=True)), []  # recordings in folders of other computers
        self._far_folders, self._more_there, self._listed, self._others_recorded = [], False, False, False  # those that were known last
        self.regions: list[Region] = []
        self._other_layers: dict[int, list] = {}  # ROIs on the piezo layers that are not on screen
        self._step = 100  # every step-th frame is played and used for the traces
        self._drawing = None  # shape being drawn; stays on until switched off
        self._rec = None  # the recording on screen
        self._entries: list[dict] = []
        self._newest = None
        self._by_itself = False  # the recording on screen was opened without a click: nothing of it is fetched from a linked computer
        self._fold: bool | None = None  # the panel with the traces is open (True) or closed because the user wants it; None: as _with_time says
        self._index = 0
        self._play_from = None  # (time, frame) while playing
        self._flyback = False  # its lines are shown
        self._was_busy = None
        self._was_recording = False
        self._n_files = 0  # finished files of the running recording
        self._drawn_state = None
        self._waits_with = ""  # why nothing can be done just now
        self._plot_t = 0.0
        self._frames, self._loaded = {}, 0  # channel number -> frame, and which one it is: on screen, or behind the image of the whole recording
        self._pictures: dict[int, tuple] = {}  # layer -> (channel number, image of the whole recording, what it is made of), once its cells were looked for
        self._shown = None  # ((folder, base), layer) of the ROIs
        self._frame_text: dict[int, str] = {}  # panel number -> what its image is
        gap = SIZE["gap"]
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns)

        # ---- left: recordings
        left = QtWidgets.QWidget()
        ll = QtWidgets.QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(gap)
        columns.add(left, 400)
        p = RecordingsPanel(self.COLUMNS, self.WHICH, kind="Recent recordings", choose=True)
        body = theme.body_layout(p)
        self.table = p.table
        self.table.itemSelectionChanged.connect(self._row_chosen)
        self.table.cellClicked.connect(self._row_clicked)
        self.which = p.which
        body.insertLayout(0, self._build_folder())
        self.list_row = row = QtWidgets.QHBoxLayout()
        self.refresh_btn = QtWidgets.QPushButton("Refresh list")
        self.refresh_btn.setIcon(icon("arrow-clockwise"))
        self.refresh_btn.setToolTip("Looks for recordings that were saved in the meantime")
        self.refresh_btn.clicked.connect(lambda: self.refresh())
        self.file_btn = QtWidgets.QPushButton("Open file")
        self.file_btn.setIcon(icon("folder-open"))
        self.file_btn.setToolTip("Opens one file from anywhere, also of another microscope, TIFF or NWB. It is only read, never changed")
        self.file_btn.clicked.connect(self._choose_file)
        row.addWidget(self.refresh_btn)
        row.addWidget(self.file_btn)
        row.addStretch(1)
        body.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        self.linked_box = QtWidgets.QCheckBox("Include linked computers")
        self.linked_box.setToolTip("Also lists what Main and Aux computers saved on their own computers with the same stack IDs, and shows it together. "
                                   "Nothing there is changed")
        self.linked_box.setChecked(bool(engine.cfg["display"].get("linked_computers", True)))
        self.linked_box.toggled.connect(self._include_linked)
        row.addWidget(self.linked_box)
        self.far_status = theme.Status(short=True)  # beside the box, so that the list stays where it is
        self._far_words = ("", "", "")
        row.addWidget(self.far_status, 1)
        self.others_btn = theme.icon_button("folder-open", "Folders of the other computers. Shows where Main and Aux save, and lets you enter it", self._others_folders,
                                            own=False)
        row.addWidget(self.others_btn)
        body.addLayout(row)
        ll.addWidget(p, 3)
        self.files = FilesPanel()
        self.files.check_wanted.connect(self._check_file)
        self.files.more_wanted.connect(self._show_together)
        self.check_window = None  # of the NWB file
        ll.addWidget(self.files, 2)

        # ---- right: status, images, transport, traces
        side = columns.add(QtWidgets.QWidget(), share=1)
        right = QtWidgets.QVBoxLayout(side)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(gap)
        self.status = theme.Status()
        self.name = theme.RecordingName()
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(gap)
        row.addWidget(self.name, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.status, 1)
        of_images = self._build_choices()
        choices = QtWidgets.QHBoxLayout()
        choices.setSpacing(gap)
        for w in of_images:
            choices.addWidget(w)
        row.addLayout(choices)
        row.setAlignment(choices, QtCore.Qt.AlignmentFlag.AlignTop)
        right.addLayout(row)
        right.addWidget(self._build_stack())
        right.addWidget(self._build_human())
        self.corrected_copy = CorrectedCopy(self)
        self.player.beside.append(self.corrected_copy)
        right.addWidget(self.corrected_copy)
        self.player.beside.append(SimpleNamespace(shutdown=self._stop_ways))
        self.aligned_copy = AlignedCopy(self)
        self.player.beside.append(self.aligned_copy)
        right.addWidget(self.aligned_copy)
        self._say("idle", "No recording open. Choose one in the list, or use Open file.")
        self.rows = Borders(UP, "rows")
        right.addWidget(self.rows, 1)
        upper = QtWidgets.QWidget()
        right = QtWidgets.QVBoxLayout(upper)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(gap)
        self.upper = self.rows.add(upper, share=3)
        self.images = Borders(SIDE, "images")
        right.addWidget(self.images, 1)
        self.panels: list[ImagePanel] = []
        self.cameras = CameraImages(self)
        self.rois = self._build_rois()
        right.addWidget(self.rois)

        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(gap)
        self.play_btn = QtWidgets.QPushButton("Play")
        self.play_btn.setIcon(icon("play"))
        self.play_btn.setToolTip("Plays the recording from this frame on, at the chosen speed. Click again to stop")
        self.play_btn.clicked.connect(self._toggle_play)
        bar.addWidget(self.play_btn)
        self._depths: list[int] = []  # go_by_depth: the frame in the middle of each depth
        # slider plus number box; the range changes with every recording and both follow playback
        self.slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.slider.setToolTip("Drag to go through the recording")
        self.slider.valueChanged.connect(lambda v: self._go(self._depths[v] if self._depths else self._snap(v), by_hand=True))
        bar.addWidget(self.slider, 1)
        self.frame_label = theme.label("Frame")
        bar.addWidget(self.frame_label)
        self.frame_box = QtWidgets.QSpinBox()
        self.frame_box.setKeyboardTracking(False)
        self.frame_box.setToolTip("Type a number to go there")
        self.frame_box.setMinimumWidth(90)
        self.frame_box.valueChanged.connect(lambda v: self._go(self._depths[v - 1] if self._depths else v - 1, by_hand=True))
        bar.addWidget(self.frame_box)
        self.time_label = theme.label("", "numbers")
        self.time_label.setMinimumWidth(170)
        bar.addWidget(self.time_label)
        self.layer_label = theme.label("Layer")
        self.layer = QtWidgets.QComboBox()
        self.layer.setToolTip("Depth of a volume. Each layer has its own ROIs.")
        self.layer.currentIndexChanged.connect(self._layer_chosen)
        for w in (self.layer_label, self.layer):
            w.hide()
            bar.addWidget(w)
        self.keep_label = theme.label("Downsample to")
        bar.addWidget(self.keep_label)
        self.keep = QtWidgets.QComboBox()
        for pct in KEEP_PERCENT:
            self.keep.addItem("", int(round(100 / pct)))
        self.keep.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.keep.setToolTip("Share of the frame rate used for playback and for the traces. Frames in between are "
                             "skipped, not averaged. The files are not changed.")
        self.keep.currentIndexChanged.connect(self._keep_changed)
        bar.addWidget(self.keep)
        bar.addWidget(theme.label("Speed"))
        self.speed = QtWidgets.QComboBox()
        for s in SPEEDS:
            self.speed.addItem(f"{s:g} x", float(s))
        self.speed.setCurrentIndex(SPEEDS.index(1))
        self.speed.setToolTip("How fast it is played. 1 x: as fast as it was recorded")
        self.speed.currentIndexChanged.connect(self._speed_changed)
        bar.addWidget(self.speed)
        right.addLayout(bar)

        self.below = QtWidgets.QWidget()
        right = QtWidgets.QVBoxLayout(self.below)
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(gap)
        self.rows.add(self.below, share=2)
        self.trace_status = theme.Status()
        self.trace_status.set("idle", "Draw an ROI on the image to plot its activity.")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(gap)
        row.addWidget(self.trace_status, 1)
        kind_label = theme.label("Traces")
        row.addWidget(kind_label)
        self.show_kind = QtWidgets.QComboBox()
        for text, kinds in (("ΔF/F", ("dff",)), ("Mean", ("mean",)), ("Mean and ΔF/F", ("mean", "dff"))):
            self.show_kind.addItem(text, kinds)
        self.show_kind.setToolTip("ΔF/F: the mean of the ROI divided by its own median over the recording "
                                  "(baseline is 1), as in the metafiles")
        self.show_kind.currentIndexChanged.connect(lambda _i: self.kind_chosen())
        row.addWidget(self.show_kind)
        self.stim_switch = StimSwitch(self.engine.cfg, self)
        self.event_switch = EventSwitch(self.engine.cfg, self)
        for switch in (self.stim_switch, self.event_switch):
            row.addWidget(switch.button())
        self.ephys = EphysTraces(self, guests)
        self.ephys.found.connect(self._found)
        self.player.look = self.ephys.of_recording
        self.responses = Responses(self)
        self.spikes = Spikes(self)
        row.addWidget(self.spikes.button)
        row.addWidget(self.responses.button)
        self.of_images = [self.rois, self.frame_label, self.frame_box, self.keep_label, self.keep, *of_images, kind_label, self.show_kind]
        row.addWidget(self.ephys.below_btn)
        row.addWidget(self.ephys.over_btn)
        right.addLayout(row)
        right.addWidget(self.spikes.row)
        right.addWidget(self.responses.row)
        self.plots_box = QtWidgets.QGridLayout()  # one row per channel: mean, ΔF/F
        self.plots_box.setSpacing(4)
        self.plots_box.addWidget(self.ephys.row, BELOW + 2, 0, 1, len(KINDS) + 1)
        self.plots_box.addWidget(self.responses.signals, BELOW + 3, self.RESPONSES)
        lower = QtWidgets.QHBoxLayout()
        lower.setSpacing(gap)
        lower.addLayout(self.plots_box, 1)
        self.thumb = RoiThumbnail()  # one for all channels
        self.thumb.hide()
        lower.addWidget(self.thumb, 0, QtCore.Qt.AlignmentFlag.AlignBottom)
        right.addLayout(lower, 1)
        self._lining = False
        self.stim_strips: dict[str, StimStrip] = {}  # one per kind, below the plots of all channels
        self.event_strips: dict[str, StimStrip] = {}
        self.plots: dict[tuple, pg.PlotWidget] = {}  # (channel number, kind)
        self.reset = ResetView(self._whole_time)  # the plots move together
        self.cursors: list[pg.InfiniteLine] = []
        self.curves: dict = {}

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self._show_plots()
        self._place_traces()
        self._name_keep()
        self.keep.setCurrentIndex(KEEP_PERCENT.index(1))
        self._keep_changed()
        self._set_enabled()

    def _build_folder(self):
        """Above the list: any folder in place of those of the setup."""
        box = QtWidgets.QVBoxLayout()
        box.setSpacing(SIZE["gap"])
        self.folder_edit = theme.PathEdit(self.folder)
        self.folder_edit.setAccessibleName("Folder")
        self.folder_edit.setPlaceholderText(self.NO_FOLDER)
        self.folder_edit.setClearButtonEnabled(True)
        self.folder_edit.editingFinished.connect(lambda: self.choose_folder(self.folder_edit.text()))
        self.folder_edit.findChild(QtGui.QAction).triggered.connect(lambda: self.choose_folder(""))  # its button to clear it
        row = theme.folder_row(self.folder_edit, self._ask_folder)
        row.insertWidget(0, theme.label("Folder"))
        box.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.subfolders = QtWidgets.QCheckBox("With subfolders")
        self.subfolders.setToolTip("Also the recordings in all folders below the chosen one")
        self.subfolders.toggled.connect(self._with_subfolders)
        row.addWidget(self.subfolders)
        self.folder_status = theme.Status(short=True)
        row.addWidget(self.folder_status, 1)
        box.addLayout(row)
        self._show_folder()
        return box

    def _build_choices(self) -> list:
        """What the images show: right of the line above them."""
        self.average = QtWidgets.QSpinBox()
        self.average.setRange(1, 200)
        self.average.setAccessibleName("Average")
        self.average.setToolTip("Shows the mean of so many frames, up to the present one; in a z series only of the same depth. "
                                "The file and the traces keep every frame")
        self.average.setKeyboardTracking(False)
        self.average.valueChanged.connect(self._average_chosen)
        self.show_images = QtWidgets.QComboBox()
        self.show_images.addItem("Counts", False)
        self.show_images.addItem("ΔF/F", True)
        self.show_images.setAccessibleName("Images")
        self.show_images.setToolTip("ΔF/F: every pixel divided by its own median over the recording (baseline is 1), "
                                    f"from {MEDIAN_FRAMES} frames spread over it. The files are not changed.")
        self.show_images.currentIndexChanged.connect(self._images_chosen)
        self.straight_btn = QtWidgets.QPushButton("Undistort")
        self.straight_btn.setCheckable(True)
        self.straight_btn.setChecked(True)
        self.straight_btn.setIcon(theme.own_icon("distortion"))
        self.straight_btn.setToolTip("Takes the measured distortion of the MEMS mirror out of the images on screen. "
                                     "The file and the traces stay as they were scanned")
        self.straight_btn.toggled.connect(lambda _: self._straighten())
        self.straight_btn.hide()
        self._straight = None  # the correction for the image that is shown
        self._lines_said = None  # what stands on lines_box
        self.lines_box = QtWidgets.QCheckBox("Straight lines")
        self.lines_box.setChecked(True)
        self.lines_box.toggled.connect(self._straight_lines)
        self.lines_box.setToolTip("Puts the lines of both scan directions in line, only on screen")
        self.lines_box.hide()
        self.player.show_straight_lines(True)
        return [self.lines_box, self.straight_btn, theme.label("Average"), self.average, theme.label("Images"), self.show_images]

    # ---- without the comb of a phase offset that was not right
    def _straight_lines(self, on: bool) -> None:
        self.player.show_straight_lines(on)
        self._name_lines()

    def _name_lines(self) -> None:
        """What was found stands on the button, and more on hover."""
        there = self._rec is not None and bool(self._rec.movies) and self._rec.movies[0].both_ways
        self.lines_box.setVisible(there)
        found = self.player.line_shift if there else None
        text = "Straight lines"
        if found is None:
            tip = "Not measured yet."
        elif found.px:
            text += f" ({abs(found.px):.1f} px)"
            tip = f"Every second line lies {abs(found.px):.1f} pixels beside its neighbours: the phase offset was not right."
        elif found.clear:
            tip = "The lines fit: nothing is moved."
        else:
            tip = "Nothing is moved: the images show too little, or the shift changed meanwhile."
        self.lines_box.setText(text)
        self.lines_box.setToolTip(f"Puts the lines of both scan directions in line, only on screen. {tip}\nFile and traces stay as recorded.")

    # ---- without the distortion of a MEMS mirror
    def _straighten(self, draw: bool = True) -> None:
        """For the depth that is shown now. The ROIs are kept as in the file, and only shown where their cells are on the corrected image."""
        movies = self._rec.movies if self._rec is not None else []
        there = bool(movies) and movies[0].distortion is not None and movies[0].sensor_region() is not None
        self.straight_btn.setVisible(there)
        new = None
        if there and self.straight_btn.isChecked() and not self._flyback:
            new = movies[0].straight(None if self._layout is None else self._layout.z_um[int(self._layout.places(self._loaded)[1])])
        if new is self._straight:
            return
        self._straight = new
        for k, (panel, m) in enumerate(zip(self.panels, movies)):
            panel.set_aspect(m.aspect if new is None else new.um[0] / new.um[1])
            if draw and k in self._frames:
                self._draw_image(k)
        self._draw_regions()

    def _as_shown(self, region: Region, back: bool = False) -> Region:
        """An ROI of the file where it is on the corrected image. back: one that was drawn on that image, as in the file."""
        if self._straight is None:
            return region
        x, y = self._rec.movies[0].sensor_region()[:2]
        out = self._straight.region(moved(region, x, y), back=not back)
        return region if out is None else replace(moved(out, -x, -y), moved=region.moved)

    def _shown_regions(self) -> list[Region]:
        return [self._as_shown(r) for r in self.regions]

    def _build_stack(self):
        """The line of a z series: what its check has found."""
        self.stack_check = stackcheck.StackCheck(lambda: self.player.busy() or self.player.gentle())
        self.player.beside.append(self.stack_check)
        self._layout, self._job = None, None  # of the z series on screen; the check of the stack that is shown
        self._checked: dict[int, stackcheck.Found] = {}  # its stacks that were looked at
        self._moved = None  # [frame, (lines, pixels)] by which the images are shown beside their place in the file
        self._stack_said = None
        self.stack_window = self.hologram_window = None
        self.stack_row = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.stack_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        self.stack_status = theme.Status()
        self.deconvolve = Deconvolve(self)
        said = QtWidgets.QVBoxLayout()
        said.setSpacing(4)
        said.addWidget(self.stack_status)
        said.addWidget(self.deconvolve.status)
        row.addLayout(said, 1)
        self.corrected = QtWidgets.QCheckBox("Depths in line")
        self.corrected.setToolTip("The images and the ROIs of each depth are moved by what the check has found. Off: as recorded. The file is not changed")
        self.corrected.setChecked(True)
        self.corrected.toggled.connect(self._move_stack)
        self.stack_btn = QtWidgets.QPushButton("Spine3D")
        self.stack_btn.setToolTip(STACK_TIP)
        self.stack_btn.clicked.connect(self._show_stack)
        self.hologram_btn = QtWidgets.QPushButton("Hologram")
        self.hologram_btn.setToolTip(HOLOGRAM_TIP)
        self.hologram_btn.clicked.connect(self._show_hologram)
        self.scale_btn = QtWidgets.QPushButton("Size of a pixel")
        self.scale_btn.setToolTip("This file does not say it. " + SCALE_TIP)
        self.scale_btn.clicked.connect(self._find_scale)
        self.scale_window = None
        beside = QtWidgets.QHBoxLayout()  # in line with each other, and at the top beside a text of several lines
        beside.setSpacing(SIZE["gap"])
        beside.addWidget(self.scale_btn)
        beside.addWidget(self.corrected)
        beside.addWidget(self.deconvolve.average)
        beside.addWidget(self.deconvolve.button)
        beside.addWidget(self.hologram_btn)
        beside.addWidget(self.stack_btn)
        row.addLayout(beside)
        row.setAlignment(beside, QtCore.Qt.AlignmentFlag.AlignTop)
        self.stack_row.hide()
        return self.stack_row

    def _build_human(self):
        """The line of a recording of a person: fMRI, or an EEG."""
        self.together_window = self.eeg_window = self.brain_window = None
        self.human_row = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.human_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        row.addStretch(1)
        self.eeg_btn = QtWidgets.QPushButton("EEG")
        self.eeg_btn.setToolTip(EEG_TIP)
        self.eeg_btn.clicked.connect(self._show_eeg)
        self.human_brain_btn = QtWidgets.QPushButton("Brain in 3D")
        self.human_brain_btn.setToolTip(BRAIN_TIP)
        self.human_brain_btn.clicked.connect(self._show_brain)
        for b in (self.eeg_btn, self.human_brain_btn):
            row.addWidget(b)
        self.human_row.hide()
        return self.human_row

    def _build_rois(self):
        """The row under the images, as on the Acquire page of the two-photon setups."""
        box = mark(QtWidgets.QWidget(), "ROIs")
        box.part_kind = "ROI"  # its first name: user profiles keep its own window under it
        row = QtWidgets.QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        row.addWidget(theme.label("ROI"))
        self.shape_btns = shape_buttons(self._set_drawing)
        self.chosen = None  # number of the selected one
        self.alone, self._was_alone = False, None  # only the trace of the selected one is plotted; which one that was before the last click
        self.delete_btn, self.delete_all_btn = delete_buttons(self._delete_region, self._delete_all)
        self.outlines_btn = _switch("Hide outlines", "Show outlines")
        self.outlines_btn.setToolTip("The images with or without the ROIs on them. Their traces stay")
        self.outlines_btn.clicked.connect(self._hide_outlines)
        self.hands = RoiHands(self, self._shown_regions, lambda: None if self.outlines_btn.isChecked() else self.chosen, self._clicked, lambda i, r: self._change_region(i, self._as_shown(r, back=True)),
                              self._delete_region, self._clicked_twice)
        for w in (*self.shape_btns.values(), self.delete_btn, self.delete_all_btn, self.outlines_btn):
            row.addWidget(w)
        self.depths_btn = QtWidgets.QPushButton(AS_DEPTHS)
        self.depths_btn.setToolTip(AS_DEPTHS_TIP)
        self.depths_btn.clicked.connect(self._depths_or_times)
        self.depths_btn.hide()
        self.depths_box = None  # its question
        row.addWidget(self.depths_btn)
        self.cells_window, self._cells_later = None, False
        self.cells_btn = QtWidgets.QPushButton(CELLS)
        self.cells_btn.setToolTip(CELLS_TIP)
        self.cells_btn.clicked.connect(self._show_cells)
        self.cells_btn.hide()
        row.addWidget(self.cells_btn)
        self.fret_btn, self.frap_btn, self.lifetimes_btn = (QtWidgets.QPushButton(words) for words in ("FRET", "FRAP", "Lifetimes"))
        self.fret_btn.setToolTip(FRET_TIP)
        self.frap_btn.setToolTip(FRAP_TIP)
        self.fret_btn.clicked.connect(self._show_fret)
        self.frap_btn.clicked.connect(self._show_frap)
        self.lifetimes_btn.setToolTip(LIFETIMES_TIP)
        self.lifetimes_btn.clicked.connect(self._show_lifetimes)
        self.fret_window = self.frap_window = self.lifetimes_window = None  # of this recording
        for w in (self.fret_btn, self.frap_btn, self.lifetimes_btn):
            w.hide()
            row.addWidget(w)
        self.align_window = None
        self._way_search, self._ways, self._ways_by_hand, self._ways_wanted = None, {}, set(), False  # which way round the cameras are
        self.align_btn = QtWidgets.QPushButton("Align channels")
        self.align_btn.setToolTip(ALIGN_TIP)
        self.align_btn.clicked.connect(self._show_align)
        self.align_btn.hide()
        row.addWidget(self.align_btn)
        row.addWidget(self.aligned_copy.button)
        self.place_window = None
        self.place_btn = QtWidgets.QPushButton("Auto ROIs")
        self.place_btn.setToolTip(PLACE_TIP)
        self.place_btn.clicked.connect(self._show_auto_rois)
        self.place_btn.hide()
        row.addWidget(self.place_btn)
        self._placed_names: set[str] = set()
        self._brain_names: set[str] = set()
        self.brain_btn = QtWidgets.QPushButton("Brain regions")
        self.brain_btn.setToolTip("The regions on the brain that were saved with this recording, as ROIs")
        self.brain_btn.clicked.connect(self._take_brain_regions)
        self.brain_btn.hide()
        row.addWidget(self.brain_btn)
        self._result_names: set[str] = set()
        self.results_btn = QtWidgets.QPushButton()
        self.results_btn.setToolTip("Outlines of the cells that another program has found in this recording, as ROIs. Their own traces are below, under Signals")
        self.results_btn.clicked.connect(self._take_results)
        self.results_btn.hide()
        row.addWidget(self.results_btn)
        self.picture_btn = _switch("Show ROI image", "Hide ROI image")
        self.picture_btn.setToolTip(PICTURE_TIP)
        self.picture_btn.clicked.connect(self._show_picture)
        row.addWidget(self.picture_btn)
        self.hint = theme.ElidedLabel()
        row.addWidget(self.hint, 1)
        self.traces_btn = _switch("Show traces", "Hide traces")
        self.traces_btn.setToolTip("The panel under the images: traces of the ROIs, signals of the other devices and the stimulation")
        self.traces_btn.clicked.connect(self._traces_wanted)
        row.addWidget(self.traces_btn)
        return box

    def update_colors(self):
        for p in (*self.panels, *self.cameras.panels):
            p.set_color(theme.channel_color(self.engine.cfg, p.channel))

    def _say(self, kind: str, text: str, base: str = "", busy: bool = False) -> None:
        """The line above the images. base: the recording it is about, with its stack ID to copy."""
        number = stack_id_of(base)
        self.name.set(base, () if number is None else (number,))
        self.name.setVisible(bool(base))
        self.status.set(kind, text, busy)

    @cached_property
    def newest_cells(self):
        """The network of the page Quests that finds cells. Loaded only when the page is shown."""
        from ..engine.quests.newest import Newest
        return Newest("cells", lambda: self.player.busy() or self.player.gentle())

    # ------------------------------------------------------------------ any folder
    def _ask_folder(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder with recordings", self.folder)
        if folder:
            self.choose_folder(folder)

    def choose_folder(self, folder: str):
        """Its recordings are listed in place of those of the setup; empty: those of the setup again. The recording on screen stays."""
        folder = str(Path(folder.strip().strip('"'))) if folder.strip() else ""  # as Windows copies a path: in quotes
        if folder != self.folder:
            self.folder = folder
            self._other_folder()
        elif folder != self.folder_edit.text():
            self._show_folder()

    def _with_subfolders(self, on: bool):
        self.below_too = on
        self._other_folder()

    def _other_folder(self):
        self.listing.stop()
        self._in_folder = []
        self._show_folder()
        self.refresh()
        self._tell_folder()

    def _show_folder(self):
        self.folder_edit.setText(self.folder)
        self.subfolders.blockSignals(True)
        self.subfolders.setChecked(self.below_too)
        self.subfolders.blockSignals(False)
        self.folder_edit.setToolTip(self.folder or f"Now: {self.NO_FOLDER}. Choose any other one, or paste its path here")
        for w in (self.subfolders, self.folder_status):
            w.setVisible(bool(self.folder))
        self.table.setColumnHidden(self.table.col("folder"), not self.folder)
        self.which.setText(self.WHICH_IN if self.folder else self.WHICH)

    def _tell_folder(self):
        """How far the search is, whenever that has changed."""
        listing, waits = self.listing, self.listing.busy()
        if not self.folder:
            now = "", ""
        elif listing.looking():
            now = ("idle", "Waits: something is recorded on this computer") if waits else \
                ("busy", f"{listing.recordings:,} recordings in {listing.folders:,} folders so far")
        elif listing.problem:
            now = "error", listing.problem
        else:
            n = listing.recordings
            words = f"{n:,} recording{'' if n == 1 else 's'}"
            now = "ok" if n else "idle", f"The newest {MOST:,} of {words}" if n > MOST else words
        if now != self._told:
            self._told = now
            self.folder_status.set(*now)
            self.folder_status.setToolTip(now[1])
            if self._rec is None and not self.player.opening:
                self._say("idle", self._none_in(self.ephys.places()))

    # ------------------------------------------------------------------ recordings
    def showEvent(self, ev):
        super().showEvent(ev)
        self.timer.start(33)
        self.look()

    def look(self):
        """The page was chosen: the list as it is now, and a new recording."""
        self.refresh(look=not self.folder)  # a chosen one is looked through when it is chosen, and with Refresh list
        self.newest_cells.look()
        if self.engine.state not in ("recording", "calibrating"):
            viewing.keep_or_say(self.engine.cfg)
            self._open_newest()

    def hideEvent(self, ev):
        super().hideEvent(ev)
        if not seen(self):  # it goes on while a part of it is in its own window
            self._pause()
            self.timer.stop()

    def seen_outside(self):
        """A part went into its own window while another page is open."""
        self.timer.start(33)
        self.refresh()

    @staticmethod
    def _entry_key(e):
        return e["folder"], e["base"]

    def _open_newest(self):
        """A new recording since the last visit is opened by itself. Not if there are linked computers: only what is clicked is worth its way through the network."""
        if self.folder:
            return  # the user looks for a recording there
        if self.ephys.with_linked and self.ephys.linked.known():
            if self._entries and self._rec is None and not self.player.opening:
                self._say("idle", "Click a stack ID in the list to load its data, from this computer and from the linked ones")
            return
        if self._entries and self._entry_key(self._entries[0]) != self._newest and (self._entries[0]["channels"] or self._entries[0].get("signals")):
            self._newest = self._entry_key(self._entries[0])
            self.table.selectRow(0)
            self._by_itself = True

    def refresh(self, look: bool = True):
        """look: also in the folders of other computers. What is found there comes a moment later."""
        folders = self.ephys.places()
        recording = self.engine.state == "recording"
        if self.folder and not recording:
            if look:
                self.listing.look(self.folder, self.below_too)
            self._entries = self._in_folder
            return self._list([self.folder], False)
        # while recording only its own finished files are offered, and no folder is searched
        self._entries = self.engine.finished_files() if recording else self._with_others(find_recordings(folders, signals=True))
        if look and not recording and not self.ephys.others_record() and (others := self.ephys.others()):
            self._elsewhere.look(others)
        self._list(folders, recording)

    def _with_others(self, entries) -> list[dict]:
        """Also those of this program that have neither images nor signals here, only stimulation, and those in the folders of other computers."""
        there = {e["base"]: e for e in entries}
        for r in self.engine.recordings:
            if not r.get("channels") and r["base"] not in there:
                there[r["base"]] = {"base": r["base"], "folder": str(r.get("folder") or recording_folders(self.engine.cfg)[0]), "channels": {}, "meta": None,
                                    "modified": datetime.datetime.fromisoformat(r["started"]).timestamp() + r["duration_s"], "signals": {}}
        for e in self._far:
            if e["base"] in there:
                near = there[e["base"]]  # its own files count first; a channel that only the other computer has comes with them
                there[e["base"]] = {**(near if near["channels"] or not e["channels"] else e), "signals": {**near["signals"], **e["signals"]},
                                    "channels": {**near["channels"], **{c: p for c, p in e["channels"].items() if c not in near["channels"]}}}
            else:
                there[e["base"]] = e
        return sorted(there.values(), key=lambda e: e["modified"], reverse=True)[:100]

    def _list(self, folders, recording):
        shown = (str(self._rec.folder), self._rec.base) if self._rec else None
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.set_recordings([{"base": e["base"], "stack_id": stack_id_of(e["base"]), "saved": e["modified"], "folder": e.get("where"),
                                    "channels": [*e["channels"], *(DEVICES.get(s, s) for s in e.get("signals", ()))]} for e in self._entries])
        for i, e in enumerate(self._entries):
            if self._entry_key(e) == shown:
                self.table.selectRow(i)
        self.table.blockSignals(False)
        if not self._entries and self._rec is None and not recording:
            self._say("idle", self._none_in(folders))

    def _none_in(self, folders) -> str:
        """In place of the images, as long as no recording is open."""
        if self.folder:
            if self.listing.looking():
                return f"Looking for recordings in {self.folder}"
            if self.listing.recordings:
                return "Choose a recording in the list."
            return f"No recordings in {self.folder}{' or its subfolders' if self.below_too else '. Its subfolders were left out'}."
        if self._entries:
            return "Choose a recording in the list, or use Open file."
        return f"No recordings in {' or '.join(map(str, folders))}. Use Open file for another folder."

    def _row_chosen(self):
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self._by_itself = False
            self.open(self._entries[rows[0].row()])

    def _row_clicked(self, row, _column):
        """The one that was opened by itself before the linked computers were found: now with what is there."""
        if self._by_itself and self.ephys.with_linked and self.ephys.linked.known():
            self._by_itself = False
            self.open(self._entries[row])

    def _choose_file(self):
        folder = self.folder or str(resolve_path(self.engine.cfg, self.engine.cfg["save_folder"]))
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open recording", folder, FILTER)
        if path:
            self.table.clearSelection()
            self.open(path)

    def _reads_from_recorder(self) -> bool:
        """What is opened, or if nothing is, what is on screen, is on a linked computer while one of them records: then nothing of it is read."""
        if not self.ephys.others_record():
            return False
        source, rec, far = self.player._opening, self.player.recording, self.ephys.linked.far
        if isinstance(source, dict):
            return not source["channels"] or far(source["folder"]) or any(far(Path(p).parent) for p in source["channels"].values())
        if source is not None:
            return far(Path(source).parent)
        return rec is not None and any(far(m.path.parent) for m in rec.movies)

    def _others_folders(self):
        from .others_folders import OthersDialog
        OthersDialog(self.engine.cfg, self).exec()

    def _include_linked(self, on: bool):
        """The box: the list and the recording on screen with or without what is on the linked computers."""
        self.engine.cfg["display"]["linked_computers"] = bool(on)
        if on or self.engine.state == "recording":
            return  # what is there comes with _linked_answered
        self._far_folders, self._more_there = self.ephys.others(), False
        gone, self._far = self._far, []
        self.refresh()
        rec = self._rec
        if rec is None or not any(e["base"] == rec.base for e in gone):
            return
        entry = next((e for e in self._entries if e["base"] == rec.base), None)
        if entry is not None and (entry["channels"] or entry.get("signals")):
            self.open(entry)
        else:  # all of it was there
            self.player.close_recording()
            self._rec = None
            self.ephys.close()
            self._say("idle", f"{rec.base} is on a linked computer")
            self._set_enabled()

    def _linked_answered(self):
        """Folders of the linked computers can be read since a moment ago, or a recording there has ended: also the recording on screen may have more there."""
        for w in (self.linked_box, self.others_btn):
            w.setVisible(self.ephys.linked is not None)
        if self.ephys.linked is None:
            return
        records, before = self.ephys.others_record(), self._others_recorded
        self._others_recorded = records
        if before and not records and self.engine.state != "recording":
            self.refresh()
        far = self.ephys.others()
        if far == self._far_folders or self.engine.state == "recording":
            return
        new, self._far_folders = set(far) - set(self._far_folders), far
        if new:
            self._more_there, self._listed = True, False
            self.refresh()

    def _check_file(self, file):
        from .nwb_check import CheckWindow
        if self.check_window is not None:
            self.check_window.close()
            self.check_window.deleteLater()
        self.check_window = CheckWindow(self, self.engine.cfg, file, let_go=lambda f: self.open(str(f)))
        self.check_window.deleted.connect(self.refresh)
        self.check_window.show()

    def _more_of_this(self):
        """The list of the other computers has come: signals of the recording on screen that were not looked for yet."""
        rec, self._more_there = self._rec, False
        if rec is None:
            self._open_newest()  # says what to do
        if rec is None or self._by_itself or not any(e["base"] == rec.base for e in self._far):
            return
        entry = next((e for e in self._entries if e["base"] == rec.base), rec.entry)
        searched = set(self.ephys.others()) <= set(self.ephys.searched)
        if rec.movies and set(entry["channels"]) <= set(rec.entry["channels"]):
            if not searched:
                self.ephys.open(rec)
        elif rec.movies or not searched or entry["channels"]:
            self.open(entry)

    def open(self, source):
        self._pause()
        if isinstance(source, dict) and self.ephys.with_linked and (records := self.ephys.linked.records_of(source["folder"])):
            source = {**source, "records": str(record_folder(records, source["base"]))}
        try:
            self.player.open(source)
        except RuntimeError as error:
            self._say("idle", str(error))
            return
        self.stack_check.leave()
        self.deconvolve.leave()
        self.stack_status.clear()
        if self.cells_window is not None:
            self.cells_window.leave()
        self._rec = self._stack_said = None
        name = source["base"] if isinstance(source, dict) else Path(source).name
        self._say("active", f"Opening {name}", busy=True)
        self._set_enabled()

    def _layer_chosen(self, i):
        if self._rec is not None and i not in (-1, self._rec.layer):
            self.open({**self._rec.entry, "layer": i})

    def _show_layer(self, rec):
        """The ROIs of this piezo layer; those of the others wait."""
        same = self._same_file = self._shown is not None and self._shown[0] == (str(rec.folder), rec.base)
        if same and self._shown[1] != rec.layer:
            self._other_layers[self._shown[1]] = self.regions
            self.regions = self._other_layers.pop(rec.layer, [])
        elif not same:
            self._other_layers, self._pictures = {}, {}
            self.regions = [replace(r, layer=rec.layer, moved=None) for r in self.regions]
        self._shown = ((str(rec.folder), rec.base), rec.layer)
        self.layer.blockSignals(True)
        self.layer.clear()
        self.layer.addItems(rec.layer_names)
        self.layer.setCurrentIndex(rec.layer)
        self.layer.blockSignals(False)
        for w in (self.layer, self.layer_label):
            w.setVisible(rec.layers > 1)
        few = bool(rec.movies) and (rec.movies[0].full_field() is not None or rec.other is not None)  # two-photon, or of another program
        if few and rec.n / self._step < 200:  # a short one is shown with more of its frames
            fits = [i for i in range(self.keep.count()) if rec.n / self.keep.itemData(i) >= 200]
            self.keep.setCurrentIndex(max(fits, default=0))

    def _opened(self, rec):
        self.spikes.close()
        self._rec, self.chosen, self.alone = rec, None, False  # chosen: the number of an ROI on the recording before
        self._show_layer(rec)
        n = len(rec.movies)
        known = self.engine.cfg["stack3d"]  # sizes of a pixel, for files that do not say it
        self._layout = next((lay for m in rec.movies if (lay := layout_of(m, um_for(known, m))) is not None), None)
        for part in self.of_images:
            part.setVisible(n > 0)
        w, h = (rec.movies[0].width, rec.movies[0].height) if n else (0, 0)
        while len(self.panels) < n:
            panel = ImagePanel("", (w, h), vertical_lut=True)
            panel.roi_drawn.connect(self._region_drawn)
            panel.polygon_drawn.connect(self._polygon_drawn)
            panel.color_chosen.connect(self.color_chosen)
            panel.flyback_wanted.connect(self._show_flyback)
            panel.offer_flips()
            panel.flip_wanted.connect(partial(self._flip, panel))
            self.hands.add(panel)
            self.panels.append(panel)
            self.images.add(panel, share=1, at=len(self.panels) - 1)  # the behaviour cameras are on the right
        self._need_plots()
        for k, panel in enumerate(self.panels):
            panel.setVisible(k < n)
            if k < n:
                m = rec.movies[k]
                panel.title.setText(channel_words(self.engine.cfg, m.suffix))
                panel.set_channel(m.suffix, theme.channel_color(self.engine.cfg, m.suffix))
                panel.set_aspect(m.aspect)
                panel.offer_flyback(m.skip, self._flyback)
                panel.set_sensor_size(m.width, m.height)
                panel.set_top_count(m.top_count)
                self._place(panel, m)
                panel.reset.reset()
                self._name_plots(k)
        self._look_for_ways()
        self._lay_channels()
        for strip in (*self.stim_strips.values(), *self.event_strips.values()):
            strip.set_rows([])
        self.files.set_files([], "Looking for them")
        self.responses.open()
        self.ephys.open(rec)
        self._show_plots()
        self._show_place(rec)
        self._straighten(draw=False)
        self._lines_said = None
        self._name_lines()
        if n and any(not (0 <= r.x < w and 0 <= r.y < h) for r in self.regions):
            self.regions = []  # drawn on a recording with a larger frame
        self._set_range()
        self.spikes.offer()
        self._job, self._checked, self._moved = None, {}, None
        self._fold = self._fold and None  # opened: only for the recording before. Closed: also for this one
        self._set_average()
        self.stack_row.setVisible(self._layout is not None)
        self.corrected_copy.opened(rec)
        self.aligned_copy.opened(rec)
        self.scale_btn.setVisible(self._layout is not None and not self._layout.known)
        if self.scale_window is not None:
            self.scale_window.close()  # of the recording before
        self.cells_btn.setVisible(_is_series(rec, self._layout))
        self._offer_ratios(rec)
        self._offer_human()
        self.files.more_btn.show()
        self.depths_btn.setVisible(self._may_be_depths())
        self.depths_btn.setText(AS_DEPTHS if self._layout is None else AS_TIMES)
        self.depths_btn.setToolTip(AS_DEPTHS_TIP if self._layout is None else "They are times after all")
        self.brain_btn.setVisible(n > 0 and rec.brain_regions is not None and rec.movies[0].sensor_region() is not None)
        self.align_btn.setVisible(self.has_other_cameras())
        if self.align_window is not None and rec is not self.align_window.recording:
            self.align_window.close()  # of the recording before
        self.place_btn.setVisible(self._is_widefield())
        if self.place_window is not None and rec is not self.place_window.recording:
            self.place_window.close()
        self.results_btn.hide()  # until they are found
        if self._result_names and not self._same_file:
            self.regions = [r for r in self.regions if r.name not in self._result_names]
            self._result_names = set()
        if self._brain_names and not self._same_file:  # they were at other places in another recording
            self.regions = [r for r in self.regions if r.name not in self._brain_names]
            self._brain_names = set()
        if self._placed_names and not self._same_file:
            self.regions = [r for r in self.regions if r.name not in self._placed_names]
            self._placed_names = set()
        self._find_cells(rec if self.cells_btn.isVisibleTo(self.rois) else None)
        self._set_drawing(self._drawing)  # also on new images; a polygon begun on the old ones is dropped
        self._name_keep()
        self._keep_changed()
        self._frames = {}
        self._show_picture(False)
        self._index = -1
        self._go(0)
        self.reset.reset()
        self._say_what()
        self._regions_changed()
        self.opened.emit()

    def _may_be_depths(self) -> bool:
        return self._rec is not None and self._rec.other is not None and bool(self._rec.movies) and self._rec.movies[0].may_be_depths

    def _depths_or_times(self):
        """What a file has that does not say it. The file is not changed."""
        if not self._may_be_depths():
            return
        rec, on = self._rec, self._layout is None
        if not on:
            return self._show_as(rec, None)
        movie = rec.movies[0]
        self.depths_box = box = Question(self.window(), False, min(um_for(self.engine.cfg["stack3d"], movie)) <= 0 and "pyris.scan.um_per_px" not in movie.info, True, AS_DEPTHS)

        def answered():
            if box.um:
                keep_um(self.engine.cfg["stack3d"], movie, [w.value() for w in box.um])
            if self._rec is rec:
                self._show_as(rec, box.step.value())
        box.accepted.connect(answered)
        box.finished.connect(box.deleteLater)
        box.help.hide()
        box.open()

    def _show_as(self, rec, step_um: float | None):
        """Its images are depths, so far apart, or None: times."""
        self.stack_check.leave()
        self.deconvolve.leave()
        self._stack_said = None
        self.stack_status.clear()
        for m in rec.movies:
            m.as_depths(step_um is not None)
            if step_um is not None:
                m.layout = m.layout.with_step(step_um)
        self._opened(rec)

    def take_layout(self, layout):
        """The step in z that the user has entered. The z series is checked again with it."""
        self._layout = layout
        for m in self._rec.movies:
            if m.layout is not None:
                m.layout = layout
        self._job, self._checked = None, {}
        self._move_stack()

    def _clear(self):
        """Nothing is open, because the last one could not be: what is on screen would be taken for it."""
        for w in (*self.panels, self.thumb, self.stack_row, self.human_row, self.files.more_btn, self.corrected_copy, self.aligned_copy, self.aligned_copy.button):
            w.hide()
        self._frames = {}
        self.time_label.clear()
        self.files.set_files([])
        self.files.words.clear()
        self.trace_status.set("idle", "No recording is open.")
        self._find_cells(None)
        self._select(None)
        for strip in (*self.stim_strips.values(), *self.event_strips.values()):
            strip.set_rows([])
        self.ephys.leave()
        self._show_plots()
        self._place_traces()

    def _offer(self, button, window, tip):
        """The button of a window that is loaded when it is opened for the first time. That takes a moment, in which this thread would not look after the
        devices: not while something is recorded."""
        on = window is not None or not (self.player.busy() or self.player.gentle())
        if on != button.isEnabled():
            button.setEnabled(on)
            button.setToolTip(tip if on else "Can be opened when nothing is recorded any more")

    def _show_stack(self):
        """The z series on screen in a window of its own, in 3D."""
        if self.stack_window is None:
            with stackcheck.LOADING:  # only now: with scipy, which it needs, the program would start more slowly
                from .twophoton.stack_window import StackWindow
            self.stack_window = StackWindow(self)
            join(self, "Spine3D", self.stack_window)
        self.stack_window.open(self._rec)

    def _find_scale(self):
        """For all that needs lengths: deconvolution, the 3D windows, Quests. Kept for the files that do not say it."""
        with stackcheck.LOADING:  # as above
            from .twophoton import scale_window
        self.scale_window = scale_window.show(self.window(), self.scale_window, self._rec.movies[0], self._rec.layer, self.deconvolve._layout(),
                                              self._job.stack if self._job else 0, self.deconvolve._waits, self.deconvolve.psf is not None)
        self.scale_window.found.connect(lambda x, y, movie=self._rec.movies[0]: keep_um(self.engine.cfg["stack3d"], movie, (x, y)))

    def _show_hologram(self):
        """The same, only to look at."""
        if self.hologram_window is None:
            with stackcheck.LOADING:  # as above
                from .twophoton.hologram_window import HologramWindow
            self.hologram_window = HologramWindow(self)
            join(self, "Hologram", self.hologram_window)
        self.hologram_window.open(self._rec)

    def _offer_human(self) -> None:
        """What there is for human recordings, as soon as it is known that this is one."""
        rec = self._rec
        eeg = any(s.kind == "EEG" for s in self.ephys.sources)
        scan = rec.other is not None and kind_of(rec.other)[1] in SCANS and bool(rec.movies) and rec.movies[0].file.data.shape[3] > 1
        self.eeg_btn.setVisible(eeg)
        self.human_brain_btn.setVisible(scan or eeg)
        self.human_row.setVisible(scan or eeg)

    def _human_window(self, name: str, module: str, kind: str):
        window = getattr(self, name)
        if window is None:
            with stackcheck.LOADING:  # as in _show_stack
                window = getattr(import_module(f".human.{module}", __package__), kind)(self)
            setattr(self, name, window)
            join(self, kind, window)
        window.open(self._rec)

    def _show_together(self):
        if self._rec is not None:
            self._human_window("together_window", "together_window", "TogetherWindow")

    def _show_eeg(self):
        self._human_window("eeg_window", "eeg_window", "EegWindow")

    def _show_brain(self):
        self._human_window("brain_window", "brain_window", "BrainWindow")

    def read_again(self) -> None:
        """Other files are shown with this recording, or in another way. The images and the ROIs stay."""
        if self._rec.movies:
            self._rec.found = None
            self.ephys.open(self._rec)
        else:
            self.open(self._rec.entry)

    def _offer_ratios(self, rec) -> None:
        """FRET: of a recording that names donor and acceptor. FRAP: of one with a bleach. Lifetimes: if the photons were timed. The windows belong to one
        recording."""
        if self.fret_window is not None:
            self.fret_window.end()
        for w in (self.fret_window, self.frap_window, self.lifetimes_window):
            if w is not None:
                w.close()
                w.deleteLater()
        self.fret_window = self.frap_window = self.lifetimes_window = None
        self.lifetimes_btn.setVisible(rec.photons is not None)
        self.fret_btn.setVisible(fret.of_recording(rec) is not None)
        self.frap_btn.setVisible(self._layout is None and frap.offered(rec, self.engine.cfg))

    def _show_fret(self):
        if self.fret_window is None:
            from .twophoton.fret_window import FileSource, FretWindow
            self.fret_window = FretWindow(FileSource(self), self)
        self.fret_window.open()

    def _show_frap(self):
        if self.frap_window is None:
            from .twophoton.frap_window import FrapWindow
            self.frap_window = FrapWindow(self, self)
        self.frap_window.open()

    def _show_lifetimes(self):
        if self.lifetimes_window is None:
            with stackcheck.LOADING:  # as above
                from .twophoton.saved_lifetimes_window import SavedLifetimes
            self.lifetimes_window = SavedLifetimes(self)
        self.lifetimes_window.open()

    def _find_cells(self, rec):
        """Of a time series that is shown now, by itself; None: this is none."""
        self._cells_later, cfg = False, self.engine.cfg["cells"]
        if cfg.get("auto") and not self._same_file:
            self.regions = [r for r in self.regions if not _was_found(r)]  # cells of another recording
        if rec is None:
            if self.cells_window is not None:
                self.cells_window.close()
            return
        if self.cells_window is None:
            wanted = cfg["auto"] and bool(cfg["network"] or self.newest_cells.file)
            self._cells_later = wanted and (self.player.busy() or self.player.gentle())  # as in _offer
            self.cells_btn.setText("Auto ROIs: waits" if self._cells_later else CELLS)
            if self._cells_later or not wanted:
                return
            self._make_cells_window()
        self.cells_window.take(rec, look=not any(_was_found(r) for r in self.regions))  # there may be some of when this layer was shown before

    def _make_cells_window(self):
        with stackcheck.LOADING:  # only now: with scipy, which it needs, the program would start more slowly
            from .twophoton.cells_window import CellsWindow
        self.cells_window = CellsWindow(self)
        self.cells_window.found.connect(self._cells_found)
        self.cells_window.followed.connect(self._cells_follow)
        self.cells_window.said.connect(lambda words: self.cells_btn.setText(f"Auto ROIs: {words}" if words else CELLS))

    def _show_cells(self):
        if self.cells_window is None:
            self._make_cells_window()
        self.cells_window.open(self._rec)

    def _cells_found(self, regions):
        """In place of those that were found before; drawn ones stay. The image in which they are seen best comes with them, unless a film is watched."""
        if (picture := self.cells_window.whole_image()) is not None:
            self._pictures[self._rec.layer] = picture
        self.outlines_btn.setChecked(False)
        self.regions = [r for r in self.regions if not _was_found(r)] + regions
        self._regions_changed()
        if self.picture is not None and self._play_from is None:
            self._show_picture(True)

    def _cells_follow(self, moved):
        """The ROIs that were found follow this movement of the animal (Region.moved), or stay at one place: None. Their traces can be read now."""
        self.regions = [replace(r, moved=moved) if _was_found(r) else r for r in self.regions]
        self._regions_changed(select=self.chosen)

    @property
    def picture(self) -> tuple | None:
        """Of the layer on screen, see _pictures."""
        return None if self._rec is None else self._pictures.get(self._rec.layer)

    def _show_picture(self, on):
        """The image of the whole recording in place of the frame, in the channel that was searched. Whoever plays, or goes to another frame, sees frames again."""
        self.picture_btn.setChecked(on)
        for k in self._frames:
            self._draw_image(k)

    def _images_chosen(self, *_):
        """Counts or ΔF/F."""
        self._show_picture(False)
        self.player.show_dff(self.show_images.currentData())

    def _waits(self, region) -> bool:
        """With its trace, until it is known how the animal has moved."""
        return self.cells_window is not None and self.cells_window.follows_later and _was_found(region)

    def _check_stack(self):
        """Every z series is looked at as soon as it is shown. What the check finds is taken out of its images and traces."""
        stack = int(self._layout.places(max(0, self._index))[0])
        if self._job is None or self._job.stack != stack and self._play_from is None:
            if stack in self._layout.stacks_in(self._rec.movies[0].n):
                self._job = self.stack_check.look(self._rec, self._layout, stack)
        job = self._job
        if job is None:
            now = "idle", "These frames are not part of a whole z series."
        elif job.error:
            now = "error", f"The z series could not be checked: {job.error}"
        elif job.found is not None:
            now = stackcheck.words(job.found, self._layout, self.corrected.isChecked())
            if self._checked.get(job.stack) is not job.found:
                self._checked[job.stack] = job.found
                self._move_stack()
        elif job.waits:
            now = "idle", "The check of the z series waits until nothing is recorded any more."
        else:
            now = "active", f"Checking the z series: {100 * job.part:.0f} %"
        if job is not None and self._layout.stacks > 1:
            now = now[0], f"Stack {job.stack + 1} of {self._layout.stacks}: {now[1]}"
        if now != self._stack_said:
            self._stack_said = now
            self.stack_status.set(*now, busy=now[0] == "active")

    def _move_stack(self, *_):
        """The images of the depths in line with each other, or as recorded."""
        if self._layout is None:
            return
        before = self._moved
        self._moved = stackcheck.moved(self._layout, self._rec.n, self._checked) if self.corrected.isChecked() and self._checked else None
        if self._moved is not None and not self._moved.any():
            self._moved = None
        if not np.array_equal(*(np.round(0 if m is None else m) for m in (before, self._moved))):
            self.player.set_moved(self._moved)  # the traces are read again
            self._drawn_state = None
        self.player.request(self._index)

    def _show_place(self, rec):
        """The thumbnail: where on the sensor the images are."""
        if not rec.movies:
            self.thumb.hide()
            return
        place = rec.movies[0].sensor_region()
        full = rec.movies[0].full_field() or (self.engine.sensor.width, self.engine.sensor.height)
        skip = rec.movies[0].skip  # the thumbnail begins below the flyback, too
        if place and skip:
            place, full = (place[0], place[1] - skip, *place[2:]), (full[0], full[1] - skip)
        self.thumb.set_flip(*self.panels[0].flip)
        self.thumb.clear()
        self.thumb.set_roi(place, full, rec.movies[0].aspect)
        self.thumb.setVisible(place is not None)  # older files do not say where the region was
        self.thumb.feed_from(self.panels[0], self.panels)

    def _say_what(self):
        """The line above the images."""
        rec = self._rec
        if rec.movies:
            m = rec.movies[0]
            rate = f"{rec.fps:.5g} Hz" if rec.rate_known else "frame rate unknown, times are frame numbers"
            text = f"{rec.n:,} frames, {rec.n / rec.fps:.1f} s, {rate}, {m.width} x {m.height + m.skip} px"  # as in the files
        else:
            text = f"{'Images of the behaviour camera only' if self.cameras.cameras else 'No images'}, {rec.n / rec.fps:.1f} s"
        if rec.mouse:
            text += f", subject {rec.mouse}"
        text += "".join(f". {note[:1].upper()}{note[1:]}" for note in rec.notes)
        if problems := [*rec.problems, *self.ephys.problems, *self.cameras.problems]:
            self._say("error", text + ". Problems in this recording: " + "; ".join(problems), rec.base)
        else:
            self._say("ok", text, rec.base)

    def kinds(self) -> tuple:
        """Of the traces that are shown. Without images there is one column."""
        if self._rec is not None and not self._rec.movies:
            return ("dff",)
        return *self.show_kind.currentData(), *((SPIKES,) if self.spikes.on else ())

    def _whole_time(self):
        for plot in self.plots.values():
            plot.setXRange(self._rec.start_s, self._rec.time(self._rec.n), padding=0.01)

    def _place(self, panel, movie):
        """All places count from the first line of the image: the flyback lies above it, if it is shown."""
        skip = movie.skip if self._flyback else 0
        panel.set_field((0, -skip, movie.width, movie.height + skip))

    def _show_flyback(self, on):
        """In the images of all channels alike, until the program ends."""
        self._flyback = on
        self._straighten()  # not with the lines of the flyback, which are no part of the field
        self.player.show_flyback(on)
        for panel, movie in zip(self.panels, self._rec.movies):
            panel.flyback_btn.setChecked(on)
            self._place(panel, movie)
            if not panel.reset.changed:
                panel.reset.reset()

    def _need_plots(self):
        """Those that are not there yet. The first ones carry the time axis of all others, also when they are hidden."""
        n, new = len(self._rec.movies), False
        for k in range(max(1, n)):
            for kind in KINDS:
                if (k, kind) not in self.plots and (kind != "spikes" or "spikes" in self.kinds()):
                    self._add_plot(k, kind)
                    new = kind == "spikes"
                    if new and k < n:
                        self._name_plots(k)
        if new:  # beside the others, which know all this already
            for strips in (self.stim_strips, self.event_strips):
                strips["spikes"].set_rows(strips["dff"].rows)
            for c in self.cursors:
                c.setValue(self.now())
            self._range_changed(self.plots[0, "dff"].getPlotItem().vb, None)

    def _name_plots(self, k):
        rec = self._rec
        for kind, words in KINDS.items():
            if (plot := self.plots.get((k, kind))) is not None:
                plot.part_name = f"{rec.movies[k].suffix} {words}"
                plot.setLabel("left", plot.part_name)
                plot.showAxis("bottom", k == len(rec.movies) - 1)

    def kind_chosen(self):
        if self._rec is not None and self._rec.movies:
            self._need_plots()
        self._show_plots()
        self.draw_again()

    def draw_again(self):
        self._drawn_state = None
        self._draw_traces()

    @property
    def is_z_series(self) -> bool:
        return self._layout is not None

    def _show_plots(self):
        n = len(self._rec.movies) if self._rec else 0
        for (k, kind), plot in self.plots.items():
            plot.setVisible(k < n and kind in self.kinds())
        for c, kind in enumerate(KINDS):
            for strips in (self.stim_strips, self.event_strips):
                if kind in strips:
                    strips[kind].allowed(kind in self.kinds())
            self.plots_box.setColumnStretch(c, 3 * int(kind in self.kinds()))
        self.spikes.show()
        self.ephys.show()

    def _found(self, found):
        """More is known of what there is beside the images."""
        for strips, rows in ((self.stim_strips, found.stim), (self.event_strips, found.events)):
            for strip in strips.values():
                if [r.name for r in strip.rows] != [r.name for r in rows]:
                    strip.set_rows(rows)
        self.responses.found([*found.stim, *found.events])
        self._offer_results(found.results)
        self._offer_human()
        if found.files:
            self.files.set_files(found.files)
        self._say_what()
        self._show_hint()

    def _add_plot(self, k, kind):
        plot = pg.PlotWidget(enableMenu=False)
        plot.setMinimumHeight(90)
        plot.setLabel("bottom", "Time (s)")
        plot.getPlotItem().getAxis("left").setWidth(70)
        plot.getPlotItem().getAxis("left").enableAutoSIPrefix(kind == "mean")  # else 0.1 of ΔF/F becomes 100 (x0.001)
        plot.setClipToView(True)
        plot.setDownsampling(auto=True, mode="peak")
        plot.setMouseEnabled(x=True, y=False)
        cursor = pg.InfiniteLine(0, angle=90, movable=True, pen=pg.mkPen(theme.current().text2, width=1))
        cursor.sigDragged.connect(lambda line: self._go_time(line.value()))
        plot.addItem(cursor, ignoreBounds=True)
        plot.scene().sigMouseClicked.connect(lambda ev, p=plot: self._plot_clicked(ev, p))
        self.reset.add(plot)
        self.in_line(plot)
        column = list(KINDS).index(kind)
        if k == 0:
            below = self.ephys.add_plot(kind, plot)
            below.scene().sigMouseClicked.connect(lambda ev, p=below: self._plot_clicked(ev, p))
            self.cursors.append(pg.InfiniteLine(0, angle=90, movable=True, pen=cursor.pen))
            self.cursors[-1].sigDragged.connect(lambda line: self._go_time(line.value()))
            below.addItem(self.cursors[-1], ignoreBounds=True)
            self.reset.add(below)
            self.plots_box.addWidget(below, BELOW + 3, column)
        self.plots[k, kind] = mark(plot, "Traces")
        self.cursors.append(cursor)
        if k == 0:
            for row, (strips, switch) in enumerate(((self.stim_strips, self.stim_switch), (self.event_strips, self.event_switch))):
                strips[kind] = StimStrip(plot, switch)
                self.plots_box.addWidget(strips[kind], BELOW + row, column)
        self.plots_box.addWidget(plot, k, column)
        if column == 0:
            self.plots_box.addWidget(self.responses.add_plot(k), k, self.RESPONSES)

    def in_line(self, plot):
        """The same time axis for all plots. They are equally wide, so that the range is simply the same: pyqtgraph's own links go by where the plots are on
        the screen, which is not known of one that is hidden."""
        plot.getPlotItem().vb.sigXRangeChanged.connect(self._range_changed)

    def _range_changed(self, changed, _):
        if self._lining:
            return
        self._lining = True
        first, last = changed.viewRange()[0]
        for plot in (*self.plots.values(), *self.ephys.plots.values()):
            if (vb := plot.getPlotItem().vb) is not changed:
                vb.setXRange(first, last, padding=0)
        self._lining = False

    def share_room(self, signals: bool, lines: int):
        """Between images, their traces and the other signals. signals: they are shown, as so many lines."""
        n = len(self._rec.movies) if self._rec else 0
        self.rows.set_share(self.upper, 3 if n or self.cameras.cameras or not signals else 0)
        self.rows.set_share(self.below, (3 if signals else 1 if self._layout is not None else 2) if n or signals else 0)
        for k in {k for k, _ in self.plots}:
            self.plots_box.setRowStretch(k, int(k < n))
        self.plots_box.setRowStretch(BELOW + 3, (1 if lines < 4 else 2 if lines < 12 else 3) if signals else 0)

    # ------------------------------------------------------------------ position
    def _go(self, index: int, by_hand: bool = False):
        rec = self._rec
        if rec is None:
            return
        index = int(np.clip(index, 0, rec.n - 1))
        if by_hand and self._play_from is not None:
            self._play_from = (time.perf_counter(), index)
        if index == self._index:
            return
        if by_hand and self.picture_btn.isChecked():
            self._show_picture(False)
        self._index = index
        at = self._depth_at(index) if self._depths else index
        for w, v in ((self.slider, at), (self.frame_box, at + 1)):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)
        t = rec.time(index)
        self.time_label.setText(f"{t:.2f} / {rec.time(rec.n):.2f} s")
        for c in self.cursors:
            c.setValue(t)
        self.player.request(index)
        self.cameras.go(t)

    def now(self) -> float:
        """The time in view, in s from the start trigger."""
        return self._rec.time(max(0, self._index)) if self._rec else 0.0

    def _snap(self, index: float) -> int:
        """The nearest frame that is kept with the chosen downsampling, or that stands for its depth."""
        if self._depths:
            return self._depths[self._depth_at(index)]
        return min(int(round(index / self._step)) * self._step, self._last())

    def _depth_at(self, index: float) -> int:
        """Place in _depths."""
        return int(np.abs(np.array(self._depths) - index).argmin())

    def _set_range(self):
        """Of the slider and the number: frames, or depths."""
        n = len(self._depths) or (self._rec.n if self._rec else 1)
        step = 1 if self._depths else self._step
        for box, lo in ((self.slider, 0), (self.frame_box, 1)):
            box.blockSignals(True)
            box.setRange(lo, lo + n - 1)
            box.setSingleStep(step)
            box.blockSignals(False)
        self.slider.setPageStep(step if self._depths else 10 * step)
        self.frame_label.setText("Depth" if self._depths else "Frame")

    def _average_chosen(self, *_):
        self._show_picture(False)
        self._set_average()

    def _set_average(self):
        self.player.set_average(1 if self._depths else self.average.value(), (self._layout.frames, self._layout.first) if self._layout else None)

    def go_by_depth(self, on: bool):
        """The slider, the number and Play go from depth to depth of a z series, not from frame to frame."""
        depths = depths_in(self._layout, self._rec.n) if on and self._rec is not None and self._layout is not None else []
        if depths == self._depths:
            return
        self._depths = depths
        self._pause()
        self._set_average()
        self._set_enabled()
        self._set_range()
        if self._rec is not None:
            at, self._index = self._snap(self._index), -1
            self._go(at)

    def _last(self) -> int:
        if self._depths:
            return self._depths[-1]
        return (self._rec.n - 1) // self._step * self._step if self._rec else 0

    def _name_keep(self):
        for i, pct in enumerate(KEEP_PERCENT):
            text = f"{pct} %" if pct < 100 else "100 % (all frames"
            if self._rec is not None and self._rec.rate_known:
                rate = f"{self._rec.fps / self.keep.itemData(i):.3g} Hz"
                text = f"{pct} % ({rate})" if pct < 100 else f"{text}, {rate})"
            elif pct == 100:
                text += ")"
            self.keep.setItemText(i, text)

    def _keep_changed(self):
        self._step = int(self.keep.currentData()) if self._rec is None or self._rec.movies else 1
        self._set_range()
        self.player.set_step(self._step)
        if self.cells_window is not None:
            self.cells_window.other_frames()
        self._drawn_state = None
        if self._rec is not None:
            self._go(self._snap(self._index), by_hand=True)
            self._draw_traces()

    def _go_time(self, t: float):
        if self._rec is not None:
            self._go(self._snap(self._rec.index(t)), by_hand=True)

    def _plot_clicked(self, ev, plot):
        vb = plot.getPlotItem().vb
        if ev.button() == QtCore.Qt.MouseButton.LeftButton and vb.sceneBoundingRect().contains(ev.scenePos()):
            self._go_time(vb.mapSceneToView(ev.scenePos()).x())

    def _toggle_play(self):
        if self._play_from is not None:
            self._pause()
            return
        if self._rec is None:
            return
        if self.picture_btn.isChecked():
            self._show_picture(False)
        if self._index >= self._last():
            self._go(self._snap(0))
        self._play_from = (time.perf_counter(), self._index)
        self.play_btn.setText("Pause")
        self.play_btn.setIcon(icon("pause"))

    def _pause(self):
        self._play_from = None
        self.cameras.go(self.now())
        self.play_btn.setText("Play")
        self.play_btn.setIcon(icon("play"))

    def _speed_changed(self):
        if self._play_from is not None:
            self._play_from = (time.perf_counter(), self._index)

    # ------------------------------------------------------------------ regions
    def _set_drawing(self, shape):
        """Drawing stays on for any number of regions until it is switched off."""
        self._drawing = shape
        if shape:
            self.outlines_btn.setChecked(False)
        for s, b in self.shape_btns.items():
            b.setChecked(s == shape)
        for p in self.panels:
            p.start_drawing(shape) if shape else p.stop_drawing()
        self._draw_regions()
        self._show_hint()

    def _show_hint(self):
        if self._rec is None or not self._rec.movies:
            text = ""
        elif self._waits_with:
            text = self._waits_with
        elif self._drawing == "polygon":
            text = ("Click the corners on an image, double click the last one to finish. Right click takes back a "
                    "corner. Move ends drawing.")
        elif self._drawing:
            how = "from corner to corner" if self._drawing == "rect" else "from the centre outwards"
            text = f"Drag on an image {how}, as often as you like. Move ends drawing."
        elif self.regions and self.outlines_btn.isChecked():
            text = "The outlines are hidden. The ROIs are still there, with their traces."
        elif self.chosen is not None:
            r = self.regions[self.chosen]
            text = (f"{r.name}: {SHAPES[r.shape].lower()}, {self._n_pixels(r):,} pixels. Delete it with Delete, move it with the mouse or the arrow keys. A double click "
                    + ("brings the other traces back." if self.alone else "plots its trace alone."))
            if r.shape == "polygon":
                text += " Click an edge to add a corner."
        elif self.regions:
            text = "Click an ROI to select it, double click it to plot its trace alone. ROIs apply to every channel and are not saved."
        else:
            text = "Choose a shape and draw one or more ROIs on an image. They apply to every channel and are not saved."
            if self.below.isHidden() and (self.ephys.names or any(s.rows for s in (*self.stim_strips.values(), *self.event_strips.values()))):
                text = f"There are other signals and stimulation of this recording: Show traces. {text}"
        self.hint.setText(text)

    def _region_drawn(self, shape, x0, y0, x1, y1):
        region = dragged(self._next_name(), shape, x0, y0, x1, y1, self._rec.layer, self.panels[0].aspect)
        self._add_region(self._as_shown(region, back=True))

    # ------------------------------------------------------------------ cameras with a light path of their own (engine/coregister.py)
    def has_other_cameras(self) -> bool:
        """Widefield channels, which can be from different cameras."""
        return self._is_widefield() and len(self._rec.movies) > 1

    def _is_widefield(self) -> bool:
        rec = self._rec
        return rec is not None and bool(rec.movies) and rec.other is None and self._layout is None and all(m.format == ".wid" for m in rec.movies)

    def words_of(self, suffix: str) -> str:
        return channel_words(self.engine.cfg, suffix)

    def _lay_channels(self) -> None:
        """All channels the same way round, as the first one lies: exactly once they are aligned, so that an ROI has the same outline in all, and until then at least flipped."""
        first = self._first_flip()
        for k, (p, m) in enumerate(zip(self.panels, self._rec.movies)):
            aligned, turned = m.placed is not None, self._turned(k)
            p.lay(coregister.back(m.placed) if aligned else None)
            on = first[0] != turned[0], first[1] != turned[1]  # compared with what the camera has seen
            p.set_flip(*(first if aligned else on), marked=on)
            for b, words in zip(p.flip_btns, ("left to right", "top to bottom")):
                what = "all images, which lie the same way" if k == 0 or aligned else "this image; the first one flips all"
                b.setToolTip(f"Flip {what}, {words}. Highlighted: shown the other way round than the camera has recorded it.\nOnly the view: the files and the traces stay as they are")
            seen = self._rec.movies[0] if aligned else m
            if p.sensor_size != (seen.width, seen.height):
                p.set_sensor_size(seen.width, seen.height)
                self._place(p, seen)
        if self._rec.movies:
            self.thumb.set_flip(*self.panels[0].flip)

        self.aligned_copy.lies_changed()

    def flips_shown(self) -> list[tuple[bool, bool]]:
        """For each channel, as it is on the screen."""
        first = self._first_flip()
        return [first if m.placed is not None else (first[0] != t[0], first[1] != t[1]) for k, m in enumerate(self._rec.movies) for t in [self._turned(k)]]

    def _rig(self) -> str:
        return str(self._rec.meta.get("rig") or ("aligned copies" if OF in self._rec.movies[0].info else ""))

    def _flip_key(self, k: int) -> str:
        """Of a further channel: compared with the first one."""
        first, name = self._rec.movies[0].suffix, self._rec.movies[k].suffix
        return f"{self._rig()}/{name}" + (f" on {first}" if k else "")

    def _chosen_flip(self, k: int) -> tuple[bool, bool] | None:
        chosen = self.engine.cfg["display"].get("flips", {}).get(self._flip_key(k))
        return (bool(chosen[0]), bool(chosen[1])) if isinstance(chosen, (list, tuple)) and len(chosen) == 2 else None

    def _first_flip(self) -> tuple[bool, bool]:
        """As the user has flipped the first channel, else as this setup shows its images."""
        if not self._rec.movies:
            return False, False
        if OF in self._rec.movies[0].info:
            return self._chosen_flip(0) or (False, False)
        return self._chosen_flip(0) or (view_flip(self.engine.cfg) if self._rec.other is None else (False, False))

    def _turned(self, k: int) -> tuple[bool, bool]:
        """How this channel has to be flipped to lie as the first one."""
        if k == 0:
            return False, False
        m = self._rec.movies[k]
        if m.placed is not None:
            return orientation.of(m.placed) or (False, False)
        return self._chosen_flip(k) or self._ways.get(m.suffix) or (False, False)

    def _flip(self, panel, left_right: bool, top_bottom: bool) -> None:
        """For all recordings of this setup. They lie the same way, so the first channel flips all of them, and so does each one that is aligned. Another one by itself: pyRIS
        did not know, or was wrong."""
        k = self.panels.index(panel)
        if self._rec is None or k >= len(self._rec.movies):
            return
        by = self._turned(k) if k == 0 or self._rec.movies[k].placed is not None else self._first_flip()
        if k and self._rec.movies[k].placed is None:
            self._ways_by_hand.add(self._rec.movies[k].suffix)
        key = self._flip_key(0 if self._rec.movies[k].placed is not None else k)
        self.engine.cfg["display"].setdefault("flips", {})[key] = [left_right != by[0], top_bottom != by[1]]
        self._lay_channels()

    def _look_for_ways(self) -> None:
        """Another recording: what is known of its cameras, and a search for the rest. Without the name of a setup it may be another one each time, so it is always looked for."""
        self._stop_ways()
        self._way_search, self._ways, self._ways_by_hand, self._ways_wanted = None, {}, set(), False
        if not self.has_other_cameras() or OF in self._rec.movies[0].info:  # a copy lies right already
            return
        self._ways = orientation.known(self._rig(), self._rec.movies[0].suffix)
        self._ways_wanted = any(m.placed is None and not (self._rig() and (self._chosen_flip(k) or m.suffix in self._ways)) for k, m in enumerate(self._rec.movies) if k)

    def _stop_ways(self) -> None:
        if self._way_search is not None:
            self._way_search.stop()

    def _rests(self) -> bool:
        return self.player.busy() or self.player.gentle()

    def _ways_tick(self) -> None:
        if self._ways_wanted and self._way_search is None and self._rec is not None and not self._rests():
            self._ways_wanted = False
            self._way_search = orientation.Search([m for k, m in enumerate(self._rec.movies) if k == 0 or m.placed is None], self._rests)
        search = self._way_search
        if search is None or not search.done:
            return
        self._way_search = None
        if search.stopped:
            self._ways_wanted = True  # again when nothing is recorded any more
            return
        for k, m in enumerate(self._rec.movies):
            if m.placed is None and m.suffix in search.found and m.suffix not in self._ways_by_hand:
                self.engine.cfg["display"].setdefault("flips", {})[self._flip_key(k)] = list(search.found[m.suffix])
        self._lay_channels()

    def _show_align(self):
        if self.align_window is None:
            with stackcheck.LOADING:
                from .align_window import AlignWindow
            self.align_window = AlignWindow(self)
            self.align_window.aligned.connect(self._aligned)
            join(self, "Align channels", self.align_window)
        self.align_window.open(self._rec)

    def _aligned(self, channels: dict, by: str):
        """From now on the ROIs lie at the same place of the brain in each channel. It is kept beside the recording."""
        rec, first = self._rec, self._rec.movies[0].suffix
        self.player.align(channels)
        for k, m in enumerate(rec.movies):
            if m.suffix in channels:  # it says that better
                self.engine.cfg["display"].get("flips", {}).pop(self._flip_key(k), None)
        self._ways = orientation.known(self._rig(), first)
        self._lay_channels()
        self._draw_regions()
        self._drawn_state = None
        try:
            coregister.write(rec.alignment_file, first, channels, by)
            if channels:
                coregister.remember(str(rec.meta.get("rig") or ""), first, channels)
        except OSError as error:
            self.align_window.said("error", f"In use, but it could not be saved beside the recording: {error}")
            return
        self.align_window.said("ok", "In use, and saved beside the recording" if channels else "Removed. ROIs lie at the same pixels in each channel")

    def _show_auto_rois(self):
        if self.place_window is None:
            with stackcheck.LOADING:
                from .place_window import PlaceWindow
            self.place_window = PlaceWindow(self)
            self.place_window.placed.connect(self._take_placed)
            join(self, "Auto ROIs", self.place_window)
        self.place_window.open(self._rec)

    @property
    def has_placed(self) -> bool:
        return bool(self._placed_names)

    def _take_placed(self, found: list) -> None:
        """The ROIs of a template, in place of those that were placed before. []: only these are taken away. Drawn ones stay."""
        kept = [r for r in self.regions if r.name not in self._placed_names]
        taken = {r.name for r in kept}
        inside = [r if r.name not in taken else replace(r, name=f"{r.name} (template)") for r in found if self._n_pixels(r)]
        self.regions, self._placed_names = kept + inside, {r.name for r in inside}
        if inside:
            self.outlines_btn.setChecked(False)
        self._regions_changed()
        words = f"{len(inside)} ROIs in use" + (f", {len(found) - len(inside)} are outside of the image" if len(inside) < len(found) else "") if found else "The placed ROIs are taken away"
        if inside and self.has_other_cameras() and not self._rec.alignment:
            self.place_window.said("warning", words + ". The channels are not aligned: use Align channels, or they lie beside their place in the other ones")
        else:
            self.place_window.said("ok" if inside or not found else "warning", words)

    def _take_brain_regions(self):
        """In place of those that were taken before."""
        from ..engine.brainmap import regions_of_file
        m = self._rec.movies[0]
        roi = m.sensor_region()
        try:
            found = regions_of_file(self._rec.brain_regions, roi, roi[2] / m.width)
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.problem.emit(f"The regions on the brain cannot be read: {error}")
            return
        names = {r.name for r in found}
        inside = [r for r in found if self._n_pixels(r)]
        self.regions = [r for r in self.regions if r.name not in names] + inside
        self._brain_names = names
        self.outlines_btn.setChecked(False)
        self._regions_changed()
        if len(inside) < len(found):
            self.hint.setText(f"{len(found) - len(inside)} of {len(found)} regions are outside of the recorded region.")

    def _offer_results(self, results) -> None:
        self._results = [r for r in results if r.regions()]
        self.results_btn.setVisible(bool(self._results))
        self.results_btn.setText("ROIs of " + ", ".join(dict.fromkeys(r.program for r in self._results)))

    def _take_results(self) -> None:
        """In place of those that were taken before; drawn ones stay."""
        several, found = len(self._results) > 1, []
        for r in self._results:
            found += [replace(region, name=f"{r.program} {region.name}") if several else region for region in r.regions()]
        self.regions = [r for r in self.regions if r.name not in self._result_names] + [r for r in found if self._n_pixels(r)]
        self._result_names = {r.name for r in found}
        self.outlines_btn.setChecked(False)
        self._regions_changed()

    def _next_name(self):
        return next_name([r for rs in (self.regions, *self._other_layers.values()) for r in rs if not _was_found(r)])

    def _polygon_drawn(self, corners):
        if len(corners) < 3:
            self.hint.setText("A polygon needs at least 3 corners. Click them on the image, double click the last.")
            return
        self._add_region(self._as_shown(Region.polygon(self._next_name(), corners, self._rec.layer), back=True))

    def _add_region(self, region):
        if not self._n_pixels(region):
            self.hint.setText("That ROI holds no pixels. Draw it again on the image.")
            return
        self.regions.append(region)
        self._regions_changed(select=len(self.regions) - 1)

    def _n_pixels(self, region) -> int:
        m = self._rec.movies[0]
        return int(region.mask(m.height, m.width, m.stamp)[2].sum())

    def _region_moved(self, i, x, y, size):
        region = self._as_shown(reshaped(self._as_shown(self.regions[i]), x, y, size), back=True)
        # after the mouse handler of the moved item has returned, because its item is replaced
        QtCore.QTimer.singleShot(0, lambda: self._change_region(i, region))

    def _change_region(self, i, region):
        if i >= len(self.regions) or not self._n_pixels(region):  # it would be off the image
            return self._draw_regions()
        self.regions[i] = region
        self._regions_changed(select=i)

    def _select(self, i):
        self.chosen = i if i is not None and i < len(self.regions) else None
        before, self.alone = self.alone, self.alone and self.chosen is not None
        self._show_hint()
        self._draw_regions()
        self._set_enabled()
        if len(self.regions) > MANY or before:
            self._draw_traces()

    def _clicked(self, i):
        """On this ROI, or beside them: None. While one is plotted alone, that is the next one, or all are again."""
        if not self.outlines_btn.isChecked():
            self._was_alone = self.chosen if self.alone else None
            self._select(i)

    def _clicked_twice(self, i):
        """Only the trace of this ROI. If it was alone before: all again."""
        if i is not None and not self.outlines_btn.isChecked():
            self.alone = i != self._was_alone
            self._select(i if self.alone else None)
            self._draw_traces()

    def _hide_outlines(self, on):
        """Only the images, to see what is under the outlines."""
        self.outlines_btn.setChecked(on)
        if on and self._drawing:
            self._set_drawing(None)
        self._select(self.chosen)

    def _with_traces(self) -> list[int]:
        """Of many ROIs: the drawn ones and the selected one, or else the first of those that were found. Nobody can tell 200 curves apart."""
        if self.alone:
            return [self.chosen]
        if len(self.regions) <= MANY:
            return list(range(len(self.regions)))
        found = [i for i, r in enumerate(self.regions) if _was_found(r) or r.name in self._brain_names or r.name in self._placed_names or r.name in self._result_names]
        some = found[:MANY // 2] if self.chosen is None else []
        return [i for i in range(len(self.regions)) if i == self.chosen or i in some or i not in found]

    def _delete_region(self):
        if self.chosen is not None:
            del self.regions[self.chosen]
            self._regions_changed()

    def _delete_all(self):
        self.regions.clear()
        self._regions_changed()

    def _regions_changed(self, select=None):
        self._select(select)
        self.player.set_regions([Region(**vars(r)) for r in self.regions if not self._waits(r)])
        self._drawn_state = None
        self._draw_traces()
        self._place_traces()

    # ------------------------------------------------------------------ the panel under the images
    def _wants_traces(self) -> bool:
        """There is something to plot: ROIs that were drawn or found on images with a time series, or a recording without images, which is nothing but signals."""
        if self._rec is None:
            return False
        return not self._rec.movies or bool(self.regions) and (self._layout is None or self._layout.timed)

    def _traces_wanted(self, on: bool):
        self._fold = None if on == self._wants_traces() else on
        self._place_traces()

    def _place_traces(self):
        """Without its traces the images have all the room."""
        on = self._wants_traces()
        if self._rec is not None and self._rec.movies and self._fold is not None:
            on = self._fold
        self.traces_btn.setChecked(on)
        if on == self.below.isHidden():
            self.below.setVisible(on)
            self.ephys.show()
            QtCore.QTimer.singleShot(0, self, self.ephys._want)  # once its plots have their size: as many samples as fit into it
            self._show_hint()

    def _draw_regions(self, *_):
        regions = [] if self.outlines_btn.isChecked() else self._shown_regions()
        for p in self.panels:
            # while drawing, regions stay where they are, so that a new one can start inside another
            p.set_targets(regions, self.chosen, editable=self._drawing is None, on_moved=self._region_moved)

    # ------------------------------------------------------------------ traces
    def _draw_traces(self):
        rec = self._rec
        if rec is None:
            return
        if not rec.movies:
            first = "Only the behaviour camera has recorded images" if self.cameras.cameras else "This recording has no images"
            self.trace_status.set("idle", f"{first}. Everything else of it is below{'' if rec.other else ', in line with the start trigger'}.")
            return
        some = self._with_traces()
        traces = {(k, i): self.player.trace(k, self.regions[i]) for k in range(len(rec.movies)) for i in some}
        state = self.alone, *((key, None if t is None else (t.count, t.error)) for key, t in traces.items())
        if state == self._drawn_state:
            return
        self._drawn_state = state
        spikes = self.spikes.of_traces(traces, self._step, rec.fps) if self.spikes.on else {}
        if self.spikes.later:
            self._drawn_state = None
        for key in [key for key in self.curves if key[:2] not in traces]:
            self.plots[key[0], key[2]].removeItem(self.curves.pop(key))
        for (k, i), t in traces.items():
            at = np.zeros(0, int) if t is None else np.flatnonzero(t.done[::self._step]) * self._step
            mean = t.values[at] if len(at) else np.zeros(0)
            for kind, y in (("mean", mean), ("dff", divide_by_median(mean)), ("spikes", spikes.get((k, i), np.zeros(0)))):
                if (k, kind) not in self.plots:
                    continue
                curve = self.curves.get((k, i, kind))
                if curve is None:
                    curve = self.curves[k, i, kind] = theme.add_trace(self.plots[k, kind], plot_pen(i))
                curve.setData(at[:len(y)] / rec.fps, y)
        for plot in self.plots.values():
            plot.enableAutoRange(axis="y")
        self.ephys.images_changed()
        known = [t for t in traces.values() if t is not None]
        if not self.regions:
            self.trace_status.set("idle", "Draw an ROI on the image to plot its activity.")
        elif any(t.error for t in known):
            self.trace_status.set("error", next(t.error for t in known if t.error))
        elif any(self._waits(self.regions[i]) for i in some):
            self.trace_status.set("active", "The traces of the cells that were found are read as soon as it is known how the animal has moved.", busy=True)
        elif len(known) == len(traces) and not any(t.missing(self._step) for t in known):
            blank = sum(int(m.blank.sum()) for m in rec.movies)
            which = "every frame" if self._step == 1 else f"1 of every {self._step} frames"
            text = f"Mean raw pixel value (counts) of each ROI, {which}. ΔF/F: that mean divided by its median."
            if blank:
                text += f" {blank} blank frames (triggers without a frame) are left out."
            if self.alone and len(self.regions) > 1:
                name = self.regions[self.chosen].name
                text = f"Only {name} is plotted, of {len(self.regions)} ROIs. Click another one to see its trace; a double click on {name} brings the others back. {text}"
            elif len(some) < len(self.regions):
                text += f" {len(some)} of {len(self.regions)} ROIs are plotted: click one on the image to see its own."
            self.trace_status.set("ok", text)
        else:
            total = sum(len(range(0, rec.movies[k].n, self._step)) for k, _i in traces)
            read = sum(np.count_nonzero(t.done[::self._step]) for t in known)
            self.trace_status.set("active", f"Reading the traces: {read:,} of {total:,} "
                                            "frames. The curves fill in as they are read.", busy=True)

    @staticmethod
    def _waiting_text(recording, n_files):
        if not recording:
            return "A calibration is running. The data viewer waits until it has finished."
        if n_files:
            return "The data viewer waits: the recording needs the disk and the computer now."
        return "A recording is running. Its files can be played as soon as each one is finished."

    def _depth_text(self, index: int) -> str:
        if self._layout is None:
            return ""
        stack, depth = self._layout.places(index)
        return f"  depth {depth + 1} of {len(self._layout.z_um)}" if stack < self._layout.stacks else ""

    # ------------------------------------------------------------------ timer
    def _set_enabled(self):
        busy = self.player.busy()
        ready = self._rec is not None and not busy
        for w in (self.layer, self.play_btn, self.slider, self.frame_box, self.speed, self.keep, self.show_images, self.lines_box, *self.shape_btns.values()):
            w.setEnabled(ready)
        self.average.setEnabled(ready and not self._depths)
        self.delete_btn.setEnabled(ready and self.chosen is not None and not self.outlines_btn.isChecked())
        for w in (self.delete_all_btn, self.outlines_btn):
            w.setEnabled(ready and bool(self.regions))
        self.picture_btn.setVisible(self.picture is not None)
        self.picture_btn.setEnabled(ready)
        self.table.setEnabled(not busy)
        for w in (self.file_btn, self.refresh_btn):
            w.setEnabled(not busy and self.engine.state != "recording")

    def _show_in(self, panel, m, image, x, y, skip: int = 0) -> None:
        """x, y: by so much beside its place."""
        place = [0, 0, m.width, m.height]
        if self._straight is not None and not skip:
            roi = m.sensor_region()
            image, at = self._straight.image(image, tuple(roi))
            place = [at[0] - roi[0], at[1] - roi[1], *at[2:]]
        panel.show_frame(image, [place[0] + x, place[1] + y - skip, place[2], place[3] + skip], 1, skip=skip)

    def _draw_image(self, k):
        """Of this channel: the frame on screen, or the image of the whole recording. In that one the movement of the animal is corrected."""
        m, panel, frame, index = self._rec.movies[k], self.panels[k], self._frames[k], self._loaded
        if self.picture_btn.isChecked() and self.picture[0] == k:
            _, image, self._frame_text[k] = self.picture
            self._show_in(panel, m, image, 0, 0)
            panel.follow(None)
            return
        skip = len(frame) - m.height  # lines of the flyback, if they are shown
        y, x = (0, 0) if self._moved is None else self._moved[index]
        mean, sharp = self.deconvolve.image(k, index, frame) or (None, False)
        if mean is not None:  # its depths are in line already
            frame, skip, y, x = mean, 0, 0, 0
        self._show_in(panel, m, frame, x, y, skip)
        panel.follow(index)
        first = self.player.averaged_from(index)
        if mean is not None:
            now = f"mean of {self._layout.frames} frames"
        else:
            now = f"frame {index + 1}" if first == index else f"mean of frames {first + 1} to {index + 1}"
        self._frame_text[k] = now + self._depth_text(index) + ("  deconvolved" if sharp else "  blank" if mean is None and first == index and m.blank[index] else "")

    def _tick(self):
        if not seen(self):  # its last part went back while another page is open
            self._pause()
            return self.timer.stop()
        for text in self.player.take_errors():
            self.problem.emit(text)
            if self._rec is None and not self.player.opening:
                self._say("error", text)
                self._clear()
        self._ways_tick()
        busy = self.player.busy()
        recording = self.engine.state == "recording"
        n_files = len(self.engine.finished_files()) if recording else 0
        ended = self._was_recording and not recording
        if (busy, recording, n_files) != (self._was_busy, self._was_recording, self._n_files):
            was, self._was_busy = self._was_busy, busy
            if recording != self._was_recording or n_files != self._n_files:
                self._was_recording, self._n_files = recording, n_files
                if ended and self.folder and self.engine.cfg["display"].get("playback_after_recording"):  # the new one is to be seen
                    self.choose_folder("")
                self.refresh(look=not self.folder)  # a file finished in between is listed, never opened by itself
            self._set_enabled()
            self._drawn_state = None
            self._waits_with = self._waiting_text(recording, n_files) if busy else ""
            self._show_hint()
            if busy:
                self._pause()
                self.trace_status.set("idle", self._waits_with)
            elif self._rec is None:
                self.trace_status.set("idle", "Draw an ROI on the image to plot its activity.")
            if ended or (was and not busy and not recording):
                self._open_newest()
        if self.files.words.busy() and self.ephys.look and self.ephys.look.done:
            self.files.set_files([])  # none were found; if some were, they come with the next look at it
        if (held := self.player.hold()) != self._held:
            self._held = held
            if held:
                self._pause()
            if self._rec is None and self.player.opening:
                self._say("active", "This recording is on a linked computer. It is opened when the recording that runs there has ended." if held else "Opening", busy=True)
        self._linked_answered()
        kind, words, more = ("busy", self.LOOKING, "") if self._elsewhere.looking() else \
            self.ephys.linked.words() if self.ephys.with_linked else ("", "", "")
        if (kind, words, more) != self._far_words:
            self._far_words = kind, words, more
            self.far_status.set(kind, words)
            self.far_status.setToolTip(more)
        if (far := self._elsewhere.take()) is not None and far != self._far:
            self._far = far
            if not recording:
                self.refresh(look=False)
                self._listed = True
        if (found := self.listing.take()) is not None and self.folder:
            self._in_folder = found
            if not recording:
                self.refresh(look=False)
        self._tell_folder()
        rec = self.player.recording
        if rec is not None and rec is not self._rec:
            self._opened(rec)
        if self._more_there and self._listed and not self.player.opening:  # one that was being opened meanwhile did not have it all yet
            self._more_of_this()
        if self._rec is not None and self._layout is not None:
            self._check_stack()
            self.deconvolve.tick()
            self._offer(self.stack_btn, self.stack_window, STACK_TIP)
            self._offer(self.hologram_btn, self.hologram_window, HOLOGRAM_TIP)
        if self._rec is not None:
            self._offer(self.fret_btn, self.fret_window, FRET_TIP)
            self._offer(self.lifetimes_btn, self.lifetimes_window, LIFETIMES_TIP)
            self._offer(self.eeg_btn, self.eeg_window, EEG_TIP)
            self._offer(self.human_brain_btn, self.brain_window, BRAIN_TIP)
        if self._rec is not None and self._layout is None:
            self._offer(self.cells_btn, self.cells_window, CELLS_TIP)
            self._offer(self.frap_btn, self.frap_window, FRAP_TIP)
            self._offer(self.align_btn, self.align_window, ALIGN_TIP)
            self._offer(self.place_btn, self.place_window, PLACE_TIP)
            if self._cells_later and self.cells_btn.isEnabled():
                self._find_cells(self._rec)
        if self._rec is None or busy:
            return
        if self.player.line_shift is not self._lines_said:
            self._lines_said = self.player.line_shift
            self._name_lines()
        if self._play_from is not None:
            t0, i0 = self._play_from
            if self._depths:
                k = self._depth_at(i0) + int((time.perf_counter() - t0) * DEPTHS_PER_S * self.speed.currentData())
                self._go(self._depths[min(k, len(self._depths) - 1)])
                if k >= len(self._depths):
                    self._pause()
        if self._play_from is not None and not self._depths:
            at = min(i0 + (time.perf_counter() - t0) * self._rec.fps * self.speed.currentData(), self._rec.n - 1)
            self._go(min(int(at) // self._step * self._step, self._last()))
            self.cameras.go(self._rec.time(at))  # all of its images, also between the frames that are left out
            if at >= self._rec.n - 1:
                self._pause()
        self.cameras.tick()
        got = self.player.take_frames()
        if got is not None:
            self._loaded, frames = got
            self._frames.update(frames)
            self._straighten(draw=False)  # another depth of a z series has another one
            for k in frames:
                self._draw_image(k)
        part = self.player.median_progress()
        waiting = "" if part is None else f"  ΔF/F: median image {100 * part:.0f} %"
        if (part := self.player.average_progress()) is not None:
            waiting += f"  averaging {100 * part:.0f} %"
        for k, text in self._frame_text.items():
            self.panels[k].info.setText(text + waiting)
        now = time.perf_counter()
        if now - self._plot_t > 0.25:
            self._plot_t = now
            self.ephys.tick()
            self._draw_traces()
            self.responses.tick()
