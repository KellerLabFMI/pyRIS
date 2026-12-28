"""FRAP: the dialog that plans the bleach on the page of the opto laser, and the window with the recovery of a recording (engine: frap.py)."""

from __future__ import annotations

import csv
from dataclasses import replace

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine import frap
from ...engine.opto import StimEvent
from ...engine.twophoton import fret, gate, slm
from ...engine.twophoton.beam import same_beam
from .. import tables, theme
from ..downsample import KEEP_PERCENT
from .fret_window import button, cells, plot

COLUMNS = ("ROI", "Half-time (s)", "Mobile (%)", "Bleached (%)")
E_COLUMNS = ("ROI", "Efficiency (%)")
DRAWN = 3000  # points


def event_of(d: dict, targets: list, settle_us: float, fading_ms: float = 0.0, together: bool = False) -> StimEvent:
    """One bleach: in every pass the laser goes over all targets, each for d["pulse_ms"]. fading_ms: the light goes on for so long after the end of a pulse.
    together: a hologram lights all targets at the same time."""
    n = 1 if together else len(targets)
    pulse = float(d["pulse_ms"]) * n
    period = pulse + fading_ms + 2 * settle_us / 1000 + 1.0
    return StimEvent(float(d["before_s"]), list(targets), pulse_ms=pulse, freq_hz=1000 / period, n_pulses=int(d["passes"]), power_mw=float(d["power_mw"]), label=frap.LABEL)


