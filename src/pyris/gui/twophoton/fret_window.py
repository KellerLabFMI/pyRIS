"""FRET as the ratio of two channels (engine: twophoton/fret.py). Live, beside the images, where the numbers for it are also measured, or of a recording in the
data viewer, with the numbers that are in its file. The colour of a pixel is acceptor / donor, its brightness the light of both.
"""

from __future__ import annotations

import csv
import time
from dataclasses import replace

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, plot_pen

from ...engine.playback import Player
from ...engine.twophoton import fret
from ...engine.twophoton.settings import TWOPHOTON, pmt_name
from .. import tables, theme
from ..image_panel import view_flip
from ..reset_view import ResetView
from .flim_window import COLORS, colored

COLUMNS = ("ROI", "Donor", "Acceptor", "Ratio")
MANY = 12  # ROIs whose curves are drawn; of more the selected one
ASK = {"leak": "Is a sample with the donor alone in focus, with the wavelength, gains and filters of the experiment?\n\nIts bright pixels say how much of the donor's "
               "light the acceptor channel sees.",
       "back": "Is a sample with the acceptor alone in focus, with the wavelength, gains and filters of the experiment?\n\nIts bright pixels say how much of the "
               "acceptor's light the donor channel sees.",
       "direct": "Is a sample with the acceptor alone in focus, and does the live view run with two lasers in turn, both with the power, gains and filters of the "
                 "experiment?\n\nThis says how much of the acceptor the imaging laser excites directly.",
       "zero": "pyRIS cannot close the shutter of this laser.\n\nClose it by hand now and leave the live view running. Is it closed?"}


def plot(across: str, up: str) -> pg.PlotWidget:
    p = pg.PlotWidget()
    p.setMouseEnabled(x=False, y=False)
    p.setMenuEnabled(False)
    p.hideButtons()
    p.setMinimumSize(200, 130)
    p.setLabel("bottom", across)
    p.setLabel("left", up)
    for side in ("left", "bottom"):
        p.getAxis(side).enableAutoSIPrefix(False)
    return p


def button(words: str, tip: str, clicked, picture=None) -> QtWidgets.QPushButton:
    b = QtWidgets.QPushButton(words)
    b.setToolTip(tip)
    if picture:
        b.setIcon(icon(picture))
    b.clicked.connect(clicked)
    return b


def cells(table, r: int, words) -> None:
    for c, text in enumerate(words):
        if table.item(r, c) is None:
            table.setItem(r, c, QtWidgets.QTableWidgetItem())
        table.item(r, c).setText(text)


class LiveSource:
    """The images and traces of the Imaging page."""

    def __init__(self, window):
        self.w, self.e = window, window.engine
        self.job = self.e.fret
        self.names = [pmt_name(self.e.cfg, k) for k in range(len(self.e.channels))]
        self.settings = self.e.cfg["fret"]

    def numbers(self):
        return self.job.numbers()

    def images(self, donor, acceptor):
        a, b = (self.w.panels[k].live for k in (donor, acceptor))
        if a is None or b is None or a[0].shape != b[0].shape:
            return None
        return (id(a[0]), id(b[0])), a[0], b[0], None

    def aspect(self) -> float:
        return self.w._scan.aspect if self.w._scan is not None else 1.0

    def traces(self, donor, acceptor):
        t, v = self.e.traces.get("mean")
        names = [r.name for r in self.e.regions]
        if not len(t) or not names or v.shape[1] != len(names):
            return None
        return (self.e.traces.key, len(t), t[-1]), names, t, v[donor], v[acceptor], None

    def notes(self) -> list[str]:
        if not self.job.two_lasers:
            return []
        if self.e.layer % 2:
            return ["These are the images of the second laser: choose the layer of the imaging laser for the ratio"]
        return ["Live, the acceptor that the imaging laser excites directly is in the ratio. In the data viewer it is taken off"] if self.settings["direct"] else []

    def flip(self):
        return view_flip(self.e.cfg)


