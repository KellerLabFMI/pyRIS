"""Measuring the point spread function (PSF) with fluorescent beads, and the log of all measurements (engine: psf.py)."""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, icon

from ...engine.twophoton.devices import LOCKED
from ...engine.twophoton.scan import MAX_ZOOM
from ...engine.twophoton.settings import pmt_name
from .. import theme
from ..detach import seen
from ..image_panel import ImagePanel
from .laser_panel import LaserPanel
from .stage_panel import StagePanel

COLUMNS = ("Measured", "x (µm)", "y (µm)", "z (µm)", "Beads", "Size (µm)", "Laser", "Objective", "Note", "State")


def ago(measured: str) -> str:
    days = (datetime.now().date() - datetime.fromisoformat(measured).date()).days
    return "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago"


def size_words(entry: dict) -> str:
    return " x ".join(f"{v:.2f}" for v in entry["fwhm_um"]) + " µm (x, y, z)"


class PsfView(QtWidgets.QWidget):
    """The average of the beads through its middle, seen along each axis, and below it the profiles with the fit."""

    CUTS = (("x", "y"), ("x", "z"), ("y", "z"))

    def __init__(self):
        super().__init__()
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(SIZE["gap"])
        t = theme.current()
        self.images, self.profiles = [], []
        for c, (across, down) in enumerate(self.CUTS):
            p = self._plot(across, down)
            p.setAspectLocked(True)
            p.invertY(True)
            img = pg.ImageItem()
            p.addItem(img)
            grid.addWidget(p, 0, c)
            self.images.append(img)
        for c, a in enumerate("xyz"):
            p = self._plot(a, None)
            p.setYRange(-0.05, 1.1)
            fitted = p.plot(pen=pg.mkPen(t.accent, width=2))
            measured = p.plot(pen=None, symbol="o", symbolSize=5, symbolPen=None, symbolBrush=pg.mkBrush(t.text))
            grid.addWidget(p, 1, c)
            self.profiles.append((measured, fitted))
        self.key = theme.label("Points: average of the beads. Line: the PSF that was fitted, without the size of the beads.", wrap=True)
        grid.addWidget(self.key, 2, 0, 1, 3)
        grid.setRowStretch(0, 3)
        grid.setRowStretch(1, 2)

    @staticmethod
    def _plot(across, down):
        p = pg.PlotWidget()
        p.setMouseEnabled(x=False, y=False)
        p.setMenuEnabled(False)
        p.hideButtons()
        p.setMinimumSize(120, 110)
        p.setLabel("bottom", f"{across} (µm)")
        if down:
            p.setLabel("left", f"{down} (µm)")
        return p

    def show_psf(self, images: dict):
        a, size, fit = images["measured"], images["grid_um"], images["fitted"]  # z, y, x
        middle = [n // 2 for n in a.shape]
        for img, (across, down) in zip(self.images, self.CUTS):
            i, j = "zyx".index(across), "zyx".index(down)
            cut = [slice(None)] * 3
            other = 3 - i - j
            cut[other] = middle[other]
            flat = a[tuple(cut)] if j < i else a[tuple(cut)].T  # [down, across]
            img.setImage(flat.T, levels=(0, float(a.max())))
            w, h = size[i] * a.shape[i], size[j] * a.shape[j]
            img.setRect(QtCore.QRectF(-w / 2, -h / 2, w, h))
        for (measured, fitted), i in zip(self.profiles, (2, 1, 0)):
            line = [m if k != i else slice(None) for k, m in enumerate(middle)]
            at = (np.arange(a.shape[i]) - middle[i]) * size[i]
            measured.setData(at, a[tuple(line)] / a[tuple(middle)])
            fitted.setData(at, fit[tuple(line)] / fit[tuple(middle)])


class PsfPage(QtWidgets.QWidget):
    def __init__(self, engine, problem):
        super().__init__()
        self.engine, self.psf, self.problem = engine, engine.psf, problem
        self._then = None  # what to do once live view has stopped
        self._shown = None  # the result on the page
        self._entries = None
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        self.laser = LaserPanel(engine)
        self.stage = StagePanel(engine, problem)
        row.addWidget(self._column(400, self._build_settings(), self.laser))
        middle = QtWidgets.QVBoxLayout()
        middle.setSpacing(SIZE["gap"])
        row.addLayout(middle, 1)
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(SIZE["gap"])
        middle.addLayout(top, 3)
        self.image = ImagePanel("", (engine.sensor.width, engine.sensor.height), kind="int16")
        self.marks = pg.ScatterPlotItem(size=26, pen=pg.mkPen(theme.current().accent, width=2), brush=None, symbol="o")
        self.image.vb.addItem(self.marks)
        top.addWidget(self.image, 1)
        top.addWidget(self._build_result(), 1)
        middle.addWidget(self._build_log(), 2)
        row.addWidget(self._column(368, self.stage))
        self._set_channel()
        self._changed()
        self.fill_log()

    @property
    def cfg(self) -> dict:
        return self.engine.cfg["psf"]

    def refresh(self):
        """The page is opened: the folder of the log or the calibration may have changed."""
        d = self._entry()
        self._changed()
        self.fill_log(select=d["id"] if d else None)

    @staticmethod
    def _column(width, *panels):
        scroll, inside = QtWidgets.QScrollArea(), QtWidgets.QWidget()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedWidth(width)
        scroll.setWidget(inside)
        lay = QtWidgets.QVBoxLayout(inside)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(SIZE["gap"])
        for p in panels:
            lay.addWidget(p)
        lay.addStretch(1)
        return scroll

    # ------------------------------------------------------------------ building
    def _spin(self, key, low, high, decimals, step, unit, tip, prefix=""):
        w = QtWidgets.QDoubleSpinBox() if decimals else QtWidgets.QSpinBox()
        w.setRange(low, high)
        if decimals:
            w.setDecimals(decimals)
        w.setSingleStep(step)
        w.setPrefix(prefix)
        w.setSuffix(unit)
        w.setToolTip(tip)
        w.setKeyboardTracking(False)
        w.setValue((float if decimals else int)(self.cfg[key] or 0))
        w.valueChanged.connect(lambda v: self._set(key, v))
        return w

    def _text(self, key, hint):
        w = QtWidgets.QLineEdit(str(self.cfg[key] or ""))
        w.setPlaceholderText(hint)
        w.textChanged.connect(lambda v: self._set(key, v.strip()))
        return w

    def _build_settings(self):
        p = theme.Panel("Measure the PSF")
        v = p.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.bead = self._spin("bead_um", 0, 10, 3, 0.05, " µm", "Diameter as given by the maker. It is taken out of the measured widths. Beads of "
                               "0.1 to 0.2 µm are smaller than the PSF, so their exact size matters little.")
        self.bead.setSpecialValueText("enter it")
        self.bead_name = self._text("bead_name", "maker, colour, lot")
        self.objective = self._text("objective", "e.g. 16x 0.8 W")
        self.note = QtWidgets.QLineEdit()
        self.note.setPlaceholderText("saved with it")
        self.zoom = self._spin("zoom", 1.5, MAX_ZOOM, 1, 1, " x", "Smaller field with the same number of pixels: both scanners move less")
        self.range = self._spin("range_um", 2, 200, 1, 1, " µm", "Above and below the present depth. About 3 times the expected width in z",
                                prefix="± ")
        self.step = self._spin("step_um", 0.05, 10, 2, 0.1, " µm", "Between two depths, with fine z. At least 5 steps in the expected width in z")
        self.average = self._spin("average", 2, 1000, 0, 5, " frames", "Averaged at each depth")
        self.channel = QtWidgets.QComboBox()
        for k in range(len(self.engine.channels)):
            self.channel.addItem(pmt_name(self.engine.cfg, k))
        self.channel.setCurrentIndex(min(int(self.cfg["channel"]), self.channel.count() - 1))
        self.channel.setToolTip("The channel in which the beads are measured. The images of all channels are stored.")
        self.channel.currentIndexChanged.connect(self._set_channel)
        self.pixels = QtWidgets.QCheckBox("Measure the size of a pixel first")
        self.pixels.setChecked(bool(self.cfg["measure_pixels"]))
        self.pixels.setToolTip("The stage moves a few µm in x and y and returns. Without it the size is calculated from that of the full field, which "
                               "is only right if the field follows the voltages of the scanners exactly.")
        self.pixels.toggled.connect(lambda on: self._set("measure_pixels", on))
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(SIZE["gap"])
        grid.setVerticalSpacing(SIZE["gap"])
        for i, (words, w) in enumerate((("Bead diameter", self.bead), ("Beads", self.bead_name), ("Objective", self.objective), ("Note", self.note),
                                        ("Zoom", self.zoom), ("Channel", self.channel), ("Depth range", self.range), ("Step", self.step))):
            grid.addWidget(theme.form_field(words, w), i // 2, i % 2)
        grid.addWidget(theme.form_field("Average", self.average), 4, 0)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        v.addLayout(grid)
        v.addWidget(self.pixels)
        self.words = theme.Status()
        v.addWidget(self.words)
        self.live = QtWidgets.QPushButton("Show beads")
        self.live.setCheckable(True)
        self.live.setIcon(icon("crosshair"))
        self.live.setToolTip("Live view of the small field, to focus on the beads and set laser power and gain. Nothing is saved.")
        self.live.clicked.connect(self._live)
        self.measure = QtWidgets.QPushButton("Measure PSF")
        self.measure.setIcon(theme.own_icon("psf"))
        self.measure.setToolTip("Images at all depths around the present one, with fine z. The stage returns; the result is stored in the log.")
        self.measure.clicked.connect(self._measure)
        v.addLayout(theme.side_by_side((self.live, 1), (self.measure, 1)))
        self.bar = QtWidgets.QProgressBar()
        self.bar.setTextVisible(False)
        v.addWidget(self.bar)
        self.state = theme.Status()
        v.addWidget(self.state)
        return p

    def _build_result(self):
        p = theme.Panel("Result")
        v = p.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        grid = QtWidgets.QGridLayout()
        self.values = []
        for c, a in enumerate(("Width in x", "Width in y", "Width in z")):
            name = theme.label(a)
            name.setToolTip("Full width at half maximum, without the size of the beads: median of the beads, and how much they differ")
            grid.addWidget(name, 0, c)
            self.values.append(theme.label("–", "numbers"))
            grid.addWidget(self.values[c], 1, c)
            grid.setColumnStretch(c, 1)
        v.addLayout(grid)
        self.about = theme.label("", wrap=True)
        v.addWidget(self.about)
        self.view = PsfView()
        v.addWidget(self.view, 1)
        self.empty = QtWidgets.QWidget()  # keeps the place of the view
        v.addWidget(self.empty, 1)
        return p

    def _build_log(self):
        p = theme.Panel("Log")
        v = p.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.last = theme.Status()
        self.use = QtWidgets.QPushButton("Do not use")
        self.use.setToolTip("Keep the selected measurement in the log, but do not name it in recordings")
        self.use.clicked.connect(self._use)
        self.folder = QtWidgets.QPushButton("Open folder")
        self.folder.setIcon(icon("folder-open"))
        self.folder.setToolTip("The files of the selected measurement: the PSF as TIFF for a deconvolution, the images and all numbers")
        self.folder.clicked.connect(self._open_folder)
        v.addLayout(theme.side_by_side((self.last, 1), (self.use, 0), (self.folder, 0)))
        self.table = QtWidgets.QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        for c, w in enumerate((130, 62, 62, 62, 54, 72, 66, 120, 0, 120)):
            self.table.setColumnWidth(c, w)
        self.table.horizontalHeader().setSectionResizeMode(COLUMNS.index("Note"), QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._selected)
        v.addWidget(self.table, 1)
        return p

    # ------------------------------------------------------------------ settings
    def _set(self, key, value):
        self.cfg[key] = (value or None) if key == "bead_um" else value
        if key == "zoom" and self.psf.shown and not self.psf.busy:
            self._when_idle(self._show)
        self._changed()

    def _set_channel(self, *_):
        k = self.cfg["channel"] = self.channel.currentIndex()
        suffix = self.engine.channels[k]
        self.image.title.setText(pmt_name(self.engine.cfg, k))
        self.image.set_channel(suffix, theme.channel_color(self.engine.cfg, suffix))

    def _changed(self):
        """What the settings give, or what is wrong with them."""
        wrong, unsure = self.psf.problems(), self.psf.warnings()
        (x, y), source = self.psf.pixel_size()
        text = f"{len(self.psf.depths())} depths. A pixel is {x:.3f} x {y:.3f} µm, {source}."
        self.words.set("warning" if wrong or unsure else "", " ".join((*wrong, text, *unsure)))
        self._ready = not wrong

    # ------------------------------------------------------------------ run
    def _try(self, do, *args):
        try:
            do(*args)
        except Exception as error:
            self.problem(str(error))

    def _when_idle(self, do):
        """Live view shows one field at a time: another one starts once this one has stopped."""
        if self.engine.state == "live":
            self._then = do
            self.engine.stop()
        else:
            do()

    def _show(self):
        self._try(self.psf.show)

    def _live(self, on):
        if self.engine.busy_with or self.engine.state == "recording":
            return
        self._when_idle(self._show) if on else self.engine.stop()

    def _measure(self):
        self.marks.clear()
        self._shown = None
        self.table.clearSelection()
        if self.engine.state == "live" and not self.psf.shown:
            self._when_idle(lambda: self._try(self.psf.measure, self.note.text().strip()))
        else:
            self._try(self.psf.measure, self.note.text().strip())

    def add_frame(self, frame, roi, info, k: int):
        """Of any live view or recording: the full field helps to find the beads."""
        if k == self.channel.currentIndex() and seen(self):
            self.image.show_frame(frame, roi, 1, info)

    def show_scan(self, scan):
        self.image.set_aspect(scan.aspect)
        self.image.set_field((0, scan.flyback_lines, scan.full[0], scan.full[1] - scan.flyback_lines))
        self.image.set_region(scan.shown)

    def update_state(self):
        e, psf, shown = self.engine, self.psf, seen(self)
        if e.state == "idle" and self._then:
            do, self._then = self._then, None
            do()
        if psf.shown and not psf.busy and not self.image.isVisible() and self._then is None:
            e.stop()  # nobody looks at the beads any more
        if psf.result is not None and psf.result is not self._shown and not psf.busy:
            self._shown = psf.result
            self.fill_log(select=psf.result["id"])
            skip = int(e.cfg["scan"]["flyback_lines"])
            self.marks.setData([b["pixel"] for b in psf.result["beads"]], [b["line"] + skip for b in psf.result["beads"]])
            self._changed()
        if not shown:
            return
        self.laser.update_state()
        self.stage.update_state()
        if not psf.shown and len(self.marks.data):
            self.marks.clear()
        free = not e.busy_with and e.state in ("idle", "live")
        for w in (self.bead, self.bead_name, self.objective, self.note, self.zoom, self.channel, self.range, self.step, self.average, self.pixels,
                  self.live):
            w.setEnabled(free)
        self.laser.setEnabled(not psf.busy)
        self.measure.setEnabled(free and self._ready and e.links["stage"].connected)
        theme.lock([self.measure], LOCKED if e.stage_locked else "")
        self.live.setChecked(psf.shown)
        self.live.setText("Stop live view" if psf.shown else "Show beads")
        done, of = psf.progress
        self.bar.setVisible(bool(psf.busy))
        self.bar.setMaximum(max(1, of))
        self.bar.setValue(done)
        if psf.busy:
            shown = ("active", psf.busy)
        elif psf.error:
            shown = ("warning" if psf.error == "Stopped." else "error", psf.error)
        elif e.state == "live":
            shown = ("idle", f"Live, zoom {e.job['scan'].zoom:g} x" if psf.shown else "Live, full field")
        else:
            shown = ("", "Bring beads into focus with Show beads, then measure. Simulated: beads of "
                     f"{e.cfg['simulation']['bead_um']:g} µm." if e.simulated else "Bring beads into focus with Show beads, then measure.")
        if shown != getattr(self, "_state", None):
            self._state = shown
            self.state.set(*shown)

    # ------------------------------------------------------------------ log
    def _entry(self) -> dict | None:
        rows = self.table.selectionModel().selectedRows()
        return self._entries[rows[0].row()] if rows and self._entries else None

    def fill_log(self, select=None):
        self._entries = list(self.psf.log.entries)
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._entries))
        chosen = None
        for r, d in enumerate(self._entries):
            size = [f"{v:.2f}" for v in d["fwhm_um"]] if d["fwhm_um"] else ["–"] * 3
            nm = f"{d['wavelength_nm']:g} nm" if d["wavelength_nm"] else "–"
            state = "In use" if d is self.psf.log.last() else "Can be used" if d["usable"] else "Not used" + (f": {d['why_not']}" if d["why_not"] else "")
            for c, text in enumerate((d["measured"][:16], *size, len(d["beads"]), f"{d['bead_um']:g}", nm, d["objective"], d["note"], state)):
                item = QtWidgets.QTableWidgetItem(str(text))
                item.setToolTip(str(text))
                self.table.setItem(r, c, item)
            if d["id"] == select:
                chosen = r
        self.table.blockSignals(False)
        last = self.psf.log.last()
        if last is None:
            self.last.set("idle", "No PSF was measured yet")
        else:
            nm = f" at {last['wavelength_nm']:g} nm" if last["wavelength_nm"] else ""
            self.last.set("ok", f"Last measured {ago(last['measured'])} ({last['measured'][:16]}): {size_words(last)}{nm}")
        self.table.clearSelection()
        if chosen is not None:
            self.table.selectRow(chosen)
        self._selected()

    def _selected(self):
        d = self._entry()
        for b in (self.use, self.folder):
            b.setEnabled(d is not None)
        if d is None:
            for w in self.values:
                w.setText("–")
            self.about.setText("Measure, or select a line of the log.")
            self._show_images(None)
            return
        self.use.setText("Do not use" if d["usable"] else "Use again")
        self.use.setEnabled(d["usable"] or bool(d["fwhm_um"]))
        for w, *v in zip(self.values, d["fwhm_um"] or (None,) * 3, d["spread_um"] or (None,) * 3):
            w.setText("–" if v[0] is None else f"{v[0]:.2f} ± {v[1]:.2f} µm")
        left = sum(d["left_out"].values())
        words = [f"{len(d['beads'])} beads of {d['bead_um']:g} µm in {d['channel']}" + (f", {left} left out" if left else ""),
                 f"Pixel {d['um_per_px'][0]:.3f} x {d['um_per_px'][1]:.3f} µm, {d['um_per_px_from']}"]
        if d["usable"] and len(d["beads"]) < 5:
            words.append("Few beads: better measure at another place as well")
        self.about.setText(". ".join(words) + ".")
        self.about.setToolTip("Left out: " + ", ".join(f"{n} {why}" for why, n in d["left_out"].items()) if left else "")
        try:
            new = self.psf.images if self.psf.result and self.psf.result["id"] == d["id"] and self.psf.images else self.psf.load(d["id"])
        except Exception as error:
            self._show_images(None)
            self.problem(f"The files of this PSF measurement cannot be read: {error}")
            return
        self._show_images(new)

    def _show_images(self, images):
        there = images is not None and images["measured"] is not None
        self.view.setVisible(there)
        self.empty.setVisible(not there)
        if there:
            self.view.show_psf(images)

    def _use(self):
        d = self._entry()
        why = ""
        if d["usable"]:
            why, ok = QtWidgets.QInputDialog.getText(self, "Do not use this measurement", "Reason (kept in the log):")
            if not ok:
                return
        self._try(self.psf.log.set_usable, d["id"], not d["usable"], why.strip())
        self.fill_log(select=d["id"])

    def _open_folder(self):
        d = self._entry()
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str((self.psf.log.folder / d["id"]).resolve())))