class FrapDialog(QtWidgets.QDialog):
    WIDTH = 420

    def __init__(self, cfg: dict, targets: list, parent=None):
        super().__init__(parent)
        self.setWindowTitle("FRAP")
        self.d, n, together = cfg["frap"], len(targets), slm.present(cfg)
        form = QtWidgets.QFormLayout(self)
        about = theme.label(f"The {'imaging beam' if same_beam(cfg) else 'opto laser'} bleaches {n} target{'s' * (n > 1)}: {', '.join(targets)}. {'While it does so the images are dark.' if same_beam(cfg) else 'The images go on before, during and after it.'}\n\n"
                            "Leave some of the structure unbleached, and have another one in the image that is not lit: it shows how much the imaging itself bleaches.\n\n"
                            + ("The gates of the PMTs are closed during the bleach." if gate.gated(cfg) else
                               "The PMTs stay on during the bleach. Try it with little power first, and see that its light does not overload them."), whole=True, wrap=True)
        about.ensurePolished()
        about.setFixedWidth(self.WIDTH)
        about.setMinimumHeight(about.heightForWidth(self.WIDTH))
        form.addRow(about)
        self.fields = {}
        for key, words, low, high, decimals, unit, tip in (
                ("before_s", "Images before", 0.5, 3600, 1, " s", "The light before the bleach is what the recovery is compared with"),
                ("pulse_ms", "Light for each target", 0.1, 10000, 1, " ms", "In every pass"),
                ("passes", "Passes", 1, 1000, 0, "", "So often over all targets"),
                ("power_mw", "Power at each target" if together else "Power", 0.1, float(cfg["slm"]["max_mw_per_target"] if together else cfg["laser"]["max_power_mw"]), 1, " mW", "At the sample"),
                ("after_s", "Images after", 1, 86400, 1, " s", "At least four times the half-time of the recovery")):
            box = self.fields[key] = QtWidgets.QDoubleSpinBox() if decimals else QtWidgets.QSpinBox()
            box.setRange(low, high)
            if decimals:
                box.setDecimals(decimals)
            box.setSuffix(unit)
            box.setValue(self.d[key])
            box.setToolTip(tip)
            form.addRow(words, box)
        box = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.go = box.addButton("Plan", QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.go.setToolTip("Puts the bleach into the sequence and sets the length of the recording. Nothing is lit before you press Record")
        box.button(QtWidgets.QDialogButtonBox.StandardButton.Cancel).setToolTip(theme.LEAVE)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def accept(self):
        self.d.update({k: w.value() for k, w in self.fields.items()})
        super().accept()


class FrapWindow(QtWidgets.QWidget):
    """Of the recording that is open on the page Data viewer, with its ROIs."""

    def __init__(self, page, parent=None):
        super().__init__(parent, QtCore.Qt.WindowType.Window)
        import scipy.optimize
        import scipy.stats  # noqa: F401 - now, not with the first fit: it takes a moment
        self.setWindowTitle("FRAP")
        self.page, self.rec = page, page._rec
        self._drawn, self._keep, self.fits = None, None, {}  # ROI: (Recovery, Fit | efficiency | reason)
        path = frap.stim_file(self.rec)
        self.bleaches = frap.bleaches(path) if path else []
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*[SIZE["padding"]] * 4)
        lay.setSpacing(SIZE["gap"])
        self.status = theme.Status()
        lay.addWidget(self.status)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        lay.addLayout(row, 1)
        panel = theme.Panel("Recovery")
        self.plot = plot("Time from the end of the bleach (s)", "Fluorescence (before the bleach: 1)")
        self.plot.addItem(pg.InfiniteLine(1, angle=0, pen=pg.mkPen(theme.current().text2, width=1)), ignoreBounds=True)
        self.points = self.plot.plot(pen=None, symbol="o", symbolSize=4, symbolPen=None, symbolBrush=pg.mkBrush(theme.current().text))
        self.line = self.plot.plot(pen=pg.mkPen(theme.current().accent, width=2))
        body = theme.body_layout(panel)
        body.addWidget(self.plot, 1)
        self.words = theme.label("", wrap=True)
        body.addWidget(self.words)
        row.addWidget(panel, 3)
        row.addWidget(self._choices(), 0)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.resize(1200, 700)

    def _choices(self):
        w = QtWidgets.QWidget()
        w.setFixedWidth(460)
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(SIZE["gap"])
        panel = theme.Panel("What is calculated")
        f = theme.body_layout(panel, QtWidgets.QFormLayout)
        self.kind = QtWidgets.QComboBox()
        self.kind.addItem("Recovery of the bleached light", "recovery")
        self.kind.addItem("FRET efficiency from the donor", "fret")
        self.kind.setToolTip("FRET efficiency: the acceptor was bleached, and the donor got brighter by the energy that it no longer gives away. Choose the channel of the donor")
        f.addRow("Result", self.kind)
        self.bleach = QtWidgets.QComboBox()
        self.bleach.setToolTip("Which bleach of this recording, if there were several")
        for b in self.bleaches:
            self.bleach.addItem(f"{b.name} at {b.start_s:.2f} s" + (f" ({', '.join(b.targets)})" if b.targets else ""))
        f.addRow("Bleach", self.bleach)
        self.channel = QtWidgets.QComboBox()
        self.channel.setToolTip("The channel whose light is measured")
        for k, m in enumerate(self.rec.movies):
            self.channel.addItem(m.suffix, k)
        f.addRow("Channel", self.channel)
        self.reference, self.back = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        self.reference.setToolTip("An ROI that was not bleached, of the same kind as the others. What the imaging itself bleaches is taken off with it")
        self.back.setToolTip("What the channel gives without fluorescence: a place without cells, or a number of counts")
        f.addRow("Reference", self.reference)
        self.zero = QtWidgets.QDoubleSpinBox()
        self.zero.setRange(-30000, 30000)
        self.zero.setDecimals(1)
        self.zero.setSuffix(" counts")
        self.zero.setKeyboardTracking(False)
        self.zero.setToolTip("Counts of the channel without fluorescence. They are taken off")
        self.zero.setAccessibleName("Background in counts")
        f.addRow("Background", theme.side_by_side((self.back, 1), (self.zero, 1)))
        self.kind.currentIndexChanged.connect(self._again)
        for box in (self.bleach, self.reference, self.back):
            box.currentIndexChanged.connect(self._again)
        self.channel.currentIndexChanged.connect(self._zero_of)
        self.zero.valueChanged.connect(self._again)
        v.addWidget(panel)
        panel = theme.Panel("ROIs")
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, COLUMNS, COLUMNS[1:], read_only=True)
        self.table.setToolTip("With 95 % intervals")
        self.table.itemSelectionChanged.connect(self._draw_one)
        theme.body_layout(panel).addWidget(self.table)
        v.addWidget(panel, 1)
        self.csv_btn = button("Save values", "The results and the curves of all ROIs, as a .csv file", self._save_values)
        v.addWidget(self.csv_btn)
        self._names, self.zero_known = None, False
        self._zero_of()
        return w

    def _zero_of(self, *_):
        """The zero of the PMT, if it was measured for this recording."""
        got, k = fret.of_recording(self.rec), self.channel.currentData()
        name = self.rec.movies[k].suffix if k is not None else ""
        before = self.zero.value() if self.zero_known else None  # of the channel that was chosen until now
        self.zero_known = bool(got and got[2] and name in got[:2])
        if self.zero_known:
            self.zero.setValue(got[2].zero[got[:2].index(name)])
        elif before is not None:
            self.zero.setValue(0)
        self._again()

    # ------------------------------------------------------------------ data
    def open(self):
        if not self.timer.isActive():
            self._keep = self.page.keep.currentIndex()
        self.page.keep.setCurrentIndex(KEEP_PERCENT.index(100))  # every image counts here
        self.show()
        self.raise_()
        self.activateWindow()
        self.timer.start(250)
        self.tick()

    def closeEvent(self, ev):
        self.timer.stop()
        if self._keep is not None and self.page._rec is self.rec:
            self.page.keep.setCurrentIndex(self._keep)
        self._keep = None
        super().closeEvent(ev)

    def _again(self, *_):
        self._drawn = None

    def _rois(self) -> list:
        """Reference and background follow the ROIs of the page."""
        names = [r.name for r in self.page.regions]
        if names != self._names:
            self._names = names
            for box, first in ((self.reference, "None"), (self.back, "A number")):
                had = box.currentText()
                box.blockSignals(True)
                box.clear()
                box.addItem(first, None)
                for i, n in enumerate(names):
                    box.addItem(n, i)
                box.setCurrentIndex(max(0, box.findText(had)))
                box.blockSignals(False)
            self._drawn = None
        return self.page.regions

    def tick(self):
        page = self.page
        if page._rec is not self.rec:
            self.close()
            return
        regions, k = self._rois(), self.channel.currentData()
        self.zero.setEnabled(self.back.currentData() is None)
        if not regions or not self.bleaches:
            self.status.set("idle", "Draw an ROI on the bleached place in the data viewer, and one on a place that was not bleached." if self.bleaches else "This recording has no bleach")
            self._show({})
            return
        other = self._other()
        traces, others = [page.player.trace(k, r) for r in regions], [page.player.trace(other[0], r) for r in regions] if other else []
        some = [t for t in traces + others if t is not None]
        if wrong := next((t.error for t in some if t.error), ""):
            self.status.set("error", wrong)
            return
        n = self.rec.movies[k].n
        if len(some) < len(traces + others) or any(t.missing() for t in some):
            read = sum(int(np.count_nonzero(t.done)) for t in some) / (n * len(traces + others))
            self.status.set("busy", f"Reading every image: {100 * read:.0f} %")
            self._drawn = None
            return
        key = tuple(r.key for r in regions)
        if key == self._drawn:
            return
        self._drawn = key
        self._show(self._calculate([t.values for t in traces], others and [t.values for t in others]))

    def _other(self):
        """For the FRET efficiency: (channel of the acceptor, numbers of the calibration), if the recording says them for this donor."""
        got = fret.of_recording(self.rec) if self.kind.currentData() == "fret" else None
        if not got or not got[2] or self.rec.movies[self.channel.currentData()].suffix != got[0]:
            return None
        return next(k for k, m in enumerate(self.rec.movies) if m.suffix == got[1]), got[2]

    def _calculate(self, values, others=None) -> dict:
        """others: the same ROIs in the channel of the acceptor."""
        b = self.bleaches[self.bleach.currentIndex()]
        since = max((x.end_s for x in self.bleaches if x.end_s <= b.start_s), default=-np.inf)
        until = min((x.start_s for x in self.bleaches if x.start_s >= b.end_s), default=np.inf)
        ref, back = self.reference.currentData(), self.back.currentData()
        fps, out, efficiency = self.rec.fps, {}, self.kind.currentData() == "fret"
        zero = self.zero.value()
        if others:  # the light of each molecule in place of that of each channel
            numbers = self._other()[1]
            numbers = replace(numbers, zero=(zero, numbers.zero[1]))
            values, others = zip(*(numbers.light(d, a) for d, a in zip(values, others)))
            zero = 0.0
        t = np.arange(len(values[0])) / fps

        def one(all_of, i):
            return frap.recovery(t, 1 / fps, all_of[i], b.start_s, b.end_s, None if ref is None else all_of[ref], zero if back is None else all_of[back], until, since)
        for i in range(len(values)):
            if i in (ref, back):
                continue
            r = None
            try:
                r = one(values, i)
                out[i] = r, frap.efficiency(r, one(others, i) if others else None) if efficiency else frap.fit(r)
            except ValueError as error:
                out[i] = r, str(error)
        return out

    # ------------------------------------------------------------------ display
    def _show(self, fits: dict):
        self.fits, table = fits, self.table
        efficiency = self.kind.currentData() == "fret"
        heads = E_COLUMNS if efficiency else COLUMNS
        table.blockSignals(True)
        table.clearContents()
        table.setColumnCount(len(heads))
        table.setHorizontalHeaderLabels(heads)
        table.setRowCount(len(fits))
        for row, (i, (_, f)) in enumerate(fits.items()):
            if isinstance(f, frap.Fit):
                words = (f"{f.half_s:.3g} ({f.half_ci[0]:.3g} to {f.half_ci[1]:.3g})", f"{100 * f.mobile:.0f} ({100 * f.mobile_ci[0]:.0f} to {100 * f.mobile_ci[1]:.0f})", f"{100 * (1 - f.first):.0f}")
            elif isinstance(f, tuple):
                words = (f"{100 * f[0]:.1f} ± {100 * f[1]:.1f}",)
            else:
                words = ("none",)
            cells(table, row, (self._names[i], *words))
        if fits and table.currentRow() < 0:
            table.selectRow(0)
        table.resizeColumnsToContents()
        table.blockSignals(False)
        self.csv_btn.setEnabled(any(r is not None for r, _ in fits.values()))
        self._draw_one()

    def _draw_one(self):
        row = self.table.currentRow()
        if not 0 <= row < len(self.fits):
            self.points.setData([], [])
            self.line.setData([], [])
            self.words.setText("")
            return
        i = list(self.fits)[row]
        r, f = self.fits[i]
        notes = [] if r is None else list(r.notes)
        if r is not None:
            step, at = max(1, len(r.t) // DRAWN), []
            for part in (r.t <= 0, r.t > 0):  # no mean over the bleach
                n = np.count_nonzero(part) // step * step
                at.append([x[part][:n].reshape(-1, step).mean(axis=1) for x in (r.t, r.f)])
            self.points.setData(*(np.concatenate(x) for x in zip(*at)))
        else:
            self.points.setData([], [])
        self.line.setData([], [])
        if isinstance(f, str):
            self.status.set("warning", f"{self._names[i]}: {f}")
            self.words.setText("")
            return
        if isinstance(f, frap.Fit):
            self.line.setData(f.t, f.line)
            notes = list(f.notes)
            self.words.setText("One exponential. The half-time of a bleached spot depends on its size: compare only spots of the same size. Some light can come back "
                               "without any movement: a fixed sample shows how much.")
        else:
            if self._other() is None:
                notes.append("As if every acceptor was bleached, and without the light of the acceptor in this channel: the FRET calibration of this recording is not known, or "
                             "this is not the channel of the donor")
            self.words.setText("From the donor before and after the bleach of the acceptor, for one acceptor per donor. A bleach that also bleaches the donor makes it too small.")
        if self.back.currentData() is None and not self.zero_known and not self.zero.value():
            notes.insert(0, "No background is taken off: choose an ROI without cells, or enter a number")
        self.status.set("warning" if notes else "ok", ". ".join(notes) if notes else f"{self._names[i]}: every image between the bleaches is used")

    def _save_values(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save FRAP", f"{self.rec.base}_frap.csv", "CSV (*.csv)")
        if path:
            try:
                self.save(path)
            except OSError as error:
                QtWidgets.QMessageBox.warning(self, "FRAP", str(error))

    def save(self, path) -> None:
        with open(path, "w", encoding="utf-8", newline="") as file:
            w = csv.writer(file)
            w.writerow(["roi", "half_s", "half_low_s", "half_high_s", "mobile", "mobile_low", "mobile_high", "first", "plateau", "fret_efficiency", "fret_error", "notes"])
            for i, (r, f) in self.fits.items():
                if isinstance(f, frap.Fit):
                    row = [*(f"{x:.6g}" for x in (f.half_s, *f.half_ci, f.mobile, *f.mobile_ci, f.first, f.plateau)), "", "", "; ".join(f.notes)]
                elif isinstance(f, tuple):
                    row = [""] * 8 + [f"{f[0]:.6g}", f"{f[1]:.6g}", "; ".join(r.notes)]
                else:
                    row = [""] * 10 + [f]
                w.writerow([self._names[i], *row])
            w.writerow([])
            w.writerow(["roi", "time_after_bleach_s", "fluorescence"])
            for i, (r, _) in self.fits.items():
                for t, y in zip(*((r.t, r.f) if r is not None else ((), ()))):
                    w.writerow([self._names[i], f"{t:.5f}", f"{y:.6g}"])
