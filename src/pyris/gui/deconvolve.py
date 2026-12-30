"""The data viewer shows the mean of all frames of each depth of a z series, plain or deconvolved with the measured PSF (engine/twophoton/deconvolve.py).
Without a measurement it asks if a PSF that is inferred from the z series itself may be used, and recommends to measure one.

The images are then gone through depth by depth. The recording, its traces and ΔF/F stay as they are.
"""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..engine.config import REPO_ROOT
from ..engine.twophoton.deconvolve import Deconvolution, Task, scaled_anyhow, with_scale
from ..engine.twophoton.zlayout import keep_um, um_for
from . import theme

WORDS, BACK = "Deconvolve", "Show without it"  # the style of the lab does not show that a button is pressed: its words do
NO_PSF_TIP = "No PSF was measured for this setup. One can be inferred from the z series itself."
QUESTION = "No PSF found. Do you want to proceed with inferred PSF from the data?"
ADVICE = ("We recommend measuring the PSF: record fluorescent beads once (two-photon, Settings, PSF). Recordings that were made before can then be deconvolved with it, too.\n\n"
          "The inferred PSF is the blur of the thinnest dendrites and axons in this z series. It includes their thickness and small movements, so it may be wider than the real one.")
AVERAGE_TIP = "Show the mean of all frames of each depth, and go from depth to depth. The file and the traces are not changed."
MEASURE = "Measuring the PSF with beads is recommended."
FIND_SIZE = "Find the size of a pixel"
WAITS_TIP = "Can be used when nothing is recorded any more"
SIZE_QUESTION = "How large is a pixel of this z series?"
SIZE_WORDS = "This file does not say the size of a pixel. Enter it here once: it is kept for further files, and can be changed in the window Spine3D."
STEP_QUESTION = "How far apart are the depths of this z series?"
STEP_WORDS = "This file does not say the step in z. It counts only for this file, until another one is opened."
NO_SIZE = "This file does not say the size of a pixel or the step in z. Enter them in the window Spine3D, then press Deconvolve again."


