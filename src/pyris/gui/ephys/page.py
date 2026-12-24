"""The page ePhys of an imaging program and of the auxiliary recorder.

It holds the window of each ePhys setup whose board is on this computer (window.py), with its own engine and its own process, and a list that
says where the boards are (engine/ephys/host.py). A board on the other computer has no controls here, only the words where it is controlled.
"""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, StatusDot, set_kind

from ...engine.config import save_overrides
from ...engine.ephys import host
from ...engine.stim.control import PLACES
from ...engine.stim.joined import JoinedStim
from .. import theme
from ..stim_page import StimPage
from .window import EphysWindow


class Boards(QtWidgets.QWidget):
    """Which setups for electrophysiology belong to this one, and on which computer the board of each is."""

    def __init__(self, page):
        super().__init__()
        self.page, self.cfg, self.here = page, page.win.cfg, page.win.HERE
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        g = theme.Panel("Where the boards are")
        g.setFixedWidth(900)
        g.body.addWidget(theme.label("Setups for electrophysiology that record together with this one. Each is controlled by the program on the computer that "
                                     "has its board. Choose here if that is this computer.", wrap=True))
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(2 * SIZE["gap"])
        grid.setVerticalSpacing(SIZE["gap"])
        grid.setColumnStretch(1, 1)
        self.known, self.boxes, self.states = host.setups(), {}, {}
        for row, (name, rig) in enumerate(self.known.items()):
            box = self.boxes[name] = QtWidgets.QComboBox()
            box.setAccessibleName(f"Board of {name}")
            box.addItem("Not used with this setup", None)
            for place, words in PLACES.items():
                box.addItem(words[4].upper() + words[5:] + (" (this one)" if place == self.here else ""), place)
            box.activated.connect(lambda _: self._edited())
            self.states[name] = theme.Status()
            grid.addWidget(QtWidgets.QLabel(name), 2 * row, 0)
            grid.addWidget(theme.label(rig.title), 2 * row, 1)
            grid.addWidget(box, 2 * row, 2)
            grid.addWidget(self.states[name], 2 * row + 1, 0, 1, 3)
        g.body.addLayout(grid)
        self.note = theme.Status()
        self.back_btn = QtWidgets.QPushButton("Back to the signals")
        self.back_btn.clicked.connect(lambda: page.show_guest(0))
        self.back_btn.setVisible(bool(page.names))
        self.cancel_btn, self.apply_btn = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton("Apply")
        self.cancel_btn.clicked.connect(self.load)
        self.apply_btn.clicked.connect(self._apply)
        g.body.addLayout(theme.side_by_side((self.note, 1), (self.back_btn, 0), (self.cancel_btn, 0), (self.apply_btn, 0)))
        lay.addWidget(g, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)
        self.load()

    def load(self) -> None:
        """As it is set."""
        self.set = host.places(self.cfg)
        for name, box in self.boxes.items():
            box.setCurrentIndex(max(0, box.findData(self.set.get(name))))
            place, open_ = self.set.get(name), name in self.page.names
            if name in self.page.refused:
                self.states[name].set("error", self.page.refused[name])
            elif place is None:
                self.states[name].clear()
            elif place != self.here:
                self.states[name].set("idle", f"On {PLACES[place]}: control it there. Playback shows its recordings here too.")
            else:
                self.states[name].set(*(("ok", "On this page") if open_ else ("warning", "On this page when pyRIS is started again")))
            self.states[name].setVisible(bool(self.states[name].text()))
        self.note.clear()
        self._edited()

    def _chosen(self) -> dict:
        return {name: place for name, box in self.boxes.items() if (place := box.currentData()) is not None}

    def _edited(self) -> None:
        for b in (self.cancel_btn, self.apply_btn):
            b.setVisible(self._chosen() != {k: v for k, v in self.set.items() if k in self.boxes})

    def _apply(self) -> None:
        old, new = dict(self.cfg["ephys"]), self._chosen()
        self.cfg["ephys"] = {**{k: None for k in old if k not in new}, **new}  # None: also if the settings of the setup have it
        try:
            save_overrides(self.cfg, {"ephys": dict(self.cfg["ephys"])})
        except OSError as error:
            self.cfg["ephys"] = old
            self.note.set("error", f"It could not be saved: {error}")
            return
        self.load()
        if {k for k, v in new.items() if v == self.here} != set(self.page.names):
            self.page.start_again()


