"""The window that Data viewer in the start window opens: the page Data viewer of the imaging programs, for any folder. It belongs to no setup and uses no
device (engine/viewer.py)."""

from __future__ import annotations

from types import SimpleNamespace

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE

from ..engine import viewing
from ..engine.viewer import Viewer
from .base_window import BaseWindow
from .detach import Detacher
from .playback_page import PlaybackPage
from .problem_strip import ProblemStrip


class FolderPage(PlaybackPage):
    """The same page. There are no folders of a setup, and the chosen one is kept."""

    NO_FOLDER = "a folder with recordings"

    def __init__(self, viewer: Viewer):
        super().__init__(viewer)
        self.folder, self.below_too = viewer.cfg["folder"], viewer.cfg["subfolders"]
        self._show_folder()

    def _other_folder(self):
        self.engine.choose(self.folder)
        self.engine.cfg["subfolders"] = self.below_too
        super()._other_folder()

    def refresh(self, look: bool = True):
        if self.folder:
            return super().refresh(look)
        self._entries = []
        self._list([], False)

    def _open_newest(self):
        """Nothing is opened by itself: the user looks for a recording here."""

    def _none_in(self, folders) -> str:
        return super()._none_in(folders) if self.folder else "Choose a folder to see the recordings in it, or use Open file."

    @staticmethod
    def _waiting_text(recording, n_files):
        return "A program on this computer is recording. The data viewer waits until it has finished."

    def close_all(self):
        for w in (self.cells_window, self.stack_window, self.hologram_window):
            if w is not None:
                w.close()


class ViewerWindow(QtWidgets.QMainWindow):
    PAGES = ("Playback",)
    open_windows = BaseWindow.open_windows  # errors that nobody expected are told in all of them

    def __init__(self, user: str = "", viewer: Viewer | None = None, host: BaseWindow | None = None):
        """host: the window that this one is a page of (all_pages.py)."""
        super().__init__()
        self.setWindowTitle("pyRIS: data viewer")
        self.resize(1700, 1000)
        self.engine = viewer or Viewer(user)
        self.cfg, gap = self.engine.cfg, SIZE["gap"]
        self.host, self.nav, self.page_list = host, QtWidgets.QWidget(self), SimpleNamespace(locked=())  # there is no list of pages
        self.nav.hide()
        if host is None:
            self.open_windows.add(self)
        else:
            self.setWindowFlags(QtCore.Qt.WindowType.Widget)
        self._last_problem = ""
        self.detach = Detacher(self)
        self.playback = FolderPage(self.engine)
        self.problems = ProblemStrip()
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer = QtWidgets.QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        body = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(body)
        lay.setContentsMargins(*(4 * (gap,) if host is None else (0, gap, 0, 0)))
        lay.setSpacing(gap)
        lay.addWidget(self.problems)
        self.pages = QtWidgets.QStackedWidget()
        self.pages.addWidget(self.playback)
        lay.addWidget(self.pages, 1)
        outer.addWidget(body, 1)
        self.playback.problem.connect(self._problem)
        self.playback.color_chosen.connect(self._color_chosen)
        self.playback.opened.connect((host or self).detach.restore)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(200)
        if host is None:  # otherwise its parts are those of the window around it
            self.detach.place_main()
            QtCore.QTimer.singleShot(0, self.detach, self.detach.restore)
        self.playback.folder_edit.browse.setFocus()
        self.playback.refresh()

    def open_place(self) -> None:
        self.detach.open_main()

    def _tick(self):
        for text, level in self.engine.take_messages():
            if level in ("ERROR", "WARN"):
                self._problem(text)

    # ------------------------------------------------------------------ as the windows of the setups
    def _problem(self, text):
        self._last_problem = str(text)
        self.problems.add(self._last_problem)

    def problem_text(self) -> str:
        return "" if self.problems.isHidden() else self._last_problem

    def state_shown(self) -> tuple[str, str]:
        return "idle", "Data viewer"

    def _color_chosen(self, suffix, color):
        self.cfg["display"].setdefault("channel_colors", {})[suffix] = color
        self.playback.update_colors()

    def contextMenuEvent(self, ev: QtGui.QContextMenuEvent):
        if self.host is None:
            self.detach.context_menu(self, ev)
        else:
            ev.ignore()  # the window around it gets it

    def closeEvent(self, ev):
        self.timer.stop()
        self.playback.timer.stop()
        if self.host is None:
            self.detach.store()
            self.detach.end()
        self.playback.close_all()
        viewing.keep_or_say(self.cfg)
        try:
            self.engine.save()
        except OSError as error:
            self.engine._msg(f"The choices could not be kept for the next time: {error}", "WARN")
        self.engine.shutdown()
        self.open_windows.discard(self)
        super().closeEvent(ev)
