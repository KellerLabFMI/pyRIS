"""The pages that a program does not have itself. Every machine shows all modules of a setup in the same order (page_list.py): those of another machine are
empty and locked, and the Data viewer, Recordings, Channels, Devices and Settings are there on each of them (engine/machines.py). Optics and Quests need no device,
so every machine can have them too (engine/page_switch.py).

BaseWindow adds them after the pages of the window. A window that has such a page of its own, made for its devices, keeps it."""

from __future__ import annotations

from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, set_kind

from .. import rigs
from ..drivers import NONE, catalogue, is_simulated, title
from ..engine import machines, profiles, users
from ..engine.config import has_opto, load_config, rig_name, setup_id, whole_setup
from ..engine.line_edits import addable
from . import tables, theme
from .borders import SIDE, UP, Borders
from .devices_page import TestPanel, _Card
from .firstuse_window import TryButton
from .in_out import InOut
from .later import Later
from .log_panel import LogPanel
from .page_list import MODULES, module_of
from .pages import Views
from .recording_list import RecordingsPanel
from .system import System

ICONS = {"Acquire": "camera", "Ephys": "ephys", "Stim": "lightning", "VR": "virtual-reality", "Behaviour": "mouse", "Training": "drop", "Record": "channels",
         "Playback": "film-strip", "Recordings": "clipboard", "Channels": "bnc", "Devices": "plug", "Settings": "gear",
         "Optics": "prism", "Quests": "quests"}


def missing(own, cfg: dict, here: str = "") -> tuple:
    """Of the pages that every window has, those that this one does not make itself. here: BaseWindow.HERE. The auxiliary recorder shows its last recordings on
    the page AuxRec, and the backup is beside the data viewer: no page Recordings."""
    have = {module_of(p) for p in own} | ({"Recordings"} if here == "aux" else set())
    more = ("Optics", "Quests") if _microscope(cfg) else ("Quests",)
    return tuple(p for p in (*MODULES, *more) if p in ICONS and p not in have)


def _own_setup(cfg: dict) -> str:
    """The setup of this machine, also for a part of it."""
    path = Path(cfg.get("_path") or "")
    return setup_id(whole_setup(path) or path) if rig_name(cfg) else ""


def machine_of(cfg: dict):
    """This machine of its setup (engine/machines.py), None if it belongs to no room."""
    found = machines.find(rigs.setups(), _own_setup(cfg))
    return found and found[1]


def _microscope(cfg: dict):
    """The rig of the machine of this setup that has the imaging. None: there is none, or its file is not here."""
    found = machines.find(rigs.setups(), _own_setup(cfg))
    holder = found[0].holder("imaging") if found else None
    return rigs.rigs().get(holder.opens) if holder else None


def reasons(window) -> dict:
    """page -> why it is locked: on which machine of the setup it is."""
    return machines.lock_reasons(rigs.setups(), _own_setup(window.cfg), rigs.computers_of)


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
        return DataViewer(window) if window.HERE == "aux" else Later(lambda: _viewer(window))
    if page == "Devices":
        return Later(lambda: Devices(window))
    if page == "Optics":
        return Later(lambda: _optics(window), by_time=False)  # it computes the whole assessment
    if page == "Quests":
        from .quests.place import QuestsPlace
        return QuestsPlace(window)
    return {"Recordings": Recordings, "Channels": Channels}[page](window)


class _Planned:
    """For the page Optics on another machine than that of the microscope: its settings as in its rig file, and no devices."""

    opto_on_aux = False

    def __init__(self, cfg: dict):
        self.cfg, self.has_opto = cfg, has_opto(cfg)

    def shutters(self) -> dict:
        return {}


def _optics(window) -> QtWidgets.QWidget:
    """Filters, dyes and light path of the setup, from its files on this computer. What is lit now is known on the machine with the microscope only."""
    rig = _microscope(window.cfg)
    if rig.engine == "twophoton":
        from .twophoton.optics_page import OpticsPage as Page
    else:
        from .optics_tab import OpticsTab as Page
    page = Page(_Planned(load_config(rig.path)))
    page.live_box.setChecked(False)
    page.live_box.hide()
    return page


def _viewer(window) -> QtWidgets.QWidget:
    """As in the start window: any folder, at first the one where this program saves."""
    from ..engine import viewer, viewing
    from .viewer_window import ViewerWindow
    kept = viewing.KEPT / (rig_name(window.cfg) or "no setup")  # the folder of the start window is another one
    own = viewer.Viewer(profiles.split(window.cfg.get("_profile") or "")[0], kept)
    own.cfg["_users"] = str(window.cfg.get("_users") or users.folder(window.cfg.get("_path")))  # the other choices are those of the user on every setup
    view = ViewerWindow(viewer=own, host=window)
    if not view.cfg["folder"] and str(window.cfg.get("save_folder") or "").strip():
        view.playback.choose_folder(str(window.cfg["save_folder"]))
    view.playback.ephys.linked = window.linked
    window.closed.connect(view.close)
    return view


