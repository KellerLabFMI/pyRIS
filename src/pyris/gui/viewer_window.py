"""The window that Data viewer in the start window opens: the page Data viewer of the imaging programs, for any folder. It belongs to no setup and uses no
device (engine/viewer.py)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, ProblemStrip, icon

from ..engine.viewer import MOST, Viewer
from . import theme
from .base_window import BaseWindow
from .detach import Detacher
from .playback_page import PlaybackPage


class FolderPage(PlaybackPage):
    """The recordings of the chosen folder in place of those of the setup."""

    COLUMNS, WHICH = (*PlaybackPage.COLUMNS, "folder"), "In the chosen folder, newest first"
    LOOKING = "Looking through the folder"

    def __init__(self, viewer: Viewer):
        super().__init__(viewer)
        self._elsewhere = viewer.listing

    def look(self):
        """The window is seen, for the first time or again. The folder is looked through only when it is chosen, and with Refresh list."""
        self.newest_cells.look()

    def refresh(self, look: bool = True):
        folder = self.engine.cfg["folder"]
        if look and folder:
            self.engine.listing.look(folder, self.engine.cfg["subfolders"])
        self._entries = self._far
        self._list([folder], False)

    def other_folder(self):
        """It was chosen just now. The recording on screen stays."""
        self._far = []
        self.refresh()

    def _open_newest(self):
        """Nothing is opened by itself: the user looks for a recording here."""

    def _none_in(self, folders) -> str:
        """In place of the images, as long as no recording is open."""
        cfg, listing = self.engine.cfg, self.engine.listing
        if not cfg["folder"]:
            return "Choose a folder to see the recordings in it, or use Open file."
        if listing.looking():
            return f"Looking for recordings in {cfg['folder']}"
        if listing.recordings:
            return "Choose a recording in the list."
        return f"No recordings in {cfg['folder']}{' or its subfolders' if cfg['subfolders'] else '. Its subfolders were left out'}."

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
        self._told, self._last_problem = None, ""
        self.detach = Detacher(self)
        self.playback = FolderPage(self.engine)
        self.problems = ProblemStrip()
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer = QtWidgets.QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_bar())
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
        self.choose_btn.setFocus()
        self.playback.refresh()

    def _build_bar(self):
        bar = QtWidgets.QFrame()
        bar.setProperty("kind", "bar")
        row = QtWidgets.QHBoxLayout(bar)
        row.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        row.setSpacing(SIZE["gap"])
        row.addWidget(theme.label("Folder"))
        self.folder = theme.PathEdit(self.cfg["folder"])
        self.folder.setAccessibleName("Folder")
        self.folder.setPlaceholderText("a folder with recordings")
        self.folder.editingFinished.connect(lambda: self.choose(self.folder.text()))
        row.addWidget(self.folder, 1)
        self.choose_btn = QtWidgets.QPushButton("Choose folder")
        self.choose_btn.setIcon(icon("folder-open"))
        self.choose_btn.clicked.connect(self._ask)
        row.addWidget(self.choose_btn)
        self.below = QtWidgets.QCheckBox("With subfolders")
        self.below.setToolTip("Also the recordings in all folders below this one")
        self.below.setChecked(self.cfg["subfolders"])
        self.below.toggled.connect(self._below)
        row.addWidget(self.below)
        self.found = theme.Status(short=True)
        self.found.setMinimumWidth(300)
        row.addWidget(self.found)
        return bar

    def open_place(self) -> None:
        self.detach.open_main()

    # ------------------------------------------------------------------ the folder
    def _ask(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder with recordings", self.cfg["folder"])
        if folder:
            self.choose(folder)

    def choose(self, folder: str):
        folder = str(Path(folder.strip().strip('"'))) if folder.strip() else ""  # as Windows copies a path: in quotes
        self.folder.setText(folder)
        if folder != self.cfg["folder"]:
            self.engine.choose(folder)
            self._again()

    def _below(self, on):
        self.cfg["subfolders"] = on
        self._again()

    def _again(self):
        self.engine.listing.stop()
        self.playback.other_folder()
        self._tick()

    def _tick(self):
        for text, level in self.engine.take_messages():
            if level in ("ERROR", "WARN"):
                self._problem(text)
        listing, page = self.engine.listing, self.playback
        waits, looking = self.engine.player.busy(), listing.looking()
        if not self.cfg["folder"]:
            now = "", ""
        elif waits:
            now = "idle", "Waits: a program on this computer is recording"
        elif looking:
            now = "busy", f"{listing.recordings:,} recordings in {listing.folders:,} folders so far"
        elif listing.problem:
            now = "error", listing.problem
        else:
            n = listing.recordings
            words = f"{n:,} recording{'' if n == 1 else 's'}"
            now = "ok" if n else "idle", f"The newest {MOST:,} of {words}" if n > MOST else words
        if now != self._told:
            self._told = now
            self.found.set(*now)
            if page._rec is None and not self.engine.player.opening:
                page._say("idle", page._none_in(()))
                if not waits:
                    page.trace_status.set("idle", "Draw an ROI on the image to plot its activity.")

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
        try:
            self.engine.save()
        except OSError as error:
            self.engine._msg(f"The choices could not be kept for the next time: {error}", "WARN")
        self.engine.shutdown()
        self.open_windows.discard(self)
        super().closeEvent(ev)
