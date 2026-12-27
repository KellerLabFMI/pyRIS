"""The line of a miniscope recording in the data viewer: a copy of it without movement and background (engine/miniscope/corrected.py)."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from .. import theme

MAKE, STOP, SHOW = "Corrected copy", "Stop", "Show it"
TIP = ("Write a second movie beside this one, in which the brain stands still and the uneven light from out of focus is gone:\nfor traces, and for programs that find cells. "
       "The recorded file is not changed. The new one is as large,\nand a table says by how much each image was moved.")


class CorrectedCopy(QtWidgets.QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.job = None
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        self.status = theme.Status()
        row.addWidget(self.status, 1)
        self.button = QtWidgets.QPushButton(MAKE)
        self.button.clicked.connect(self._pressed)
        row.addWidget(self.button)
        self.timer = QtCore.QTimer(self, interval=250)  # also while another page is shown
        self.timer.timeout.connect(self._tell)
        self.hide()

    def _waits(self) -> bool:
        """Raw data come first: nothing is calculated while anything is recorded on this computer."""
        return self.page.player.busy() or self.page.player.gentle()

    def opened(self, rec) -> None:
        """Another recording is on screen. A copy that is being made goes on, and can be seen here until it is done."""
        self._movie = None
        if any("Focus" in m.info and "LED_percent" in m.info for m in rec.movies):
            from ...engine.miniscope.corrected import fits, path_of
            self._movie = next((m for m in rec.movies if fits(m) and not path_of(m).exists()), None)
        self._records = rec.records
        if self.job is not None and not self.job.running():
            self.job = None
            self.status.clear()
        self.setVisible(self._movie is not None or self.job is not None)
        self._show_button()

    def _show_button(self) -> None:
        running = self.job is not None and self.job.running()
        words = STOP if running else SHOW if self.job is not None and self.job.finished else MAKE
        self.button.setText(words)
        self.button.setToolTip(TIP if words == MAKE else "")
        self.button.setVisible(words != MAKE or self._movie is not None)

    def _pressed(self) -> None:
        job = self.job
        if job is not None and job.running():
            job.stop(0)
        elif job is not None and job.finished:
            self.page.open(str(job.path))
        elif self._movie is not None:
            from ...engine.miniscope.corrected import Copy
            self.job = Copy(self._movie, self._records, self._waits).start()
            self.timer.start()
            self._tell()

    def _tell(self) -> None:
        job = self.job
        if job is None:
            return self.timer.stop()
        name = Path(job.path).name
        if job.running():
            share = f"{100 * job.done // job.movie.n} %"
            if self._waits():
                self.status.set("idle", f"{name}: {share}. Goes on when nothing is recorded any more")
            else:
                self.status.set("active", f"Writing {name}: {share}", busy=True)
        else:
            self.timer.stop()
            if job.finished:
                bad = f" In {job.unclear} of {job.movie.n} images the place was not clear: they lie as the one before." if job.unclear else ""
                self.status.set("warning" if job.unclear > job.movie.n / 10 else "ok", f"{name} is written.{bad}")
                self.page.refresh(look=False)
            elif job.error:
                self.status.set("error", f"{name} was not written: {job.error}")
            else:
                self.status.set("idle", f"{name} was not written: stopped.")
                self.job = None
        self._show_button()

    def shutdown(self) -> None:
        """With the program. Called from another thread: nothing of the window is touched."""
        if self.job is not None:
            self.job.stop()
