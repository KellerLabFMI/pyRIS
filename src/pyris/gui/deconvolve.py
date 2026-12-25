"""The button of the data viewer that shows a z series deconvolved with the measured PSF (engine/twophoton/deconvolve.py).

Each frame is shown as the deconvolved mean image of its depth. The recording, its traces and ΔF/F stay as they are.
"""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..engine.twophoton.deconvolve import Deconvolution, Task, with_scale
from . import theme

WORDS, BACK = "Deconvolve", "Show as recorded"  # the style of the lab does not show that a button is pressed: its words do
NO_PSF = f"{WORDS}: no PSF recorded"
NO_PSF_TIP = "Measure the PSF with fluorescent beads on the page PSF. Recordings that were made before can then be deconvolved, too."
WAITS_TIP = "Can be used when nothing is recorded any more"


class Deconvolve:
    def __init__(self, page):
        self.page, self.engine, self.player = page, page.engine, page.player
        self.job = Deconvolution(self._waits)
        self.player.beside.append(self)
        self.psf: dict | None = None  # that is used
        self._known = self._drawn = None  # measurements that psf was chosen from; what is on screen
        self._remarks: list[str] = []
        self._ends = False  # the program
        self.button = QtWidgets.QPushButton(WORDS)
        self.button.setCheckable(True)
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
        self.button.setChecked(False)
        self._say()
        self.psf = self._known = None

    def shutdown(self) -> None:
        """With the program. Called from another thread: nothing of the window is touched."""
        self._ends = True
        self.job.shutdown()

    def tick(self) -> None:
        """While a z series is on screen."""
        self._choose_psf()
        waits = self._waits()
        if self.button.isChecked():
            words, tip, on = BACK, "End the deconvolution and show the images of the file again", True
        elif self.psf is None:
            words, tip, on = NO_PSF, NO_PSF_TIP, False
        else:
            words, tip, on = (WORDS, WAITS_TIP, False) if waits else (WORDS, self._tip(), True)
        if (words, tip, on) != (self.button.text(), self.button.toolTip(), self.button.isEnabled()):
            self.button.setText(words)
            self.button.setToolTip(tip)
            self.button.setEnabled(on)
        if self.button.isChecked():
            if not waits and not self._ends:
                self._start()
            if self.button.isChecked():
                self._tell(waits)

    def _choose_psf(self) -> None:
        """The one that the 3D view offers first. Looked for again when there is a new measurement."""
        rec, log = self.page._rec, getattr(getattr(self.engine, "psf", None), "log", None)
        known = log.entries if log is not None else []
        if known is self._known or self._known is not None and not known and not self._known:
            return
        self._known = known
        if known or rec.meta.get("psf"):
            from ..engine.twophoton.psf import offered
            self.psf = next(iter(offered(log, rec)), None)
        else:
            self.psf = None
        if self.psf is None:
            self.button.setChecked(False)

    def _tip(self) -> str:
        x, y, z = self.psf["fwhm_um"]
        return (f"Show the mean image of each depth, deconvolved with the PSF of {self.psf['measured'][:10]} ({x:.2f} x {y:.2f} x {z:.2f} µm in x, y and z). "
                "The file and the traces are not changed.")

    # ------------------------------------------------------------------ calculating
    def _pressed(self, on: bool) -> None:
        if not on:
            self.timer.stop()
            self.job.leave()
            self._say()
            self._draw()
        elif self.page._rec is not None and self.page._layout is not None:
            self.tick()

    def _start(self) -> None:
        """If the stack on screen, its corrections or the PSF are not those that were calculated."""
        from ..engine.twophoton import sharpen
        from ..engine.twophoton.psf import remarks
        page, check, was = self.page, self.page._job, self.job.task
        if check is None or check.found is None and not check.error or page._play_from is not None and was is not None:
            return  # the check comes first; while it plays, the stack stays that it was
        layout = with_scale(page._layout, self.engine.cfg.get("stack3d", {}).get("um_per_px", (0.0, 0.0)))
        psf_um = tuple(reversed(self.psf["fwhm_um"]))
        task = Task(page._rec, layout, check.stack, check.found, page.corrected.isChecked(), psf_um, self.psf["id"])
        if task == was:
            return
        size = layout.step_um, *reversed(layout.um_per_px)
        if min(size) <= 0:
            return self._give_up("This file does not say the size of a pixel. Enter it once in the window 3D (experimental), then press Deconvolve again.")
        if not any(sharpen.axes(size, psf_um)):
            return self._give_up("The pixels and the steps in z are too large for this PSF: there is nothing to deconvolve.")
        self._remarks = [*sharpen.too_coarse(size, psf_um), *remarks(self.psf, page._rec)]
        self.job.start(task)
        self.timer.start(50)

    def _give_up(self, why: str) -> None:
        self.button.setChecked(False)
        self._say("warning", why)

    def _poll(self) -> None:
        self.job.poll()
        if self.job.state == "idle":
            self.timer.stop()
        self._draw()

    def _draw(self) -> None:
        """The image on screen again, if there is another one for it now."""
        shown = self.job.task, len(self.job.images)
        if shown != self._drawn:
            self._drawn = shown
            self.player.request(self.page._index)

    def image(self, channel: int, frame: int, recorded):
        """In place of the image of a frame, or None. ΔF/F (decimal numbers) needs the recorded ones."""
        return None if recorded.dtype.kind == "f" else self.job.image(channel, frame)

    # ------------------------------------------------------------------ what is said
    def _say(self, kind: str = "", text: str = "") -> None:
        if text != self.status.text():
            self.status.set(kind, text, busy=kind == "active")
            self.status.setVisible(bool(text))

    def _tell(self, waits: bool) -> None:
        job = self.job
        if job.error:
            self._say("error", f"The z series could not be deconvolved: {job.error}")
        elif job.state == "waits" or waits and (job.task is None or job.state != "idle"):
            self._say("idle", "The deconvolution waits until nothing is recorded any more.")
        elif job.task is None:
            self._say("active", "The deconvolution starts when the z series was checked.")
        elif job.state == "working":
            self._say("active", f"Deconvolving: {100 * job.part:.0f}%. Until then the images are as recorded.")
        elif self.page.show_images.currentData():
            self._say("idle", "ΔF/F is shown of the recorded images. Choose Counts to see the deconvolved ones.")
        else:
            dim = [m.suffix for k, m in enumerate(job.task.rec.movies) if not job.rounds.get(k)]
            words = [f"Deconvolved with the PSF of {self.psf['measured'][:10]}: the mean image of each depth. The file and the traces are not changed."]
            if dim:
                words.append(f"Too dim for it, so shown as the plain mean: {', '.join(dim)}.")
            self._say("warning" if dim or self._remarks else "ok", " ".join([*words, *self._remarks]))

