"""Any z series as a hologram: to look at it from all sides, through it and into it (engine: hologram.py). Opened from the data viewer.

The images of each channel are read and brought into line by the calculation of the 3D window for spines (reconstruct.py), in a process of its own, one channel
after the other. The pictures are drawn in a thread. Both wait while anything is recorded.
"""

from __future__ import annotations

import os
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, SliderWithBox, icon

from ...engine.config import resolve_path
from ...engine.files import record_folder
from ...engine.twophoton import headset, hologram, reconstruct, render, stackcheck, zlayout
from ...engine.twophoton.deconvolve import with_scale
from ...engine.twophoton.settings import channel_words
from .. import theme
from ..borders import SIDE, Borders
from ..detach import fit, mark
from ..lut_strip import SceneLut
from . import headset_window, scale_window
from .stack_window import LOOK_TIP, SEEN, SHORT_Z, SHORT_Z_TIP, STOP_TIP, View, _Painter, layout_of

Qt = QtCore.Qt
WAYS = {"brightest": ("Brightest points", "Along each line of sight the brightest point is seen. Shows thin and dim structures best"),
        "through": ("See-through", "Everything along a line of sight adds up, like a glowing cloud"),
        "solid": ("Solid", "The surface of all that is brighter than the limit, in the light of a lamp")}
