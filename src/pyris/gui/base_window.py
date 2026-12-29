"""What the windows of all engines have in common: top bar with the state in words, problem strip, main buttons, the list
of pages, status footer, user profiles and closing. A window of one kind of setup adds its pages and what they do.
"""

from __future__ import annotations

import copy
import gc
import math
import sys
import threading
import time
import traceback
import weakref
from pathlib import Path

from PySide6 import QtCore, QtWidgets

from ..drivers import fixed_settings
from ..engine import accounts, checksums, data_paths, helpers, journal, page_switch, profiles, report, rights, shared, users, viewing
from ..engine.config import rig_name
from ..engine.files import SOURCES, raw_folder, recording_folders, records_folder, stack_id_of
from ..engine.ledswitch import LedSwitchHost, switches
from ..engine.linked import Linked
from ..engine.pace import Pace
from ..engine.shutdown import Checklist
from ..engine.streams import STREAMS, device_words, lock_reasons, this_computer
from ..engine.stim.control import PLACES
from ..engine.triggers import link
from ..engine.triggers.live import hub
from ..engine.triggers.sources import place_of
from . import all_pages
from .detach import Detacher
from .devices_page import StopDialog
from .live_view import LiveView
from .page_list import PageList
from .pages import Room
from .pin_dialog import ask_pin, ask_whose, make_pin
from .problem_strip import ProblemStrip
from .report_window import RequestButton
from .profile_dialog import NewUser, ProfileDialog, ask_name
from .resources_bar import ResourcesBar
from .session_page import details_on
from .shutdown_panel import shut_down
from labstyle import SIZE, icon, set_kind

from . import backup_panel, theme


class _Unseen(QtCore.QObject):
    """Errors while no window with a problem strip is open, as at the choice of user and setup, or in Train models. They can come from any thread."""

    came = QtCore.Signal(str)

    def __init__(self):
        super().__init__(QtWidgets.QApplication.instance())
        self._busy = False
        self.came.connect(self._show, QtCore.Qt.ConnectionType.QueuedConnection)

    def _show(self, text: str) -> None:
        at = QtWidgets.QApplication.activeModalWidget() or QtWidgets.QApplication.activeWindow()
        if self._busy or at is None or BaseWindow.open_windows:  # None: the program is just opening or closing
            return
        from .report_window import offer
        self._busy = True
        try:
            offer("An error that pyRIS did not expect.", text.removesuffix(" Please report it."), at, messages=[text])
        finally:
            self._busy = False


def tell_unexpected_errors() -> None:
    """An error that no code expected goes to the problem strip of every window as well: a program that was not started from
    a console shows it nowhere else. From there it can be reported."""
    before, last, unseen = sys.excepthook, {}, _Unseen()

    def tell(kind, error, trace):
        try:
            before(kind, error, trace)
        except Exception:
            pass  # without a console there is nothing to print to
        if not issubclass(kind, Exception):
            return
        where = traceback.extract_tb(trace)[-1:] if trace else []
        text = f"Unexpected error in the program: {kind.__name__}: {error}" + "".join(
            f" ({Path(at.filename).name}, line {at.lineno})" for at in where) + ". Please report it."
        if time.monotonic() - last.get(text, -60.0) < 60:  # from a timer it can come many times a second
            return
        last[text] = time.monotonic()
        words = "".join(traceback.format_exception(kind, error, trace))
        report.remember(text, words)
        journal.write("TRACE", words)
        for w in list(BaseWindow.open_windows):
            w.engine._msg(text, "ERROR")
        if not BaseWindow.open_windows:
            unseen.came.emit(text)
    sys.excepthook = tell
    threading.excepthook = lambda a: tell(a.exc_type, a.exc_value, a.exc_traceback)


def free_memory_between_events():
    """Python looks for unused objects in circles at any moment, also while Qt makes a graphics item. With PySide6 the program then
    crashes now and then: Qt calls back into a deleted ROI from inside the making of the next one. So Python's own search is turned
    off, and a timer does it between two events. Keep what this returns.

    While something is recorded, only what was made lately is looked through. The search through everything takes 20 to 30 ms, more with each page that is
    open, and no thread of the program can do anything meanwhile."""
    from pyqtgraph.util.garbage_collector import GarbageCollector

    class Collector(GarbageCollector):
        def check(self):
            self.threshold = (*usual[:2], math.inf if helpers.recording() else usual[2])
            super().check()
    usual = gc.get_threshold()
    return Collector()


def ask_to_stop(window) -> bool:
    """False: what this window is doing has to go on, so nothing is closed."""
    question = window.running_words()
    return not question or QtWidgets.QMessageBox.question(window, *question) == QtWidgets.QMessageBox.StandardButton.Yes


