"""Which files are shown together with the recording in the data viewer, and how each is lined up (engine/human/together.py): EEG, results of DeepLabCut, videos."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon

from ...engine import formats, results
from ...engine.human import pose, together
from .. import tables, theme
from .work import Worker

EEG = {"pulses": "Scanner pulses", "event": "First marker", "hand": "By hand"}
RESULT = {"result": "Images, or raw data"}
VIDEO = {"hand": "By hand", "images": "Pulse of each image"}
TIPS = {"pulses": "The scanner has given a pulse for each volume, and the EEG has recorded it as a marker, often R128", "event": "The first marker of this name is at the time that you enter",
        "hand": "You say which moment of the file is at which time of the recording", "images": "A pulse of the camera for each image, recorded as a marker of the EEG or at another input",
        "result": "It has a value for each image, or the number of the sample of the raw data for each spike"}
FILES = "EEG, DeepLabCut, videos, results of Suite2p, CaImAn, Inscopix, Kilosort and Phy (*.vhdr *.edf *.bdf *.gdf *.set *.cnt *.fif *.nxe *.lay *.eeg *.h5 *.csv *.mp4 *.mov *.mkv *.m4v *.avi *.npy *.hdf5 *.isxd params.py)"


def is_result(file: dict) -> bool:
    return file.get("how") == "result"


def is_eeg(path) -> bool:
    return formats.KINDS.get(Path(path).suffix.lower(), ("", ""))[1] == "human_eeg"


class TogetherWindow(QtWidgets.QWidget):
    def __init__(self, page):
        super().__init__(page, QtCore.Qt.WindowType.Window)
        self.setWindowTitle("Files shown together")
        self.resize(900, 560)
        self.page, self.cfg = page, page.engine.cfg
        self.files: list[dict] = []
        self.key, self._filling = "", False
        self._then = None  # what the data viewer showed when it was asked to read the files again. None: it was not
        self.worker = Worker(page.ephys.waits)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(*[SIZE["padding"]] * 4)
        lay.setSpacing(SIZE["gap"])
        self.status, self.working = theme.Status(), theme.Working()
        self.working.stopped.connect(self._stop)
        lay.addLayout(self.working.beside(self.status))
        lay.addWidget(self._build_list(), 1)
        lay.addWidget(self._build_one())
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)

    # ------------------------------------------------------------------ building
    def _button(self, words, tip, clicked, picture=None):
        b = QtWidgets.QPushButton(words)
        b.setToolTip(tip)
        b.clicked.connect(lambda _=False: clicked())
        if picture:
            b.setIcon(icon(picture))
        return b

    def _build_list(self):
        p = theme.Panel("With this recording")
        body = theme.body_layout(p)
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, ("File", "What it is", "How it is lined up"), read_only=True)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setAccessibleName("Files with this recording")
        self.table.itemSelectionChanged.connect(self._fill)
        body.addWidget(self.table, 1)
        self.add_btn = self._button("Add file", "An EEG file, a video, or a result of DeepLabCut, Suite2p (stat.npy), CaImAn (.hdf5), Inscopix (.isxd), Kilosort or Phy (params.py). No file is changed", self._add, "folder-open")
        self.remove_btn = self._button("Take out", "It is not shown with this recording any more. The file itself stays", self._remove)
        self.follow_btn = self._button("Follow body parts", "Finds 17 body parts of one human in the chosen video, or in the recording if that is a video, with the ready-made network of DeepLabCut", self._follow)
        row = theme.side_by_side((self.add_btn, 0), (self.remove_btn, 0), (self.follow_btn, 0))
        row.addStretch(1)
        body.addLayout(row)
        return p

    def _seconds(self, tip):
        w = QtWidgets.QDoubleSpinBox()
        w.setRange(-1e6, 1e6)
        w.setDecimals(3)
        w.setSuffix(" s")
        w.setKeyboardTracking(False)
        w.setToolTip(tip)
        w.valueChanged.connect(self._changed)
        return w

    def _build_one(self):
        p = theme.Panel("The chosen file")
        self.form = form = theme.body_layout(p, QtWidgets.QFormLayout)
        self.how = QtWidgets.QComboBox()
        self.how.setToolTip("How the times of this file are found")
        self.how.currentIndexChanged.connect(self._how_chosen)
        form.addRow("Lined up by", self.how)
        self.marker = QtWidgets.QComboBox()
        self.marker.setToolTip("The name of the marker in the EEG file, or of the input")
        self.marker.currentIndexChanged.connect(self._changed)
        form.addRow("Marker", self.marker)
        self.own = self._seconds("A moment of this file, counted from its first sample or image")
        self.at = self._seconds("The time of the recording at which it was")
        self.now_btn = self._button("Time in view", "Takes the time that the data viewer shows just now", lambda: self.at.setValue(self.page.now()))
        self.moment = QtWidgets.QWidget()
        row = theme.side_by_side(theme.form_field("This moment of the file", self.own), theme.form_field("is at this time of the recording", self.at),
                                 theme.form_field(" ", self.now_btn))
        row.setContentsMargins(0, 0, 0, 0)
        self.moment.setLayout(row)
        form.addRow(self.moment)
        self.fps = QtWidgets.QDoubleSpinBox()
        self.fps.setRange(0, 10_000)
        self.fps.setDecimals(3)
        self.fps.setSuffix(" per second")
        self.fps.setKeyboardTracking(False)
        self.fps.setToolTip("Only if the video says a wrong rate, as many slow-motion videos do. 0: as the video says")
        theme.word_at_lowest(self.fps, "as the video says")
        self.fps.valueChanged.connect(self._changed)
        form.addRow("Images", self.fps)
        self.scanner = QtWidgets.QCheckBox("Take out the scanner artefact")
        self.scanner.setToolTip("Takes the mean of the volumes around each volume off the EEG. Needs scanner pulses and 1000 samples per second at least. Only for viewing")
        self.heart = QtWidgets.QCheckBox("Take out the heartbeat artefact")
        self.heart.setToolTip("Takes the mean of the beats around each beat off the EEG. Needs an ECG channel. Some of the artefact always stays. Only for viewing")
        for box in (self.scanner, self.heart):
            box.toggled.connect(self._changed)
            form.addRow(box)
        self.show_btn = self._button("Show with these choices", "Reads the files again and shows them so. The choices are kept for this recording", self.apply)
        row = theme.side_by_side((self.show_btn, 0))
        row.addStretch(1)
        p.body.addLayout(row)
        self.one = p
        return p

    # ------------------------------------------------------------------ what is there
    def open(self, rec) -> None:
        self.rec, folders = rec, self.page.ephys.searched or [rec.folder]
        self.key = together.key_of(rec.base, folders)
        self.files = [dict(f) for f in (self.page.ephys.together or together.items(self.cfg, self.key))]
        self._list(0)
        self.show()
        self.raise_()
        self.timer.start(200)

    def _sources(self) -> dict:
        return {str(s.path): s for s in self.page.ephys.sources}

    def _list(self, row: int) -> None:
        there = self._sources()
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.files))
        for r, f in enumerate(self.files):
            path = Path(f["path"])
            what = results.words_of(path) if is_result(f) else formats.KINDS[path.suffix.lower()][0] if is_eeg(path) else "Video" if path.suffix.lower() in pose.MOVIES else "DeepLabCut"
            source = next((s for p, s in there.items() if Path(p) == path or path in Path(p).parents), None) if is_result(f) else there.get(str(path))
            for c, text in enumerate((path.name, what, source.words if source else "Not shown" if is_result(f) else (VIDEO if not is_eeg(path) else EEG)[f.get("how", "hand")])):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip(f"{text}\n{path.parent}" if not c else text)
                self.table.setItem(r, c, item)
        self.table.resizeColumnsToContents()
        self.table.blockSignals(False)
        if self.files:
            self.table.selectRow(min(row, len(self.files) - 1))
        self._fill()

    @property
    def chosen(self) -> dict | None:
        rows = self.table.selectionModel().selectedRows()
        return self.files[rows[0].row()] if rows and rows[0].row() < len(self.files) else None

    @property
    def movie(self) -> dict | None:
        """The video in which body parts would be followed: the chosen one, or the recording itself."""
        f, own = self.chosen, self.rec.other
        if f is not None and Path(f["path"]).suffix.lower() in pose.MOVIES:
            return f
        return {"path": str(own), "how": "hand", "at_s": 0.0} if own and Path(own).suffix.lower() in pose.MOVIES else None

    def _markers(self, file: dict) -> list[str]:
        if is_eeg(file["path"]):
            source = self._sources().get(file["path"])
            return list(source.markers) if source else []
        return list(dict.fromkeys(r.name for r in self.page.responses.rows))

    def _fill(self) -> None:
        f = self.chosen
        self.one.setVisible(f is not None)
        self.remove_btn.setEnabled(f is not None)
        self.follow_btn.setVisible(self.movie is not None)
        if f is None:
            self.status.set("idle", "Add the EEG or the videos that were recorded at the same time, or what another program has found in this recording.")
            return
        self._filling = True
        eeg = is_eeg(f["path"])
        self.how.clear()
        for key, words in (RESULT if is_result(f) else EEG if eeg else VIDEO).items():
            self.how.addItem(words, key)
            self.how.setItemData(self.how.count() - 1, TIPS[key], QtCore.Qt.ItemDataRole.ToolTipRole)
        self.how.setCurrentIndex(max(0, self.how.findData(f.get("how", "hand"))))
        self.marker.clear()
        if eeg:
            self.marker.addItem("Found by itself", "")
        for name in dict.fromkeys([*self._markers(f), *([f["marker"]] if f.get("marker") else [])]):
            self.marker.addItem(name, name)
        self.marker.setCurrentIndex(max(0, self.marker.findData(f.get("marker", ""))))
        self.own.setValue(float(f.get("own_s") or 0))
        self.at.setValue(float(f.get("own_s") or 0) + float(f.get("at_s") or 0))
        self.fps.setValue(float(f.get("fps") or 0))
        self.scanner.setChecked(bool(f.get("scanner")))
        self.heart.setChecked(bool(f.get("heart")))
        self.form.setRowVisible(self.fps, not eeg and not is_result(f))
        for box in (self.scanner, self.heart):
            self.form.setRowVisible(box, eeg)
        self._filling = False
        self._rows()

    def _rows(self) -> None:
        how = self.how.currentData()
        self.how.setToolTip(TIPS.get(how, "How the times of this file are found"))
        self.form.setRowVisible(self.marker, how not in ("hand", "result"))
        self.form.setRowVisible(self.moment, how in ("hand", "event"))
        self.own.parentWidget().setVisible(how == "hand")

    def _how_chosen(self, *_) -> None:
        if not self._filling:
            self._rows()
            self._changed()

    def _changed(self, *_) -> None:
        f = self.chosen
        if self._filling or f is None or is_result(f):
            return
        f["how"], f["marker"] = self.how.currentData(), self.marker.currentData() or ""
        f["own_s"] = self.own.value() if f["how"] == "hand" else 0.0
        f["at_s"] = self.at.value() - f["own_s"]
        if is_eeg(f["path"]):
            f["scanner"], f["heart"] = self.scanner.isChecked(), self.heart.isChecked()
        else:
            f["fps"] = self.fps.value()
        self.status.set("active", "Changed. Press Show with these choices.")

    # ------------------------------------------------------------------ what the user does
    def _add(self) -> None:
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, "Add files", str(self.rec.folder), FILES)
        self.add(paths)

    def add(self, paths) -> None:
        wrong = []
        for path in map(Path, paths):
            if any(Path(f["path"]) == path for f in self.files):
                continue
            if is_eeg(path):
                scan = self.rec.other and formats.kind_of(self.rec.other)[1] in formats.SCANS
                self.files.append({"path": str(path), "how": "pulses" if scan else "hand", "at_s": 0.0})
            elif results.is_result(path):  # for those of several files their folder stands for all
                path = path if path.suffix.lower() in (".hdf5", ".h5", ".isxd") or path.is_dir() else path.parent
                if not any(Path(f["path"]) == path for f in self.files):
                    self.files.append({"path": str(path), "how": "result"})
            elif path.suffix.lower() in pose.MOVIES or pose.is_result(path):
                self.files.append({"path": str(path), "how": "hand", "at_s": 0.0})
            else:
                wrong.append(path.name)
        self._list(len(self.files) - 1)
        if wrong:
            self.status.set("error", f"{', '.join(wrong)}: no EEG, no video and no result of DeepLabCut, Suite2p, CaImAn, Kilosort or Phy.")
        elif paths:
            self.apply()

    def _remove(self) -> None:
        if (f := self.chosen) is not None:
            row = self.files.index(f)
            self.files.remove(f)
            self._list(max(0, row - 1))
            self.apply()

    def apply(self) -> None:
        try:
            together.keep(self.cfg, self.key, self.files)
        except OSError as error:
            return self.status.set("error", f"The choices could not be kept: {error}")
        self.status.set("busy", "Reading the files")
        self._then = self.page.ephys.sources
        self.page.read_again()

    def _follow(self) -> None:
        f, cfg = self.movie, self.cfg["human"]
        if f is None:
            return
        network = cfg["network"]
        if not network or not Path(network).is_file():
            network, _ = QtWidgets.QFileDialog.getOpenFileName(self, "The network for the human body, made with tools/deeplabcut/export_human.py", "", "Network (*.onnx)")
            if not network:
                return
            cfg["network"] = network
        video = Path(f["path"])
        out, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save the body parts as", str(video.with_name(f"{video.stem}{pose.MADE}.csv")), "DeepLabCut (*.csv)")
        if out:
            self.follow(f, network, out)

    def follow(self, f: dict, network, out) -> None:
        def call(wait):
            def tell(share):
                self.worker.share = share
            return f, pose.follow(f["path"], out, network, tell, wait)
        self.worker.ask("follow", f"Following the body parts in {Path(f['path']).name}", call)

    def _stop(self) -> None:
        self.worker.stop()
        self.status.set("idle", "Stopped.")

    # ------------------------------------------------------------------ in the timer
    def _tick(self) -> None:
        if self.page._rec is not self.rec and self.page._rec is not None:
            if self.page._rec.base != self.rec.base:
                return self.close()  # another recording has other files
            self.rec = self.page._rec
        doing = self.worker.doing
        self.working.set(self.worker.share if doing else None)
        if doing:
            waits = self.worker.busy()
            self.status.set("active", "Waits: something is being recorded" if waits else doing, busy=not waits)
        for _kind, answer, wrong in self.worker.take():
            if wrong:
                self.status.set("error", wrong)
                continue
            f, out = answer
            if f not in self.files:  # of the recording itself: what was made before for it goes
                self.files = [g for g in self.files if g["path"] != str(out)] + [f]
            f.update(path=str(out), video=f["path"])
            self.apply()
        if self._then is not None and not doing and self.page.ephys.sources is not self._then and (self.page.ephys.look is None or self.page.ephys.look.seen):
            self._then = None
            row = self.table.currentRow()
            self._list(max(0, row))
            wrong = self.page.ephys.problems
            self.status.set("error" if wrong else "ok", "; ".join(wrong) if wrong else "Shown in the data viewer.")

    def closeEvent(self, ev) -> None:
        self.timer.stop()
        self.worker.stop()
        super().closeEvent(ev)