SPEED = 24.0  # degrees per second when it turns by itself
FRAMES = 600  # of all depths and channels together: so many are followed in some seconds
THREADS = max(1, min(4, (os.cpu_count() or 2) // 2))  # that read and follow the frames
FEWEST = 8  # of a depth
WAITS = "Waits: something is being recorded. It goes on by itself afterwards."


class Hologram(View):
    """With the edges of the stack, and Shift + wheel to cut into it."""

    cuts = QtCore.Signal(int)

    def __init__(self):
        super().__init__()
        self.edges, self.scale = [], None  # in the picture; (colours, words at the top, at the bottom)
        self.setToolTip("Drag: turn. Right button: move. Wheel: zoom. Shift and wheel: cut into the stack from the front. "
                        "Click: show this place in the data viewer. Double click: back to the first view")
        self.setAccessibleName("Hologram")
        self.loading = QtWidgets.QWidget()  # in the middle as long as there is no picture
        inner = QtWidgets.QVBoxLayout(self.loading)
        inner.setSpacing(SIZE["gap"])
        self.words, self.bar = theme.label(""), QtWidgets.QProgressBar()
        self.words.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.bar.setTextVisible(False)
        self.bar.setFixedWidth(260)
        for w in (theme.Spinner(56), self.words, self.bar):
            inner.addWidget(w, 0, Qt.AlignmentFlag.AlignHCenter)
        QtWidgets.QVBoxLayout(self).addWidget(self.loading, 0, Qt.AlignmentFlag.AlignCenter)
        self.loading.hide()

    def show_loading(self, words: str, part: float) -> None:
        """words: what is done. Empty: nothing."""
        self.loading.setVisible(bool(words) and self._image is None)
        self.words.setText(words)
        self.bar.setValue(round(100 * part))

    @property
    def held(self) -> bool:
        return self._press is not None

    def reset(self):
        super().reset()
        self.look(render.turned(-12, 0) @ render.turned(0, -25))  # mostly from above, where the images are sharpest

    def paintEvent(self, ev):
        super().paintEvent(ev)
        if self._image is None:
            return
        p, s, corner, color = QtGui.QPainter(self), self._scale(), self._corner(), QtGui.QColor(theme.current().text)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        for x0, y0, x1, y1, near in self.edges:
            color.setAlphaF(float(np.clip(0.1 + 0.5 * near, 0, 1)))
            p.setPen(QtGui.QPen(color, 1))
            p.drawLine(QtCore.QPointF(x0, y0) * s + corner, QtCore.QPointF(x1, y1) * s + corner)
        if self.scale is not None:
            colors, top, bottom = self.scale
            x, y, high = SIZE["padding"], SIZE["padding"], 120
            for k in range(high):
                p.fillRect(QtCore.QRectF(x, y + k, 10, 1), QtGui.QColor(*(int(v) for v in colors[k * 255 // (high - 1)])))
            p.setPen(QtGui.QColor(theme.current().text))
            p.setFont(self._numbers.font())
            p.drawText(QtCore.QPointF(x + 16, y + 10), top)
            p.drawText(QtCore.QPointF(x + 16, y + high), bottom)

    def wheelEvent(self, ev):
        if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            way = ev.angleDelta().y() or ev.angleDelta().x()  # some systems turn it to the side with Shift
            self.cuts.emit(int(np.sign(way)))
            ev.accept()
        else:
            super().wheelEvent(ev)


class HologramWindow(QtWidgets.QWidget):
    def __init__(self, page):
        super().__init__(page, Qt.WindowType.Window)
        self.resize(fit(QtCore.QRect(0, 0, 1280, 860), [page.screen().availableGeometry()]).size())
        self.page, self.engine, self.player = page, page.engine, page.player
        self.cfg = self.engine.cfg["hologram"]
        self.player.beside.append(self)
        self.jobs: list[reconstruct.Reconstruction] = []  # one for each channel
        self.painter = None
        self.headset_window, self._for_headset, self._told, self._done = None, False, None, 0  # it has not been told of the newest look; the offer that was told; the last wish from there
        self._rec, self._plan, self._at = None, None, 0  # what is shown; its first plan; the channel that is calculated
        self._kept: dict[reconstruct.Plan, tuple] = {}  # with and without the correction, deconvolved or not: (scenes, what the check has found, how each channel was deconvolved)
        self._read: dict[tuple, list] = {}  # the jobs that have read these images: to deconvolve them they are not read again
        self._after: reconstruct.Plan | None = None  # comes next: the corrected images, while those as recorded are shown until the z series was checked
        self._awaits, self._own_check, self._checks = False, False, 0.0  # the check of the data viewer, which began when the recording was opened; one that the calculation makes
        self._loading = None  # the scenes of before, while the thread loads others
        self._stale, self._note, self._error, self._told_choices = False, "", "", None
        self._colors_shown = None  # of the channels and by depth, in the newest picture
        self._cut_from, self._then, self._colors = None, 0.0, None  # the view that the cut faces; time of the last tick; colours of the depths
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(*[SIZE["padding"]] * 4)
        columns = Borders(SIDE, "columns")
        outer.addWidget(columns)
        left = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(left)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(SIZE["gap"])
        for panel in (self._build_series(), self._build_look(), self._build_cut()):
            lay.addWidget(panel)
        lay.addWidget(self.checked)  # below everything: its text may be long, and nothing else moves with it
        lay.addStretch(1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(left)
        columns.add(scroll, 340)
        right = mark(QtWidgets.QWidget(), "3D view")
        lay = QtWidgets.QVBoxLayout(right)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.status, self.working = theme.Status(), theme.Working()
        self.working.stop_btn.setToolTip(STOP_TIP)
        self.working.stopped.connect(self._stop)
        lay.addLayout(self.working.beside(self.status))
        self.view = Hologram()
        self.view.turned.connect(self._changed)
        self.view.clicked.connect(self._clicked)
        self.view.cuts.connect(lambda way: self.front._box.setValue(self.front.value() + 2 * way))
        lay.addWidget(self.view, 1)
        lay.addLayout(self._build_bar())
        columns.add(right, share=1)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)

    # ------------------------------------------------------------------ building
    def _build_series(self):
        p = theme.Panel("z series")
        form = self.form = theme.body_layout(p, QtWidgets.QFormLayout)
        self.stack = QtWidgets.QComboBox()
        self.stack.setToolTip("Which z series of this recording, if it holds several")
        self.stack.activated.connect(lambda _k: self._start())
        form.addRow("Stack", self.stack)
        box = QtWidgets.QWidget()
        self._channels = QtWidgets.QVBoxLayout(box)
        self._channels.setContentsMargins(0, 0, 0, 0)
        self._channels.setSpacing(4)
        form.addRow("Channels", box)
        self.channels: list[QtWidgets.QCheckBox] = []
        self.movement = QtWidgets.QComboBox()
        self.movement.addItem("Corrected", True)
        self.movement.addItem("As recorded", False)
        self.movement.setToolTip("Corrected: movement of the animal in x and y is taken out before the frames of a depth are averaged. "
                                 "As recorded: their plain mean")
        self.movement.setCurrentIndex(0 if self.cfg["corrected"] else 1)
        self.movement.currentIndexChanged.connect(self._movement_chosen)
        form.addRow("Movement in x and y", self.movement)
        self.sharp = QtWidgets.QCheckBox("Deconvolved")
        self.sharp.setToolTip("Takes out the blur of the microscope as far as noise allows, with the PSF measured on this setup or one inferred from the images. "
                              "The recording is not changed")
        self.sharp.setChecked(self.cfg["deconvolved"])
        self.sharp.toggled.connect(self._sharp_chosen)
        form.addRow(self.sharp)
        self.quick = QtWidgets.QCheckBox("Downsampled, for a quick view")
        self.quick.setToolTip("Uses only some frames of each depth. Untick it to use all of them: less noise, but it can take minutes")
        self.quick.setChecked(True)
        self.quick.toggled.connect(self._quick_chosen)
        form.addRow(self.quick)
        self.checked = theme.Status()  # what is shown now
        self.checked.hide()
        self.um = []
        for name in "xy":
            w = QtWidgets.QDoubleSpinBox()
            w.setRange(0, 100)
            w.setDecimals(4)
            w.setSingleStep(0.01)
            w.setSuffix(" µm")
            theme.word_at_lowest(w, "enter it")
            w.setKeyboardTracking(False)
            w.setToolTip("Size of a pixel. This file does not say it")
            self.um.append(w)
        self.um_row = theme.side_by_side(*(theme.form_field(f"Pixel {k}", w) for k, w in zip("xy", self.um)))
        self.um_btn = QtWidgets.QPushButton("Show with these pixels")
        self.um_btn.setToolTip("Draws the stack anew with the size of a pixel that you entered. The file is not changed")
        self.um_btn.clicked.connect(self._um_entered)
        form.addRow(self.um_row)
        self.scale_btn = QtWidgets.QPushButton(scale_window.BUTTON)
        self.scale_btn.setToolTip(scale_window.TIP)
        self.scale_btn.clicked.connect(self._find_scale)
        self.scale_window = None
        form.addRow(self.scale_btn)
        form.addRow(self.um_btn)
        return p

    def _build_look(self):
        p = theme.Panel("Look")
        form = theme.body_layout(p, QtWidgets.QFormLayout)
        self.way = QtWidgets.QComboBox()
        for key, (words, tip) in WAYS.items():
            self.way.addItem(words, key)
            self.way.setItemData(self.way.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        self.way.setCurrentIndex(max(0, self.way.findData(self.cfg["way"])))
        self.way.currentIndexChanged.connect(self._way_chosen)
        form.addRow("Show", self.way)
        box = QtWidgets.QWidget()
        self._strips = QtWidgets.QVBoxLayout(box)
        self._strips.setContentsMargins(0, 0, 0, 0)
        self._strips.setSpacing(SIZE["gap"])
        form.addRow(box)
        self.luts: list[SceneLut] = []  # one for each channel: what is darker than the lower limit is left out
        self._offers = False
        self.by_depth = self._tick_box("Colour by depth", "Colours from the top to the bottom of the stack, in place of those of the channels", form, self.cfg["by_depth"])
        self.glasses = self._tick_box("For red-cyan glasses", "One picture for each eye: with red-cyan glasses (red on the left) the stack stands in front of you. "
                                      "Without colours of its own", form)
        return p

    def _build_cut(self):
        p = theme.Panel("Cut")
        form = theme.body_layout(p, QtWidgets.QFormLayout)
        self.front = self._slider(0, 99, 0, "%", "From the front", "Takes away what is nearest to you, so that you see into the stack. Also Shift and wheel", form)
        self.hold = self._tick_box("Keep the cut where it is", "The cut turns with the stack, so that you can look at it from the side. Off: it always faces you", form)
        self.top, self.bottom = QtWidgets.QSpinBox(), QtWidgets.QSpinBox()
        for w, other in ((self.top, self.bottom), (self.bottom, self.top)):
            w.setToolTip("Only these depths are shown, counted from the top of the stack")
            w.valueChanged.connect(self._depths_changed)
        form.addRow(theme.side_by_side(theme.form_field("From depth", self.top), theme.form_field("To depth", self.bottom)))
        self.whole = QtWidgets.QPushButton("Show the whole stack")
        self.whole.setToolTip("Takes all cuts back, from the front and in depth")
        self.whole.clicked.connect(self._uncut)
        form.addRow(self.whole)
        return p

    def _slider(self, low, high, value, unit, words, tip, form):
        w = SliderWithBox(low, high, value, 1, unit)
        w.setToolTip(tip)
        for part in (w, *w.findChildren(QtWidgets.QWidget)):
            part.setAccessibleName(words)
        w.value_changed.connect(self._look_changed)
        form.addRow(words, w)
        return w

    def _tick_box(self, words, tip, form, on=False):
        w = QtWidgets.QCheckBox(words)
        w.setChecked(bool(on))
        w.setToolTip(tip)
        w.toggled.connect(self._look_changed)
        form.addRow(w)
        return w

    def _build_bar(self):
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        for words, turn in SEEN.items():
            b = QtWidgets.QPushButton(words)
            b.setToolTip(LOOK_TIP)
            b.clicked.connect(lambda _on=False, t=turn: self._look_from(t))
            row.addWidget(b)
        self.turning = QtWidgets.QCheckBox("Turn by itself")
        self.turning.setToolTip("Slowly around the axis from top to bottom, until you untick it. It waits while you drag")
        row.addWidget(self.turning)
        self.short_z = QtWidgets.QCheckBox(SHORT_Z)
        self.short_z.setToolTip(SHORT_Z_TIP)
        self.short_z.setChecked(self.cfg["short_z"])
        self.short_z.toggled.connect(self._short_chosen)
        row.addWidget(self.short_z)
        row.addStretch(1)
        self.headset_btn = QtWidgets.QPushButton(headset_window.BUTTON)
        self.headset_btn.setToolTip(headset_window.TIP)
        self.headset_btn.clicked.connect(self._to_headset)
        row.addWidget(self.headset_btn)
        self.save_btn = QtWidgets.QPushButton("Save picture")
        self.save_btn.setIcon(icon("floppy-disk"))
        self.save_btn.setToolTip("What you see here, as a .png file")
        self.save_btn.clicked.connect(self._save)
        row.addWidget(self.save_btn)
        return row

    # ------------------------------------------------------------------ the recording
    def waits(self) -> bool:
        """Raw data come first: nothing is calculated or drawn while anything is recorded on this computer."""
        return self.player.busy() or self.player.gentle()

    def open(self, rec):
        """A finished recording, deconvolved also if the data viewer shows it so."""
        if self.painter is None:
            self.painter = _Painter(lambda *folders: hologram.load(folders),
                                    lambda scenes, turn, short, **how: hologram.draw([s.seen(short) for s in scenes], turn, **how))
        self.show()
        self.raise_()
        self.activateWindow()
        self.timer.start(33)
        if self._rec is not rec:
            self._forget()
            self._rec = rec
            self.setWindowTitle(f"{rec.base}: hologram")
            self.movies = [m for m in rec.movies if layout_of(m, self.engine.cfg) is not None]
            self.quick.blockSignals(True)
            self.quick.setChecked(True)  # every recording begins with it
            self.quick.blockSignals(False)
            self.sharp.blockSignals(True)
            self.sharp.setChecked(self.cfg["deconvolved"] or self.page.deconvolve.button.isChecked() and self.page._rec is rec)
            self.sharp.blockSignals(False)
            self._fill(rec)
        elif self._first_plan() == (self._after or self._plan) and not self._error:
            return
        self._start()

    def _fill(self, rec):
        for w in (*self.channels, *self.luts):
            w.deleteLater()
        self.channels, self.luts, self._luts_of = [], [], None
        for m in self.movies:
            w = QtWidgets.QCheckBox(channel_words(self.engine.cfg, m.suffix))
            w.setToolTip("Shows or hides this channel")
            w.setChecked(True)
            w.toggled.connect(self._changed)
            self._channels.addWidget(w)
            self.channels.append(w)
            strip = SceneLut(w.text() if len(self.movies) > 1 else "")
            strip.set_channel(m.suffix, self._color(m.suffix))
            strip.changed.connect(self._lut_changed)
            strip.color_chosen.connect(self._color_chosen)
            w.toggled.connect(strip.setVisible)
            self._strips.addWidget(strip)
            self.luts.append(strip)
        self._offer_limits()
        lay = layout_of(self.movies[0], self.engine.cfg)
        self.stack.clear()
        for s in lay.stacks_in(self.movies[0].n):
            self.stack.addItem(f"{s + 1} of {lay.stacks}", s)
        self.stack.setCurrentIndex(max(0, self.stack.findData(self.page._job.stack if self.page._job else 0)))
        self.form.setRowVisible(self.stack, self.stack.count() > 1)
        for w, v in zip(self.um, lay.um_per_px):
            w.setValue(v)
        for w in (self.um_row, self.scale_btn, self.um_btn):
            self.form.setRowVisible(w, not lay.known)
        self._uncut()

    def _movement_chosen(self, *_):
        self.cfg["corrected"] = self.movement.currentData()
        self._quick_chosen()

    def _sharp_chosen(self, on):
        self.cfg["deconvolved"] = on
        self._quick_chosen()

    def _quick_chosen(self, *_):
        if self._rec is not None and self._plan is not None:
            self._start()  # the other picture stays until this one is there

    def _find_scale(self):
        if self.stack.count() == 0:
            return
        m = self.movies[0]
        lay = with_scale(layout_of(m, self.engine.cfg), [w.value() for w in self.um])
        self.scale_window = scale_window.show(self, self.scale_window, m, self._rec.layer, lay, int(self.stack.currentData()), self.waits, self.page.deconvolve.psf is not None)
        self.scale_window.found.connect(self._scale_found)

    def _scale_found(self, x, y):
        for w, v in zip(self.um, (x, y)):
            w.setValue(v)
        self._um_entered()

    def _um_entered(self):
        """Kept for the next file that does not say it, as in the 3D window."""
        zlayout.keep_um(self.engine.cfg["stack3d"], self.movies[0], [w.value() for w in self.um])
        self._start()

    def _first_plan(self) -> reconstruct.Plan | None:
        """Of the first channel. None: the file has no whole stack, or its scale is not known."""
        page, m, stack = self.page, self.movies[0], self.stack.currentData()
        lay = layout_of(m, self.engine.cfg)
        if stack is None or min(*lay.um_per_px, lay.step_um) <= 0:
            return None
        deconvolved = self.sharp.isChecked()
        sharp = page.deconvolve.psf if deconvolved and page._rec is self._rec else None
        cfg, on = self.engine.cfg["stack3d"], self.movement.currentData()
        return reconstruct.Plan(m.source, str(m.records or ""), lay, self._rec.layer, int(stack), None, on, on, on and cfg["even_shift"],
                                tuple(reversed(sharp["fwhm_um"])) if sharp else (0.0, 0.0, 0.0), sharp["id"] if sharp else "inferred" if deconvolved else "",
                                samples=self._samples(lay), threads=THREADS, guess_psf=deconvolved and not sharp)

    def _samples(self, lay) -> int:
        """Frames of each depth that are used, 0: all."""
        each = max(FEWEST, FRAMES // (len(lay.z_um) * len(self.movies)))
        return each if self.quick.isChecked() and each < lay.frames else 0

    def _start(self):
        """What is on screen stays until the new images are there, if it is the same stack."""
        wanted = self._first_plan()
        soft = wanted and replace(wanted, psf_um=(0.0, 0.0, 0.0), psf_name="", guess_psf=False)
        plain = wanted and replace(soft, frames_in_line=False, depths_in_line=False, even_shift=False)
        if self.jobs and not self._kept and wanted is not None and self._plan in (plain, soft):  # these come first in any case
            self._after = wanted if wanted != self._plan else None
            return
        self._close_jobs()
        self._error = self._note = ""
        before, self._plan = self._plan, wanted
        if self._plan is None:
            self._nothing()
            self._note = "This file has no whole stack." if self.stack.count() == 0 else \
                "This file does not say the size of a pixel. Enter it on the left, then press Show with these pixels."
            return
        if before is None or (before.stack, before.layout) != (self._plan.stack, self._plan.layout):
            self._nothing()
        if self._plan in self._kept:
            self._show(self._kept[self._plan][0])
            return
        if not self._kept:
            first = plain if self._check()[0] is None else soft
            if first != wanted:
                self._plan, self._after = first, wanted
        self._calculate_plan()

    def _check(self) -> tuple:
        """(what the data viewer has found in this stack or None, whether it still looks at it)."""
        page, plan = self.page, self._plan
        if page._rec is not self._rec or page._layout != plan.layout:
            return None, False
        job = page._job
        if plan.stack in page._checked or job is None or job.stack != plan.stack:
            return page._checked.get(plan.stack), False
        return job.found, job.found is None and not job.error

    def _calculate_plan(self, checked: bool = False):
        """checked: it has waited for the check."""
        there = self._read.get(self._plan.images)
        self._at, self.jobs = 0, there or [reconstruct.Reconstruction(self.waits) for _ in self.movies]
        if there:
            found, self._awaits = there[0].plan.found, False
        else:
            found, self._awaits = self._check() if self._plan.depths_in_line else (stackcheck.Found(()), False)  # as recorded: each frame stays at its depth
        self._own_check = found is None  # the calculation begins with it
        self._checks = 0.4 if self._own_check or checked else 0.0  # share of the check in the progress
        if not self._awaits:
            self.jobs[0].start(replace(self._plan, found=found), False)

    def _show(self, scenes):
        self.painter.scene, self._stale = scenes, True

    def _nothing(self):
        """No picture, and none kept."""
        self._kept.clear()
        for jobs in self._read.values():
            for job in jobs:
                job.close()
        self._read.clear()
        self.painter.scene, self.painter.error = (), ""
        self.view.clear()

    def _close_jobs(self):
        kept = self.jobs in self._read.values()
        for job in self.jobs:
            job.stop() if kept else job.close()
        self.jobs, self._loading, self._after, self._awaits = [], None, None, False

    def _stop(self):
        """Back to what is on screen, or to nothing."""
        self._close_jobs()
        self._plan = next((plan for plan, (scenes, *_) in self._kept.items() if scenes is self._scenes()), None)
        self._note = "Stopped. Press Hologram in the data viewer to start again."
        if self._plan is not None:
            for w in (self.movement, self.quick, self.sharp):
                w.blockSignals(True)
            self.movement.setCurrentIndex(0 if self._plan.depths_in_line else 1)
            self.quick.setChecked(self._plan.samples > 0)
            self.sharp.setChecked(self._plan.sharpened)
            for w in (self.movement, self.quick, self.sharp):
                w.blockSignals(False)
            self.cfg.update(corrected=self._plan.depths_in_line, deconvolved=self._plan.sharpened)
            self._note = "Stopped."

    def _forget(self):
        self._close_jobs()
        self._rec = self._plan = None
        self._nothing()
        self.view.reset()

    # ------------------------------------------------------------------ the look
    def _look_from(self, turn):
        self.turning.setChecked(False)
        self.view.look(turn)

    def _uncut(self):
        depths = len(layout_of(self.movies[0], self.engine.cfg).z_um) if self._rec is not None else 1
        for w, v in ((self.top, 1), (self.bottom, depths)):
            w.blockSignals(True)
            w.setRange(1, depths)
            w.setValue(v)
            w.blockSignals(False)
        self.hold.setChecked(False)
        self.front._box.setValue(0)
        self._look_changed()

    def _depths_changed(self, *_):
        """From is never below To: the other one goes along."""
        if self.top.value() > self.bottom.value():
            (self.bottom if self.sender() is self.top else self.top).setValue(self.sender().value())
        self._changed()

    def _way_chosen(self, *_):
        self._look_changed()
        self._offer_limits()

    def _offer_limits(self):
        """Each way has limits of its own: surfaces need a higher one, or noise is a crust around everything."""
        self._offers = True
        way = self.way.currentData()
        for strip in self.luts:
            strip.offer((2.55 * self.cfg["low"][way], 2.55 * self.cfg["high"]))
            strip.put(self.cfg["own"].get(f"{strip.channel}, {way}"))
        self._offers = False

    def _lut_changed(self):
        self._stale = True
        if self._offers:
            return
        for strip in self.luts:
            key, state = f"{strip.channel}, {self.way.currentData()}", strip.state()
            if state is None:
                self.cfg["own"].pop(key, None)
            else:
                self.cfg["own"][key] = state

    def _color(self, suffix):
        """Two channels lie in one another here, so not in grey."""
        return (theme.together_color if len(self.movies) > 1 else theme.channel_color)(self.engine.cfg, suffix)

    def _color_chosen(self, suffix, color):
        """One colour per channel, the same on every page."""
        self.engine.cfg["display"].setdefault("channel_colors", {})[suffix] = color
        self.page.color_chosen.emit(suffix, color)
        self._changed()

    def _look_changed(self, *_):
        self.cfg.update(way=self.way.currentData(), by_depth=self.by_depth.isChecked())
        self.way.setToolTip(WAYS[self.way.currentData()][1])
        self._changed()

    def _short_chosen(self, on):
        self.cfg["short_z"] = on
        self._changed()

    def _changed(self, *_):
        self._stale = True

    def _look(self) -> hologram.Look:
        n = max(1, self.bottom.maximum())
        scenes = self._drawn()
        if self._cut_from is None or not self.hold.isChecked():
            self._cut_from = self.view.turn.copy()
        cut = hologram.cut_from_front(scenes, self._cut_from, self.front.value() / 100)
        return hologram.Look(self.way.currentData(), depths=((self.top.value() - 1) / n, self.bottom.value() / n), cut=cut, glasses=self.glasses.isChecked())

    def _limits(self) -> list[tuple[float, float]]:
        """For each channel, from 0 to 1."""
        levels = [strip.levels() for strip in self.luts]
        return [(low / 255, max(high, low + 5) / 255) for low, high in levels]

    def _scenes(self):
        return self.painter.scene or ()

    def _drawn(self):
        return [s.seen(self.short_z.isChecked()) for s in self._scenes()]

    # ------------------------------------------------------------------ in the timer
    def _tick(self):
        waits = self.waits()
        self._calculate(waits)
        now, before = time.perf_counter(), self._then
        self._then = now
        if self.turning.isChecked() and not self.view.held and not waits and self._scenes() and not self._stale:
            by = min(now - before, 0.1) * SPEED * np.pi / 180
            around = np.array([[np.cos(by), -np.sin(by), 0], [np.sin(by), np.cos(by), 0], [0, 0, 1]])
            self.view.look(self.view.turn @ around)
        if self._stale and not waits and self._scenes():
            self._stale = False
            self._ask()
        got = self.painter.take()
        if got is not None and self._scenes():
            scenes = [s.seen(got[2]["short"]) for s in self._scenes()]
            self.view.um_per_px, self.view.extent, self.view.z_drawn = hologram.pixel_um(scenes), self._room(scenes), scenes[0].z_drawn
            self.view.edges = hologram.edges(scenes, got[1])
            self.view.set_picture(got[0])
        self._say(waits)

    @staticmethod
    def _room(scenes):
        """Width and height that the view has to hold, also when the stack turns around its axis from top to bottom."""
        z, y, x = scenes[0].extent_um
        across = float(np.hypot(x, y))
        return 1.05 * across, float(max(0.7 * across + 0.6 * z, y))

    def _calculate(self, waits: bool):
        """One channel after the other. Then the thread loads them all."""
        for job in self.jobs:
            job.poll()
        if not self.jobs:
            return
        if self._awaits:
            if not self._check()[1]:
                self._close_jobs()
                self._calculate_plan(checked=True)
            return
        job = self.jobs[self._at]
        if self._loading is not None:
            if self.painter.scene is not self._loading[0]:
                self._kept[self._plan] = self.painter.scene, job.plan.found, [j.sharp for j in self.jobs]
                self._read[self._plan.images] = self.jobs  # their files stay until the window shows another stack
                after = self._after
                self._close_jobs()
                self._stale = True
                if after is not None:
                    self._plan = after
                    self._calculate_plan()
            elif self.painter.error:
                self._error = self.painter.error
                self._close_jobs()
        elif job.error:
            self._error = job.error
            self._close_jobs()
        elif job.has("view") and job.state == "idle":
            if self._at + 1 < len(self.jobs):
                self._at += 1
                m = self.movies[self._at]
                self.jobs[self._at].start(replace(self._plan, movie=m.source, records=str(m.records or ""), layout=layout_of(m, self.engine.cfg), found=job.plan.found), False)
            elif not waits:
                self.painter.error, self._loading = "", (self.painter.scene,)
                self.painter.load(*(j.folder for j in self.jobs))

    def _ask(self):
        by_depth = None
        if self.by_depth.isChecked() and not self.glasses.isChecked():
            if self._colors is None:
                self._colors = theme.colormap(theme.IMAGE_COLORMAP_ALTERNATIVE).getLookupTable(1.0, 0.35, 256)[:, :3]
            by_depth = self._colors
        self.view.scale = None if by_depth is None else (by_depth, "top", f"{self._scenes()[0].deep_um:.0f} µm deeper")
        scenes = self._scenes()
        for k, strip in enumerate(self.luts):
            strip.set_color(self._color(strip.channel))  # it may have been chosen elsewhere
            if self._luts_of is not scenes and k < len(scenes):
                strip.show_values(scenes[k].values)
        self._luts_of, self._stale, self._for_headset = scenes, False, True
        colors = [strip.colors(plain=by_depth is not None) if w.isChecked() else None for strip, w in zip(self.luts, self.channels)]
        self._colors_shown = colors, by_depth
        self.painter.draw(self.view.turn.copy(), short=self.short_z.isChecked(), look=self._look(), colors=colors, by_depth=by_depth, limits=self._limits())

    def _part(self) -> float:
        """Of the whole calculation, 0 to 1. It never goes back."""
        if self._loading is not None:
            return 0.98
        job = self.jobs[self._at]
        checks = self._checks
        if self._awaits:
            return checks * self.page._job.part if self.page._job else 0.0
        if self._at == 0 and self._own_check and job.step == "check":
            return checks * job.part
        reads = 0.0 if self.jobs in self._read.values() else 0.5 if self._plan.sharpened else 0.95  # share of the reading
        view = (0.95 - reads) * job.part if self._plan.sharpened else 0.0
        read = reads * job.part if job.step == "read" else reads + view if job.step == "view" else 0.0
        return checks + (0.97 - checks) * (self._at + read) / len(self.jobs)

    def _say(self, waits: bool):
        if waits:
            self.status.set("idle", WAITS)
        elif self._error or self.painter.error:
            self.status.set("error", self._error or self.painter.error)
        elif self.jobs:
            job, of = self.jobs[self._at], len(self.jobs)
            words = "Preparing the view" if self._loading is not None else "Checking the z series" if self._awaits else \
                "Deconvolving" if job.step == "view" and self._plan.sharpened else reconstruct.WORDS.get(job.step, "")
            if of > 1 and not self._awaits and self._loading is None:
                words += f", channel {self._at + 1} of {of}"
            self.status.set("active", words + (". Until then the picture stays as it is" if self._scenes() else ""), busy=True)
        elif self._note:
            self.status.set("idle", self._note)
        elif self._scenes():
            self.status.set("ok", "Drag to turn, wheel to zoom, Shift and wheel to cut into it. Click a place to see it in the data viewer.")
        part = self._part() if self.jobs and not waits else None
        self.working.set(part)
        self._tell_headset(waits)
        self.view.show_loading("" if part is None else self.status.text(), part or 0)
        self.save_btn.setEnabled(self.view._image is not None and not waits)
        shown = next(((plan, *of) for plan, (scenes, *of) in self._kept.items() if scenes is self._scenes()), None)
        if shown is not None:  # also while the other one is calculated
            plan, found, sharp = shown
            kind, text = stackcheck.words(found, plan.layout) if plan.depths_in_line else ("idle", "Shown as recorded: movement is not taken out.")
            each = plan.layout.frames
            used = len(range(0, each, -(-each // plan.samples))) if plan.samples else each
            worse, how = self._sharp_words(plan, sharp)
            self.checked.set("warning" if worse and kind != "error" else kind, " ".join(filter(None, (f"Made from {used} of the {each} frames of each depth.", how, text))))
        self.checked.setVisible(shown is not None)

    def _sharp_words(self, plan, sharp) -> tuple[bool, str]:
        """(whether something is in doubt, how the channels that are shown were deconvolved)."""
        if not plan.sharpened:
            return False, "Not deconvolved."
        done, not_done = [], []
        for box, one in zip(self.channels, sharp):
            name = f"{box.text()}: " if len(self.channels) > 1 else ""
            z, side, _ = one["psf_um"]
            if one["rounds"]:
                done.append(f"{name}{side:.2f} µm sideways, {z:.1f} µm in z")
            else:
                not_done.append(f"{name}Not deconvolved, because {one['why'] or 'it is too dim'}.")
        if done:
            done = [f"Deconvolved with {'a PSF inferred from the images' if plan.guess_psf else 'the measured PSF'} ({'; '.join(done)})."
                    + (" Better: measure the PSF with beads (Settings, PSF)." if plan.guess_psf else "")]
        return plan.guess_psf or bool(not_done), " ".join(done + not_done)

    # ------------------------------------------------------------------ in a VR headset
    def _to_headset(self):
        if self.headset_window is None:
            self.headset_window = headset_window.HeadsetWindow(self)
        self.headset_window.open()

    def _tell_headset(self, waits: bool):
        w = self.headset_window
        if w is None or not w.isVisible():
            return
        shown = None
        if w.offer is not None and not waits and self._scenes():
            wishes = w.offer.take_wishes()
            if wishes is not None:
                self._from_headset(wishes)
            choices = self._choices(), self._words_for_headset()
            if wishes is None and (self._for_headset or self._told is not w.offer or choices != self._told_choices) and not self._stale and self._colors_shown is not None:
                colors, by_depth = self._colors_shown
                shown = headset.Shown(tuple(headset.Channel(strip.channel, box.text(), scene, color, limits, strip.curve.gamma, strip.auto.isChecked())
                                            for strip, box, scene, color, limits in zip(self.luts, self.channels, self._drawn(), colors, self._limits()) if color is not None),
                                      self._look(), by_depth, self.view.turn.copy(), self._rec.base, self._done, choices=choices[0], words=choices[1])
                self._for_headset, self._told, self._told_choices = False, w.offer, choices
        w.follow(waits, shown)

    def _choices(self) -> tuple:
        return ("corrected", "Movement corrected", bool(self.movement.currentData())), ("sharp", self.sharp.text(), self.sharp.isChecked()), \
            ("short", self.short_z.text(), self.short_z.isChecked())

    def _words_for_headset(self) -> str:
        """Until the other images are there."""
        return f"{self.status.text().split('. ')[0]}, {10 * int(10 * self._part())} %" if self.jobs else self._error

    def _from_headset(self, wishes: dict):
        """What was set there, as if it had been set here."""
        if "way" in wishes:
            self.way.setCurrentIndex(self.way.findData(wishes["way"]))  # first: each way has limits of its own
        for strip in self.luts:
            if strip.channel in wishes["channels"]:
                limits = wishes["channels"][strip.channel]
                strip.put(None if limits is None else [False, 255 * limits[0], 255 * limits[1], limits[2]])
        choices = wishes.get("choices", {})
        if "corrected" in choices:
            self.movement.setCurrentIndex(self.movement.findData(choices["corrected"]))
        for key, box in (("sharp", self.sharp), ("short", self.short_z)):
            if key in choices:
                box.setChecked(choices[key])
        self._done, self._stale = wishes["done"], True

    # ------------------------------------------------------------------ a place, a picture
    def _clicked(self, x, y):
        if self.waits() or not self._scenes() or self._plan is None:
            return
        shown = [(s, limits) for s, limits, w in zip(self._drawn(), self._limits(), self.channels) if w.isChecked()]
        at = hologram.place_at([s for s, _ in shown], self.view.turn, self._look(), x, y, limits=[limits for _, limits in shown])
        if at is None:
            return
        plan, page = self._plan, self.page
        lay = plan.layout
        depths = sorted((lay.z_um[d], d, frames[0]) for d, frames in lay.numbers(self.movies[0].n, plan.stack))
        z, depth, frame = depths[min(int(at[0] / lay.step_um), len(depths) - 1)]
        self._note = f"x {at[2]:.0f} µm, y {at[1]:.0f} µm, depth {depth + 1} of {len(lay.z_um)} (z {z:.1f} µm)"
        if page._rec is self._rec:
            page._pause()
            page._go(frame)
            self._note += ", now in the data viewer"

    def _save(self):
        folder = record_folder(resolve_path(self.engine.cfg, self.engine.cfg["records_folder"]), self._rec.base)
        picture = self.view.grab()  # as it was when the button was pressed
        start = folder if folder.is_dir() else Path(self.movies[0].path).parent
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save picture", str(start / f"{self._rec.base}_hologram.png"), "Picture (*.png)")
        if path:
            self._note = f"Saved in {path}" if picture.save(path) else "The picture could not be saved there."

    def closeEvent(self, ev):
        super().closeEvent(ev)
        self.timer.stop()
        for w in (self.scale_window, self.headset_window):
            if w is not None:
                w.close()
        self._forget()

    def shutdown(self):
        """With the program: no process and no folder is left behind. Called from another thread: nothing of the window is touched."""
        self._close_jobs()
        if self.scale_window is not None:
            self.scale_window.job.stop()
        if self.headset_window is not None:
            self.headset_window.stop()
        if self.painter is not None:
            self.painter.close()
