"""The page Auxiliary recorder of an imaging program, for setups whose board with the auxiliary inputs is on the imaging computer.

It holds the window of the auxiliary recorder (window.py) with its own engine. If the board is on the auxiliary computer the page is empty and locked
(base_window.py): the recorder runs there as a program of its own."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtWidgets

from labstyle import SIZE, StatusDot

from ... import rigs
from ...engine import streams
from ...engine.auxrec import host
from ...engine.config import whole_setup
from ...engine.ephys.host import Host


class AuxRecPage(QtWidgets.QWidget):
    def __init__(self, win):
        """win: the BaseWindow that this is a page of."""
        super().__init__()
        self.win = win
        self.name = ""  # of the setup that is open here
        self.refused = ""  # or why it could not be opened
        self.guest = None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        try:
            self._open()
        except (ValueError, OSError) as error:
            self.refused = str(error)
            win._problem(f"Auxiliary recorder: {error}")
        if self.guest is not None:
            lay.addWidget(self.guest)

    def _open(self) -> None:
        win, simulate = self.win, bool(self.win.cfg.get("_simulate"))
        chosen = streams.places(win.cfg, "auxrec")
        if not chosen:
            return
        known = rigs.rigs()
        name = next((n for n, place in chosen.items() if n in known and streams.is_here(known[n], place, win.HERE, simulate)), "")
        if not name:
            return
        if whole_setup(Path(win.cfg.get("_path") or "")) is not None:
            raise ValueError("a setup with several units cannot have it as a page: each unit would open the same board.")
        if why := host.why_not(known[name], simulate):
            self.refused = why
            return
        from .window import AuxRecWindow
        engine = host.open_engine(Host(win.engine, win.HERE), known[name], simulate, win.cfg.get("_profile", ""))
        self.name, self.guest = name, AuxRecWindow(engine, win)
        self.guest.host_state = StatusDot("idle", "")
        win.guest_states.addWidget(self.guest.host_state)
        win.guests.append(self.guest)
        self.guest.as_page()


def tabs_of(window) -> QtWidgets.QWidget:
    """In place of the list of pages and the top bar that the window of its own has: its pages as tabs, and what it does in words."""
    w = QtWidgets.QWidget()
    lay = QtWidgets.QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(SIZE["gap"])
    tabs = window.tabs = QtWidgets.QTabBar()
    tabs.setDrawBase(False)
    tabs.setExpanding(False)
    for name in window.PAGES:
        tabs.addTab({"Record": "Signals", "Stim": "Stimulation"}.get(name, name))
    tabs.currentChanged.connect(lambda i: window.show_page(window.PAGES[i]))
    window.page_list.opened.connect(tabs.setCurrentIndex)
    lay.addWidget(tabs)
    lay.addWidget(window.toolbar, 1)
    for x in (window.state_dot, window.rec_name, window.counter):
        lay.addWidget(x)
    return w
