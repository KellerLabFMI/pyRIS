"""The pages that a program does not have itself. Every machine shows all modules of a setup in the same order (page_list.py): those of another machine are
empty and locked, and the Data viewer, Recordings, Channels, Devices and Settings are there on each of them (engine/machines.py).

BaseWindow adds them after the pages of the window. A window that has such a page of its own, made for its devices, keeps it."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon

from .. import rigs
from ..drivers import NONE, catalogue, is_simulated, title
from ..engine import machines, profiles
from ..engine.config import rig_name, setup_id, whole_setup
from . import tables, theme
from .borders import SIDE, Borders
from .devices_page import _Card
from .later import Later
from .log_panel import LogPanel
from .page_list import MODULES, module_of
from .recording_list import RecordingsPanel

ICONS = {"Acquire": "camera", "ePhys": "ephys", "Stim": "lightning", "VR": "virtual-reality", "Behaviour": "mouse", "Training": "drop", "Record": "time-series",
         "Playback": "play", "Recordings": "clipboard", "Channels": "channels", "Devices": "plug", "Settings": "gear"}


def missing(own) -> tuple:
    """Of the pages that every window has, those that this one does not make itself."""
    have = {module_of(p) for p in own}
    return tuple(p for p in MODULES if p in ICONS and p not in have)


def reasons(window) -> dict:
    """page -> why it is locked: on which machine of the setup it is."""
    path = Path(window.cfg.get("_path") or "")
    own = setup_id(whole_setup(path) or path) if rig_name(window.cfg) else ""
    known = rigs.rigs()
    return machines.lock_reasons(rigs.setups(), own, lambda opens: known[opens].computers if opens in known else ())


def make(window, page: str) -> QtWidgets.QWidget:
    """One of missing(). What belongs to a module of another machine is only a place, and is locked."""
    aux = getattr(getattr(window, "auxrec", None), "guest", None)  # the auxiliary recorder runs in this program
    if page == "Training" and hasattr(aux, "training"):
        window.elsewhere[page] = ""
        return aux.training
    if page in {p for p, _ in machines.DEVICES.values()}:
        window.elsewhere[page] = window.elsewhere.get(page) or reasons(window).get(page) or "No device for it is entered on this machine."
        return QtWidgets.QWidget()
    if page == "Playback":
        return Later(lambda: _viewer(window))
    if page == "Devices":
        return Later(lambda: Devices(window))
    return {"Recordings": Recordings, "Channels": Channels}[page](window)


def _viewer(window) -> QtWidgets.QWidget:
    """As in the start window: any folder, at first the one where this program saves."""
    from ..engine import viewer
    from .viewer_window import ViewerWindow
    kept = viewer.KEPT / (rig_name(window.cfg) or "no setup")  # the folder of the start window is another one
    view = ViewerWindow(viewer=viewer.Viewer(profiles.split(window.cfg.get("_profile") or "")[0], kept), host=window)
    if not view.cfg["folder"] and str(window.cfg.get("save_folder") or "").strip():
        view.choose(str(window.cfg["save_folder"]))
    view.playback.ephys.linked = window.linked
    window.closed.connect(view.close)
    return view


class Recordings(QtWidgets.QWidget):
    def __init__(self, window):
        super().__init__()
        self.engine, self._n = window.engine, 0
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        saves = hasattr(self.engine, "recordings")
        panel = RecordingsPanel(("name", "started", "duration", "status"), "Made since the program started, newest first" if saves else
                                "This program saves no recordings: the auxiliary recorder records its signals.", kind="Recordings of this program")
        self.table = panel.table
        lay.addWidget(panel)

    def refresh(self) -> None:
        done = getattr(self.engine, "recordings", ())
        if len(done) != self._n:
            self._n = len(done)
            self.table.set_recordings([{**r, "duration_s": r["seconds"]} for r in reversed(done)])


class Channels(QtWidgets.QWidget):
    """The lines and ports of the devices of this program, as they are in its settings; beside them what the window has to try them."""

    def __init__(self, window):
        super().__init__()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tests = window.devices.tests if hasattr(getattr(window, "devices", None), "tests") else None
        columns = Borders(SIDE, "columns")
        panel = theme.Panel("Lines and ports")
        panel.body.addWidget(theme.label("As this program uses them. They are changed in Settings, or in the start window with Change setup.", wrap=True))
        self.table = QtWidgets.QTableWidget()
        self.table.setAccessibleName("Lines and ports")
        tables.set_up(self.table, ("Device", "Signal", "Line or port"), read_only=True)
        self._cfg = window.cfg  # until the table is filled
        self.table.horizontalHeader().setStretchLastSection(True)
        panel.body.addWidget(self.table, 1)
        columns.add(panel, share=1)
        if self.tests is not None:
            columns.add(self.tests, 500)
        aux = getattr(getattr(window, "auxrec", None), "guest", None)
        if not hasattr(aux, "channels"):
            lay.addWidget(columns)
            return
        self.tabs, stack = QtWidgets.QTabBar(), QtWidgets.QStackedWidget()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        for words, w in (("Imaging", columns), ("Auxiliary recorder", aux.channels)):
            self.tabs.addTab(words)
            stack.addWidget(w)
        self.tabs.currentChanged.connect(stack.setCurrentIndex)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(self.tabs)
        lay.addWidget(stack, 1)

    def showEvent(self, ev) -> None:
        """What a device has for lines is in its driver, which is not loaded only to open the window."""
        super().showEvent(ev)
        if self._cfg is not None:
            cfg, self._cfg = self._cfg, None
            self._fill(cfg)

    def _fill(self, cfg: dict) -> None:
        places = catalogue.places(cfg)
        self.table.setRowCount(len(places))
        for r, p in enumerate(places):
            value = p.value(cfg)
            for c, text in enumerate((catalogue.kind_name(p.kind), p.label, "not entered" if value is None else str(value))):
                self.table.setItem(r, c, QtWidgets.QTableWidgetItem(text))
        self.table.resizeColumnsToContents()


class Devices(QtWidgets.QWidget):
    """What this program uses, whether it answers, and the log."""

    def __init__(self, window):
        super().__init__()
        self.engine, cfg = window.engine, window.cfg
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        lay.addWidget(columns)
        panel = theme.Panel("Devices")
        self.state = theme.Status("idle", "")
        panel.body.addWidget(self.state)
        for kind in catalogue.present(cfg):
            chosen = cfg["hardware"][kind]
            if chosen != NONE:
                card = _Card(catalogue.kind_name(kind), "")
                card.set("idle" if is_simulated(cfg, kind) else "ok", "Simulated" if is_simulated(cfg, kind) else "Chosen", _name(kind, chosen))
                panel.body.addWidget(card)
        connect = getattr(self.engine, "connect_devices", None) or getattr(self.engine, "connect", None)
        if connect is not None:
            self.connect_btn = QtWidgets.QPushButton("Connect all")
            self.connect_btn.setIcon(icon("plug"))
            self.connect_btn.setToolTip("Try again to connect what is not connected. Changed settings need a restart.")
            self.connect_btn.clicked.connect(lambda: self._connect(window, connect))
            panel.body.addWidget(self.connect_btn, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        panel.body.addStretch(1)
        columns.add(panel, 440)
        self.log = getattr(window, "log", None) or LogPanel(self.engine)
        columns.add(self.log, share=1)
        self.refresh()

    @staticmethod
    def _connect(window, connect) -> None:
        try:
            connect()
        except RuntimeError as error:
            window._problem(error)

    def refresh(self) -> None:
        wrong = str(getattr(self.engine, "not_found", "") or "")
        if self.engine.state == "starting":
            now = "busy", "Connecting"
        elif wrong:
            now = "error", wrong
        else:
            now = "ok", "All devices answer"
        self.state.set(*now)
        self.log.refresh()


def _name(kind: str, chosen: str) -> str:
    from ..drivers import devices, drivers
    known = devices(kind)
    return known[chosen].name if chosen in known else title(kind, chosen) if chosen in drivers(kind) else chosen