class _WhenSeen(Later):
    """A view of a page is called visible as soon as it has its place. Built only when it is on the screen."""

    def setVisible(self, on: bool) -> None:
        QtWidgets.QWidget.setVisible(self, on)

    def showEvent(self, ev) -> None:
        if not self.made:
            self.page.show()
        super().showEvent(ev)


class DataViewer(System):
    """The page Data viewer of the auxiliary computer: the viewer, which is built when it is opened, and the backup. The switch above the pages changes between them."""

    NAMES = (("Viewer", "Look at a finished recording"), ("Backup", "Copy the recordings to the backup folders, and check the copies"))

    def __init__(self, window):
        self.later = _WhenSeen(lambda: _viewer(window))
        self.built = self.later.built
        self.rows = Borders(UP, "backup")  # the window puts the backup here
        super().__init__(self.later, self.rows, self.NAMES)

    @property
    def page(self) -> QtWidgets.QWidget:
        return self.later.page

    def make(self) -> None:
        """Also called by the Detacher (detach.py)."""
        self.later.make()

    def refresh(self) -> None:
        self.later.refresh()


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
        self.rows = Borders(UP, "backup")  # the window puts the backup below
        self.rows.add(panel, share=1)
        lay.addWidget(self.rows)

    def refresh(self) -> None:
        done = getattr(self.engine, "recordings", ())
        if len(done) != self._n:
            self._n = len(done)
            self.table.set_recordings([{**r, "duration_s": r["seconds"]} for r in reversed(done)])


class Channels(QtWidgets.QWidget):
    """All inputs and outputs of this program, and beside them what the window has to try them. The inputs of an auxiliary recorder in this program are
    named and described here."""

    def __init__(self, window):
        super().__init__()
        self._lay = QtWidgets.QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self.tests = window.devices.tests if hasattr(getattr(window, "devices", None), "tests") else None
        self.recorder = getattr(getattr(window, "auxrec", None), "guest", None)
        self.recorded = getattr(self.recorder, "channels", None)
        engines = (window.engine,) if self.recorded is None else (window.engine, self.recorder.engine)
        panels = [p for p in (self.tests or self._panel(window.engine), self._panel(self.recorder.engine, "Test stimulation and valves") if self.recorded is not None else None) if p]
        self.tests = panels[0] if panels else None
        self.parts = InOut(engines, self.recorded, self._stacked(panels), panels=tuple(panels), recorder=self.recorded)
        self.tabs = self.parts.tabs
        self._lay.addWidget(self.parts)

    @staticmethod
    def _panel(engine, title: str = "Test outputs"):
        """None if this program has no output that can be tried."""
        if not callable(getattr(engine, "set_output", None)):
            return None
        panel = TestPanel(engine, title, by_itself=True)
        return panel if panel.rows or addable(engine) else None

    @staticmethod
    def _stacked(panels: list):
        if len(panels) < 2:
            return panels[0] if panels else None
        out = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(out)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        for p in panels:
            lay.addWidget(p, 1)
        return out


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
        self.try_btn = TryButton(self.engine)
        panel.body.addWidget(self.try_btn, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        self.log = getattr(window, "log", None) or LogPanel(self.engine)
        self.choices, self.entries = {}, {}
        if getattr(window, "stim_page", None) is not None and window.HERE == "aux" and window.host is None:
            columns.add(self._add_choices(window, panel), share=1)
        else:
            columns.add(self.log, share=1)
        panel.body.addStretch(1)
        columns.add(panel, 440, at=0)
        self.refresh()

    def _add_choices(self, window, panel) -> QtWidgets.QWidget:
        """The auxiliary computer: which stimulation and which cameras the setup has, each beside the list like the log."""
        from .setup_devices import CameraChoice, StimChoice
        from .stim_system import Entry
        self.choices = {"stimulation": StimChoice(window.stim_page.stim, lambda: window.cfg["channels"]), "cameras": CameraChoice(window, window.behaviour)}
        self.choices["stimulation"].changed.connect(window.show_what_there_is)
        self.stack = Views()
        for key, words, w in (("stimulation", "Stimulation", self.choices["stimulation"]), ("cameras", "Behaviour cameras", self.choices["cameras"]), ("log", "Log", self.log)):
            self.stack.addWidget(w)
            self.entries[key] = e = Entry(key, words)
            e.button.setToolTip("Shows it at the right")
            e.chosen.connect(self.open_entry)
            panel.body.addWidget(e)
        self.entries["log"].state.hide()
        self.open_entry("stimulation")
        return self.stack

    def open_entry(self, key: str) -> None:
        self.stack.setCurrentIndex(list(self.entries).index(key))
        for k, e in self.entries.items():
            set_kind(e.button, "primary" if k == key else "")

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
        for key, choice in self.choices.items():
            choice.refresh()
            self.entries[key].state.set(*choice.state())
            self.entries[key].short.setText(choice.words())
        self.log.refresh()


def _name(kind: str, chosen: str) -> str:
    from ..drivers import devices, drivers
    known = devices(kind)
    return known[chosen].words if chosen in known else f"{title(kind, chosen)} (untested)" if chosen in drivers(kind) else chosen
