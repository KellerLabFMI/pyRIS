"""Playback page: play a finished recording and plot the mean activity of drawn regions.

All reading is done by engine.player (engine/playback.py) in background threads; this page asks
for frames and traces on a timer. While a recording runs, playback waits.
"""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from ..engine.config import resolve_path
from ..engine.files import recording_folders, stack_id_of
from ..engine.playback import MEDIAN_FRAMES, Region, divide_by_median, find_recordings
from ..engine.stim.rows import rows_of_files
from ..engine.twophoton.settings import channel_words
from labstyle import SIZE, icon, plot_pen

from . import theme
from .detach import mark, seen
from .ephys_traces import EphysTraces
from .image_panel import ImagePanel, RoiThumbnail, view_flip
from .recording_list import RecordingsPanel
from .regions import SHAPES, RoiHands, delete_buttons, dragged, next_name, reshaped, shape_buttons
from .stim_trace import StimStrip, StimSwitch

SPEEDS = (0.1, 0.25, 0.5, 1, 2, 5, 10, 20, 50, 100)
KINDS = ("mean", "dff")  # the two plots of every channel
BELOW = 100  # row under the plots of all channels
KEEP_PERCENT = (100, 50, 25, 10, 5, 2, 1)  # of the frames; 1 % is the default


class PlaybackPage(QtWidgets.QWidget):
    problem = QtCore.Signal(str)
    color_chosen = QtCore.Signal(str, str)  # channel, colour
    opened = QtCore.Signal()  # a recording is shown; there may be new images and plots

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.player = engine.player
        self.regions: list[Region] = []
        self._other_layers: dict[int, list] = {}  # ROIs on the piezo layers that are not on screen
        self._step = 100  # every step-th frame is played and used for the traces
        self._drawing = None  # shape being drawn; stays on until switched off
        self._rec = None  # the recording on screen
        self._entries: list[dict] = []
        self._newest = None
        self._index = 0
        self._play_from = None  # (time, frame) while playing
        self._was_busy = None
        self._was_recording = False
        self._n_files = 0  # finished files of the running recording
        self._drawn_state = None
        self._plot_t = 0.0
        self._frames: dict = {}  # on screen
        self._shown = None  # ((folder, base), layer) of the ROIs
        self._frame_text: dict[int, str] = {}  # panel number -> what its image is
        gap = SIZE["gap"]
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(gap)

        # ---- left: recordings
        left = QtWidgets.QWidget()
        left.setFixedWidth(400)
        ll = QtWidgets.QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(gap)
        lay.addWidget(left)
        p = RecordingsPanel(("name", "saved", "channels"), "The last ones in the save folder, newest first", kind="Recent recordings",
                            choose=True)
        body = theme.body_layout(p)
        self.table = p.table
        self.table.itemSelectionChanged.connect(self._row_chosen)
        row = QtWidgets.QHBoxLayout()
        self.refresh_btn = QtWidgets.QPushButton("Refresh list")
        self.refresh_btn.setIcon(icon("arrow-clockwise"))
        self.refresh_btn.clicked.connect(self.refresh)
        self.file_btn = QtWidgets.QPushButton("Open file")
        self.file_btn.setIcon(icon("folder-open"))
        self.file_btn.clicked.connect(self._choose_file)
        row.addWidget(self.refresh_btn)
        row.addWidget(self.file_btn)
        row.addStretch(1)
        body.addLayout(row)
        ll.addWidget(p)

        # ---- right: status, images, transport, traces
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(gap)
        lay.addLayout(right, 1)
        self.status = theme.Status()
        self.name = theme.RecordingName()
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(gap)
        row.addWidget(self.name, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.status, 1)
        right.addLayout(row)
        self._say("idle", "No recording open. Choose one in the list, or use Open file.")
        self.images = QtWidgets.QHBoxLayout()
        self.images.setSpacing(gap)
        right.addLayout(self.images, 3)
        self.panels: list[ImagePanel] = []
        right.addWidget(self._build_rois())

        bar = QtWidgets.QHBoxLayout()
        bar.setSpacing(gap)
        self.play_btn = QtWidgets.QPushButton("Play")
        self.play_btn.setIcon(icon("play"))
        self.play_btn.clicked.connect(self._toggle_play)
        bar.addWidget(self.play_btn)
        # slider plus number box; the range changes with every recording and both follow playback
        self.slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.slider.valueChanged.connect(lambda v: self._go(self._snap(v), by_hand=True))
        bar.addWidget(self.slider, 1)
        bar.addWidget(theme.label("Frame"))
        self.frame_box = QtWidgets.QSpinBox()
        self.frame_box.setKeyboardTracking(False)
        self.frame_box.setMinimumWidth(90)
        self.frame_box.valueChanged.connect(lambda v: self._go(v - 1, by_hand=True))
        bar.addWidget(self.frame_box)
        self.time_label = theme.label("", "numbers")
        self.time_label.setMinimumWidth(170)
        bar.addWidget(self.time_label)
        self.layer_label = theme.label("Layer")
        self.layer = QtWidgets.QComboBox()
        self.layer.setToolTip("Piezo layer. Each layer has its own ROIs.")
        self.layer.currentIndexChanged.connect(self._layer_chosen)
        for w in (self.layer_label, self.layer):
            w.hide()
            bar.addWidget(w)
        bar.addWidget(theme.label("Downsample to"))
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
        self.speed.currentIndexChanged.connect(self._speed_changed)
        bar.addWidget(self.speed)
        right.addLayout(bar)

        self.trace_status = theme.Status()
        self.trace_status.set("idle", "Draw an ROI on the image to plot its activity.")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(gap)
        row.addWidget(self.trace_status, 1)
        row.addWidget(theme.label("Images"))
        self.show_images = QtWidgets.QComboBox()
        self.show_images.addItem("Counts", False)
        self.show_images.addItem("ΔF/F", True)
        self.show_images.setAccessibleName("Images")
        self.show_images.setToolTip("ΔF/F: every pixel divided by its own median over the recording (baseline is 1), "
                                    f"from {MEDIAN_FRAMES} frames spread over it. The files are not changed.")
        self.show_images.currentIndexChanged.connect(
            lambda _i: self.player.show_dff(self.show_images.currentData()))
        row.addWidget(self.show_images)
        row.addWidget(theme.label("Traces"))
        self.show_kind = QtWidgets.QComboBox()
        for text, kinds in (("ΔF/F", ("dff",)), ("Mean", ("mean",)), ("Mean and ΔF/F", KINDS)):
            self.show_kind.addItem(text, kinds)
        self.show_kind.setToolTip("ΔF/F: the mean of the ROI divided by its own median over the recording "
                                  "(baseline is 1), as in the metafiles")
        self.show_kind.currentIndexChanged.connect(self._show_plots)
        row.addWidget(self.show_kind)
        self.stim_switch = StimSwitch(self.engine.cfg, self)
        row.addWidget(self.stim_switch.button())
        self.ephys = EphysTraces(self)
        row.addWidget(self.ephys.below_btn)
        row.addWidget(self.ephys.over_btn)
        right.addLayout(row)
        self.plots_box = QtWidgets.QGridLayout()  # one row per channel: mean, ΔF/F
        self.plots_box.setSpacing(4)
        self.plots_box.addWidget(self.ephys.row, BELOW + 1, 0, 1, len(KINDS))
        lower = QtWidgets.QHBoxLayout()
        lower.setSpacing(gap)
        lower.addLayout(self.plots_box, 1)
        self.thumb = RoiThumbnail()  # one for all channels
        self.thumb.hide()
        lower.addWidget(self.thumb, 0, QtCore.Qt.AlignmentFlag.AlignBottom)
        right.addLayout(lower, 2)
        self.stim_strips: dict[str, StimStrip] = {}  # one per kind, below the plots of all channels
        self.plots: dict[tuple, pg.PlotWidget] = {}  # (channel number, kind)
        self.cursors: list[pg.InfiniteLine] = []
        self.curves: dict = {}

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self._name_keep()
        self.keep.setCurrentIndex(KEEP_PERCENT.index(1))
        self._keep_changed()
        self._set_enabled()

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
        self.delete_btn, self.delete_all_btn = delete_buttons(self._delete_region, self._delete_all)
        self.hands = RoiHands(self, lambda: self.regions, lambda: self.chosen, self._select, self._change_region, self._delete_region)
        for w in (*self.shape_btns.values(), self.delete_btn, self.delete_all_btn):
            row.addWidget(w)
        self.hint = theme.ElidedLabel()
        row.addWidget(self.hint, 1)
        return box

    def update_colors(self):
        for p in self.panels:
            p.set_color(theme.channel_color(self.engine.cfg, p.channel))

    def _say(self, kind: str, text: str, base: str = "") -> None:
        """The line above the images. base: the recording it is about, with its stack ID to copy."""
        number = stack_id_of(base)
        self.name.set(base, () if number is None else (number,))
        self.name.setVisible(bool(base))
        self.status.set(kind, text)

    # ------------------------------------------------------------------ recordings
    def showEvent(self, ev):
        super().showEvent(ev)
        self.timer.start(33)
        self.look()

    def look(self):
        """The page was chosen: the list as it is now, and a new recording."""
        self.refresh()
        if self.engine.state not in ("recording", "calibrating"):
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
        """A new recording since the last visit is opened by itself."""
        if self._entries and self._entry_key(self._entries[0]) != self._newest:
            self._newest = self._entry_key(self._entries[0])
            self.table.selectRow(0)

    def refresh(self):
        folders = recording_folders(self.engine.cfg)
        recording = self.engine.state == "recording"
        # while recording only its own finished files are offered, and no folder is searched
        self._entries = self.engine.finished_files() if recording else find_recordings(folders)
        shown = (str(self._rec.folder), self._rec.base) if self._rec else None
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.set_recordings([{"base": e["base"], "stack_id": stack_id_of(e["base"]), "saved": e["modified"],
                                    "channels": e["channels"]} for e in self._entries])
        for i, e in enumerate(self._entries):
            if self._entry_key(e) == shown:
                self.table.selectRow(i)
        self.table.blockSignals(False)
        if not self._entries and self._rec is None and not recording:
            self._say("idle", f"No recordings in {' or '.join(map(str, folders))}. Use Open file for another folder.")

    def _row_chosen(self):
        rows = self.table.selectionModel().selectedRows()
        if rows:
            self.open(self._entries[rows[0].row()])

    def _choose_file(self):
        folder = str(resolve_path(self.engine.cfg, self.engine.cfg["save_folder"]))
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open recording", folder, "Recordings (*.wid *.h5 *.bin *.tif)")
        if path:
            self.table.clearSelection()
            self.open(path)

    def open(self, source):
        self._pause()
        try:
            self.player.open(source)
        except RuntimeError as error:
            self._say("idle", str(error))
            return
        self._rec = None
        name = source["base"] if isinstance(source, dict) else Path(source).name
        self._say("idle", f"Opening {name}")
        self._set_enabled()

    def _layer_chosen(self, i):
        if self._rec is not None and i not in (-1, self._rec.layer):
            self.open({**self._rec.entry, "layer": i})

    def _show_layer(self, rec):
        """The ROIs of this piezo layer; those of the others wait."""
        same = self._shown is not None and self._shown[0] == (str(rec.folder), rec.base)
        if same and self._shown[1] != rec.layer:
            self._other_layers[self._shown[1]] = self.regions
            self.regions = self._other_layers.pop(rec.layer, [])
        elif not same:
            self._other_layers = {}
            self.regions = [replace(r, layer=rec.layer) for r in self.regions]
        self._shown = ((str(rec.folder), rec.base), rec.layer)
        self.layer.blockSignals(True)
        self.layer.clear()
        self.layer.addItems([f"{k + 1} of {rec.layers}" for k in range(rec.layers)])
        self.layer.setCurrentIndex(rec.layer)
        self.layer.blockSignals(False)
        for w in (self.layer, self.layer_label):
            w.setVisible(rec.layers > 1)
        two_photon = rec.movies[0].full_field() is not None
        if two_photon and rec.n / self._step < 200:  # a short one is shown with more of its frames
            fits = [i for i in range(self.keep.count()) if rec.n / self.keep.itemData(i) >= 200]
            self.keep.setCurrentIndex(max(fits, default=0))

    def _opened(self, rec):
        self._rec = rec
        self._show_layer(rec)
        n = len(rec.movies)
        w, h = rec.movies[0].width, rec.movies[0].height
        while len(self.panels) < n:
            panel = ImagePanel("", (w, h))
            panel.roi_drawn.connect(self._region_drawn)
            panel.polygon_drawn.connect(self._polygon_drawn)
            panel.color_chosen.connect(self.color_chosen)
            self.hands.add(panel)
            self.panels.append(panel)
            self.images.addWidget(panel, 1)
        for k in range(n):
            for kind in KINDS:
                if (k, kind) not in self.plots:
                    self._add_plot(k, kind)
        for k, panel in enumerate(self.panels):
            panel.setVisible(k < n)
            if k < n:
                m = rec.movies[k]
                panel.title.setText(channel_words(self.engine.cfg, m.suffix))
                panel.set_channel(m.suffix, theme.channel_color(self.engine.cfg, m.suffix))
                panel.set_aspect(m.aspect)
                panel.set_sensor_size(m.width, m.height)
                panel.set_flip(*view_flip(self.engine.cfg))
                for kind, words in zip(KINDS, ("mean", "ΔF/F")):
                    self.plots[k, kind].setLabel("left", f"{m.suffix} {words}")
                    self.plots[k, kind].part_name = f"{m.suffix} {words}"
                    self.plots[k, kind].showAxis("bottom", k == n - 1)
        self.ephys.open(rec)
        self._show_plots()
        self._show_stim()
        place = rec.movies[0].sensor_region()
        full = rec.movies[0].full_field() or (self.engine.sensor.width, self.engine.sensor.height)
        skip = getattr(rec.movies[0], "skip", 0)  # the thumbnail begins below the flyback, too
        if place and skip:
            place, full = (place[0], place[1] - skip, *place[2:]), (full[0], full[1] - skip)
        self.thumb.set_flip(*view_flip(self.engine.cfg))
        self.thumb.clear()
        self.thumb.set_roi(place, full, rec.movies[0].aspect)
        self.thumb.setVisible(place is not None)  # older files do not say where the region was
        self.thumb.feed_from(self.panels[0], self.panels)
        if any(not (0 <= r.x < w and 0 <= r.y < h) for r in self.regions):
            self.regions = []  # drawn on a recording with a larger frame
        for box, lo, hi in ((self.slider, 0, rec.n - 1), (self.frame_box, 1, rec.n)):
            box.blockSignals(True)
            box.setRange(lo, hi)
            box.blockSignals(False)
        self._set_drawing(self._drawing)  # also on new images; a polygon begun on the old ones is dropped
        self._name_keep()
        self._frames = {}
        self._index = -1
        self._go(0)
        for plot in self.plots.values():
            plot.setXRange(0, rec.n / rec.fps, padding=0.01)
        rate = f"{rec.fps:.5g} Hz" if rec.rate_known else "frame rate unknown, times are frame numbers"
        text = f"{rec.n:,} frames, {rec.n / rec.fps:.1f} s, {rate}, {w} x {h} px"
        if rec.mouse:
            text += f", mouse {rec.mouse}"
        if problems := [*rec.problems, *filter(None, [self._problem_of_stim])]:
            self._say("error", text + ". Problems in this recording: " + "; ".join(problems), rec.base)
        else:
            self._say("ok", text, rec.base)
        self._regions_changed()
        self.opened.emit()

    def _show_plots(self):
        n = len(self._rec.movies) if self._rec else 0
        for (k, kind), plot in self.plots.items():
            plot.setVisible(k < n and kind in self.show_kind.currentData())
        for c, kind in enumerate(KINDS):
            if kind in self.stim_strips:
                self.stim_strips[kind].allowed(kind in self.show_kind.currentData())
            self.plots_box.setColumnStretch(c, int(kind in self.show_kind.currentData()))
        self.ephys.show()

    def _show_stim(self):
        rec = self._rec
        try:
            rows = rows_of_files((rec.records, rec.folder), rec.base, self.engine.stim.modules, self.engine.cfg) + self.ephys.stim_rows(rec)
        except (OSError, ValueError) as error:
            rows = []
            self._problem_of_stim = f"the stimulation cannot be read: {error}"
        else:
            self._problem_of_stim = ""
        for strip in self.stim_strips.values():
            strip.set_rows(rows)

    def _add_plot(self, k, kind):
        plot = pg.PlotWidget()
        plot.setMinimumHeight(90)
        plot.setLabel("bottom", "Time (s)")
        plot.getPlotItem().getAxis("left").setWidth(70)
        plot.setClipToView(True)
        plot.setDownsampling(auto=True, mode="peak")
        plot.setMenuEnabled(False)
        plot.setMouseEnabled(x=True, y=False)
        cursor = pg.InfiniteLine(0, angle=90, movable=True, pen=pg.mkPen(theme.current().text2, width=1))
        cursor.sigDragged.connect(lambda line: self._go_time(line.value()))
        plot.addItem(cursor, ignoreBounds=True)
        plot.scene().sigMouseClicked.connect(lambda ev, p=plot: self._plot_clicked(ev, p))
        if self.plots:
            plot.setXLink(self.plots[0, KINDS[0]])
        if k == 0:
            below = self.ephys.add_plot(kind, plot)
            below.scene().sigMouseClicked.connect(lambda ev, p=below: self._plot_clicked(ev, p))
            self.cursors.append(pg.InfiniteLine(0, angle=90, movable=True, pen=cursor.pen))
            self.cursors[-1].sigDragged.connect(lambda line: self._go_time(line.value()))
            below.addItem(self.cursors[-1], ignoreBounds=True)
            self.plots_box.addWidget(below, BELOW + 2, KINDS.index(kind))
            self.plots_box.setRowStretch(BELOW + 2, 1)
        self.plots[k, kind] = mark(plot, "Traces")
        self.cursors.append(cursor)
        if k == 0:
            self.stim_strips[kind] = StimStrip(plot, self.stim_switch)
            self.plots_box.addWidget(self.stim_strips[kind], BELOW, KINDS.index(kind))
        self.plots_box.addWidget(plot, k, KINDS.index(kind))
        self.plots_box.setRowStretch(k, 1)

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
        self._index = index
        for w, v in ((self.slider, index), (self.frame_box, index + 1)):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)
        t = index / rec.fps
        self.time_label.setText(f"{t:.2f} / {rec.n / rec.fps:.2f} s")
        for c in self.cursors:
            c.setValue(t)
        self.player.request(index)

    def _snap(self, index: float) -> int:
        """The nearest frame that is kept with the chosen downsampling."""
        return min(int(round(index / self._step)) * self._step, self._last())

    def _last(self) -> int:
        return (self._rec.n - 1) // self._step * self._step if self._rec else 0

    def _name_keep(self):
        for i, pct in enumerate(KEEP_PERCENT):
            text = f"{pct}%" if pct < 100 else "100% (all frames"
            if self._rec is not None and self._rec.rate_known:
                rate = f"{self._rec.fps / self.keep.itemData(i):.3g} Hz"
                text = f"{pct}% ({rate})" if pct < 100 else f"{text}, {rate})"
            elif pct == 100:
                text += ")"
            self.keep.setItemText(i, text)

    def _keep_changed(self):
        self._step = int(self.keep.currentData())
        self.slider.setSingleStep(self._step)
        self.slider.setPageStep(10 * self._step)
        self.frame_box.setSingleStep(self._step)
        self.player.set_step(self._step)
        self._drawn_state = None
        if self._rec is not None:
            self._go(self._snap(self._index), by_hand=True)
            self._draw_traces()

    def _go_time(self, t: float):
        if self._rec is not None:
            self._go(self._snap(t * self._rec.fps), by_hand=True)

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
        if self._index >= self._last():
            self._go(0)
        self._play_from = (time.perf_counter(), self._index)
        self.play_btn.setText("Pause")
        self.play_btn.setIcon(icon("pause"))

    def _pause(self):
        self._play_from = None
        self.play_btn.setText("Play")
        self.play_btn.setIcon(icon("play"))

    def _speed_changed(self):
        if self._play_from is not None:
            self._play_from = (time.perf_counter(), self._index)

    # ------------------------------------------------------------------ regions
    def _set_drawing(self, shape):
        """Drawing stays on for any number of regions until it is switched off."""
        self._drawing = shape
        for s, b in self.shape_btns.items():
            b.setChecked(s == shape)
        for p in self.panels:
            p.start_drawing(shape) if shape else p.stop_drawing()
        self._draw_regions()
        self._show_hint()

    def _show_hint(self):
        if self._drawing == "polygon":
            text = ("Click the corners on an image, double click the last one to finish. Right click takes back a "
                    "corner. Click the button again to stop drawing.")
        elif self._drawing:
            how = "from corner to corner" if self._drawing == "rect" else "from the centre outwards"
            text = f"Drag on an image {how}, as often as you like. Click the button again to stop drawing."
        elif self.chosen is not None and self._rec:
            r = self.regions[self.chosen]
            text = f"{r.name}: {SHAPES[r.shape].lower()}, {self._n_pixels(r):,} pixels. Move it with the mouse or the arrow keys, delete it with Delete."
            if r.shape == "polygon":
                text += " Click an edge to add a corner."
        elif self.regions:
            text = "Click an ROI to select it. ROIs apply to every channel and are not saved."
        else:
            text = "Choose a shape and draw one or more ROIs on an image. They apply to every channel and are not saved."
        self.hint.setText(text)

    def _region_drawn(self, shape, x0, y0, x1, y1):
        self._add_region(dragged(self._next_name(), shape, x0, y0, x1, y1, self._rec.layer, self._rec.movies[0].aspect))

    def _next_name(self):
        return next_name([*self.regions, *(r for rs in self._other_layers.values() for r in rs)])

    def _polygon_drawn(self, corners):
        if len(corners) < 3:
            self.hint.setText("A polygon needs at least 3 corners. Click them on the image, double click the last.")
            return
        self._add_region(Region.polygon(self._next_name(), corners, self._rec.layer))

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
        region = reshaped(self.regions[i], x, y, size)
        # after the mouse handler of the moved item has returned, because its item is replaced
        QtCore.QTimer.singleShot(0, lambda: self._change_region(i, region))

    def _change_region(self, i, region):
        if i >= len(self.regions) or not self._n_pixels(region):  # it would be off the image
            return self._draw_regions()
        self.regions[i] = region
        self._regions_changed(select=i)

    def _select(self, i):
        self.chosen = i if i is not None and i < len(self.regions) else None
        self._show_hint()
        self._draw_regions()
        self._set_enabled()

    def _delete_region(self):
        if self.chosen is not None:
            del self.regions[self.chosen]
            self._regions_changed()

    def _delete_all(self):
        self.regions.clear()
        self._regions_changed()

    def _regions_changed(self, select=None):
        self._select(select)
        self.player.set_regions([Region(**vars(r)) for r in self.regions])
        self._drawn_state = None
        self._draw_traces()

    def _draw_regions(self, *_):
        for p in self.panels:
            # while drawing, regions stay where they are, so that a new one can start inside another
            p.set_targets(self.regions, self.chosen, editable=self._drawing is None, on_moved=self._region_moved)

    # ------------------------------------------------------------------ traces
    def _draw_traces(self):
        rec = self._rec
        if rec is None:
            return
        traces = {(k, i): self.player.trace(k, r) for k in range(len(rec.movies)) for i, r in enumerate(self.regions)}
        state = tuple((key, None if t is None else (t.count, t.error)) for key, t in traces.items())
        if state == self._drawn_state:
            return
        self._drawn_state = state
        for key in [key for key in self.curves if key[:2] not in traces]:
            self.plots[key[0], key[2]].removeItem(self.curves.pop(key))
        for (k, i), t in traces.items():
            at = np.zeros(0, int) if t is None else np.flatnonzero(t.done[::self._step]) * self._step
            mean = t.values[at] if len(at) else np.zeros(0)
            for kind, y in zip(KINDS, (mean, divide_by_median(mean))):
                curve = self.curves.get((k, i, kind))
                if curve is None:
                    curve = self.curves[k, i, kind] = theme.add_trace(self.plots[k, kind], plot_pen(i))
                curve.setData(at / rec.fps, y)
        for plot in self.plots.values():
            plot.enableAutoRange(axis="y")
        self.ephys.images_changed()
        known = [t for t in traces.values() if t is not None]
        if not self.regions:
            self.trace_status.set("idle", "Draw an ROI on the image to plot its activity.")
        elif any(t.error for t in known):
            self.trace_status.set("error", next(t.error for t in known if t.error))
        elif len(known) == len(traces) and not any(t.missing(self._step) for t in known):
            blank = sum(int(m.blank.sum()) for m in rec.movies)
            which = "every frame" if self._step == 1 else f"1 of every {self._step} frames"
            text = f"Mean raw pixel value (counts) of each ROI, {which}. ΔF/F: that mean divided by its median."
            if blank:
                text += f" {blank} blank frames (triggers without a frame) are left out."
            self.trace_status.set("ok", text)
        else:
            total = sum(len(range(0, rec.movies[k].n, self._step)) for k, _i in traces)
            read = sum(np.count_nonzero(t.done[::self._step]) for t in known)
            self.trace_status.set("active", f"Reading the traces: {read:,} of {total:,} "
                                            "frames. The curves fill in as they are read.")

    @staticmethod
    def _waiting_text(recording, n_files):
        if not recording:
            return "A calibration is running. Playback waits until it has finished."
        if n_files:
            return "Playback waits: the recording needs the disk and the computer now."
        return "A recording is running. Its files can be played as soon as each one is finished."

    # ------------------------------------------------------------------ timer
    def _set_enabled(self):
        busy = self.player.busy()
        ready = self._rec is not None and not busy
        for w in (self.layer, self.play_btn, self.slider, self.frame_box, self.speed, self.keep, self.show_images, *self.shape_btns.values()):
            w.setEnabled(ready)
        self.delete_btn.setEnabled(ready and self.chosen is not None)
        self.delete_all_btn.setEnabled(ready and bool(self.regions))
        self.table.setEnabled(not busy)
        for w in (self.file_btn, self.refresh_btn):
            w.setEnabled(not busy and self.engine.state != "recording")

    def _tick(self):
        if not seen(self):  # its last part went back while another page is open
            self._pause()
            return self.timer.stop()
        for text in self.player.take_errors():
            self.problem.emit(text)
            if self._rec is None and not self.player.opening:
                self._say("error", text)
        busy = self.player.busy()
        recording = self.engine.state == "recording"
        n_files = len(self.engine.finished_files()) if recording else 0
        ended = self._was_recording and not recording
        if (busy, recording, n_files) != (self._was_busy, self._was_recording, self._n_files):
            was, self._was_busy = self._was_busy, busy
            if recording != self._was_recording or n_files != self._n_files:
                self._was_recording, self._n_files = recording, n_files
                self.refresh()  # a file finished in between is listed, never opened by itself
            self._set_enabled()
            self._drawn_state = None
            if busy:
                self._pause()
                self.trace_status.set("idle", self._waiting_text(recording, n_files))
            if ended or (was and not busy and not recording):
                self._open_newest()
        rec = self.player.recording
        if rec is not None and rec is not self._rec:
            self._opened(rec)
        if self._rec is None or busy:
            return
        if self._play_from is not None:
            t0, i0 = self._play_from
            target = i0 + int((time.perf_counter() - t0) * self._rec.fps * self.speed.currentData())
            self._go(min(target // self._step * self._step, self._last()))
            if target >= self._rec.n - 1:
                self._pause()
        got = self.player.take_frames()
        if got is not None:
            index, frames = got
            for k, frame in frames.items():
                m = self._rec.movies[k]
                self._frames[k] = frame
                self.panels[k].show_frame(frame, [0, 0, m.width, m.height], 1)
                self._frame_text[k] = f"frame {index + 1}" + ("  blank" if m.blank[index] else "")
        part = self.player.median_progress()
        waiting = "" if part is None else f"  ΔF/F: median image {100 * part:.0f}%"
        for k, text in self._frame_text.items():
            self.panels[k].info.setText(text + waiting)
        now = time.perf_counter()
        if now - self._plot_t > 0.25:
            self._plot_t = now
            self.ephys.tick()
            self._draw_traces()
