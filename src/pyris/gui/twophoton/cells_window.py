"""Finds the cells of a two-photon time series and makes ROIs of them (engine: celljob.py, cells.py). Opened from the data viewer. Experimental.

By itself: as soon as a time series is shown, if there is a network: the one that was chosen, or the newest one that was trained with the answers of the
page Quests. The window does not have to be open for that.

Everything is calculated in a process of its own, which is ended as soon as anything is recorded and starts again afterwards.
"""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon

from ...engine.playback import Region
from ...engine.twophoton import celljob, cells
from ...engine.twophoton.settings import channel_words
from .. import theme

NAME = "C"  # C1, C2, ...: ROIs that were found; drawn ones are R1, R2, ... The data viewer tells them apart by it


def scale_of(movie) -> tuple[tuple[float, float], bool]:
    """((y, x) of a pixel, whether that is in µm). A file that does not say it: 1 for x, and for y how much higher than wide a pixel is shown."""
    try:
        x, y = (float(v) for v in str(movie.info.get("pyris.scan.um_per_px", "")).split())
        if min(x, y) > 0:
            return (y, x), True
    except ValueError:
        pass
    return (1 / movie.aspect, 1.0), False


class CellsWindow(QtWidgets.QWidget):
    found = QtCore.Signal(list)  # the ROIs
    said = QtCore.Signal(str)  # how far it is, or an empty text

    def __init__(self, page):
        super().__init__(page, QtCore.Qt.WindowType.Window)
        self.setWindowTitle("Auto ROIs (experimental)")
        self.page, self.engine, self.player, self.newest = page, page.engine, page.player, page.newest_cells
        self.cfg = self.engine.cfg["cells"]
        self.job = celljob.CellJob(lambda: self.player.busy() or self.player.gentle())
        self.player.beside.append(self.job)
        self._rec, self._note, self._told = None, ("", ""), None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*[SIZE["padding"]] * 4)
        lay.setSpacing(SIZE["gap"])
        self.status = theme.Status()
        lay.addWidget(self.status)
        panel = theme.Panel("Cells")
        form = theme.body_layout(panel, QtWidgets.QFormLayout)
        self.network = theme.PathEdit(self.cfg["network"])
        self.network.textChanged.connect(lambda t: self.cfg.__setitem__("network", t.strip()))
        form.addRow("Network", theme.folder_row(self.network, self._choose_network))
        self.network.browse.setToolTip("Choose the network. tools/cellpose/export_model.py makes the file from a network of Cellpose")
        self.network.browse.setAccessibleName("Choose the network")
        self.channel, self.picture = QtWidgets.QComboBox(), QtWidgets.QComboBox()
        form.addRow("Channel", self.channel)
        for key, words in {"": "As the network was trained", **cells.PICTURES}.items():
            self.picture.addItem(words, key)
        self.picture.setCurrentIndex(max(0, self.picture.findData(self.cfg["picture"])))
        self.picture.setToolTip("What the network sees. Cells that are silent are in the mean image only, cells that are dim at rest in that of the activity")
        self.picture.currentIndexChanged.connect(lambda _i: self.cfg.__setitem__("picture", self.picture.currentData()))
        form.addRow("Image", self.picture)
        self.diameter = QtWidgets.QDoubleSpinBox()
        self.diameter.setRange(0, 500)
        self.diameter.setSpecialValueText("Automatic")
        self.diameter.setDecimals(1)
        self.diameter.setKeyboardTracking(False)
        self.diameter.valueChanged.connect(self._diameter_changed)
        form.addRow("Diameter of a cell", self.diameter)
        self.likely = QtWidgets.QDoubleSpinBox()
        self.likely.setRange(0.01, 0.99)
        self.likely.setSingleStep(0.05)
        self.likely.setKeyboardTracking(False)
        self.likely.setValue(float(self.cfg["likely"]))
        self.likely.setToolTip("Of a cell. Lower: more and larger cells, and more that are none")
        self.likely.valueChanged.connect(lambda v: self.cfg.__setitem__("likely", v))
        form.addRow("From probability", self.likely)
        self.over_time = QtWidgets.QCheckBox("Also look for pixels that are active together")
        self.over_time.setToolTip("Over the whole recording, without the network: it finds active cells that hardly show in an image")
        self.over_time.setChecked(bool(self.cfg["over_time"]))
        self.over_time.toggled.connect(lambda on: self.cfg.__setitem__("over_time", on))
        form.addRow("", self.over_time)
        self.agree = QtWidgets.QSpinBox()
        self.agree.setRange(1, 4)
        self.agree.setSuffix(" of the searches")
        self.agree.setValue(int(self.cfg["agree"]))
        self.agree.setToolTip("Each image is searched by itself, and the activity over time: 1 shows all cells, 2 only those on which two of these agree, which are more often right")
        self.agree.valueChanged.connect(lambda v: self.cfg.__setitem__("agree", v))
        form.addRow("Found by at least", self.agree)
        self.auto = QtWidgets.QCheckBox("By itself, when a time series is opened")
        self.auto.setToolTip("Then the ROIs that were found in another recording do not stay either. It waits while something is recorded")
        self.auto.setChecked(bool(self.cfg["auto"]))
        self.auto.toggled.connect(lambda on: self.cfg.__setitem__("auto", on))
        form.addRow("", self.auto)
        lay.addWidget(panel)
        self.words = theme.label("", wrap=True)
        lay.addWidget(self.words)
        lay.addStretch(1)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        row.addStretch(1)
        self.stop_btn = QtWidgets.QPushButton("Stop")
        self.stop_btn.setIcon(icon("stop"))
        self.stop_btn.clicked.connect(self._stop)
        self.find_btn = QtWidgets.QPushButton("Find cells")
        self.find_btn.setIcon(icon("magnifying-glass"))
        self.find_btn.setToolTip("ROIs that were found before are replaced, drawn ones stay")
        self.find_btn.clicked.connect(self._start)
        row.addWidget(self.stop_btn)
        row.addWidget(self.find_btn)
        lay.addLayout(row)
        self.resize(460, 400)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)

    def open(self, rec):
        """A finished time series, as the data viewer shows it."""
        self.take(rec)
        self.show()
        self.raise_()
        self.activateWindow()
        self.timer.start(50)
        self._tick()

    def leave(self):
        """Another recording is being opened."""
        self.job.stop()
        self._rec, self._note, self.job.result, self._told = None, ("", ""), None, None
        self._say()

    def take(self, rec, look=False):
        """The time series that is shown now. look: for its cells too, if that is wanted without being asked."""
        if rec is self._rec:
            return
        self.leave()
        self._rec = rec
        self.channel.clear()
        self.channel.addItems([channel_words(self.engine.cfg, m.suffix) for m in rec.movies])
        known = scale_of(rec.movies[0])[1]
        self._key = "diameter_um" if known else "diameter_px"
        self.diameter.setSuffix(" µm" if known else " pixels")
        self.diameter.setToolTip(("Across, on average." if known else "Across, on average, in pixels along a line, for this file does not say how large they are.") +
                                 " 0: found out by a first look at the image")
        self.diameter.setValue(float(self.cfg[self._key]))
        self.newest.look()
        self.network.setPlaceholderText("The newest one of Quests" if self.newest.file else "Cellpose network (.onnx). Without one: only cells that are active")
        if look and self.cfg["auto"] and self._path():
            self._start()

    def _path(self) -> str:
        """Of the network that was chosen, or of the newest one. Empty: there is none."""
        return self.network.text().strip() or str(self.newest.file or "")

    def _diameter_changed(self, v):
        self.cfg[self._key] = v

    def _choose_network(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Choose the network", str(Path(self._path()).parent), "Cellpose for pyRIS (*.onnx)")
        if path:
            self.network.setText(path)

    def _start(self):
        path = self._path()
        if path and (text := cells.missing()):
            self._note = "warning", text
        elif path and not Path(path).is_file():
            self._note = "error", "The file of the network was not found."
        else:
            m = self._rec.movies[self.channel.currentIndex()]
            size, known = scale_of(m)
            self._note, self._told = ("", ""), None
            self.job.start(celljob.Plan(str(m.path), str(m.records or ""), path, size, self._rec.layer, cells.Settings(
                diameter=self.diameter.value(), guess=cells.Settings.guess if known else cells.GUESS_PX, likely=self.likely.value(), misfit=float(self.cfg["misfit"]), picture=self.picture.currentData(),
                over_time=self.over_time.isChecked(), agree=self.agree.value())))
            self.timer.start(50)
        self._tick()

    def _stop(self):
        self.job.stop()
        self._note = "idle", "Stopped."

    def _tick(self):
        job = self.job
        job.poll()
        if job.state == "idle" and job.result is not None and job.result is not self._told:
            self._told = job.result
            self.found.emit([Region.polygon(f"{NAME}{k}", corners, self._rec.layer) for k, corners in enumerate(job.result["outlines"], 1)])
        self._say()
        if job.state == "idle" and not self.isVisible():
            self.timer.stop()

    def _say(self):
        job, working = self.job, self.job.state != "idle"
        self.said.emit(("failed" if job.error or self._note[0] == "error" else "") if not working else "waits" if job.state == "waits" else f"{100 * (celljob.STEPS.index(job.step) + job.part) / len(celljob.STEPS):.0f}%")
        if job.state == "waits":
            self.status.set("idle", "Waits: something is being recorded. It goes on by itself afterwards.")
        elif working:
            self.status.set("active", f"{celljob.WORDS[job.step]}: {100 * job.part:.0f}%")
        elif job.error:
            self.status.set("error", job.error)
        elif self._note[1]:
            self.status.set(*self._note)
        elif job.result is not None:
            n = len(job.result["outlines"])
            self.status.set("ok" if n else "warning", f"{n} cell{'s' * (n != 1)}. Check them against the images." if n else
                            "No cells. Try another diameter or a lower probability.")
        else:
            self.status.set("idle", "Cells become ROIs in the data viewer. The recording is only read.")
        self.words.setText(self._more() if not working else "")
        for w in (self.find_btn, self.channel):
            w.setEnabled(not working and self._rec is not None)
        self.stop_btn.setEnabled(working)

    def _more(self) -> str:
        """What there is to know of the images, and what was left out."""
        about, out = self.job.about or {}, []
        if self.job.result is None:
            return ""
        if about.get("unclear", 0) > 0.5:
            out.append("The images show too little to correct the movement of the animal.")
        elif about.get("moved", 0) >= 1:
            out.append(f"The movement of the animal, mostly up to {about['moved']:.0f} pixels, was corrected in the images for the search. The ROIs stay at one place.")
        if about and not about["activity"]:
            out.append("The recording is too short for an image of the activity.")
        if self.job.result["outlines"] and not self.diameter.value():
            out.append(f"The cells are about {self.job.result['diameter']:.0f}{self.diameter.suffix()} across.")
        if left := self.job.result["left_out"]:
            out.append("Left out: " + ", ".join(f"{n} x {why}" for why, n in left.items()))
        return "\n".join(out)

    def closeEvent(self, ev):
        """What is being looked for goes on, as it does without the window."""
        if self.job.state == "idle":
            self.timer.stop()
        super().closeEvent(ev)
