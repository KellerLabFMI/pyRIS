"""Fluorescence lifetimes (engine: twophoton/flim/). Opened from the images; only on setups with a photon timing unit.

The colour of a pixel is its lifetime, its brightness the number of its photons. Beside it the decay of the ROI that is chosen in the table, with a fit, the
phasors of all ROIs, and the lifetimes over time. Live, of the photons of the last seconds, or of all photons of a saved file.
"""

from __future__ import annotations

import threading
import time

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon

from ...engine.twophoton.flim import decay, offline
from ...engine.twophoton.flim.lens import ALL
from ...engine.twophoton.settings import pmt_name
from .. import tables, theme
from ..image_panel import view_flip
from ..plots import Axis
from ..reset_view import ResetView

COLORS = "CET-I1"  # all equally bright: only photons make a pixel brighter
COLUMNS = ("ROI", "Photons", "Lifetime (ns)", "Fit (ns)", "Bound (%)")
TOO_MANY = 0.05  # photons per laser pulse
CROWDED = 0.1  # the same at the brightest places
FIT_S = 0.05  # for the fits of all ROIs at one update; the rest has its turn at the next ones


def colored(tau, photons, low: float, high: float, least: float) -> np.ndarray:
    """RGB image. Pixels without a lifetime are grey."""
    table = pg.colormap.get(COLORS).getLookupTable(0, 1, 256, alpha=False).astype(np.float32)
    grey = table.mean()
    known = np.isfinite(tau) & (photons >= least)
    at = np.where(known, (np.nan_to_num(tau) - low) / max(high - low, 1e-6), 0).clip(0, 1)
    rgb = np.where(known[..., None], table[(at * 255).astype(np.uint8)], grey)
    full = np.percentile(photons, 99.5) if photons.size else 0
    return (rgb * np.clip(photons / max(full, 1), 0, 1)[..., None]).astype(np.uint8)


class _Decades(Axis):
    """Of a logarithm: words only at 100, 1000, ... The others would lie over each other."""

    def logTickStrings(self, values, scale, spacing):
        return [w if abs(v - round(v)) < 1e-6 else "" for v, w in zip(values, super().logTickStrings(values, scale, spacing))]