class BaseWindow(QtWidgets.QMainWindow):
    """One engine. A subclass has PAGES (their usual order; what they are called on the screen: page_list.py), PAGE_ICONS and LIVE_TIP,
    builds its pages in __init__ (self.pages, in the order of PAGES; self.left for the panels of _group), and ends with _start(). It
    gives _params(), _record(), _live(), _snapshot(), _tick() and frames_saved()."""

    HERE = ""  # imaging | aux: the program of that computer, which has the page ephys (ephys/page.py)
    PAGES: tuple = ()
    PAGE_ICONS: tuple = ()
    FIRST_PAGE = ""  # that is open at the start, if it is not the first of PAGES
    RECORD_TIP = "Takes a new stack ID and saves everything that is ticked, until Stop or the end of its duration"
    LIVE_TIP = LOST_TEXT = ""  # LOST_TEXT: in the warning about lost frames

    closed = QtCore.Signal()  # the engine has ended
    open_windows = weakref.WeakSet()  # of this program

    def __init__(self, engine, host: "BaseWindow | None" = None):
        """host: the window that this one is a page of."""
        super().__init__()
        self.open_windows.add(self)
        self.host = host
        self.added = all_pages.missing(self.PAGES, engine.cfg) if host is None else ()  # pages that every window has, and this one does not make itself
        self.PAGES, self.PAGE_ICONS = (*self.PAGES, *self.added), (*self.PAGE_ICONS, *(all_pages.ICONS[p] for p in self.added))
        self.giver: link.Giver | None = None  # of the data to other computers
        self.guests: list[BaseWindow] = []  # windows that are pages of this one, each with its own engine
        self.engine = engine
        self.cfg = engine.cfg
        self.setWindowTitle(f"pyRIS {rig_name(self.cfg)}".strip())
        self.resize(1700, 1000)
        self._disk_t = 0.0
        self._final = None  # (status, words) of the last finished recording, for the top bar
        self._may_close = False  # everything has been asked before closing
        self._profile_told = "Not changed"
        self.startup_panel = None  # while it is open (startup_panel.py)
        self.ending = self.ended = False  # the checklist of shutdown_panel.py is being worked through, is finished
        self._problems_shown = set()
        self._lost_box = None  # the warning about lost frames
        self._alarm_box = None  # critical warnings, as that the stage does not follow
        self._last_problem = ""
        self._n_msgs = 0
        self.next_profile = None  # set when the program is to start again with another profile
        self.cfg.setdefault("display", {})
        self.detach = Detacher(self)  # parts in windows of their own
        self.live_view = LiveView(self)  # what may be drawn while the closed loop needs the computer

        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        self.outer = QtWidgets.QVBoxLayout(central)
        self.outer.setContentsMargins(0, 0, 0, 0)
        self.outer.setSpacing(0)
        gap = SIZE["gap"]
        self.header = self._build_header()
        self.outer.addWidget(self.header)
        self.pages = QtWidgets.QStackedWidget()
        self.problems = ProblemStrip()  # errors and data problems stay here until acknowledged
        shown = self.cfg["display"]
        self.page_list = PageList(self.PAGES, self.PAGE_ICONS, bool(shown.get("page_names", False)), shown.get("page_order") or ())
        self.page_list.switched.connect(lambda on: self.cfg["display"].update(page_names=on))
        self.page_list.ordered.connect(lambda order: self.cfg["display"].update(page_order=order))
        self.nav = self.page_list.list
        body = QtWidgets.QWidget()
        bl = self.body = QtWidgets.QVBoxLayout(body)
        bl.setContentsMargins(gap, gap, gap, gap)
        bl.setSpacing(gap)
        bl.addWidget(self.problems)
        self.toolbar = self._build_toolbar()
        bl.addWidget(self.toolbar)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(gap)
        row.addWidget(self.page_list)
        row.addWidget(Room(self.pages), 1)
        bl.addLayout(row, 1)
        self.outer.addWidget(body, 1)
        self._flash_timer = QtCore.QTimer(self, singleShot=True)  # goes with the window when a profile is changed
        self._flash_timer.timeout.connect(self.state_label.clear)
        self.elsewhere: dict[str, str] = {}  # page: why its device is not on this computer (streams.py)
        self._answered = set()  # pages whose device has answered since the start: they stay open, also if it fails later
        self._open_anyway = set()  # pages that the user wants to open without the device
        self._locks_t = 0.0
        self.linked = Linked(self.cfg, bool(getattr(engine, "simulated", False))) if host is None else None  # where the other computers save
        self._data_paths = data_paths.Teller() if host is None else None
        self._asked_others = 0.0
        if host is None:
            shared.tell_at_start(self.cfg, bool(getattr(engine, "simulated", False)))  # what this machine is, for the others of the setup
        self.led_switch = None  # the LEDs of the Main that the board of this computer switches
        if host is None and switches(self.cfg):
            self.led_switch = LedSwitchHost(self.cfg, self._say_leds)
        self.starter = None  # of an imaging program: does it start the recordings, or a board of the page ephys?
        if self.HERE and host is None:
            from .ephys.page import EphysPage
            from .ephys.starter import Starter
            from .sensory_page import why_locked
            self.ephys = EphysPage(self)
            self.elsewhere = lock_reasons(self.cfg, self.HERE)
            if getattr(engine, "has_opto", False):  # its laser is on this computer, whatever the rig file says of the machines
                self.elsewhere["Stim"] = ""
            self.view_locks, self.elsewhere["VR"] = why_locked(self.elsewhere)
            if self.HERE == "imaging":
                self.starter = Starter(self.ephys)
                self.toolbar.layout().insertWidget(self.toolbar.layout().indexOf(self.snap_btn) + 1, self.starter)

    @property
    def windows(self) -> list["BaseWindow"]:
        """This one and its guests: started, checked and closed together."""
        return [self, *self.guests]

    def all_settings(self) -> list[dict]:
        """Of this program and of those that are pages of it: each has its own save folder."""
        return [w.cfg for w in self.windows]

    def _start(self):
        """At the end of the subclass's __init__."""
        hub.offer(self.engine)
        self._give_data()
        self.added_pages = {page: all_pages.make(self, page) for page in self.added}
        for w in self.added_pages.values():
            self.pages.addWidget(w)
            if hasattr(w, "built"):
                w.built.connect(self.detach.restore)  # its panels may have been in windows of their own
        if self.host is None:
            self.backup = backup_panel.BackupPanel(self.all_settings)
            (self.added_pages.get("Recordings") or self.session).rows.add(self.backup, share=2)
        self.timer = QtCore.QTimer(self)
        self.pace = Pace(f"Window {rig_name(self.cfg)}".strip(), self._how_it_goes)
        self.timer.timeout.connect(self._timed_tick)
        self.timer.start(33)
        for page in page_switch.PAGES:
            if page in self.PAGES and self.host is None and not page_switch.is_on(self.cfg, page):
                self.page_list.hide_page(page, True)
        self._params()
        self._kept = profiles.comparable(profiles.snapshot(self.cfg))  # to see what was changed since
        self._show_profile()
        self._lock_pages()
        if self.linked is not None:
            self._say_where()
            if hasattr(self, "playback"):
                self.playback.ephys.linked = self.linked
        if self.FIRST_PAGE:
            self.show_page(self.FIRST_PAGE)
        if self.host is None:  # otherwise its parts are those of the window around it
            self.detach.hosts.add(self)  # also if it is in a window with several setups
            self.detach.place_main()
            QtCore.QTimer.singleShot(0, self.detach, self.detach.restore)  # once this window is on the screen

    def _give_data(self) -> None:
        """To other computers, for triggers there, if that is wanted. One for the whole program; an auxiliary recorder in it does the same by itself."""
        t = self.cfg.get("traces") or {}
        if self.host is not None or not t.get("give") or hub.givers or hasattr(self.engine, "giver"):
            return
        try:
            self.giver = link.Giver(int(t["port"]), self.engine._msg, place_of(self.cfg))
        except (OSError, ValueError) as error:
            self.engine._msg(f"The data cannot be given to other computers: {error}", "ERROR")

    def link_state(self) -> tuple[str, str]:
        """(status kind, words) for Settings, Triggers."""
        return hub.givers[0].state() if hub.givers else ("idle", "No other computer gets the data of this program.")

    def _timed_tick(self):
        self.pace.tick(self._tick)
        helpers.tell(self.engine, self._needs_the_cores())
        if self.led_switch is not None:
            self.led_switch.poll()
        if time.monotonic() - self._locks_t > 0.5:
            self._locks_t = time.monotonic()
            self._lock_pages()
            if not self.cfg.get("_simulate") and not self.ending:
                accounts.say_open(rig_name(self.cfg))
            if self.linked is not None:
                self._say_where()
            for part in self.added_pages.values():
                if hasattr(part, "refresh") and part.isVisible():
                    part.refresh()

    def _say_leds(self, text: str, level: str) -> None:
        if hasattr(self.engine, "_msg"):
            self.engine._msg(text, level)
        if level == "ERROR":
            self._problem(text)
        else:
            self._flash(text)

    def _say_where(self) -> None:
        """For the data viewers of the linked computers: where this window and its pages save."""
        folders, records = [], []
        for w in self.windows:
            cfg = w.cfg
            if hasattr(w.engine, "folder"):
                folders.append(w.engine.folder())
            elif str(cfg.get("save_folder") or "").strip():
                own = [s for s in SOURCES if str((cfg.get("save_folders") or {}).get(s) or "").strip()]
                folders += [*recording_folders(cfg), *(raw_folder(cfg, s) for s in own)]
            if "records_folder" in cfg:
                records.append(records_folder(cfg))
        self.linked.saves_to(folders, dict.fromkeys(records))
        if time.monotonic() - self._asked_others > data_paths.AGAIN_S:  # one that was opened later, or saves somewhere else now
            self._asked_others = time.monotonic()
            self.linked.folders()
        self._data_paths.look(self.all_settings(), self.linked.places())

    def _doing(self) -> str:
        return getattr(self.engine, "mode", "") or self.engine.state  # the VR controller has modes

    def _needs_the_cores(self) -> bool:
        """It records, or a loop with the animal is closed: nothing else on this computer may use many cores."""
        return self._doing() not in ("starting", "idle", "live")

    def _recording_begins(self) -> None:
        """Record was pressed: what calculates on this computer, here or in another pyRIS, ends while the recording is prepared, not during its first
        images. If it does not begin after all, _timed_tick takes this back."""
        helpers.tell(self.engine, True)

    def _how_it_goes(self) -> tuple[str, int, str]:
        """For the log file: what the window does, frames that wait to be written, rate and dropped frames as in the footer."""
        state = self._doing()
        if state != "recording" or not hasattr(self, "f_queue"):
            return state, 0, ""
        waiting = self.f_queue.text().split()[0].replace(",", "")
        return state, int(waiting) if waiting.isdigit() else 0, f"rate {self.f_rate.text()}, dropped {self.f_dropped.text()}"

    # ------------------------------------------------------------------ pages without their device
    def _engines(self, page: str) -> list:
        """That take the data of this page."""
        s = next((s for s in STREAMS.values() if s.page == page), None)
        if s is None or not s.missing_locks:
            return []
        return [w.engine for w in self.windows if w.cfg.get("rig", {}).get("engine", "widefield") in s.engines]

    def _not_found(self, page: str) -> str:
        """The page has its device on this computer: does it answer?"""
        engines = self._engines(page)
        if page in self._answered or page in self._open_anyway or not engines:
            return ""
        why = [(e, e.not_found) for e in engines]
        if not all(text for _, text in why):
            if not any(e.state == "starting" for e in engines):
                self._answered.add(page)
            return ""
        device = " and ".join(device_words(e.cfg) for e in engines)
        return f"Expects {device}, which does not answer. You are on {PLACES[self.HERE]} {this_computer().upper()}. {why[0][1].strip().rstrip('.')}. " \
               "Right click: look for it again"

    def _lock_pages(self) -> None:
        """A page whose device is not on this computer, or does not answer, cannot be opened. The mouse finds the reason on it."""
        for page, why in self.elsewhere.items():
            if page not in self.PAGES:  # a module that this program has no page for
                continue
            self.page_list.lock(page, why or self._not_found(page))
        if self.page_list.page_of(self.nav.currentItem()) in self.page_list.locked:
            free = [p for p in (self.FIRST_PAGE, "Devices", *self.PAGES) if p in self.PAGES and p not in self.page_list.locked]
            self.show_page(free[0])

    def add_to_locked(self, menu, page: str) -> None:
        """What a right click on a locked page offers."""
        if self.elsewhere.get(page):
            menu.addAction("Its device is on another computer").setEnabled(False)
            return
        menu.addAction("Look for the device again", lambda: self._look_again(page))
        menu.addAction("Open without the device", lambda: self._open_without(page))

    def _look_again(self, page: str) -> None:
        for engine in self._engines(page):
            try:
                (engine.connect_devices if hasattr(engine, "connect_devices") else engine.connect)()
            except RuntimeError as error:
                self._problem(error)

    def _open_without(self, page: str) -> None:
        self._open_anyway.add(page)
        self._lock_pages()
        self.show_page(page)

    def show_page(self, page: str) -> None:
        self.page_list.show_page(page)

    def _page_changed(self, i):
        self.pages.setCurrentIndex(i)
        self.page_opened(i)
        self.detach.page_chosen(i)

    def page_opened(self, i):
        """A page came on the screen, here or in its own window: bring it up to date."""

    def contextMenuEvent(self, ev):
        if self.host is None:
            self.detach.context_menu(self, ev)
        else:
            ev.ignore()  # the window around it gets it

    def done_share(self) -> float | None:
        """How much of the running recording is over, 0 to 1. None: nobody knows."""
        return self.progress.value() / self.progress.maximum() if self.engine.state == "recording" and self.progress.maximum() > 0 else None

    def planned_s(self) -> float:
        """Length of a recording as it is set now, for the space that the page ephys needs meanwhile."""
        return 0.0

    def _profile_optics(self):
        """The light path that is saved in a profile, None where a setup has none."""
        return None

    def starter_changed(self) -> None:
        """Somebody else is to start the recordings: another word on the Record button."""

    def _look_for_a_start(self) -> None:
        """Called again and again: the other computer has started a recording, and this one listens."""
        self.starter.update_state()
        if (stack := self.starter.started()) is not None:
            self._record(asked=True, stack=stack)

    def _show_state(self, kind: str, words: str) -> None:
        if self.starter is not None:
            kind, words = self.starter.state() or (kind, words)
        if (kind, words) != getattr(self, "_state_shown", None):
            self._state_shown = (kind, words)
            self.state_dot.set_status(kind, words)

    def _show_clock(self, seconds: float) -> None:
        s = int(seconds)
        self.clock.setText(f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}")

    def _new_log_entries(self) -> bool:
        """Errors in the log go to the problem strip as well, and what may have damaged something to a window in front of everything."""
        alarms = getattr(self.engine, "alarms", None)
        while alarms:
            self._show_alarm(alarms.popleft())
        if len(self.engine.log) == self._n_msgs:
            return False
        new = self.engine.log[self._n_msgs:]
        self._n_msgs = len(self.engine.log)
        for _when, level, text in new:
            if level == "ERROR":
                self._problem(text)
        return True

    def _build_header(self):
        """Top bar: what the program is doing, in words, with the file and the saved-frame counter."""
        h = QtWidgets.QFrame()
        h.setProperty("kind", "bar")
        lay = QtWidgets.QHBoxLayout(h)
        simulated = " (simulated)" if self.cfg.get("_simulate") else ""
        machine = all_pages.machine_of(self.cfg)
        alias = f", {machine.alias}" if machine and machine.alias else ""
        name = QtWidgets.QLabel(f"pyRIS {rig_name(self.cfg)}{alias}".strip() + simulated)
        name.setToolTip(f"{machine.role if machine else 'This machine'}: computer {this_computer().upper()}")
        lay.addWidget(name)
        self.state_dot = theme.StateDot("idle", "Idle")
        lay.addWidget(self.state_dot)
        self.rec_name = theme.RecordingName()
        lay.addWidget(self.rec_name)
        self.counter = theme.label("", "numbers")
        lay.addWidget(self.counter)
        self.guest_states = QtWidgets.QHBoxLayout()  # what the page ephys is doing, seen from every page
        self.guest_states.setSpacing(SIZE["padding"])
        self.guest_states.setContentsMargins(SIZE["padding"], 0, 0, 0)
        lay.addLayout(self.guest_states)
        lay.addStretch(1)
        self.resources = ResourcesBar(lambda: recording_folders(self.cfg) if self.cfg.get("save_folder") else [])
        lay.addWidget(self.resources)
        lay.addSpacing(SIZE["padding"])
        lay.addWidget(theme.label("Profile"))
        self.profile_btn = QtWidgets.QPushButton()
        self.profile_btn.setToolTip("Save all settings under a name, or change to the settings of another profile")
        menu = QtWidgets.QMenu(self.profile_btn)
        self.update_action = menu.addAction(icon("floppy-disk"), "", self._update_profile)
        self.save_as_action = menu.addAction("Save as new profile…", self._save_as_profile)
        menu.addSeparator()
        self.switch_action = menu.addAction("Open another profile or user…", self._switch_profile)
        self.theme_menu = menu.addMenu("Theme")
        self.theme_menu.aboutToShow.connect(self._fill_themes)  # own ones may have come from another computer
        self._fill_themes()
        self.checksum_menu = menu.addMenu("Checksums")
        for kind, title in checksums.CHOICES.items():
            a = self.checksum_menu.addAction(title, lambda k=kind: self._choose_checksum(k))
            a.setCheckable(True)
            a.setData(kind)
        self.pin_action = menu.addAction("PIN…", self._pin)
        self.export_action = menu.addAction("Export all data of this user…", self._export_user)
        menu.setToolTipsVisible(True)
        for a, tip in ((self.update_action, "Writes all present settings into the open profile"),
                       (self.save_as_action, "Keeps the present settings under another name. The open profile stays as it was saved"),
                       (self.switch_action, "The window closes and opens again with the other settings"),
                       (self.theme_menu.menuAction(), "The colours of the windows, the same for this user on every setup"),
                       (self.checksum_menu.menuAction(), "Which checksum pyRIS writes for each recording. It shows later whether a file is still what it was"),
                       (self.pin_action, "With it only you can change your profiles. Others can still open them and record"),
                       (self.export_action, "The theme and all profiles of this user as one zip file: to keep it, or for another computer")):
            a.setToolTip(tip)
        self.profile_btn.setMenu(menu)
        lay.addWidget(self.profile_btn)
        self.request_btn = RequestButton(lambda: self.cfg)
        lay.addWidget(self.request_btn)
        self.clock = theme.label("00:00:00", "numbers")
        lay.addWidget(self.clock)
        return h

    def _show_name(self, text: str, bases) -> None:
        """The recording in the top bar. bases: the names of its files so far, for their stack IDs."""
        self.rec_name.set(text, [n for n in map(stack_id_of, bases) if n is not None])

    def _show_running(self, part: str) -> None:
        """Files that have not begun yet have an ID already, but it may stay unused."""
        bases = [p["names"]["base"] for p in self.engine.job["parts"] if p["started"]] or [self._rec_base]
        self._show_name(f"{self._rec_base}{part}", bases)

    def _clear_name(self) -> None:
        self.rec_name.clear()
        self.counter.clear()

    def _build_toolbar(self):
        """The main buttons. Record is the only primary button of the window."""
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.rec_btn = QtWidgets.QPushButton("Record")
        set_kind(self.rec_btn, "primary")
        self.rec_btn.setIcon(icon("record", "on_accent"))
        self.rec_btn.setToolTip(self.RECORD_TIP)
        self.live_btn = QtWidgets.QPushButton("Live")
        self.live_btn.setIcon(icon("crosshair"))
        self.live_btn.setToolTip(self.LIVE_TIP)
        self.stop_btn = QtWidgets.QPushButton("Stop")
        self.stop_btn.setIcon(icon("stop"))
        self.stop_btn.setToolTip("Ends the recording or the live view. What was recorded is saved")
        self.snap_btn = QtWidgets.QPushButton("Snapshot")
        self.snap_btn.setIcon(icon("camera"))
        self.snap_btn.setToolTip("Save the frames on screen as 16-bit PNG (folder for the details of recordings / snapshots)")
        self.rec_btn.clicked.connect(self._record)
        self.live_btn.clicked.connect(self._live)
        self.stop_btn.clicked.connect(self._stop)
        self.snap_btn.clicked.connect(self._snapshot)
        for b in (self.rec_btn, self.live_btn, self.stop_btn, self.snap_btn):
            lay.addWidget(b)
        self.state_label = theme.label("")  # short notes that are not problems
        lay.addWidget(self.state_label, 1)
        self.save_boxes = {}
        self.show_row = QtWidgets.QHBoxLayout()
        self.show_row.setSpacing(SIZE["padding"])
        lay.addLayout(self.show_row)
        return w

    def _build_footer(self):
        f = QtWidgets.QFrame()
        f.setProperty("kind", "bar")
        lay = QtWidgets.QHBoxLayout(f)
        lay.setSpacing(2 * SIZE["gap"])

        def pair(name):
            box = QtWidgets.QHBoxLayout()
            box.setSpacing(5)
            box.addWidget(theme.label(name))
            val = theme.label("–", "numbers")
            box.addWidget(val)
            lay.addLayout(box)
            return val

        self.f_frames = pair("Frame")
        self.progress = QtWidgets.QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setMinimumWidth(160)
        lay.addWidget(self.progress, 1)
        self.f_rate = pair("Rate")
        self.f_queue = pair("Write queue")
        self.f_dropped = pair("Dropped")
        self.f_disk = pair("Disk free")
        return f

    @staticmethod
    def _numbers_bar(values: dict) -> tuple[QtWidgets.QFrame, QtWidgets.QHBoxLayout]:
        """A footer with these numbers. values: name -> its label."""
        f = QtWidgets.QFrame()
        set_kind(f, "bar")
        lay = QtWidgets.QHBoxLayout(f)
        lay.setSpacing(2 * SIZE["gap"])
        for name, value in values.items():
            lay.addWidget(theme.label(name))
            lay.addWidget(value)
        lay.addStretch(1)
        return f, lay

    def _flash(self, msg, ms=8000):
        """A short note next to the buttons, for things that are not problems (also in Devices, Log)."""
        self.state_label.setText(msg)
        self._flash_timer.start(ms)

    def state_shown(self) -> tuple[str, str]:
        """(status kind, words) as in the top bar."""
        return getattr(self, "_state_shown", None) or ("busy", "Starting")

    def problem_text(self) -> str:
        """The newest problem that nobody has acknowledged, or an empty text."""
        return self._last_problem if not self.problems.isHidden() else ""

    def _problem(self, message):
        """An error or a data problem: shown in the problem strip until the user acknowledges it."""
        if self.problems.isHidden():
            self._problems_shown = set()
        message = str(message)
        if message not in self._problems_shown:
            self._problems_shown.add(message)
            self._last_problem = message
            self.problems.add(message)

    def _warn_lost(self, lost: dict):
        """A window that holds up nothing: the next recording, also of a series of locations, starts all the same. Recordings that
        lose frames while it is still open are added to it. lost: {file: frames}."""
        if self._lost_box is None:
            self._lost_box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, "Frames lost", "",
                                                   QtWidgets.QMessageBox.StandardButton.Ok, self)
            self._lost_box.setModal(False)
            self._lost_box.setInformativeText(self.LOST_TEXT.format(folder=records_folder(self.cfg)))
        box, new = self._lost_box, "\n".join(f"{base}: {n:,} {'frame was' if n == 1 else 'frames were'} lost" for base, n in lost.items())
        box.setText(f"{box.text()}\n{new}" if box.isVisible() else new)
        box.show()

    def _show_alarm(self, text: str) -> None:
        """In front of all windows until somebody has seen it. Holds up nothing: a recording goes on, and Stop can be pressed."""
        if self._alarm_box is None:
            box = self._alarm_box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Critical, "Look at the microscope", "", parent=self)
            box.addButton("I have looked", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            box.setModal(False)
            box.setWindowFlag(QtCore.Qt.WindowType.WindowStaysOnTopHint)
        box = self._alarm_box
        box.setText(f"{box.text()}\n\n{text}" if box.isVisible() else text)
        box.show()
        box.raise_()

    def _save_folder_tip(self, movie, settings):
        kinds = "the movies with their settings inside (.nwb)" if self.cfg["storage"].get("record_nwb") else f"the movies ({movie}) with their settings ({settings})"
        return (f"Gets only {kinds}.\nEverything else about a recording is in "
                f"{records_folder(self.cfg)} (Settings, General).")

    def _group(self, title):
        g = theme.Panel(title)
        g.body.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.left.addWidget(g)
        return g

    def nothing_waits(self):
        """What waited for the end of the live view does not start any more."""
        self._record_pending, self._live_pending = None, False

    def _stop(self):
        self.nothing_waits()
        if self.starter is not None and self.starter.stop():
            return
        if self.engine.state == "recording" and self.engine.job:
            if StopDialog(self.frames_saved(), self).exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return
        self.engine.stop()
        self.engine.make_safe()

    def _error(self, error):
        self._problem(error)

    def _profile_changed(self) -> bool:
        if any(g._profile_changed() for g in self.guests):
            return True
        self.detach.store()
        # settings that a device brings along (it may have been found after the start) are no change by the user
        fixed = fixed_settings(self.cfg)
        now, kept = profiles.comparable(profiles.snapshot(self.cfg)), copy.deepcopy(self._kept)
        for path in fixed:
            for settings in (now, kept):
                for k in path[:-1]:
                    settings = settings[k]
                settings.pop(path[-1], None)
        return now != kept

    def _show_profile(self):
        name = self.cfg.get("_profile")
        shown = profiles.title(name or "")
        user, root = profiles.split(name or "")[0], users.folder(self.cfg.get("_path"))
        why, asks = rights.why_not(user, root), rights.asks(user, root)
        state = ", ".join(["protected"] * bool(why) + ["changed"] * (bool(name) and self._profile_changed()))
        self.profile_btn.setText((shown + (f" ({state})" if state else "")) if name else "None")
        self.profile_btn.setToolTip(f"{why} You can record with it. What you change is kept until pyRIS is closed, or saved as a copy of your own" if why else
                                    "Save all settings under a name, or change to the settings of another profile")
        self.save_as_action.setText("Save a copy for another user…" if why else "Save as new profile…")
        self.pin_action.setVisible(rights.pins())
        self.pin_action.setText("Enter PIN…" if asks else "Change PIN…" if rights.pin_of(user, root) else "Set a PIN…")
        self.pin_action.setEnabled(bool(name) and not rights.refused(user, root))
        self.export_action.setEnabled(bool(name))
        self.update_action.setText(f"Update {shown} with the present settings" if name else "Update profile")
        self.update_action.setEnabled(bool(name) and not why)
        self.switch_action.setEnabled(self.engine.state in ("idle", "live"))
        self.theme_menu.setEnabled(bool(name) and not why and self.engine.state in ("idle", "live"))  # it belongs to a user
        for a in self.theme_menu.actions():
            a.setChecked(a.data() == theme.worn())  # only themes can be checked
        self.checksum_menu.setEnabled(bool(name) and not why)
        kind = checksums.chosen(self.cfg)
        for a in self.checksum_menu.actions():
            a.setChecked(a.data() == kind)

    def _store_profile(self, name) -> bool:
        try:
            self._params()
            self.detach.store()
            profiles.save(name, self.cfg, self._profile_optics())
        except Exception as error:
            self._problem(f"Profile {profiles.title(name)} could not be saved: {error}")
            return False
        self.cfg["_profile"] = name
        if not all([g._store_profile(name) for g in self.guests]):
            return False
        if hasattr(self, "session"):
            self.session.use()  # the experimenter is that of the profile
        self._kept = profiles.comparable(profiles.snapshot(self.cfg))
        self._show_profile()
        return True

    def _update_profile(self):
        name = self.cfg.get("_profile")
        if name and self._store_profile(name):
            self._flash(f"Profile {profiles.title(name)} updated.")

    def _save_as_profile(self):
        """Of the present user, or of a new one if none is chosen. If the profiles of the present one may not be changed: of another user."""
        user, path = profiles.split(self.cfg.get("_profile") or "")[0], self.cfg.get("_path")
        before, root = user, users.folder(path)
        try:
            if rights.why_not(user, root):
                user = ask_whose(self, root, user, NewUser(self, path, preview=False).ask)
                if not user:
                    return
            name = NewUser(self, path, preview=False).ask() if not user else \
                user if user != before and not profiles.of_user(user, path) else ask_name(self, "Save as new profile", path, user)
        except OSError as error:
            self._problem(f"The user could not be made: {error}")
            return
        if name and before and user != before and "session_info" in self.cfg:
            self.cfg["session_info"]["experimenter"] = user  # it goes into the recordings
        if name and self._store_profile(name):
            profiles.remember(name, self.cfg.get("_path"))
            self._flash(f"Profile {profiles.title(name)} saved. It is open now.")

    def _switch_profile(self):
        """Devices are opened with the settings of the profile, so the program starts again with it."""
        now = self.cfg.get("_profile", "")
        d = ProfileDialog(self.cfg.get("_path"), now, self)
        if d.exec() != QtWidgets.QDialog.DialogCode.Accepted or d.chosen == now:
            return
        self.next_profile = d.chosen
        if not self.close():
            self.next_profile = None

    def _export_user(self) -> None:
        """As saved, without what was changed since."""
        from .zip_dialog import save_zip
        try:
            if done := save_zip(self, *self._user()):
                self._flash(done)
        except (OSError, ValueError) as error:
            self._problem(f"The zip file could not be saved: {error}")

    def _pin(self) -> None:
        """Enter it now, if it was not known at the start, or make another one."""
        name, path = self.cfg["_profile"], self.cfg.get("_path")
        user, root = profiles.split(name)[0], users.folder(path)
        try:
            if rights.asks(user, root):
                if ask_pin(self, user, root):
                    profiles.settle(name, path)
                    self._flash(f"The profiles of {user} can be changed now.")
            elif done := make_pin(self, user, root):
                self._flash(done)
        except OSError as error:
            self._problem(f"The PIN or the profile could not be saved: {error}")
        self._show_profile()

    def _user(self) -> tuple[str, Path]:
        """(the user of the open profile, the folder of all users)"""
        return profiles.split(self.cfg.get("_profile") or "")[0], users.folder(self.cfg.get("_path"))

    def _fill_themes(self) -> None:
        """The themes of pyRIS, those of the user, and what can be done with these."""
        menu, (_, among) = self.theme_menu, theme.of_user(*self._user())
        for old in menu.findChildren(QtWidgets.QMenu):
            old.deleteLater()
        menu.clear()
        for name in among:
            a = menu.addAction(theme.theme_icon(name, among), theme.title(name, among).replace("&", "&&"), lambda n=name: self._choose_theme(n))
            a.setCheckable(True)
            a.setData(name)
            a.setChecked(name == theme.worn())
        menu.addSeparator()
        menu.addAction("Make your own theme…", self._edit_theme)
        mine = [name for name in among if name not in theme.THEMES]
        if mine:
            change, delete = menu.addMenu("Change own theme"), menu.addMenu(icon("trash"), "Delete own theme")
            for name in mine:
                change.addAction(f"{name}…", lambda n=name: self._edit_theme(n))
                delete.addAction(name, lambda n=name: self._delete_theme(n))

    def _edit_theme(self, name: str = "") -> None:
        """A new theme, or another look or name of an own one (name). It is the theme of the user then."""
        from .own_theme import edit_theme
        user, root = self._user()
        made = edit_theme(self, users.themes(user, root), name, begin=theme.of_user(user, root)[0])
        if made:
            self._choose_theme(*made)

    def _delete_theme(self, name: str) -> None:
        user, root = self._user()
        now, among = theme.of_user(user, root)
        begun = among[name]["from"]
        words = f"Delete the theme {name}?" + (f" {theme.title(begun)}, from which it was made, is your theme then." if name == now else "")
        if QtWidgets.QMessageBox.question(self, "Delete own theme", words) != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        own = {n: t for n, t in users.themes(user, root).items() if n != name}
        if name == now:
            return self._choose_theme(begun, own)
        try:
            users.save(user, None, root, themes=own)
        except OSError as error:
            self._problem(f"The theme could not be deleted: {error}")

    def _choose_theme(self, name: str, own: dict | None = None) -> None:
        """own: the own themes of the user from now on, if they changed. It is kept for the user on all setups. Plots and pictures have their colours from when they were made, so the window opens again."""
        profile, (user, root) = self.cfg["_profile"], self._user()
        self._show_profile()  # the tick stays at the theme that is seen
        try:
            if own is not None or name != theme.of_user(user, root)[0]:
                users.save(user, name, root, themes=own)
        except OSError as error:
            self._problem(f"The theme could not be saved: {error}")
            return
        among = theme.of_user(user, root)[1]
        if theme.is_worn(name, among):
            return
        words = f"{theme.title(name, among)} is the theme of {user} now, on every setup."
        if self.window() is not self:  # one of several setups in one window
            QtWidgets.QMessageBox.information(self, "Theme", f"{words} It is seen at the next start of pyRIS.")
            return
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, "Theme", words, parent=self)
        box.setInformativeText("To show it, the window is closed and opened again, with all devices.")
        now = box.addButton("Open again now", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(box.addButton("At the next start", QtWidgets.QMessageBox.ButtonRole.RejectRole))
        box.exec()
        if box.clickedButton() is now:
            self.next_profile = profile
            if not self.close():
                self.next_profile = None

    def _choose_checksum(self, kind: str) -> None:
        """Of the user on all setups, from the next recording on. Files that are there keep theirs."""
        path = self.cfg.get("_path")
        try:
            users.save(profiles.split(self.cfg["_profile"])[0], None, users.folder(path), kind)
        except OSError as error:
            self._problem(f"The choice could not be saved: {error}")
        self._show_profile()

    def _keep_changes(self) -> bool:
        """Before closing: ask what to do with settings that are not in the profile. False: stay open."""
        name = self.cfg["_profile"]
        if profiles.why_not(name, self.cfg.get("_path")):  # nothing can be done about it now, so nothing is asked
            self._profile_told = "Left as it was: it is protected"
            return True
        self._params()
        if not self._profile_changed():
            return True
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, "Profile",
                                    f"Settings were changed since the profile {profiles.title(name)} was opened.", parent=self)
        box.setInformativeText("Update the profile with them?")
        update = box.addButton("Update profile", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        leave = box.addButton("Leave it as it was", QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        stay = box.addButton("Cancel", QtWidgets.QMessageBox.ButtonRole.RejectRole)
        box.setEscapeButton(stay)
        box.setDefaultButton(update)
        box.exec()
        if box.clickedButton() is update:
            self._profile_told = "Updated"
            return self._store_profile(name)
        self._profile_told = "Left as it was, as chosen"
        return box.clickedButton() is leave

    # ------------------------------------------------------------------ session details, notes (Settings, Display)
    def _show_details(self) -> None:
        self.note_field.setVisible(details_on(self.cfg))
        self.session.show_details()

    def note(self) -> str:
        """For the next recording. A note that is not shown is not saved."""
        return self.notes.text() if details_on(self.cfg) else ""

    def may_close(self, recording_asked=False, backup_asked=False) -> bool:
        """Ask what has to be asked before closing. False: stay open."""
        touring = getattr(getattr(self.engine, "tour", None), "busy", "")  # on the way between two recordings
        if (any(w.engine.state == "recording" for w in self.windows) or touring) and not recording_asked:
            if QtWidgets.QMessageBox.question(self, "Recording", "A recording is running. Stop it and quit?") != \
                    QtWidgets.QMessageBox.StandardButton.Yes:
                return False
        if not recording_asked and not all(ask_to_stop(w) for w in self.windows):
            return False
        if not backup_asked and self.next_profile is None and not backup_panel.may_close(self, [self]):
            return False
        if self.led_switch is not None and self.led_switch.busy and QtWidgets.QMessageBox.question(
                self, "LEDs", "The board of this computer switches the LEDs for the Main, which is imaging. Quit all the same? Its images are dark then.") != \
                QtWidgets.QMessageBox.StandardButton.Yes:
            return False
        self._may_close = not self.cfg.get("_profile") or self._keep_changes()
        return self._may_close

    def running_words(self) -> tuple[str, str] | None:
        """(title, question) before closing, if something runs that closing ends. A recording is asked for elsewhere."""

    def begin_end(self) -> Checklist:
        """First part of closing, in the thread of the window. The rest is done by the engine with the checklist."""
        self.ending = True
        hub.withdraw(self.engine)
        if self.giver is not None:
            self.giver.close()
        if self.startup_panel is not None:
            self.startup_panel.leave(self)
        self.setEnabled(False)
        self.timer.stop()
        self.detach.store()
        self.detach.end()
        if hasattr(self, "playback"):
            viewing.keep_or_say(self.cfg)
        checklist = Checklist(rig_name(self.cfg), restart=self.next_profile is not None)
        name = self.cfg.get("_profile")
        checklist.work((f"Profile {profiles.title(name)}", lambda item: self._profile_told) if name else ("Settings", self._keep_settings))
        return checklist

    def _keep_settings(self, item) -> str:
        try:
            self._params()
            self.engine.save_settings()
        except Exception as error:
            raise RuntimeError(f"They could not be kept for the next start: {error or type(error).__name__}") from error
        return "Kept for the next start"

    def closeEvent(self, ev):
        if not self.ended:
            if self.ending or not (self._may_close or self.may_close()):
                ev.ignore()
                return
            shut_down(self.windows)
        if self.led_switch is not None:
            self.led_switch.close()
        if self.linked is not None:
            self.linked.close()
        accounts.say_closed(rig_name(self.cfg))
        ev.accept()
        self.open_windows.difference_update(self.guests)
        if self in self.open_windows:
            self.open_windows.discard(self)
            self.closed.emit()
