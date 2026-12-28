"""The EEG of the recording in the data viewer: spectrum, power over time, map of the electrodes, power of a band as a signal of its own (engine/human/eeg.py)."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, plot_pen

from ...engine.human import eeg as engine
from ...engine.human import surface, together
from .. import theme
from ..borders import SIDE, Borders
from ..reset_view import ResetView
from .work import Worker

SIGNED, POWER = "CET-D6", "magma"  # colours of what is above and below 0, and of what is not


def is_eeg(source) -> bool:
    return source.kind == "EEG"


def plot(across: str, up: str, name: str) -> pg.PlotWidget:
    p = pg.PlotWidget()
    p.setMenuEnabled(False)
    p.setMinimumSize(240, 150)
    p.setLabel("bottom", across)
    p.setLabel("left", up)
    p.setAccessibleName(name)
    for side in ("left", "bottom"):
        p.getAxis(side).enableAutoSIPrefix(False)
    return p


class HeadMap(QtWidgets.QWidget):
    """The electrodes from above, the nose at the top."""

    def __init__(self):
        super().__init__()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.words = theme.label("", wrap=True)
        self.view = plot("", "", "Map of the electrodes")
        self.view.setAspectLocked(True)
        self.view.setMouseEnabled(x=False, y=False)
        self.view.hideButtons()
        for side in ("left", "bottom"):
            self.view.hideAxis(side)
        self.view.setRange(xRange=(-1.15, 1.15), yRange=(-1.1, 1.25), padding=0)
        self.image = pg.ImageItem()
        self.image.setRect(QtCore.QRectF(-1, -1, 2, 2))
        self.view.addItem(self.image)
        angle = np.linspace(0, 2 * np.pi, 100)
        self.rim = self.view.plot(np.cos(angle), np.sin(angle))
        self.nose = self.view.plot([-0.12, 0, 0.12], [0.993, 1.14, 0.993])
        self.dots = pg.ScatterPlotItem(size=5, hoverable=True, tip=lambda x, y, data: data)
        self.view.addItem(self.dots)
        lay.addWidget(self.view, 1)
        lay.addWidget(self.words)
        self.weights = None

    def set_electrodes(self, places: dict) -> None:
        self.names = list(places)
        self.weights = surface.flat_map(np.array(list(places.values()))) if len(places) >= 4 else None
        self.view.setVisible(self.weights is not None)
        if self.weights is None:
            self.words.setText("No map: fewer than 4 electrodes have a place, or a name such as Cz or O1.")

    def show_values(self, values: np.ndarray, words: str, signed: bool, bad=()) -> None:
        """values: of each of the electrodes, in their order."""
        if self.weights is None:
            return
        inside, weights, flat = self.weights
        good = np.array([n not in bad for n in self.names])
        values = np.where(good, values, np.nan_to_num(np.nanmean(values[good]) if good.any() else 0))
        picture = np.full(inside.shape, np.nan)
        picture[inside] = np.clip(weights @ values, values.min(), values.max())  # nothing is guessed beyond the outermost electrodes
        top = max(float(np.abs(picture[inside]).max()), 1e-9)
        low = -top if signed else float(picture[inside].min())
        self.image.setColorMap(pg.colormap.get(SIGNED if signed else POWER))
        self.image.setImage(picture[::-1].T, levels=(low, top if signed else float(picture[inside].max()) + 1e-9), autoDownsample=False)
        self.image.setRect(QtCore.QRectF(-1, -1, 2, 2))
        t = theme.current()
        for line in (self.rim, self.nose):
            line.setPen(pg.mkPen(t.text2, width=1.5))
        self.dots.setData([{"pos": tuple(p), "data": n + ("" if ok else ", bad"), "brush": pg.mkBrush(t.text if ok else t.window), "pen": pg.mkPen(t.window if ok else t.text)}
                           for p, n, ok in zip(flat, self.names, good)])
        self.words.setText(words)


class EegWindow(QtWidgets.QWidget):
    def __init__(self, page):
        super().__init__(page, QtCore.Qt.WindowType.Window)
        self.resize(1150, 760)
        self.page, self.cfg = page, page.engine.cfg
        self.worker = Worker(page.ephys.waits)
        self.eeg = self.source = self._seen = None
        self._map_at, self._band = None, None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*[SIZE["padding"]] * 4)
        lay.setSpacing(SIZE["gap"])
        self.status = theme.Status()
        lay.addWidget(self.status)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns, 1)
        left = QtWidgets.QWidget()
        col = QtWidgets.QVBoxLayout(left)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(SIZE["gap"])
        col.addWidget(self._build_electrodes(), 1)
        col.addWidget(self._build_band())
        columns.add(left, 300)
        right = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(right)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(SIZE["gap"])
        self.spectrum = plot("Frequency (Hz)", "Power (µV²/Hz)", "Spectrum")
        self.spectrum.setLogMode(y=True)
        self.over_time = plot("Time (s)", "Frequency (Hz)", "Power over time")
        self.picture = pg.ImageItem()
        self.picture.setColorMap(pg.colormap.get(POWER))
        self.over_time.addItem(self.picture)
        self.cursor = pg.InfiniteLine(0, angle=90)
        self.over_time.addItem(self.cursor, ignoreBounds=True)
        self.over_time.scene().sigMouseClicked.connect(self._clicked)
        self.map = HeadMap()
        for r, c, words, w, wide in ((0, 0, "Spectrum of the whole recording", self.spectrum, 1), (0, 1, "Map of the electrodes", self.map, 1),
                                     (1, 0, "Power over time (dB from the median of each frequency)", self.over_time, 2)):
            box = theme.Panel(words)
            theme.body_layout(box).addWidget(w, 1)
            grid.addWidget(box, r, c, 1, wide)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        columns.add(right, share=1)
        self.reset, self.reset2 = ResetView(self._home), ResetView(self._home)
        self.reset.add(self.spectrum)
        self.reset2.add(self.over_time)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)

    def _build_electrodes(self):
        p = theme.Panel("Electrodes")
        body = theme.body_layout(p)
        self.which = QtWidgets.QComboBox()
        self.which.setToolTip("Which EEG, if the recording has several")
        self.which.currentIndexChanged.connect(lambda _i: self._load())
        body.addWidget(self.which)
        self.list = QtWidgets.QListWidget()
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setToolTip("The mean over the chosen ones is shown. Ctrl or Shift and click: several")
        self.list.setAccessibleName("Electrodes")
        self.list.itemSelectionChanged.connect(self._calculate)
        body.addWidget(self.list, 1)
        return p

    def _build_band(self):
        p = theme.Panel("Band")
        form = theme.body_layout(p, QtWidgets.QFormLayout)
        self.band = QtWidgets.QComboBox()
        self.band.setToolTip("Its power is on the map, and can be a signal in the data viewer")
        for name, (low, high) in engine.BANDS.items():
            self.band.addItem(f"{name}, {low:g} to {high:g} Hz", (low, high))
        self.band.addItem("Own", None)
        self.band.setCurrentIndex(2)
        form.addRow(self.band)
        self.low, self.high = QtWidgets.QDoubleSpinBox(), QtWidgets.QDoubleSpinBox()
        for w, v, tip in ((self.low, 8, "Lowest frequency of the band"), (self.high, 13, "Highest frequency of the band")):
            w.setRange(0.1, 500)
            w.setDecimals(1)
            w.setSuffix(" Hz")
            w.setValue(v)
            w.setKeyboardTracking(False)
            w.setToolTip(tip)
            w.valueChanged.connect(self._own_band)
        form.addRow(theme.side_by_side(theme.form_field("From", self.low), theme.form_field("To", self.high)))
        self.band.currentIndexChanged.connect(self._band_chosen)
        self.what = QtWidgets.QComboBox()
        self.what.addItem("Power of the band", "band")
        self.what.addItem("Voltage at the time in view", "voltage")
        self.what.setToolTip("What the map shows. The power is that of the whole recording, or of the 2 s in view while the data viewer moves")
        self.what.currentIndexChanged.connect(self._draw_map)
        form.addRow("Map", self.what)
        self.put_btn = QtWidgets.QPushButton("Show in the data viewer")
        self.put_btn.setToolTip("The power of this band at the chosen electrodes becomes a signal there: for the mean response around events, and for the map of the fMRI")
        self.put_btn.clicked.connect(self._put)
        self.none_btn = QtWidgets.QPushButton("Take all bands out")
        self.none_btn.setToolTip("No power of a band is shown in the data viewer any more")
        self.none_btn.clicked.connect(lambda: self._keep([]))
        form.addRow(self.put_btn)
        form.addRow(self.none_btn)
        return p

    # ------------------------------------------------------------------ the recording
    def open(self, rec) -> None:
        self.show()
        self.raise_()
        self.timer.start(200)
        self._sources()

    def _sources(self) -> None:
        self._seen = self.page.ephys.sources
        there = [s for s in self._seen if is_eeg(s)]
        self.which.blockSignals(True)
        self.which.clear()
        for s in there:
            self.which.addItem(s.path.name, s)
        self.which.blockSignals(False)
        self.which.setVisible(len(there) > 1)
        self.setWindowTitle(f"{self.page._rec.base if self.page._rec else ''}: EEG")
        self._load()

    def _load(self) -> None:
        source = self.which.currentData()
        if source is None:
            self.eeg = None
            return self.status.set("idle", "This recording has no EEG.")
        folders = self.page.ephys.searched

        def call(wait):
            eeg = engine.Eeg.of(source, folders)
            some = eeg.electrodes()
            wait()
            slow, rate = engine.fewer(eeg.data()[:, some], eeg.rate)
            wait()
            return eeg, slow, rate, {eeg.channels[some[k]][0] for k in engine.bad_electrodes(slow, rate)} if len(some) > 3 else set()
        self.status.set("busy", "Reading the EEG")
        self.worker.ask("load", "Reading the EEG", call)

    def _loaded(self, eeg, slow, rate, bad) -> None:
        before = self.chosen_names()
        self._band = self._map_at = None  # they are of the electrodes before
        self.eeg, self.slow, self.rate, self.bad = eeg, slow, rate, bad | eeg.bads  # slow: with fewer samples, all that is calculated here needs no more
        names = [eeg.channels[k][0] for k in eeg.electrodes()]
        self.list.blockSignals(True)
        self.list.clear()
        for n in names:
            item = QtWidgets.QListWidgetItem(f"{n}, looks bad" if n in self.bad else n)
            item.setData(QtCore.Qt.ItemDataRole.UserRole, n)
            self.list.addItem(item)
            item.setSelected(n in before if before & set(names) else n == names[0])
        self.list.blockSignals(False)
        places = engine.layout(names, eeg.positions, eeg.fiducials)
        self.map.set_electrodes(places)
        self.map_channels = [[n for n, _ in eeg.channels].index(n) for n in places]
        self.map_slow = [names.index(n) for n in places]
        words = f"{len(names)} electrodes, {eeg.rate:g} samples per second. {eeg.words}"
        self.status.set("warning" if self.bad else "ok", words + (f". Look bad: {', '.join(sorted(self.bad))}" if self.bad else ""))
        self._calculate()
        self._band_power()

    def chosen_names(self) -> set[str]:
        return {i.data(QtCore.Qt.ItemDataRole.UserRole) for i in self.list.selectedItems()}

    def _calculate(self) -> None:
        eeg, names = self.eeg, self.chosen_names()
        if eeg is None or not names:
            return
        slow, rate = self.slow, self.rate
        k = [c for c, e in enumerate(eeg.electrodes()) if eeg.channels[e][0] in names]

        def call(wait):
            x = slow[:, k].astype(float)
            f, p = engine.spectrum(x, rate)
            wait()
            total = None
            for c in range(len(k)):
                t, g, q = engine.power_over_time(x[:, c], rate)
                total = q if total is None else total + q
                wait()
            db = 10 * np.log10(np.maximum(total / len(k), 1e-12))
            return f, p.mean(1), eeg.from_file(t), g, db - np.median(db, 1, keepdims=True)
        self.worker.ask("spectrum", "Calculating the spectrum", call)

    def _band_power(self) -> None:
        low, high = self.low.value(), self.high.value()
        if self.eeg is None or not self.map_channels:
            return
        slow, rate, k = self.slow, self.rate, self.map_slow
        self.worker.ask("band", "Calculating the power of the band", lambda wait: engine.band_power(slow[:, k], rate, low, high))

    # ------------------------------------------------------------------ what the user does
    def _band_chosen(self, *_) -> None:
        if (band := self.band.currentData()) is not None:
            for w, v in ((self.low, band[0]), (self.high, band[1])):
                w.blockSignals(True)
                w.setValue(v)
                w.blockSignals(False)
            self._band_power()

    def _own_band(self, *_) -> None:
        self.band.setCurrentIndex(self.band.count() - 1)
        self._band_power()

    def _put(self) -> None:
        names = [n for n, _ in self.eeg.channels if n in self.chosen_names()] if self.eeg else []
        if names:
            self._keep([*self._item()[1].get("bands", []), {"low": self.low.value(), "high": self.high.value(), "electrodes": names}])

    def _item(self) -> tuple[list, dict]:
        """(all files with this recording, that of this EEG)."""
        key, path = together.key_of(self.page._rec.base, self.page.ephys.searched), str(self.which.currentData().path)
        files = [dict(f) for f in (self.page.ephys.together or together.items(self.cfg, key))]
        mine = next((f for f in files if f["path"] == path), None)
        if mine is None:  # the recording itself
            mine = {"path": path, "how": "hand", "at_s": 0.0}
            files.append(mine)
        return files, mine

    def _keep(self, bands: list) -> None:
        if self.which.currentData() is None:
            return
        files, mine = self._item()
        mine["bands"] = bands
        try:
            together.keep(self.cfg, together.key_of(self.page._rec.base, self.page.ephys.searched), files)
        except OSError as error:
            return self.status.set("error", f"The band could not be kept: {error}")
        self.page.read_again()

    def _clicked(self, ev) -> None:
        if ev.button() == QtCore.Qt.MouseButton.LeftButton and self.over_time.getPlotItem().vb.sceneBoundingRect().contains(ev.scenePos()):
            self.page._go_time(float(self.over_time.getPlotItem().vb.mapSceneToView(ev.scenePos()).x()))

    # ------------------------------------------------------------------ drawing
    def _home(self) -> None:
        self.spectrum.getPlotItem().vb.autoRange()
        self.spectrum.setXRange(0, 45)
        if self._shown_time is not None:
            self.over_time.setRange(xRange=self._shown_time, yRange=(0, 45), padding=0)
    _shown_time = None

    def _draw_spectrum(self, f, p, t, g, db) -> None:
        self.spectrum.clear()
        some = (f > 0) & (f <= 100)
        self.spectrum.plot(f[some], np.maximum(p[some], 1e-9), pen=plot_pen(0))
        self.picture.setImage(db.T, levels=(-6, 12))
        step = float(np.median(np.diff(t))) if len(t) > 1 else 1.0
        self.picture.setRect(QtCore.QRectF(float(t[0]) - step / 2, float(g[0]), step * len(t), float(g[-1] - g[0])))
        self._shown_time = float(t[0]), float(t[-1]) + 1e-3
        self.reset.reset()
        self.reset2.reset()
        self._home()

    def _draw_map(self, *_) -> None:
        eeg = self.eeg
        if eeg is None or not self.map_channels:
            return
        now = self.page.now()
        s = (now - eeg.offset_s) / eeg.stretch
        if self.what.currentData() == "voltage":
            k = int(round(s * eeg.rate))
            if not 0 <= k < eeg.samples:
                return self.map.words.setText("The EEG has no samples at the time in view.")
            a = max(0, k - round(eeg.rate / 2))
            v = eeg.data()[k, self.map_channels] - eeg.data()[a:k + round(eeg.rate / 2), self.map_channels].mean(0)
            self.map.show_values(v - np.median(v), f"Voltage at {now:.2f} s, from the mean of the second around it; most {np.abs(v).max():.3g} µV", True, self.bad)
        elif self._band is not None:
            whole = self._map_at is None
            k = int(s // engine.STEP_S)
            part = self._band if whole else self._band[max(0, k - 10):max(0, k + 10)]
            if not len(part):
                self.map.words.setText("The EEG has no samples at the time in view.")
            else:
                v = part.mean(0)
                self.map.show_values(v, f"{self.low.value():g} to {self.high.value():g} Hz, {'the whole recording' if whole else f'2 s around {now:.1f} s'}: "
                                     f"{v.min():.3g} to {v.max():.3g} µV²", False, self.bad)

    def _tick(self) -> None:
        if self.page._rec is None or not self.isVisible():
            return
        if self.page.ephys.sources is not self._seen:
            self._map_at = None
            return self._sources()
        for kind, answer, wrong in self.worker.take():
            if wrong:
                self.status.set("error", wrong)
            elif kind == "load":
                self._loaded(*answer)
            elif kind == "spectrum":
                self._draw_spectrum(*answer)
            elif kind == "band":
                self._band = answer
                self._draw_map()
        self.cursor.setPen(pg.mkPen(theme.current().text, width=1))
        now = self.page.now()
        if now != self.cursor.value():
            self.cursor.setValue(now)
            self._map_at = now if self._band is not None else None
            self._draw_map()

    def closeEvent(self, ev) -> None:
        self.timer.stop()
        self.worker.stop()
        super().closeEvent(ev)
