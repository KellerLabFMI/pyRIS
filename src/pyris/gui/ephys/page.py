"""The page ephys of an imaging program and of the auxiliary recorder.

It holds the window of each ephys setup whose board is on this computer (window.py), with its own engine and its own process, so several boards can
record at the same time. The user picks one by what it records: EEG, patch clamp, LFP, tetrodes (Kinds). A list says where the boards are
(engine/ephys/host.py). A board on the other computer has no controls here, only the words where it is controlled.
"""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, StatusDot, set_kind

from ...engine.config import load_config, save_overrides
from ...engine.ephys import host
from ...engine.stim.joined import JoinedStim
from ...engine.stim.places import AUX, IMAGING, Places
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
        there = Places(self.cfg, self.here)
        kinds = page.kinds(self.known)
        for row, (name, rig) in enumerate(self.known.items()):
            box = self.boxes[name] = QtWidgets.QComboBox()
            box.setAccessibleName(f"Board of {name}")
            box.setToolTip("The computer to which this board is plugged in. pyRIS shows and records it there")
            box.addItem("Not used with this setup", None)
            for place in (IMAGING, AUX):
                box.addItem(there.computer(place) + (" (this one)" if place == self.here else ""), place)
            box.activated.connect(lambda _: self._edited())
            self.states[name] = theme.Status()
            grid.addWidget(QtWidgets.QLabel(kinds[name]), 2 * row, 0)
            grid.addWidget(theme.label(f"{rig.title}, {name}"), 2 * row, 1)
            grid.addWidget(box, 2 * row, 2)
            grid.addWidget(self.states[name], 2 * row + 1, 0, 1, 3)
        g.body.addLayout(grid)
        self.note = theme.Status()
        self.back_btn = QtWidgets.QPushButton("Back to the signals")
        self.back_btn.setToolTip("Shows the live signals again")
        self.back_btn.clicked.connect(lambda: page.show_guest(0))
        self.back_btn.setVisible(bool(page.names))
        self.cancel_btn, self.apply_btn = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton("Apply")
        self.cancel_btn.setToolTip(theme.CANCEL)
        self.apply_btn.setToolTip(theme.APPLY)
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
            self.states[name].set(*self.page.state_of(name, self.set.get(name)))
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


class Kinds(QtWidgets.QWidget):
    """A button for each board that belongs to this setup, with what it records. The one whose window is shown stands out. A board without a window
    here, because it is on the other computer or could not be opened, is locked and says why."""

    def __init__(self, page, window):
        super().__init__()
        self.page, self.window_ = page, window
        self.lay = QtWidgets.QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(0)
        self.buttons: dict[str, QtWidgets.QPushButton] = {}
        for name, place in page.places.items():
            b = self.buttons[name] = QtWidgets.QPushButton()
            here = name in page.names
            set_kind(b, "" if here and page.guests[page.names.index(name)] is window else "quiet")
            if here:
                b.clicked.connect(lambda _, i=page.names.index(name): page.show_guest(i))
            else:
                b.setIcon(theme.own_icon("lock"))
                b.setEnabled(False)
            self.lay.addWidget(b)
        self.show_names()

    def show_names(self) -> None:
        for name, b in self.buttons.items():
            words = self.page.called[name]
            b.setText(words)
            b.setToolTip(f"{words}, from the board of {name}. All boards of this page listen and record at the same time, whichever is shown"
                         if b.isEnabled() else f"{words}, from the board of {name}. {self.page.state_of(name, self.page.places[name])[1]}")


class EphysPage(QtWidgets.QWidget):
    def __init__(self, win):
        """win: the BaseWindow that this is a page of."""
        super().__init__()
        self.win = win
        self.names: list[str] = []  # of the setups that are open here
        self.guests: list[EphysWindow] = []  # their windows
        self.refused: dict[str, str] = {}  # and of those that could not be opened, why
        self.places: dict[str, str] = {}  # all that belong to this setup, open here or not: on which computer
        self.called: dict[str, str] = {}  # and what each of them records
        self.rows: list[Kinds] = []  # one in each window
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
        win, known = self.win, host.setups()
        try:
            chosen = host.here(win.cfg, win.HERE)
            self.places = {name: place for name, place in host.places(win.cfg).items() if name in known}
        except ValueError as error:
            win._problem(error)
            return
        self.called = self.kinds(self.places)
        if not chosen:
            return
        around = host.Host(win.engine, win.HERE)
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
                    win._problem(f"Ephys, {name}: {why}")
                continue
            self.names.append(name)
            guest = EphysWindow(engine, win)
            guest.host_state = theme.StateDot("idle", "")
            win.guest_states.addWidget(guest.host_state)
            self.guests.append(guest)
            win.guests.append(guest)
        if self.guests and hasattr(win.engine, "other_needs"):  # the space for both is looked for before a recording starts
            before = win.engine.other_needs
            win.engine.other_needs = lambda: [*before(), *self.needs_of()]
        self.called = self.kinds(self.places)  # as the user has set it in the windows
        for g in self.guests:
            g.as_page(self)

    def kinds(self, names) -> dict[str, str]:
        """What each of these ephys setups records. With its name if another one records the same."""
        known, open_ = host.setups(), dict(zip(self.names, self.guests))
        out = {n: host.called(open_[n].cfg if n in open_ else load_config(known[n].path)) for n in names}
        return {n: f"{words} ({n})" if list(out.values()).count(words) > 1 else words for n, words in out.items()}

    def state_of(self, name: str, place: str | None) -> tuple[str, str]:
        """Of the board of this ephys setup, if it is at this place: kind and words of a status, no words if it does not belong to this setup."""
        if name in self.refused:
            return "error", self.refused[name]
        if place is None:
            return "idle", ""
        if place != self.win.HERE:
            return "idle", f"On {Places(self.win.cfg, self.win.HERE).said(place)}: control it there. The data viewer shows its recordings here too."
        return ("ok", "On this page") if name in self.names else ("warning", "On this page when pyRIS is started again")

    def kind_changed(self) -> None:
        """A board records something else from now on."""
        self.called = self.kinds(self.places)
        for row in self.rows:
            row.show_names()
        if self.win.starter is not None:
            self.win.starter.show_names()

    def needs_of(self, win=None) -> list[tuple]:
        """The program around this page is about to record: what the boards will write meanwhile, and into the folders that are entered now.
        win: another imaging of the setup that the boards may follow (mixed_window.py)."""
        win = win or self.win
        along = [g for g in self.guests if g.engine.host.begins(win.engine)]
        for g in along:
            g.engine.use_folder()
        return [n for g in along for n in g.engine.needs(win.planned_s())]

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
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, "Ephys", "pyRIS opens its boards when it starts.", parent=self)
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
    """In place of the list of pages and the top bar that an ephys window of its own has: its pages as tabs, and what it does in words."""
    w = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(SIZE["gap"])
    page.rows.append(Kinds(page, window))
    lay.addWidget(page.rows[-1])
    tabs = window.tabs = QtWidgets.QTabBar()
    tabs.setDrawBase(False)
    tabs.setExpanding(False)
    for name in window.PAGES:
        tabs.addTab("Signals" if name == "Ephys" else name)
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