class FileSource:
    """The recording that is open on the page Data viewer. images() is () while the frame of the second laser is read. ValueError: it does not say what is needed."""

    job = None

    def __init__(self, page):
        self.page, self.rec = page, page._rec
        got = fret.of_recording(self.rec)
        if got is None:
            raise ValueError("This recording does not say which channels are donor and acceptor.")
        self.names = [m.suffix for m in self.rec.movies]
        self.settings = {**TWOPHOTON["fret"], **(page.engine.cfg.get("fret") or {}), "donor": self.names.index(got[0]), "acceptor": self.names.index(got[1])}
        self._numbers, self._seen, self._seen_as, self._asked = got[2], None, None, None
        self.second = None  # reads the same recording at the frames of the second laser, for the light that the acceptor gives then
        if self.rec.movies[0].lasers > 1 and self.rec.layer % 2 == 0 and got[2] is not None and got[2].direct:
            self.second = Player(busy=page.player.busy, folders=page.player.folders, gentle=page.player.gentle, records=page.player.records)
            page.player.beside.append(self.second)  # ends with the page
            self.second.open({**self.rec.entry, "layer": self.rec.layer + 1})

    def _follow(self) -> bool:
        """The second reader looks at the same frames and ROIs as the page. False: it is not open yet."""
        if self.second.recording is None:
            return False
        page = self.page
        self.second.set_average(page.player._average, page.player._per_depth)
        now = (tuple(r.key for r in page.regions), page._step, id(page._moved))
        if now != self._asked:
            self._asked = now
            self.second.set_step(page._step)
            self.second.set_moved(page._moved)
            self.second.set_regions([replace(r, layer=self.rec.layer + 1) for r in page.regions])
        return True

    def close(self):
        if self.second is not None:
            self.second.shutdown()
            self.page.player.beside.remove(self.second)
            self.second = None

    def numbers(self):
        return self._numbers, [] if self._numbers else ["The zero of the PMTs was not measured for the gains of this recording"]

    def images(self, donor, acceptor):
        f = self.page._frames
        a, b = f.get(donor), f.get(acceptor)
        if self.page._rec is not self.rec or a is None or b is None or self.page.show_images.currentData():
            return None
        excited = None
        if self.second is not None:
            if not self._follow():
                return ()
            how = self.page.player._average, self.page.player._per_depth
            if self._seen is None or self._seen[0] != self.page._index or self._seen_as != how:
                self.second.request(self.page._index)
                got = self.second.take_frames()
                if got is None or got[0] != self.page._index:
                    return ()
                self._seen, self._seen_as = got, how
            excited = self._seen[1][acceptor]
        lines = [x if x is None else x[len(x) - self.rec.movies[k].height:] for x, k in ((a, donor), (b, acceptor), (excited, acceptor))]
        return (id(a), id(b), id(excited)), *lines

    def aspect(self) -> float:
        return self.rec.movies[0].aspect

    def traces(self, donor, acceptor):
        page, some, names, count = self.page, [], [], 0
        if page._rec is not self.rec:
            return None
        n = min(self.rec.movies[k].n for k in (donor, acceptor))
        at = np.arange(0, n, page._step)
        for r in page.regions:
            pair = [page.player.trace(k, r) for k in (donor, acceptor)]
            if self.second is not None:
                pair.append(self.second.trace(acceptor, r) if self._follow() else None)
            if any(t is None or t.error for t in pair):
                continue
            some.append([np.where(t.done[here], t.values[here], np.nan) for t in pair for here in [np.minimum(at, len(t.done) - 1)]])
            names.append(r.name)
            count += sum(t.count for t in pair)
        if not some:
            return None
        v = np.asarray(some, float)
        return (count, len(at), tuple(names), tuple(r.key for r in page.regions)), names, at / self.rec.fps, v[:, 0], v[:, 1], v[:, 2] if self.second is not None else None

    def notes(self) -> list[str]:
        """What makes one set of numbers wrong for parts of the file. Only the file with all details says it."""
        meta, out = self.rec.meta or {}, []
        if any(" gain " in f" {c.get('text', '')} " or "Wavelength" in c.get("text", "") for c in meta.get("changes") or []):
            out.append("A gain or the wavelength was changed during this recording: the ratio is only right before that")
        if self.rec.movies[0].lasers > 1:
            if self.rec.layer % 2:
                return ["These are the images of the second laser: choose the layer of the imaging laser for the ratio"]
            if self.second is None:
                out.append("The acceptor that the imaging laser excites directly was not measured for this recording: it is in the ratio")
            elif any("aser power" in c.get("text", "") or " %" in c.get("text", "") for c in meta.get("changes") or []):
                out.append("A laser power was changed during this recording: the ratio is only right before that")
        if len({tuple(s.get("gain_percent") or ()) for s in meta.get("segments") or []}) > 1:
            out.append("The gain follows the depth in this recording: the ratio is only right at the first depth")
        if self.page.show_images.currentData():
            out.append("Choose Counts in place of ΔF/F in the data viewer to see the ratio image")
        return out

    def flip(self):
        return view_flip(self.page.engine.cfg)


