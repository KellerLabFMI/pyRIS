"""The line in the data viewer for a second movie that is made of the recorded one (engine/copying.py): a button, and how far it is."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from . import theme

STOP, SHOW = "Stop", "Show it"


class CopyLine(QtWidgets.QWidget):
    MAKE = TIP = ""
    LINE = True  # also while there is only the button. False: that is somewhere else

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.job = None
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        self.status = theme.Status()
        row.addWidget(self.status, 1)
        self.button = QtWidgets.QPushButton(self.MAKE)
        self.button.setToolTip(self.TIP)
        self.button.clicked.connect(self._pressed)
        row.addWidget(self.button)
        self.timer = QtCore.QTimer(self, interval=250)  # also while another page is shown
        self.timer.timeout.connect(self._tell)
        self.hide()

    def _look_at(self, rec) -> None:
        """Another recording."""
        raise NotImplementedError

    def offered(self) -> bool:
        """A copy of this recording can be made."""
        raise NotImplementedError

    def _make(self):
        """The Copying, not started."""
        raise NotImplementedError

    def _written(self, job, name: str) -> tuple[str, str]:
        return "ok", f"{name} is written."

    def _waits(self) -> bool:
        """Raw data come first: nothing is calculated while anything is recorded on this computer."""
        return self.page.player.busy() or self.page.player.gentle()

    def opened(self, rec) -> None:
        """Another recording is on screen. A copy that is being made goes on, and can be seen here until it is done."""
        self._look_at(rec)
        if self.job is not None and not self.job.running():
            self.job = None
            self.status.clear()
        self._show_button()

    def _show_button(self) -> None:
        running = self.job is not None and self.job.running()
        words = STOP if running else SHOW if self.job is not None and self.job.finished else self.MAKE
        self.button.setText(words)
        self.button.setToolTip({self.MAKE: self.TIP, STOP: "Ends the calculation. The recording itself stays as it is"}.get(words, "Opens the copy that was made"))
        self.button.setVisible(words != self.MAKE or self.offered())
        self.setVisible(self.job is not None or self.LINE and self.offered())

    def _pressed(self) -> None:
        job = self.job
        if job is not None and job.running():
            job.stop(0)
        elif job is not None and job.finished:
            self.page.open(str(job.path))
        elif self.offered():
            self.job = self._make().start()
            self.timer.start()
            self._tell()

    def _tell(self) -> None:
        job = self.job
        if job is None:
            return self.timer.stop()
        name = Path(job.path).name
        if job.running():
            share = f"{100 * job.done // job.total} %"
            if self._waits():
                self.status.set("idle", f"{name}: {share}. Goes on when nothing is recorded any more")
            else:
                self.status.set("active", f"Writing {name}: {share}", busy=True)
        else:
            self.timer.stop()
            if job.finished:
                self.status.set(*self._written(job, name))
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