class FlimWindow(QtWidgets.QWidget):
    COURSE = "Over time"
    _read = QtCore.Signal(object)  # a file, from its thread

    def __init__(self, engine, parent=None):
        super().__init__(parent, QtCore.Qt.WindowType.Window)
        import scipy.ndimage
        import scipy.optimize  # noqa: F401 - now, not when the first photons come: it takes half a second
        self.setWindowTitle("Lifetimes")
        self.engine, self.flim = engine, engine.flim
        self.d = self.flim.d
        self.saved = None  # (view, responses of the detectors) of a file that is open
        self._drawn, self._fit, self._job = None, None, None
        self._fits, self._next = {}, 0  # of the ROIs by name; the one whose turn it is
        self._part = 0.0
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*[SIZE["padding"]] * 4)
        lay.setSpacing(SIZE["gap"])
        self.status, self.working = theme.Status(), theme.Working()
        self.working.stopped.connect(self._stop_reading)
        lay.addLayout(self.working.beside(self.status))
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        lay.addLayout(row, 1)
        left = QtWidgets.QVBoxLayout()
        left.setSpacing(SIZE["gap"])
        left.addWidget(self._image(), 3)
        left.addWidget(self._rois(), 2)
        row.addLayout(left, 5)
        row.addWidget(self._graphs(), 4)
        row.addWidget(self._settings(), 0)
        self._read.connect(self._opened)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.resize(1500, 860)
        self.tick()

    # ------------------------------------------------------------------ building
    @staticmethod
    def _plot(across, up, axes=None):
        p = pg.PlotWidget(axisItems=axes)
        p.setMouseEnabled(x=False, y=False)
        p.setMenuEnabled(False)
        p.hideButtons()
        p.setMinimumSize(200, 130)
        p.setLabel("bottom", across)
        p.setLabel("left", up)
        return p

    def _image(self):
        panel = theme.Panel("Image")
        v = theme.body_layout(panel)
        self.view = pg.GraphicsView()
        self.box = pg.ViewBox(lockAspect=True, enableMenu=False)
        self.view.setCentralItem(self.box)
        fx, fy = view_flip(self.engine.cfg)
        self.box.invertX(fx)
        self.box.invertY(not fy)
        self.picture = pg.ImageItem(axisOrder="row-major")
        self.box.addItem(self.picture)
        self.reset = ResetView(lambda: self.box.autoRange(padding=0))
        self.reset.add(self.view, self.box)
        v.addWidget(self.view, 1)
        self.key = self._plot("Lifetime (ns)", "")
        self.key.setMinimumSize(200, 60)
        self.key.setFixedHeight(60)
        self.key.hideAxis("left")
        self.ramp = pg.ImageItem(np.arange(256, dtype=np.uint8)[None], axisOrder="row-major", levels=(0, 255))
        self.ramp.setLookupTable(pg.colormap.get(COLORS).getLookupTable(0, 1, 256, alpha=False))
        self.key.addItem(self.ramp)
        v.addWidget(self.key)
        return panel

    def _rois(self):
        panel = theme.Panel("ROIs")
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, COLUMNS, COLUMNS[1:], read_only=True)
        self.table.setToolTip("Lifetime: from the phasor. Fit: mean of the lifetimes in the fit. Bound: share of the molecules with the second lifetime")
        self.table.itemSelectionChanged.connect(self._draw_again)
        theme.body_layout(panel).addWidget(self.table)
        return panel

    def _graphs(self):
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(SIZE["gap"])
        t = theme.current()
        accent, text = pg.mkPen(t.accent, width=2), pg.mkBrush(t.text)
        a, b, c = theme.Panel("Decay"), theme.Panel("Phasors"), theme.Panel(self.COURSE)
        self.decay_plot = self._plot("Time after the laser pulse (ns)", "Photons", {"left": _Decades("left")})
        self.decay_plot.setLogMode(y=True)
        self.points = self.decay_plot.plot(pen=None, symbol="o", symbolSize=4, symbolPen=None, symbolBrush=text)
        self.line = self.decay_plot.plot(pen=accent)
        self.phasors = self._plot("g", "s")
        self.phasors.setAspectLocked(True)
        self.phasors.getAxis("left").enableAutoSIPrefix(False)
        self.phasors.getAxis("bottom").enableAutoSIPrefix(False)
        self.phasors.setRange(xRange=(0, 1), yRange=(0, 0.55))
        turn = np.linspace(0, np.pi, 100)
        self.single = self.phasors.plot(0.5 + 0.5 * np.cos(turn), 0.5 * np.sin(turn), pen=pg.mkPen(t.text2))  # where single decays are
        self.marks = self.phasors.plot([], [], pen=None, symbol="o", symbolSize=7, symbolPen=None, symbolBrush=text)
        self.mark = self.phasors.plot([], [], pen=None, symbol="o", symbolSize=13, symbolPen=accent, symbolBrush=None)
        self.course_plot = self._plot("Time (s)", "Lifetime (ns)")
        self.course = self.course_plot.plot(pen=accent, connect="finite")
        self.course_panel = c
        for panel, plot in ((a, self.decay_plot), (b, self.phasors), (c, self.course_plot)):
            theme.body_layout(panel).addWidget(plot, 1)
            v.addWidget(panel, 1)
        return w

    def _number(self, key, low, high, step, suffix="", decimals=0, index=None, whole=False):
        box = QtWidgets.QSpinBox() if whole else QtWidgets.QDoubleSpinBox()
        box.setRange(low, high)
        box.setSingleStep(step)
        if not whole:
            box.setDecimals(decimals)
        box.setSuffix(suffix)
        box.setKeyboardTracking(False)
        box.setValue(self.d[key] if index is None else self.d[key][index])

        def changed(x):
            if index is not None:
                x = [x if k == index else old for k, old in enumerate(self.d[key])]
            self.flim.set(**{key: x})
            self._drawn = None
        box.valueChanged.connect(changed)
        return box

    def _button(self, words, tip, clicked, picture=None):
        b = QtWidgets.QPushButton(words)
        b.setToolTip(tip)
        if picture:
            b.setIcon(icon(picture))
        b.clicked.connect(clicked)
        return b

    def _settings(self):
        w = QtWidgets.QWidget()
        w.setFixedWidth(430)
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(SIZE["gap"])
        for panel in self._panels():
            v.addWidget(panel)
        v.addStretch(1)
        self._model()
        return w

    def _panels(self) -> list:
        """Of the settings, from top to bottom."""
        return [self._display_panel(), self._fit_panel(), *([self._lens()] if self.flim.lens else []), self._calibration_panel(), self._files_panel()]

    def _display_panel(self):
        panel = theme.Panel("Display")
        f = theme.body_layout(panel, QtWidgets.QFormLayout)
        self.detector = QtWidgets.QComboBox()
        self.detector.setToolTip("Whose photons are shown")
        for k, n in enumerate(self._inputs()):
            if n is not None:
                self.detector.addItem(pmt_name(self.engine.cfg, k), k)
        self.detector.currentIndexChanged.connect(self._draw_again)
        f.addRow("Detector", self.detector)
        self.plane = QtWidgets.QComboBox()
        self.plane.setToolTip("Depth of the focus with the TAG lens, downwards from where it is without the lens. ROIs count the photons of this depth")
        if self.flim.lens:
            f.addRow("Depth", self.plane)
            self._planes()
        self.plane.activated.connect(self._other_plane)
        self.low, self.high = (self._number("tau_ns", 0, 100, 0.1, " ns", 2, i) for i in (0, 1))
        self.low.setToolTip("Lifetime with the first colour. Shorter ones have it, too")
        self.high.setToolTip("Lifetime with the last colour. Longer ones have it, too")
        f.addRow("Colours from, to", theme.side_by_side(self.low, self.high))
        self._more_display(f)
        self.smooth = self._number("smooth", 1, 25, 2, " pixels", whole=True)
        self.smooth.setToolTip("The lifetime of a pixel is made from the photons of so many pixels in each direction. The brightness stays sharp only with 1")
        f.addRow("Average over", self.smooth)
        self.least = self._number("least_photons", 1, 100000, 10, whole=True)
        self.least.setToolTip("Pixels with fewer photons are grey")
        f.addRow("Photons at least", self.least)
        return panel

    def _more_display(self, f):
        """What only the live images have."""
        self.seconds = self._number("seconds", 0.5, 600, 1, " s", 1)
        self.seconds.setToolTip("The live images are made from the photons of this time")
        f.addRow("Photons of", self.seconds)
        self.sine = QtWidgets.QCheckBox("Places as the mirror moves")
        self.sine.setToolTip("Straight images: the mirror is slower near the ends of the lines. Off: the pixels of the recorded images, on which the ROIs were drawn")
        self.sine.setChecked(bool(self.d["sine"]))
        self.sine.toggled.connect(lambda on: self.flim.set(sine=on))
        f.addRow("", self.sine)

    def _fit_panel(self):
        panel = theme.Panel("Fit")
        f = theme.body_layout(panel, QtWidgets.QFormLayout)
        self.parts = QtWidgets.QComboBox()
        self.parts.setToolTip("Two: if a part of the molecules is in another state, such as bound. Needs more photons")
        self.parts.addItem("One lifetime", 1)
        self.parts.addItem("Two lifetimes", 2)
        f.addRow("Model", self.parts)
        self.known = []
        for words in ("First lifetime", "Second lifetime"):
            box = QtWidgets.QDoubleSpinBox()
            box.setRange(0, 50)
            box.setDecimals(2)
            box.setSingleStep(0.1)
            box.setSuffix(" ns")
            box.setKeyboardTracking(False)
            theme.word_at_lowest(box, "Fitted")
            box.setToolTip("For a FRET sensor: enter both lifetimes, measured with the donor alone and with all of it bound. The bound share is then much more exact")
            box.valueChanged.connect(self._draw_again)
            self.known.append(box)
            f.addRow(words, box)
        self.parts.currentIndexChanged.connect(self._model)
        self.words = theme.label("", wrap=True)
        theme.body_layout(panel).addWidget(self.words)
        return panel

    def _calibration_panel(self):
        panel = theme.Panel("Calibration")
        body = theme.body_layout(panel)
        self.calibration = theme.label("", wrap=True)
        body.addWidget(self.calibration)
        self.dye = QtWidgets.QDoubleSpinBox()
        self.dye.setRange(0.01, 50)
        self.dye.setDecimals(2)
        self.dye.setValue(4.0)
        self.dye.setSuffix(" ns")
        self.dye.setAccessibleName("Lifetime of the dye")
        self.dye.setToolTip("Lifetime of the dye with which you calibrate, from the literature")
        self.dye_btn = self._button("Dye of this lifetime", "Fill the whole image with a dye whose lifetime you know, and start the live view. Calibrates every detector that sees it", self._with_dye)
        self.fit_btn = self._button("Take from the fit", "When the light of a pulse arrives and how much it is spread, from the fit of the decay that is shown. "
                                    "Less exact than a dye that is known", self._from_fit)
        body.addLayout(theme.side_by_side((self.dye, 0), (self.dye_btn, 1), (self.fit_btn, 1)))
        self.align_btn = self._button("Align lines", "If odd and even lines are shifted against each other in this image but not in that of the digitizer", self._align)
        body.addWidget(self.align_btn)
        return panel

    def _files_panel(self):
        panel = theme.Panel("Files")
        body = theme.body_layout(panel)
        self.record = QtWidgets.QCheckBox("Save the photons of recordings")
        self.record.setToolTip("Every photon, in a file ending with _photons.ptu beside the images")
        self.record.setChecked(self.flim.record)
        self.record.toggled.connect(lambda on: setattr(self.flim, "record", on))
        body.addWidget(self.record)
        self.open_btn = self._button("Open file", "A .ptu file that pyRIS recorded", self._choose, "folder-open")
        self.live_btn = self._button("Back to live", "Close the file and show the unit again", self._live)
        self.csv_btn = self._button("Save values", "Lifetimes of all ROIs over time, as a .csv file", self._save_values)
        body.addLayout(theme.side_by_side(self.open_btn, self.live_btn, self.csv_btn))
        return panel

    def _lens(self):
        panel = theme.Panel("TAG lens")
        f = theme.body_layout(panel, QtWidgets.QFormLayout)
        planes = self._number("lens_planes", 1, 100, 1, whole=True)
        planes.setToolTip("Equally far apart. More planes: fewer photons in each")
        reach = self._number("lens_range_um", 1, 1000, 5, " µm", 1)
        reach.setToolTip("How far the focus goes up and down from its middle. Measure it with beads at the voltage of the lens that you use")
        for box in (planes, reach):
            box.valueChanged.connect(self._planes)
        f.addRow("Depths", planes)
        f.addRow("Travel ±", reach)
        up = QtWidgets.QCheckBox("Turn the depths round")
        up.setToolTip("The photons cannot tell up from down: move the stage up, and see whether the cells go to deeper planes")
        up.setChecked(bool(self.d["lens_up"]))
        up.toggled.connect(lambda on: self.flim.set(lens_up=on))
        f.addRow("", up)
        self.depth_btn = self._button("Align depths", "Finds from the photons where in its period the lens turns round. Once, on cells at different depths; again after "
                                      "any change at the lens", lambda: self._try(self.flim.align_depths))
        f.addRow("", self.depth_btn)
        return panel

    def _planes(self, *_):
        lens, now = self.flim.lens, self.flim.plane
        self.plane.clear()
        self.plane.addItem("All together", ALL)
        for k in range(lens.planes):
            self.plane.addItem(f"{lens.z_um(k):+.0f} µm", k)
        if now >= lens.planes:
            self.flim.set_plane(ALL)
        self.plane.setCurrentIndex(max(0, self.plane.findData(self.flim.plane)))

    def _other_plane(self, *_):
        self.flim.set_plane(self.plane.currentData())
        if self.saved is not None:
            self.read(self.saved[0].info["path"])

    def _inputs(self) -> list:
        n = len(self.engine.channels)
        return [x or None for x in (list(self.d["inputs"]) + [0] * n)[:n]]

    # ------------------------------------------------------------------ drawing
    def open(self):
        self.show()
        self.raise_()
        self.activateWindow()
        self.timer.start(100)
        self.tick()

    def closeEvent(self, ev):
        self.timer.stop()
        self._stop_reading()
        super().closeEvent(ev)

    def shown(self):
        """(view, response of the detector that is chosen) on the screen."""
        view, known = self.saved or (self.flim.view, self.flim.responses)
        k = view.detectors[self._row(view)] if view else self.detector.currentData()
        return view, known[k] if k is not None and k < len(known) else None

    def _model(self, *_):
        self.known[1].setEnabled(self.parts.currentData() == 2)
        self._draw_again()

    def _draw_again(self, *_):
        self._drawn, self._fits = None, {}

    def tick(self):
        """Never in the way of a recording: it only draws what the process of the unit has made."""
        self._state()
        if self._job is not None:
            self.working.set(self._part)
        view, response = self.shown()
        key = (id(view), response and (response.t0_ns, response.sigma_ns))
        if key == self._drawn:
            return
        self._drawn = key
        if view is None:
            for x in (self.points, self.line, self.marks, self.mark, self.course):
                x.setData([], [])
            self.picture.clear()
            self.table.setRowCount(0)
            self.words.setText("")
            self._fit = None
            return
        self._fill(view, response)
        self._draw_image(view, response)

    def _state(self):
        f, saved = self.flim, self.saved
        state = f.state or {}
        running = f.run is not None and saved is None
        self.live_btn.setEnabled(saved is not None)
        self.csv_btn.setEnabled(bool(f.courses) and saved is None)
        self.dye_btn.setEnabled(running and f.view is not None)
        self.align_btn.setEnabled(running and f.view is not None)
        if f.lens:
            self.depth_btn.setEnabled(running and f.view is not None)
        self.fit_btn.setEnabled(self._fit is not None and saved is None)
        self.record.setEnabled(self.engine.state != "recording")
        self.open_btn.setEnabled(self._job is None and self.engine.state != "recording")
        r = self.shown()[1]
        self.calibration.setText(f"Light arrives at {r.t0_ns:.2f} ns, spread {1000 * r.sigma_ns:.0f} ps ({r.source})" if r else
                                 "This detector is not calibrated: its image has no lifetimes yet.")
        if self._job is not None:
            self.status.set("busy", "Reading the file")
        elif saved:
            self.status.set("idle", f"File: {saved[0].info['path']}")
        elif "error" in state:
            self.status.set("error", f"Photon timing unit: {state['error']}")
        elif not state:
            self.status.set("busy", "Connecting the photon timing unit")
        elif not running or not f.rates:
            self.status.set("idle" if not running else "ok", f"{state['label']}. {'Start the live view' if not running else 'Measuring'}")
        else:
            most = max(f.rates["inputs"], default=0)
            share = decay.pile_up(most, f.rates["sync"])
            words = f"{most / 1e6:.2f} million photons per second, {100 * share:.1f} % of the laser pulses"
            info = f.view.info if f.view else {}
            crowded = info.get("crowded", 0.0)
            if info.get("lost") and not self.d["frame_marker"]:
                self.status.set("warning", "The laser pulses failed for a time, so the lines can be at the wrong place: stop and start again")
            elif crowded > CROWDED and share <= TOO_MANY:
                self.status.set("warning", f"{words}, but {100 * crowded:.0f} % at the brightest places: lifetimes there get too short. Use less laser power")
            elif share > TOO_MANY:
                self.status.set("warning", f"{words}. Above {100 * TOO_MANY:.0f} % the lifetimes get too short: use less laser power")
            elif info.get("left_out"):
                self.status.set("warning", f"{words}. This computer cannot show all of them; the file has them all")
            else:
                self.status.set("ok", words + (f". {info['missed_lines']} line pulses were missing" if info.get("missed_lines") else ""))

    def _row(self, view) -> int:
        """Of the detector in the view."""
        k = self.detector.currentData()
        return view.detectors.index(k) if k in view.detectors else 0

    def _draw_image(self, view, response):
        low, high = self.d["tau_ns"]
        self.ramp.setRect(QtCore.QRectF(low, 0, max(high - low, 0.01), 1))
        self.key.setXRange(low, max(high, low + 0.01), padding=0)
        k = self._row(view)
        n = view.counts[k]
        tau, used = view.tau(k, response, int(self.d["smooth"])) if response else (np.full(n.shape, np.nan), n)
        rgb = colored(tau, used, low, high, float(self.d["least_photons"]))[view.info["flyback"]:]
        first = self.picture.image is None or self.picture.image.shape != rgb.shape
        self.picture.setImage(rgb, levels=(0, 255))
        if first:
            self.box.setAspectLocked(True, view.info["aspect"])
            self.box.autoRange(padding=0)

    def fit_of(self, view, k, r, response):
        """Fit of one ROI, or the reason why there is none."""
        parts = self.parts.currentData()
        fixed = {f"tau{i + 1}": box.value() for i, box in enumerate(self.known[:parts]) if box.value() > 0}
        if response:
            fixed.update(t0=response.t0_ns, sigma=max(response.sigma_ns, 0.02))
        try:
            return decay.fit(view.decays[k, r], view.clock, parts, fixed, response)
        except ValueError as error:
            return str(error)

    def _some_fits(self, view, k, chosen, response) -> dict:
        """The ROI that is chosen always, of the others as many as there is time for."""
        end, names = time.perf_counter() + FIT_S, view.names
        self._fits = {n: f for n, f in self._fits.items() if n in names}
        self._fits[names[chosen]] = self.fit_of(view, k, chosen, response)
        for _ in names:
            if self.saved is None and time.perf_counter() > end:
                break
            self._next = (self._next + 1) % len(names)
            if self._next != chosen:
                self._fits[names[self._next]] = self.fit_of(view, k, self._next, response)
        return self._fits

    def _fill(self, view, response):
        k, scale = self._row(view), decay.Scale(view.clock, response) if response else None
        t = self.table
        chosen = min(max(t.currentRow(), 0), len(view.names) - 1)
        t.blockSignals(True)
        t.setRowCount(len(view.names))
        points, fits = [], self._some_fits(view, k, chosen, response)
        for r, name in enumerate(view.names):
            z, n = view.phasor_of(k, r)
            tau = float(scale.tau(z.real, z.imag)) if scale else np.nan
            points.append(complex(*scale.corrected(z.real, z.imag)) if scale else complex(np.nan, np.nan))
            f = fits.get(name)
            good = isinstance(f, decay.Fit)
            words = (name, f"{n:,.0f}", f"{tau:.2f}" if np.isfinite(tau) else "", f"{f.tau_mean:.2f}" if good else "",
                     f"{100 * f.amounts[1]:.0f}" if good and len(f.amounts) == 2 else "")
            for c, text in enumerate(words):
                if t.item(r, c) is None:
                    t.setItem(r, c, QtWidgets.QTableWidgetItem())
                t.item(r, c).setText(text)
            if r == chosen:
                self._show_fit(view, view.decays[k, r], f)
        t.selectRow(chosen)
        t.blockSignals(False)
        self.marks.setData([z.real for z in points], [z.imag for z in points])
        self.mark.setData([points[chosen].real], [points[chosen].imag])
        self.course.setData(*self._course(view, k, chosen, scale))

    def _course(self, view, k, chosen, scale) -> tuple:
        """(times, lifetimes) of the ROI that is chosen."""
        course = [(s, tau) for s, kk, name, _, tau in self.flim.courses if kk == view.detectors[k] and name == view.names[chosen]] if self.saved is None else []
        return [c[0] for c in course], [c[1] for c in course]

    def _show_fit(self, view, counts, f):
        good = isinstance(f, decay.Fit)
        self._fit = f if good else None
        some = counts > 0
        width = view.clock.width
        seen = width > 0
        even = width[seen].mean() / np.where(seen, width, np.nan)  # some bins have one channel of the unit less than others
        self.points.setData(view.clock.centers[some], (counts * even)[some])
        self.line.setData(view.clock.centers[seen] if good else [], (f.expected * even)[seen] if good else [])
        if counts.max() > 1:
            self.decay_plot.setYRange(np.log10(max(1, counts[some].min())), np.log10(1.3 * counts.max()), padding=0)
        if not good:
            self.words.setText(f)
            return
        taus = " and ".join(f"{tau:.2f}" + (f" ± {f.errors[name]:.2f}" if name in f.errors else "") for tau, name in zip(f.taus, ("tau1", "tau2")))
        bound = f", {100 * f.amounts[1]:.0f} % with the second one" if len(f.taus) == 2 else ""
        self.words.setText(f"{taus} ns{bound}. Background {100 * f.background:.0f} %. Misfit {f.chi2:.2f} (1 is good)")

    # ------------------------------------------------------------------ buttons
    def _try(self, what, done: str = ""):
        try:
            what()
        except (RuntimeError, ValueError, OSError) as error:
            QtWidgets.QMessageBox.warning(self, "Lifetimes", str(error))
        self._drawn = None

    def _with_dye(self):
        self._try(lambda: self.flim.calibrate_with(self.dye.value()))

    def _from_fit(self):
        """From a fit of the same decay in which nothing about the instrument is taken as known."""
        def go():
            view = self.flim.view
            if view is None:
                raise RuntimeError("Start the live view first.")
            f = self.fit_of(view, self._row(view), max(0, self.table.currentRow()), None)
            if isinstance(f, str):
                raise RuntimeError(f)
            self.flim.calibrate(view.detectors[self._row(view)], decay.Response(f.t0, f.sigma, "from a fit"))
        self._try(go)

    def _align(self):
        self._try(self.flim.align)

    def _save_values(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save lifetimes", "lifetimes.csv", "CSV (*.csv)")
        if path:
            self._try(lambda: self.flim.save_courses(path))

    # ------------------------------------------------------------------ files
    def _choose(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open photons", str(self.engine.cfg["save_folder"]), "Photons (*.ptu)")
        if path:
            self.read(path)

    def read(self, path):
        """In a thread. It gives way to recordings: it stops when one begins."""
        self._stop_reading()
        job = self._job = {"stop": False}
        self._part = 0.0
        regions, layer, sine = list(self.engine.regions), self.engine.layer, bool(self.d["sine"])
        plane, lens = self.flim.plane, self.flim.lens  # as it is set now: it can have been aligned after the recording

        def progress(part):
            self._part = part
            return not job["stop"] and self.engine.state != "recording"

        def work():
            try:
                got = offline.load(path, regions, layer, sine, progress=progress, plane=plane, lens=lens)
            except InterruptedError:
                got = None
            except Exception as error:
                got = str(error) or type(error).__name__
            self._read.emit((job, got))
        threading.Thread(target=work, name="read photons", daemon=True).start()

    def _stop_reading(self):
        if self._job is not None:
            self._job["stop"] = True

    def _opened(self, what):
        job, got = what
        if job is not self._job:
            return
        self._job = None
        self.working.set(None)
        if isinstance(got, str):
            QtWidgets.QMessageBox.warning(self, "Lifetimes", got)
        elif got is not None:
            view, response = got
            self.saved = view, response if any(response) else self.flim.responses
            self._draw_again()

    def _live(self):
        self.saved = None
        self._draw_again()