class EphysPage(QtWidgets.QWidget):
    def __init__(self, win):
        """win: the BaseWindow that this is a page of."""
        super().__init__()
        self.win = win
        self.names: list[str] = []  # of the setups that are open here
        self.guests: list[EphysWindow] = []  # their windows
        self.refused: dict[str, str] = {}  # and of those that could not be opened, why
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = QtWidgets.QStackedWidget()
        lay.addWidget(self.stack)
        self.boards = None  # made when it is looked at
        self._open()
        for g in self.guests:
            self.stack.addWidget(g)

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        if not self.names:
            self.show_boards()

    def _open(self) -> None:
        win = self.win
        try:
            chosen = host.here(win.cfg, win.HERE)
        except ValueError as error:
            win._problem(error)
            return
        if not chosen:
            return
        known, around = host.setups(), host.Host(win.engine, win.HERE)
        for name in chosen:
            simulate = bool(win.cfg.get("_simulate"))
            why = quiet = host.why_not(known[name], simulate) if name in known else f"There is no setup {name} for electrophysiology."
            if not why:
                try:
                    engine = host.open_engine(around, known[name], simulate, win.cfg.get("_profile", ""))
                except (ValueError, OSError) as error:
                    why = str(error)
            if why:
                self.refused[name] = why
                win.guest_states.addWidget(StatusDot("warning", f"{name}: not open"))
                if not quiet:
                    win._problem(f"ePhys, {name}: {why}")
                continue
            self.names.append(name)
            guest = EphysWindow(engine, win)
            guest.host_state = StatusDot("idle", "")
            win.guest_states.addWidget(guest.host_state)
            self.guests.append(guest)
            win.guests.append(guest)
        if self.guests and hasattr(win.engine, "other_needs"):  # the space for both is looked for before a recording starts
            before = win.engine.other_needs
            win.engine.other_needs = lambda: [*before(), *self._needs()]
        for g in self.guests:
            g.as_page(self)

    def _needs(self) -> list[tuple]:
        """The program around this page is about to record: what the boards will write meanwhile, and into the folders that are entered now."""
        for g in self.guests:
            g.engine.use_folder()
        return [n for g in self.guests for n in g.engine.needs(self.win.planned_s())]

    def show_guest(self, i: int) -> None:
        self.stack.setCurrentIndex(i)

    def show_boards(self) -> None:
        if self.boards is None:
            self.boards = Boards(self)
            self.stack.addWidget(self.boards)
        self.boards.load()
        self.stack.setCurrentWidget(self.boards)

    def stim_page(self, views: dict | None = None) -> StimPage:
        """The page Stim of the window: with the modules that come from the boards of this page."""
        engine, views, panels = self.win.engine, dict(views or {}), []
        others = [g for g in self.guests if g.engine.stim.keys()]
        if not others:
            return StimPage(engine, views)
        for g in others:
            for key, view in g.stim_views.items():
                views.setdefault(key, view)
            panels.append((g.tip, tuple(g.stim_views)))
        return StimPage(engine, views, panels, JoinedStim(engine.stim, [g.engine.stim for g in others]))

    def start_again(self) -> None:
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, "ePhys", "pyRIS opens its boards when it starts.", parent=self)
        box.setInformativeText("Start it again now?")
        now = box.addButton("Start again", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Later", QtWidgets.QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not now:
            return
        self.win.next_profile = self.win.cfg.get("_profile", "")
        if not self.win.close():
            self.win.next_profile = None


def tabs_of(window, page: EphysPage) -> QtWidgets.QWidget:
    """In place of the list of pages and the top bar that an ePhys window of its own has: its pages as tabs, and what it does in words."""
    w = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(SIZE["gap"])
    if len(page.guests) > 1:
        which = QtWidgets.QComboBox()
        which.setAccessibleName("Setup")
        which.addItems(page.names)
        at = page.guests.index(window)
        which.setCurrentIndex(at)
        which.activated.connect(lambda i: (page.show_guest(i), which.setCurrentIndex(at)))
        lay.addWidget(which)
    tabs = window.tabs = QtWidgets.QTabBar()
    tabs.setDrawBase(False)
    tabs.setExpanding(False)
    for name in window.PAGES:
        tabs.addTab("Signals" if name == "ePhys" else name)
    tabs.currentChanged.connect(lambda i: window.show_page(window.PAGES[i]))
    window.page_list.opened.connect(tabs.setCurrentIndex)
    lay.addWidget(tabs)
    lay.addWidget(window.toolbar, 1)
    for x in (window.state_dot, window.rec_name, window.counter):
        lay.addWidget(x)
    boards = QtWidgets.QPushButton("Boards")
    set_kind(boards, "quiet")
    boards.setToolTip("Which setups for electrophysiology there are, and on which computer the board of each is")
    boards.clicked.connect(page.show_boards)
    lay.addWidget(boards)
    return w
