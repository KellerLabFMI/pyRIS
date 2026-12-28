"""Size of a pixel: what is known, an estimate from the z series itself, the exact value from a known move of the stage, and what to record for it.
Opened wherever pyRIS needs this size and a file does not say it: the 3D window, the hologram and Deconvolve. Engine: scale_job.py, infer.py."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.twophoton import infer
from ...engine.twophoton.scale_job import Finding, Moves, Series
from .. import theme
from ..playback_page import SCALE_TIP

BUTTON = "Find the size of a pixel"
TIP = SCALE_TIP
KNOWN = "The file says the size of a pixel: {:.3g} × {:.3g} µm. An estimate can only be a rough check of it."
ENTERED = "In use: {:.3g} × {:.3g} µm, as entered. This file does not say it."
UNKNOWN = "This file does not say the size of a pixel. Lengths, volumes, deconvolution and the search for spines depend on it."
WAITS = "Something is being recorded. It goes on by itself afterwards."
FILES = "Two-photon recordings (*.bin *.nwb);;All files (*)"


def show(parent, before, *what) -> "ScaleWindow":
    """A new one, in place of the one that this window has opened before."""
    if before is not None:
        before.close()
        before.deleteLater()
    w = ScaleWindow(parent, *what)
    w.show()
    return w


class ScaleWindow(QtWidgets.QDialog):
    """found: signal with the size (x, y) that the user wants to use."""

    found = QtCore.Signal(float, float)

    def __init__(self, parent, movie, layer: int, layout, stack: int, waits, psf_measured: bool = False):
        """layout: of the z series, with the step and the size of a pixel as they are entered now."""
        super().__init__(parent)
        self.setWindowTitle("Size of a pixel")
        self.movie, self.layer, self.layout_, self.stack, self.psf_measured = movie, layer, layout, stack, psf_measured
        self.job, self.scale = Finding(waits), None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        um = layout.um_per_px
        self.known = theme.label((KNOWN if layout.known else ENTERED).format(*um) if min(um) > 0 else UNKNOWN, wrap=True)
        lay.addWidget(self.known)
        lay.addWidget(self._build_series())
        lay.addWidget(self._build_moves())
        self.status, self.working = theme.Status(), theme.Working()
        self.working.stopped.connect(self._stop)
        lay.addLayout(self.working.beside(self.status))
        lay.addWidget(self._build_advice(), 1)
        row = QtWidgets.QHBoxLayout()
        self.use = QtWidgets.QPushButton("Use this size")
        self.use.setToolTip("Keeps this size for the recording. Lengths, volumes and 3D views follow it")
        self.use.setEnabled(False)
        self.use.clicked.connect(self._use)
        close = QtWidgets.QPushButton("Close")
        close.setToolTip(theme.CLOSE)
        close.clicked.connect(self.close)
        row.addStretch(1)
        for w in (self.use, close):
            w.setAutoDefault(False)
            row.addWidget(w)
        lay.addLayout(row)
        self.resize(620, 800)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(100)
        self._tell()

    def _build_series(self):
        p = theme.Panel("From this z series")
        text = theme.label("An estimate, right within about 20 %. The step in z is the only length that it needs, so check it first.", wrap=True)
        p.body.addWidget(text)
        self.step = QtWidgets.QDoubleSpinBox()
        self.step.setToolTip("How far the focus moved from one image to the next")
        self.step.setRange(0, 1000)
        self.step.setDecimals(3)
        self.step.setSuffix(" µm")
        theme.word_at_lowest(self.step, "enter it")
        self.step.setValue(self.layout_.step_um)
        self.nm = QtWidgets.QSpinBox()
        self.nm.setRange(700, 1800)
        self.nm.setSingleStep(10)
        self.nm.setSuffix(" nm")
        self.nm.setValue(round(infer.NM))
        self.nm.setToolTip("Of the laser")
        self.photons = QtWidgets.QComboBox()
        for n, text in ((2, "Two photons"), (3, "Three photons")):
            self.photons.addItem(text, n)
        self.photons.setToolTip("How many excite a molecule at a time. With three the focus is smaller")
        p.body.addLayout(theme.side_by_side(theme.form_field("Step in z", self.step), theme.form_field("Wavelength", self.nm),
                                            theme.form_field("Excited by", self.photons)))
        self.square = QtWidgets.QCheckBox("The scanned field is a square")
        self.square.setChecked(True)
        self.square.setToolTip("Then it is known how high a pixel is beside its width. Without it, the dendrites have to tell, which is much less sure.")
        p.body.addWidget(self.square)
        self.estimate = QtWidgets.QPushButton("Estimate")
        self.estimate.setToolTip("Calculates the size of a pixel from the blur in this z series")
        self.estimate.clicked.connect(self._series)
        p.body.addWidget(self.estimate)
        return p

    def _build_moves(self):
        p = theme.Panel("From a known move of the stage")
        p.body.addWidget(theme.label("The exact way. Choose recordings of the same place at the same zoom: before the move, after a move along x, after a move along y.", wrap=True))
        self.files, self.far = {}, {}
        form = QtWidgets.QFormLayout()
        for key, words in (("before", "Before"), ("x", "Moved along x"), ("y", "Moved along y")):
            edit = QtWidgets.QLineEdit()
            edit.setToolTip("A recording of this place, " + ("before the stage was moved" if key == "before" else f"after a move along {key}"))
            edit.setPlaceholderText("Recording (.bin or .nwb)")
            edit.textChanged.connect(self._entered)
            choose = QtWidgets.QPushButton("Choose")
            choose.setToolTip("Choose the file of this recording")
            choose.setAutoDefault(False)
            choose.clicked.connect(lambda _on=False, edit=edit: self._choose(edit))
            row = QtWidgets.QHBoxLayout()
            row.addWidget(edit, 1)
            row.addWidget(choose)
            if key != "before":
                far = self.far[key] = QtWidgets.QDoubleSpinBox()
                far.setRange(0.1, 1000)
                far.setDecimals(1)
                far.setSuffix(" µm")
                far.setValue(20)
                far.setToolTip("How far the stage was moved")
                row.addWidget(far)
            self.files[key] = edit
            form.addRow(words, row)
        p.body.addLayout(form)
        self.compare = QtWidgets.QPushButton("Compare the images")
        self.compare.setToolTip("Finds how many pixels the image moved, and from it the size of a pixel")
        self.compare.clicked.connect(self._moves)
        self.compare.setAutoDefault(False)
        self.estimate.setAutoDefault(False)
        p.body.addWidget(self.compare)
        self._entered()
        return p

    def _build_advice(self):
        p = theme.Panel("What to record")
        inner = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, SIZE["gap"], 0)
        lay.setSpacing(SIZE["gap"])
        self.advice = {}
        for key, (title, steps) in infer.RECORD.items():
            block = QtWidgets.QWidget()
            one = QtWidgets.QVBoxLayout(block)
            one.setContentsMargins(0, 0, 0, 0)
            one.addWidget(theme.label(title, "body", True))
            for n, text in enumerate(steps, 1):
                one.addWidget(theme.label(f"{n}. {text}", wrap=True))
            lay.addWidget(block)
            self.advice[key] = block
        lay.addStretch(1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inner)
        scroll.setMinimumHeight(90)
        p.body.addWidget(scroll)
        return p

    # ------------------------------------------------------------------ what the user does
    def _choose(self, edit) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Choose a recording", str(Path(edit.text() or self.movie.path).parent), FILES)
        if path:
            edit.setText(path)

    def _entered(self, *_) -> None:
        self.compare.setEnabled(bool(self.files["before"].text() and (self.files["x"].text() or self.files["y"].text())))

    def _series(self) -> None:
        lay = self.layout_
        if self.step.value() != round(lay.step_um, 3):
            lay = lay.changed(self.movie.n, lay.frames, self.step.value(), lay.um_per_px)
        self._start(Series(self.movie.source, str(self.movie.records or ""), lay, self.layer, self.stack, self.nm.value(),
                           self.movie.aspect if self.square.isChecked() else 0.0, self.photons.currentData()))

    def _moves(self) -> None:
        x, y = ((self.files[k].text(), self.far[k].value()) if self.files[k].text() else None for k in "xy")
        shape = self.scale.um_per_px if self.scale else self.layout_.um_per_px
        self._start(Moves(self.files["before"].text(), x, y, self.layer, tuple(shape)))

    def _start(self, asked) -> None:
        self.job.start(asked)
        self._tick()

    def _stop(self) -> None:
        self.job.stop()

    def _use(self) -> None:
        self.found.emit(*self.scale.um_per_px)
        self.close()

    # ------------------------------------------------------------------ what is seen
    def _tick(self) -> None:
        self.job.poll()
        busy = self.job.state != "idle"
        if self.job.scale is not None:
            if self.job.scale:
                self.scale = self.job.scale
            self._tell(self.job.scale)
            self.job.scale = None
        elif self.job.error:
            self.status.set("error", self.job.error)
        elif busy:
            self.status.set(*(("idle", WAITS) if self.job.state == "waits" else ("busy", "Reading and measuring")))
        elif self.status.busy():  # stopped
            self._tell()
        self.working.set(self.job.part if busy else None)
        self.estimate.setEnabled(not busy)
        if busy:
            self.compare.setEnabled(False)
        else:
            self._entered()
        self.use.setEnabled(bool(self.scale) and not busy)

    def _tell(self, scale=None) -> None:
        scale = self.scale if scale is None else scale
        if scale is None:
            self.status.set("idle", "Nothing was measured yet.")
        else:
            self.status.set("warning" if not scale or scale.how != "stage" else "ok", infer.words(scale))
        wanted = infer.advice(self.scale, self.psf_measured)
        for key, block in self.advice.items():
            block.setVisible(key in wanted)

    def done(self, result) -> None:
        self.timer.stop()
        self.job.stop()
        super().done(result)

    def closeEvent(self, ev) -> None:
        self.timer.stop()
        self.job.stop()
        super().closeEvent(ev)