class FretWindow(QtWidgets.QWidget):
    def __init__(self, source, parent=None):
        super().__init__(parent, QtCore.Qt.WindowType.Window)
        import scipy.ndimage  # noqa: F401 - now, not with the first image: it takes a moment
        self.setWindowTitle("FRET")
        self.source, self.d = source, source.settings
        self._image_of = self._traces_of = None
        self._next, self._values = 0.0, None  # names, times, ratios as they are drawn
        self._save_at = None  # when the choices made here are written: once they have come to rest
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*[SIZE["padding"]] * 4)
        lay.setSpacing(SIZE["gap"])
        self.status = theme.Status()
        lay.addWidget(self.status)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        lay.addLayout(row, 1)
        row.addWidget(self._image(), 5)
        row.addWidget(self._traces(), 4)
        row.addWidget(self._settings(), 0)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.resize(1500, 800)
        self.tick()

    # ------------------------------------------------------------------ building
    def _image(self):
        panel = theme.Panel("Ratio image")
        v = theme.body_layout(panel)
        self.view = pg.GraphicsView()
        self.box = pg.ViewBox(lockAspect=True, enableMenu=False)
        self.view.setCentralItem(self.box)
        fx, fy = self.source.flip()
        self.box.invertX(fx)
        self.box.invertY(not fy)
        self.picture = pg.ImageItem(axisOrder="row-major")
        self.box.addItem(self.picture)
        self.reset = ResetView(lambda: self.box.autoRange(padding=0))
        self.reset.add(self.view, self.box)
        v.addWidget(self.view, 1)
        self.key = plot("Acceptor / donor", "")
        self.key.setMinimumSize(200, 60)
        self.key.setFixedHeight(60)
        self.key.hideAxis("left")
        self.ramp = pg.ImageItem(np.arange(256, dtype=np.uint8)[None], axisOrder="row-major", levels=(0, 255))
        self.ramp.setLookupTable(pg.colormap.get(COLORS).getLookupTable(0, 1, 256, alpha=False))
        self.key.addItem(self.ramp)
        v.addWidget(self.key)
        return panel

    def _traces(self):
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(SIZE["gap"])
        panel = theme.Panel("Over time")
        body = theme.body_layout(panel)
        self.kind = QtWidgets.QComboBox()
        self.kind.addItem("Ratio", "ratio")
        self.kind.addItem("ΔR/R", "change")
        self.kind.setAccessibleName("Traces")
        self.kind.setToolTip("Ratio: acceptor / donor of the means of each ROI. ΔR/R: the ratio divided by its own median, baseline is 1")
        self.kind.currentIndexChanged.connect(self._again)
        body.addWidget(self.kind)
        self.course = plot("Time (s)", "Acceptor / donor")
        self.curves = []
        body.addWidget(self.course, 1)
        v.addWidget(panel, 3)
        panel = theme.Panel("ROIs")
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, COLUMNS, COLUMNS[1:], read_only=True)
        self.table.setToolTip("Means over the time that is shown, in counts, without the zero and without the light of the other molecule")
        self.table.itemSelectionChanged.connect(self._again)
        theme.body_layout(panel).addWidget(self.table)
        v.addWidget(panel, 2)
        return w

    def _number(self, key, low, high, step, suffix="", decimals=0, index=None):
        box = QtWidgets.QDoubleSpinBox() if decimals else QtWidgets.QSpinBox()
        box.setRange(low, high)
        box.setSingleStep(step)
        if decimals:
            box.setDecimals(decimals)
        box.setSuffix(suffix)
        box.setKeyboardTracking(False)
        box.setValue(self.d[key] if index is None else self.d[key][index])
        box.valueChanged.connect(lambda x: self._set(key, x if index is None else [x if k == index else old for k, old in enumerate(self.d[key])]))
        return box

    def _set(self, key, value):
        self.d[key] = value
        self._save_at = time.monotonic() + 1
        self._again()

    def _settings(self):
        w = QtWidgets.QWidget()
        w.setFixedWidth(430)
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(SIZE["gap"])
        panel = theme.Panel("Display")
        f = theme.body_layout(panel, QtWidgets.QFormLayout)
        self.which = {}
        for key, words in (("donor", "Donor"), ("acceptor", "Acceptor")):
            box = self.which[key] = QtWidgets.QComboBox()
            box.setToolTip("The channel with the light of this molecule")
            for k, name in enumerate(self.source.names):
                box.addItem(name, k)
            box.setCurrentIndex(max(0, box.findData(self.d[key])))
            box.setEnabled(self.source.job is not None)  # of a file they are known, with its numbers
            box.currentIndexChanged.connect(lambda _i, key=key, box=box: self._set(key, box.currentData()))
            f.addRow(words, box)
        self.low, self.high = (self._number("colors", -10, 1000, 0.1, decimals=2, index=i) for i in (0, 1))
        self.low.setToolTip("Ratio with the first colour. Smaller ones have it, too")
        self.high.setToolTip("Ratio with the last colour. Larger ones have it, too")
        f.addRow("Colours from, to", theme.side_by_side(self.low, self.high))
        self.smooth = self._number("smooth", 1, 25, 2, " pixels")
        self.smooth.setToolTip("Each channel is averaged over so many pixels in each direction before it is divided")
        f.addRow("Average over", self.smooth)
        self.least = self._number("least", 1, 30000, 10, " counts")
        self.least.setToolTip("Pixels with less light of both channels together are grey: their ratio would only be noise")
        f.addRow("Light at least", self.least)
        v.addWidget(panel)
        self.buttons = {}
        if self.source.job is not None:
            panel = theme.Panel("Calibration")
            body = theme.body_layout(panel)
            body.addWidget(theme.label("For the gains and the wavelength of now, in the live view.", wrap=True))
            self.known = {}
            for key, words, tip in (("zero", "Zero of the PMTs", "What they give in the dark. pyRIS closes the shutter of the laser, averages the images, and opens it again"),
                                    ("leak", "Donor alone", "How much of the donor's light the acceptor channel sees. On a sample with the donor alone"),
                                    ("back", "Acceptor alone", "How much of the acceptor's light the donor channel sees. On a sample with the acceptor alone"),
                                    *([("direct", "Acceptor, both lasers", "How much of the acceptor the imaging laser excites directly, compared with the second laser. "
                                        "On a sample with the acceptor alone, with two lasers in turn")] if self.source.e.cfg["second_laser"]["present"] else [])):
                b = self.buttons[key] = button(words, tip, lambda _=False, key=key: self._measure(key))
                self.known[key] = theme.Status(short=True)
                body.addLayout(theme.side_by_side((b, 2), (self.known[key], 3)))
            self.stop_btn = button("Stop", "Ends the measurement. A shutter that was closed for it stays closed", lambda: self.source.job.cancel())
            body.addWidget(self.stop_btn)
            v.addWidget(panel)
        panel = theme.Panel("Files")
        self.csv_btn = button("Save values", "The ratios of all ROIs over the time that is shown, as a .csv file", self._save_values)
        theme.body_layout(panel).addWidget(self.csv_btn)
        v.addWidget(panel)
        v.addStretch(1)
        return w

    # ------------------------------------------------------------------ calibration
    def _measure(self, key):
        job = self.source.job
        by_hand = key == "zero" and not job.has_shutter
        if (key != "zero" or by_hand) and QtWidgets.QMessageBox.question(self, "FRET", ASK[key]) != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        try:
            job.measure(key, blocked=by_hand)
        except (RuntimeError, ValueError) as error:
            QtWidgets.QMessageBox.warning(self, "FRET", str(error))
        self.tick()

    def _show_known(self):
        job, (gains, nm) = self.source.job, self.source.job.now()
        for key, line in self.known.items():
            m = self.d[key]
            wrong = fret.fits(m, gains, None if key == "zero" else nm)
            if m and key != "zero" and (m["donor"], m["acceptor"]) != (self.d["donor"], self.d["acceptor"]):
                wrong = "measured for other channels"
            if key == "direct" and not wrong:
                wrong = fret.powers_fit(m, job.powers())
            if wrong:
                line.set("idle" if wrong == "not measured" else "warning", wrong[0].upper() + wrong[1:])
            elif key == "zero":
                line.set("ok", ", ".join(f"{v:g}" for v in m["value"]) + " counts")
            elif key == "direct":
                line.set("ok", f"{100 * m['value']:.1f} % of the light with the second laser")
            else:
                line.set("ok", f"{100 * m['value']:.1f} % in the other channel")
        for b in self.buttons.values():
            b.setEnabled(not job.busy and job.e.state == "live")
        self.stop_btn.setEnabled(bool(job.busy))

    # ------------------------------------------------------------------ drawing
    def open(self):
        self.show()
        self.raise_()
        self.activateWindow()
        self.timer.start(100)
        self.tick()

    def end(self):
        """The recording is not open any more."""
        self.close()
        self.source.close()

    def closeEvent(self, ev):
        self.timer.stop()
        job = self.source.job
        if job is not None:
            job.cancel()
            self._keep_choices()
        super().closeEvent(ev)

    def _keep_choices(self):
        if self._save_at is None:
            return
        self._save_at, job = None, self.source.job
        try:
            job.save()
        except OSError as error:
            job.e._msg(f"The settings of the FRET window could not be saved: {error}", "ERROR")

    def _again(self, *_):
        self._image_of = self._traces_of = None
        self._next = 0.0

    def tick(self):
        """Draws only what is new, and less often when that takes long. A recording comes first."""
        job, now = self.source.job, time.perf_counter()
        if job is not None:
            self._show_known()
            if self._save_at is not None and time.monotonic() > self._save_at:
                self._keep_choices()
        if now < self._next:
            return
        try:
            fret.channels(self.d, len(self.source.names))
            numbers, notes = self.source.numbers()
        except ValueError as error:
            numbers, notes = None, [str(error)]
        notes = notes + self.source.notes()
        if job is not None and job.busy:
            self.status.set("busy", job.busy)
        elif job is not None and job.error:
            self.status.set("error", job.error)
        elif notes:
            self.status.set("warning" if numbers else "error", ". ".join(notes))
        else:
            self.status.set("ok", (job.said if job is not None and job.said else "Zero and the light of the other molecule are taken off") + ". Raw files stay as they are")
        self._draw_image(numbers)
        self._draw_traces(numbers)
        self._next = time.perf_counter() + 8 * (time.perf_counter() - now)

    def _draw_image(self, numbers):
        low, high = self.d["colors"]
        self.ramp.setRect(QtCore.QRectF(low, 0, max(high - low, 0.01), 1))
        self.key.setXRange(low, max(high, low + 0.01), padding=0)
        got = self.source.images(self.d["donor"], self.d["acceptor"]) if numbers else None
        if got == ():
            return
        key = got and (got[0], numbers)
        if got is None:
            self.picture.clear()
            self._image_of = None
            return
        if key == self._image_of:
            return
        self._image_of = key
        self._held = got[1:]  # so that the next image is not at the same address
        r, light = fret.image(got[1], got[2], numbers, int(self.d["smooth"]), float(self.d["least"]), got[3])
        rgb = colored(r, np.maximum(light, 0), low, high, -np.inf)
        first = self.picture.image is None or self.picture.image.shape != rgb.shape
        self.picture.setImage(rgb, levels=(0, 255))
        if first:
            self.box.setAspectLocked(True, self.source.aspect())
            self.box.autoRange(padding=0)

    def _draw_traces(self, numbers):
        got = self.source.traces(self.d["donor"], self.d["acceptor"]) if numbers else None
        key = got and (got[0], numbers)
        if key is not None and key == self._traces_of:
            return
        self._traces_of = key
        self.csv_btn.setEnabled(got is not None)
        if got is None:
            self._values = None
            for c in self.curves:
                c.setData([], [])
            self.table.setRowCount(0)
            return
        _, names, t, donor, acceptor, excited = got
        r = fret.ratio(donor, acceptor, numbers, excited)
        d, a = numbers.light(donor, acceptor, excited)
        self._values = names, t, r, d, a
        table = self.table
        table.blockSignals(True)
        table.setRowCount(len(names))
        for i, name in enumerate(names):
            means = [float(np.mean(x[i][np.isfinite(x[i])])) if np.isfinite(x[i]).any() else np.nan for x in (d, a)]
            cells(table, i, (name, *(f"{m:.1f}" if np.isfinite(m) else "" for m in means), f"{means[1] / means[0]:.3f}" if means[0] > 0 else ""))
        table.blockSignals(False)
        row = table.currentRow()
        shown = range(len(names)) if len(names) <= MANY else [row if 0 <= row < len(names) else 0]
        change = self.kind.currentData() == "change"
        self.course.setLabel("left", "ΔR/R" if change else "Acceptor / donor")
        while len(self.curves) < len(shown):
            self.curves.append(theme.add_trace(self.course, plot_pen(0)))
        for k, curve in enumerate(self.curves):
            if k < len(shown):
                i = shown[k]
                y = fret.change(r[i]) if change else r[i]
                curve.setPen(plot_pen(i))
                if np.isfinite(y).any():
                    curve.setData(t, y, connect="finite")
                    continue
            curve.setData([], [])

    def _save_values(self):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save ratios", "fret.csv", "CSV (*.csv)")
        if path and self._values:
            try:
                self.save(path)
            except OSError as error:
                QtWidgets.QMessageBox.warning(self, "FRET", str(error))

    def save(self, path) -> None:
        names, t, r, d, a = self._values
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["time_s", *(f"{n} {what}" for n in names for what in ("ratio", "donor", "acceptor"))])
            for k in range(len(t)):
                w.writerow([f"{t[k]:.4f}", *(f"{x[i][k]:.6g}" for i in range(len(names)) for x in (r, d, a))])
