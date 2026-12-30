"""Correcting the image distortion of a MEMS mirror with a slide that has a grid (engine: gridslide.py, distortion.py).

The steps are on the left. In the middle the image as it is scanned, with the crossings that were found, which the user can drag, and beside it the same
image corrected. On the right laser and focus. Below the images the focuses that were measured.
"""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, icon

from ...engine.twophoton import lens
from ...engine.twophoton.settings import pmt_name
from .. import tables, theme
from ..borders import SIDE, UP, Borders
from ..detach import seen
from ..image_panel import ImagePanel, view_flip
from .laser_panel import LaserPanel
from .psf_page import PsfPage
from .stage_panel import StagePanel

COLUMNS = ("Focus (µm)", "Off before (µm)", "Off after (µm)", "Crossings", "Measured")
GOOD_SHARE = 0.75  # of the field between the outermost crossings: with less, its edges are only guessed


class Crossings(pg.GraphItem):
    """The crossings of the grid, with the lines between them. One is chosen with a click and moved by dragging it."""

    chosen = QtCore.Signal(int)
    dragged = QtCore.Signal(int, float, float)  # when the mouse is let go

    def __init__(self, movable: bool):
        super().__init__()
        self.movable, self.at, self._drag = movable, np.zeros((0, 2)), None
        self._look = {}
        self.scatter.sigClicked.connect(lambda _item, points, *_: self.chosen.emit(int(points[0].index())))

    def show(self, at, numbers, used=None, hand=None, selected: int | None = None):
        """at: x, y of each; numbers: its column and line of the grid."""
        self.at = np.array(at, float).reshape(-1, 2)
        known = {tuple(n): k for k, n in enumerate(numbers)}
        lines = [(k, known[near]) for (i, j), k in known.items() for near in ((i + 1, j), (i, j + 1)) if near in known]
        t, n = theme.current(), len(self.at)
        used, hand = (np.ones(n, bool) if used is None else used), (np.zeros(n, bool) if hand is None else hand)
        pens = [pg.mkPen(t.text if k == selected else t.accent if used[k] else t.text2, width=2) for k in range(n)]
        self._look = {"adj": np.array(lines, int).reshape(-1, 2), "pen": pg.mkPen(t.accent, width=1), "size": 13 if self.movable else 7, "symbolPen": pens,
                      "symbol": ["s" if hand[k] else "o" if used[k] else "x" for k in range(n)], "symbolBrush": None, "pxMode": True}
        self._draw()

    def _draw(self):
        if len(self.at):
            self.setData(pos=self.at, **self._look)
        else:
            self.setData(pos=np.zeros((0, 2)), adj=np.zeros((0, 2), int))

    def mouseDragEvent(self, ev):
        if not self.movable or ev.button() != QtCore.Qt.MouseButton.LeftButton:
            return ev.ignore()
        if ev.isStart():
            here = self.scatter.pointsAt(self.scatter.mapFromParent(ev.buttonDownPos()))
            self._drag = int(here[0].index()) if len(here) else None
        if self._drag is None:
            return ev.ignore()  # the view moves, as in all images
        ev.accept()
        k, to = self._drag, ev.pos()
        self.at[k] = to.x(), to.y()
        self._draw()
        if ev.isFinish():
            self._drag = None
            self.dragged.emit(k, to.x(), to.y())