class Question(QtWidgets.QDialog):
    """infer: there is no PSF, may it be inferred? size, step: the file does not say the size of a pixel, or the step in z. go: words of the button."""

    WIDTH = 460  # of the text

    def __init__(self, parent, infer: bool, size: bool, step: bool = False, go: str = WORDS):
        super().__init__(parent)
        self.setWindowTitle(WORDS)
        self.um: list[QtWidgets.QDoubleSpinBox] = []  # x, y
        self.step: QtWidgets.QDoubleSpinBox | None = None
        lay = QtWidgets.QVBoxLayout(self)
        self.words = [theme.label(QUESTION, "body", True), theme.label(ADVICE, wrap=True)] if infer else [theme.label(SIZE_QUESTION if size else STEP_QUESTION, "body", True)]
        self.words += [theme.label(SIZE_WORDS, wrap=True)] if size else []
        self.words += [theme.label(STEP_WORDS, wrap=True)] if step else []
        for w in self.words:
            w.setMinimumWidth(self.WIDTH)
            lay.addWidget(w)
        buttons = QtWidgets.QDialogButtonBox()
        self.help = QtWidgets.QPushButton(FIND_SIZE if size else "What to record")
        self.help.setToolTip("Estimates the size of a pixel from this z series, or finds it from images with a known move of the stage, and says what to record for it and for the PSF")
        self.help.setAutoDefault(False)
        self.go = buttons.addButton("Use inferred PSF" if infer else go, QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.cancel = buttons.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        self.cancel.setDefault(True)
        self.cancel.setToolTip(theme.LEAVE)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        fields = []
        if size:
            self.um = [self._field(4, 0.01, "How large a pixel is at the sample. The PSF is calculated from it") for _ in "xy"]
            fields += [theme.form_field(f"Pixel {k}", w) for k, w in zip("xy", self.um)]
        if step:
            self.step = self._field(3, 0.5, "How far the focus moved from one image to the next")
            fields.append(theme.form_field("Step in z", self.step))
        if fields:
            lay.addLayout(theme.side_by_side(*fields))
            self._entered()
        self.help.setVisible(infer or size)
        lay.addWidget(self.help)
        lay.addWidget(buttons)

    def _field(self, decimals: int, by: float, tip: str) -> QtWidgets.QDoubleSpinBox:
        w = QtWidgets.QDoubleSpinBox()
        w.setRange(0, 100)
        w.setDecimals(decimals)
        w.setToolTip(tip)
        w.setSingleStep(by)
        w.setSuffix(" µm")
        theme.word_at_lowest(w, "enter it")
        w.valueChanged.connect(self._entered)
        return w

    def _entered(self, *_) -> None:
        missing = ["the size of a pixel"] * any(w.value() <= 0 for w in self.um) + ["the step in z"] * (self.step is not None and self.step.value() <= 0)
        self.go.setEnabled(not missing)
        self.go.setToolTip(f"Enter {' and '.join(missing)} first" if missing else
                           "Calculates a sharper z series beside this one. The recorded file is not changed")


class Deconvolve:
    def __init__(self, page):
        self.page, self.engine, self.player = page, page.engine, page.player
        self.job = Deconvolution(self._waits)
        self.player.beside.append(self)
        self.psf: dict | None = None  # that is used
        self._known = self._drawn = None  # measurements that psf was chosen from; what is on screen
        self._log = None  # measurements of the setup of this recording, if the program has none itself
        self._inferred = False  # the user wants it for this recording
        self.box: Question | None = None  # the question
        self.scale_window = None  # opened from it
        self._remarks: list[str] = []
        self._refused = ""  # why it is not deconvolved
        self._ends = False  # the program
        self.average = QtWidgets.QCheckBox("Average each depth")
        self.average.setToolTip(AVERAGE_TIP)
        self.average.toggled.connect(self._averaged)
        self.button = QtWidgets.QPushButton(WORDS)
        self.button.setCheckable(True)
        self.button.setToolTip(NO_PSF_TIP)  # until it is known what is on screen
        self.button.toggled.connect(self._pressed)
        self.status = theme.Status()
        self.status.hide()
        self.timer = QtCore.QTimer(page)  # also while another page is shown: a recording may start there, and ends the calculation
        self.timer.timeout.connect(self._poll)

    def _waits(self) -> bool:
        """Raw data come first: nothing is calculated while anything is recorded on this computer."""
        return self.player.busy() or self.player.gentle()

    # ------------------------------------------------------------------ the recording
    def leave(self) -> None:
        """Another recording is opened."""
        self.average.setChecked(False)
        self._close_box()
        self._say()
        self.psf, self._known, self._log, self._inferred = None, None, None, False

    def shutdown(self) -> None:
        """With the program. Called from another thread: nothing of the window is touched."""
        self._ends = True
        self.job.shutdown()
        for w in (self.scale_window, self.page.scale_window):
            if w is not None:
                w.job.stop()

    def tick(self) -> None:
        """While a z series is on screen."""
        self._choose_psf()
        waits = self._waits()
        if self.button.isChecked():
            words, tip, on = BACK, "Show the plain mean of each depth again", True
        else:
            words, tip, on = (WORDS, WAITS_TIP, False) if waits else (WORDS, self._tip() if self.psf else NO_PSF_TIP, True)
        if (words, tip, on) != (self.button.text(), self.button.toolTip(), self.button.isEnabled()):
            self.button.setText(words)
            self.button.setToolTip(tip)
            self.button.setEnabled(on)
        on = not waits or self.average.isChecked()
        if on != self.average.isEnabled():
            self.average.setEnabled(on)
            self.average.setToolTip(AVERAGE_TIP if on else WAITS_TIP)
        if self.average.isChecked():
            if not waits and not self._ends:
                self._start()
            self._tell(waits)

    def _choose_psf(self) -> None:
        """The one that the 3D view offers first. Looked for again when there is a new measurement."""
        rec, log = self.page._rec, getattr(getattr(self.engine, "psf", None), "log", None)
        if log is None:  # no setup with a page PSF: what is stored on this computer, once for each recording
            if self._known is None and any((REPO_ROOT / "data" / "psf").glob("*/psf.json")):
                from ..engine.twophoton.psf import log_for
                self._log = log_for(self.engine, rec)
            log = self._log
        known = log.entries if log is not None else []
        if known is self._known or self._known is not None and not known and not self._known:
            return
        self._known = known
        if known or rec.meta.get("psf"):
            from ..engine.twophoton.psf import offered
            self.psf = next(iter(offered(log, rec)), None)
        else:
            self.psf = None

    def _tip(self) -> str:
        x, y, z = self.psf["fwhm_um"]
        return (f"Show the mean image of each depth, deconvolved with the PSF of {self.psf['measured'][:10]} ({x:.2f} x {y:.2f} x {z:.2f} µm in x, y and z). "
                "The file and the traces are not changed.")

    # ------------------------------------------------------------------ calculating
    def _pressed(self, on: bool) -> None:
        if not on:
            if self.average.isChecked():
                self._refused = ""
                self.tick()
        elif self.page._rec is not None and self.page._layout is not None:
            self._choose_psf()
            if self.psf is None and not self._inferred or min(self._layout().um_per_px) <= 0 or not self.page._layout.step_known:
                self.button.setChecked(False)
                self._ask()
            else:
                self._refused = ""
                self.average.setChecked(True)
                self.tick()

    def _averaged(self, on: bool) -> None:
        self.page.go_by_depth(on)
        if on:
            self._refused = ""
            self.tick()
        else:
            self.button.setChecked(False)
            self.timer.stop()
            self.job.leave()
            self._say()
            self._draw()

    def _ask(self) -> None:
        """Without holding the program: whatever runs goes on, and a recording may start."""
        self._close_box()
        self.box = Question(self.page.window(), self.psf is None and not self._inferred, min(self._layout().um_per_px) <= 0, not self.page._layout.step_known)
        self.box.accepted.connect(self._answered)
        self.box.help.clicked.connect(self._find_scale)
        self.box.open()

    def _find_scale(self) -> None:
        from ..engine.twophoton.stackcheck import LOADING
        with LOADING:
            from .twophoton import scale_window
        rec, box, check = self.page._rec, self.box, self.page._job
        lay = with_scale(self._layout(), [w.value() for w in box.um] or (0.0, 0.0))
        if box.step is not None and box.step.value() > 0:
            lay = lay.with_step(box.step.value())
        self.scale_window = scale_window.show(box, None, rec.movies[0], rec.layer, lay, check.stack if check else 0, self._waits, self.psf is not None)
        self.scale_window.found.connect(lambda *um: [w.setValue(v) for w, v in zip(box.um, um)])

    def _answered(self) -> None:
        if self.box.um:  # kept for the next file that does not say it, as in the 3D window
            keep_um(self.engine.cfg.setdefault("stack3d", {}), self.page._rec.movies[0], [w.value() for w in self.box.um])
        if self.box.step is not None:
            self.page.take_layout(self.page._layout.with_step(self.box.step.value()))
        self._inferred = True
        self.button.setChecked(True)

    def _close_box(self) -> None:
        if self.scale_window is not None:
            self.scale_window.close()
            self.scale_window = None
        if self.box is not None:
            self.box.close()
            self.box.deleteLater()
            self.box = None

    def _layout(self):
        return with_scale(self.page._layout, um_for(self.engine.cfg.get("stack3d", {}), self.page._rec.movies[0]))

    def _size(self) -> tuple:
        """Of a voxel in z, y, x. 0: not known."""
        layout = self._layout()
        return layout.step_um, *reversed(layout.um_per_px)

    def _start(self) -> None:
        """If the stack on screen, its corrections, the PSF or what is wanted are not those of the last calculation."""
        page, check, was = self.page, self.page._job, self.job.task
        if check is None or check.found is None and not check.error:
            return  # the check comes first
        if not self.button.isChecked():
            layout = scaled_anyhow(self._layout(), page._rec.movies[0].aspect)
            task = Task(page._rec, layout, check.stack, check.found, page.corrected.isChecked(), sharp=False)
            if task != was:
                self.job.start(task)
                self.timer.start(50)
            return
        from ..engine.twophoton import sharpen
        from ..engine.twophoton.psf import remarks
        psf_um = tuple(reversed(self.psf["fwhm_um"])) if self.psf else None
        task = Task(page._rec, self._layout(), check.stack, check.found, page.corrected.isChecked(), psf_um, self.psf["id"] if self.psf else "inferred")
        if task == was:
            return
        size = self._size()
        if min(size) <= 0:
            return self._give_up(NO_SIZE)
        if psf_um and not any(sharpen.axes(size, psf_um)):
            return self._give_up("The pixels and the steps in z are too large for this PSF: there is nothing to deconvolve.")
        self._remarks = [*sharpen.too_coarse(size, psf_um), *remarks(self.psf, page._rec)] if psf_um else []
        self.job.start(task)
        self.timer.start(50)

    def _give_up(self, why: str) -> None:
        """The plain mean images stay."""
        self.button.setChecked(False)
        self._refused = why

    def _poll(self) -> None:
        self.job.poll()
        if self.job.state == "idle":
            self.timer.stop()
        self._draw()

    def _draw(self) -> None:
        """The image on screen again, if there is another one for it now."""
        shown = self.job.task, len(self.job.means), len(self.job.images)
        if shown != self._drawn:
            self._drawn = shown
            self.player.request(self.page._index)

    def image(self, channel: int, frame: int, recorded):
        """In place of the image of a frame, and if it is deconvolved, or None. ΔF/F (decimal numbers) needs the recorded ones."""
        return None if recorded.dtype.kind == "f" else self.job.image(channel, frame)

    # ------------------------------------------------------------------ what is said
    def _say(self, kind: str = "", text: str = "") -> None:
        if text != self.status.text():
            self.status.set(kind, text, busy=kind == "active")
            self.status.setVisible(bool(text))

    def _tell(self, waits: bool) -> None:
        job, sharp = self.job, self.button.isChecked()
        what, done = ("The deconvolution", "deconvolved") if sharp else ("The average", "averaged")
        if job.error:
            self._say("error", f"The z series could not be {done}: {job.error}")
        elif job.state == "waits" or waits and (job.task is None or job.state != "idle"):
            self._say("idle", f"{what} waits until nothing is recorded any more.")
        elif job.task is None:
            self._say("active", f"{what} starts when the z series was checked.")
        elif job.state == "working":
            until = "the plain averages are shown" if len(job.means) == len(job.task.rec.movies) else "the images are as recorded"
            why = f"{self._refused} " if self._refused and not sharp else ""
            self._say("active", why + f"{'Deconvolving' if sharp else 'Averaging the frames of each depth'}: {100 * job.part:.0f} %. Until then {until}.")
        elif self.page.show_images.currentData():
            self._say("idle", f"ΔF/F is shown of the recorded images. Choose Counts to see the {done} ones.")
        elif not sharp:
            self._say("warning" if self._refused else "ok", " ".join(filter(None, (self._refused, "The mean of all frames of each depth is shown. The file and the traces are not changed."))))
        elif job.task.psf_um is None:
            self._tell_inferred()
        else:
            dim = [m.suffix for k, m in enumerate(job.task.rec.movies) if not job.rounds.get(k)]
            words = [f"Deconvolved with the PSF of {self.psf['measured'][:10]}: the mean image of each depth. The file and the traces are not changed."]
            if dim:
                words.append(f"Too dim for it, so shown as the plain mean: {', '.join(dim)}.")
            self._say("warning" if dim or self._remarks else "ok", " ".join([*words, *self._remarks]))

    def _tell_inferred(self) -> None:
        """Each channel has its own PSF."""
        from ..engine.twophoton import sharpen
        job, size, words, used = self.job, self._size(), [], []
        for k, m in enumerate(job.task.rec.movies):
            name = f"{m.suffix}: " if len(job.task.rec.movies) > 1 else ""
            z, side, _ = job.psf_um[k]
            if job.why[k]:
                words.append(f"{name}No PSF could be inferred, because {job.why[k]}. The plain mean of each depth is shown.")
            elif not job.rounds[k]:
                words.append(f"{name}Too dim to be deconvolved, so shown as the plain mean.")
            else:
                used.append(f"{name}{side:.2f} µm sideways, {z:.1f} µm in z")
                words += [f"{name}{w}" for w in sharpen.too_coarse(size, job.psf_um[k])]
        if used:
            words.insert(0, f"Deconvolved with a PSF inferred from this z series ({'; '.join(used)}): the mean image of each depth. The file and the traces are not changed.")
        self._say("warning", " ".join([*words, MEASURE]))