class DistortionPage(QtWidgets.QWidget):
    changed = QtCore.Signal()  # another correction holds now

    def __init__(self, engine, problem):
        super().__init__()
        self.engine, self.grid, self.problem = engine, engine.distortion, problem
        self._shown, self._listed = 0, None  # which image and which list is on the page
        self._selected = None  # number of a crossing
        self._live_now = self._was_live = False  # the image as scanned is the live one
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        row.addWidget(columns)
        columns.add(PsfPage._column(self._build_steps()), 400)
        middle = columns.add(Borders(UP, "rows"), share=1)
        images = middle.add(Borders(SIDE, "images"), share=4)
        full = engine.sensor.width, engine.sensor.height
        self.raw, self.straight = ImagePanel("As scanned", full, kind="int16"), ImagePanel("Corrected", full, kind="int16")
        self.crossings, self.lines = Crossings(True), Crossings(False)
        for p, item in ((self.raw, self.crossings), (self.straight, self.lines)):
            item.setZValue(20)
            p.vb.addItem(item)
            images.add(p, share=1)
            p.set_flip(*view_flip(engine.cfg))
        self.crossings.chosen.connect(self._choose)
        self.crossings.dragged.connect(lambda k, x, y: self._by_hand(self.grid.put, k, x, y))
        self.raw.clicked.connect(self._clicked)
        middle.add(self._build_list(), share=1)
        self.laser, self.stage = LaserPanel(engine), StagePanel(engine, problem)
        columns.add(PsfPage._column(self.laser, self.stage), 368)
        QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key.Key_Delete), self.raw, self._remove, context=QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._set_channel()
        self.update_state()

    # ------------------------------------------------------------------ building
    def _step(self, v, number: int, words: str, tip: str) -> None:
        w = theme.label(f"{number}   {words}", kind="", wrap=True)
        w.setToolTip(tip)
        v.addWidget(w)

    def _button(self, words, picture, tip, do):
        b = QtWidgets.QPushButton(words)
        b.setIcon(picture)
        b.setToolTip(tip)
        b.clicked.connect(do)
        return b

    def _build_steps(self):
        m = self.engine.cfg["mems"]
        p = theme.Panel("Correct the image distortion")
        v = p.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.spacing = QtWidgets.QDoubleSpinBox()
        self.spacing.setRange(1, 1000)
        self.spacing.setDecimals(1)
        self.spacing.setSuffix(" µm")
        self.spacing.setValue(float(m["grid_um"]))
        self.spacing.setKeyboardTracking(False)
        self.spacing.setToolTip("From the middle of one line of the grid to the middle of the next one, as the maker of the slide says")
        self.spacing.valueChanged.connect(self._spacing)
        self.channel = QtWidgets.QComboBox()
        self.channel.addItems([pmt_name(self.engine.cfg, k) for k in range(len(self.engine.channels))])
        self.channel.setCurrentIndex(min(int(m["grid_channel"]), self.channel.count() - 1))
        self.channel.setToolTip("The channel in which the grid is seen best. The correction then holds for all of them: they see through the same mirror.")
        self.channel.currentIndexChanged.connect(self._set_channel)
        self.average = QtWidgets.QSpinBox()
        self.average.setRange(2, 1000)
        self.average.setSuffix(" frames")
        self.average.setValue(int(m["grid_average"]))
        self.average.setToolTip("Mean of so many frames. More if the lines are hard to see")
        self.average.valueChanged.connect(lambda n: m.update(grid_average=n))
        self._step(v, 1, "Put a slide with a grid under the microscope", "A fluorescent slide with a grid of lines, dark or bright, for example the 50 µm grid of "
                   "the Thorlabs R1L3S3P on a fluorescent layer. It may lie turned.")
        v.addLayout(theme.side_by_side((theme.form_field("Line spacing", self.spacing), 1), (theme.form_field("Channel", self.channel), 1)))
        self._step(v, 2, "Bring its lines into focus, over the whole field", "With laser power and focus on the right")
        self.live = self._button("Show grid", icon("crosshair"), "Live view of the full field. Nothing is saved.", self._live)
        self.live.setCheckable(True)
        v.addWidget(self.live)
        self._step(v, 3, "Take the image. The crossings of the lines are found by themselves", "Then compare: in the corrected image all lines have to be straight.")
        self.take = self._button("Take image", icon("camera"), "Mean of the next frames, and the crossings of the lines in it", self._take)
        v.addLayout(theme.side_by_side((theme.form_field("Average", self.average), 1), (theme.form_field("From the live view", self.take), 1)))
        self.result = theme.Status()
        v.addWidget(self.result)
        self.hint = theme.label("Wrong ones: drag a crossing to where the lines meet, or click it and press Delete. Double click where one is missing.", wrap=True)
        v.addWidget(self.hint)
        self.again = self._button("Find again", icon("arrow-clockwise"), "All crossings anew. What was changed by hand is lost.",
                                  lambda: self._by_hand(self.grid.find))
        self.remove = self._button("Delete crossing", theme.own_icon("trash"), "The one that was clicked", self._remove)
        v.addLayout(theme.side_by_side((self.again, 1), (self.remove, 1)))
        self._step(v, 4, "Use the correction" if not lens.present(self.engine.cfg) else "Use the correction. Repeat it at two or three other focuses",
                   "The focus lens changes the magnification a little. Between the focuses that were measured the correction is calculated, beyond them it is that "
                   "of the nearest one." if lens.present(self.engine.cfg) else "It is kept for the next starts, until the scan voltages or the frequency are changed.")
        self.keep = self._button("Use it", icon("check"), "From now on the live images are shown corrected, and new recordings say in their .ini how to correct "
                                 "them. The files stay as they are scanned.", self._keep)
        v.addWidget(self.keep)
        self.state = theme.Status()
        v.addWidget(self.state)
        return p

    def _build_list(self):
        p = theme.Panel("Correction in use")
        v = p.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.use = theme.Status()
        self.delete = self._button("Delete", theme.own_icon("trash"), "Do not use the selected measurement any more", self._delete)
        v.addLayout(theme.side_by_side((self.use, 1), (self.delete, 0)))
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, COLUMNS, COLUMNS[:4], read_only=True)
        for c, w in enumerate((100, 120, 120, 90)):
            self.table.setColumnWidth(c, w)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(lambda: self.delete.setEnabled(self._row() is not None))
        v.addWidget(self.table, 1)
        return p

    # ------------------------------------------------------------------ settings
    def _set_channel(self, *_):
        k = self.engine.cfg["mems"]["grid_channel"] = self.channel.currentIndex()
        suffix = self.engine.channels[k]
        for p in (self.raw, self.straight):
            p.set_channel(suffix, theme.channel_color(self.engine.cfg, suffix))

    def _spacing(self, um):
        self.engine.cfg["mems"]["grid_um"] = um
        if self.grid.points and not self.grid.busy:
            self.grid.fit(um)
            self._show()

    # ------------------------------------------------------------------ run
    def _try(self, do, *args):
        try:
            do(*args)
        except Exception as error:
            self.problem(str(error))

    def _live(self, on):
        if self.engine.busy_with or self.engine.state == "recording":
            return
        self._try(self.engine.start_live) if on else self.engine.stop()

    def _take(self):
        self._selected = None
        self._try(self.grid.take, self.channel.currentIndex(), self.average.value(), self.spacing.value())

    def _by_hand(self, do, *args):
        self._try(do, *args, self.spacing.value())
        if do != self.grid.put:
            self._selected = None
        self._show()

    def _choose(self, k):
        self._selected = k
        self._show_crossings()

    def _clicked(self, x, y):
        if self.raw.twice and self.grid.points and not self._live_now and not self.grid.busy:
            self._by_hand(self.grid.add, x, y)

    def _remove(self):
        if self._selected is not None and self._selected < len(self.grid.points) and not self.grid.busy:
            self._by_hand(self.grid.drop, self._selected)

    def _keep(self):
        self._try(self.grid.keep)
        self._fill()
        self.changed.emit()

    def _row(self) -> int | None:
        rows = self.table.selectionModel().selectedRows()
        return rows[0].row() if rows else None

    def _delete(self):
        self._try(self.grid.delete, self.grid.saved.measured[self._row()].focus_um)
        self._fill()
        self.changed.emit()

    # ------------------------------------------------------------------ images
    def add_frame(self, frame, roi, info, k: int):
        """Of any live view, as it is scanned."""
        if k == self.channel.currentIndex() and self._live_now and seen(self):
            self.raw.show_frame(frame, roi, 1, info)

    def show_scan(self, scan):
        self.raw.set_aspect(scan.aspect)
        self.raw.set_field((0, scan.flyback_lines, scan.full[0], scan.full[1] - scan.flyback_lines))
        self.raw.set_region(scan.shown)

    def _show(self):
        """The image that was taken last, and what was found in it."""
        g = self.grid
        if g.image is None:
            return
        (w, h), n = g.full, g.skip
        self._live_now = False
        self.raw.show_frame(np.rint(g.image).astype(np.int16), (0, n, w, h - n), 1)
        self.raw.info.setText(f"mean of {self.average.value()} frames")
        got = g.preview()
        if got is None:
            self.straight.clear_frame()
        else:
            image, d = got
            self.straight.set_aspect(d.um[0] / d.um[1])
            self.straight.set_field((0, n, w, h - n))
            self.straight.set_region((0, n, w, h - n), keep_view=True)
            self.straight.show_frame(np.rint(image).astype(np.int16), (0, n, w, h - n), 1)
            self.straight.info.setText(f"{d.um[0]:.3g} x {d.um[1]:.3g} µm per pixel")
        self._show_crossings()

    def _show_crossings(self):
        g = self.grid
        points = [] if self._live_now else g.points
        numbers = [(p["i"], p["j"]) for p in points]
        at = [(p["x"], p["y"]) for p in points]
        used = g.used if len(g.used) == len(points) else None
        self.crossings.show(at, numbers, used, np.array([bool(p.get("hand")) for p in points], bool), self._selected)
        got = g.now is not None and len(points) > 0
        self.lines.show(g.preview()[1].at(g.focus).to_corrected(at) if got else [], numbers if got else [], used)

    def _fill(self):
        """The list of the focuses."""
        g = self.grid
        rows = g.saved.measured if g.saved is not None else []
        self.table.setRowCount(len(rows))
        for r, m in enumerate(rows):
            for c, text in enumerate((f"{m.focus_um:.0f}" if lens.present(self.engine.cfg) else "–", f"{m.before_um:.1f}", f"{m.error_um:.2f}", len(m.points), m.time[:16])):
                self.table.setItem(r, c, QtWidgets.QTableWidgetItem(str(text)))
        self.delete.setEnabled(self._row() is not None)

    # ------------------------------------------------------------------ state
    def _found(self) -> tuple[str, str]:
        g = self.grid
        if g.image is None:
            return "", ""
        if g.now is None:
            return "error", g.why
        m, left = g.now, int((~g.used).sum())
        words = f"{len(m.points)} crossings. Places in the image are off by {m.before_um:.1f} µm, corrected by {m.error_um:.2f} µm"
        if left:
            words += f". {left} (x) left out: {'they do' if left > 1 else 'it does'} not fit the others"
        if m.covers < GOOD_SHARE:
            return "warning", f"{words}. They cover only {100 * m.covers:.0f} % of the field: more light at its edges would make them surer."
        if m.error_um > 0.05 * m.spacing_um:
            return "warning", f"{words}. That is much: look for crossings at a wrong place."
        return "ok", words + "."

    def update_state(self):
        e, g = self.engine, self.grid
        if seen(self) != getattr(self, "_seen", None):
            self._seen = seen(self)
            g.slide(self._seen and e.simulated)  # a simulated slide lies there while this page is open
        live = e.state == "live"
        if live and not self._was_live:
            self._live_now = True
            self._show_crossings()
        self._was_live = live
        if g.number != self._shown and not g.busy:
            self._shown = g.number
            e.stop()  # the slide need not be lit any longer
            self._show()
        key = id(g.saved), g.outdated
        if key != self._listed:
            self._listed = key
            self._fill()
        if not self._seen:
            return
        self.laser.update_state()
        self.stage.update_state()
        free = not e.busy_with and e.state in ("idle", "live")
        for w in (self.spacing, self.channel, self.average, self.live):
            w.setEnabled(free)
        self.laser.setEnabled(not g.busy)
        self.live.setChecked(live)
        self.live.setText("Stop live view" if live else "Show grid")
        self.take.setEnabled(free and live)
        there = not g.busy and not self._live_now
        self.again.setEnabled(there and g.image is not None)
        self.remove.setEnabled(there and self._selected is not None)
        self.keep.setEnabled(there and g.now is not None and not g.kept)
        self.keep.setText("In use" if g.kept else f"Use it for the focus at {g.focus:.0f} µm" if g.image is not None and lens.present(e.cfg) else "Use it")
        self.hint.setVisible(there and g.image is not None)
        self.result.set(*self._found())
        if g.busy:
            shown = "busy", g.busy
        elif g.error:
            shown = "warning" if g.error == "Stopped." else "error", g.error
        elif live:
            shown = "idle", "Live, full field"
        else:
            shown = "", "Simulated: a slide with a grid lies under the microscope while this page is open." if e.simulated else ""
        self.state.set(*shown)
        if g.unreadable:
            self.use.set("error", g.unreadable)
        elif g.saved is None or not g.saved.measured:
            self.use.set("idle", "Not measured yet: images are shown as they are scanned")
        elif g.outdated:
            self.use.set("warning", "Not used: frequency, voltages or the curve of the lens were changed since. Measure it again.")
        else:
            n = len(g.saved.measured)
            self.use.set("ok", "Live images are shown corrected (button Undistort at the top)"
                         + (f", calculated from {n} focuses" if n > 1 else ", the same at every focus: measure others too" if lens.present(e.cfg) else ""))
