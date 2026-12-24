"""What the windows of all engines have in common: top bar with the state in words, problem strip, main buttons, the list
of pages, status footer, user profiles and closing. A window of one kind of setup adds its pages and what they do.
"""

from __future__ import annotations

import copy
import sys
import threading
import time
import traceback
import weakref
from pathlib import Path

from PySide6 import QtCore, QtWidgets

from ..drivers import fixed_settings
from ..engine import helpers, journal, profiles, users
from ..engine.config import rig_name
from ..engine.files import recording_folders, records_folder, stack_id_of
from ..engine.pace import Pace
from ..engine.shutdown import Checklist
from .detach import Detacher
from .devices_page import StopDialog
from .profile_dialog import NewUser, ProfileDialog, ask_name
from .resources_bar import ResourcesBar
from .session_page import details_on
from .shutdown_panel import shut_down
from labstyle import SIZE, ProblemStrip, StatusDot, icon, set_kind

from . import theme


def tell_unexpected_errors() -> None:
    """An error that no code expected goes to the problem strip of every window as well: a program that was not started from
    a console shows it nowhere else."""
    before, last = sys.excepthook, {}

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
        journal.write("TRACE", "".join(traceback.format_exception(kind, error, trace)))
        for w in list(BaseWindow.open_windows):
            w.engine._msg(text, "ERROR")
    sys.excepthook = tell
    threading.excepthook = lambda a: tell(a.exc_type, a.exc_value, a.exc_traceback)


def free_memory_between_events():
    """Python looks for unused objects in circles at any moment, also while Qt makes a graphics item. With PySide6 the program then
    crashes now and then: Qt calls back into a deleted ROI from inside the making of the next one. So Python's own search is turned
    off, and a timer does it between two events. Keep what this returns."""
    from pyqtgraph.util.garbage_collector import GarbageCollector
    return GarbageCollector()


class _Pages(QtWidgets.QListWidget):
    """A right click is for the menu (detach.py); it does not open the page."""

    def mousePressEvent(self, ev):
        if ev.button() == QtCore.Qt.MouseButton.RightButton:
            ev.accept()
        else:
            super().mousePressEvent(ev)


class PageList(QtWidgets.QFrame):
    """The list of pages: icons only, or icons with names. The button on top switches between the two."""

    switched = QtCore.Signal(bool)  # names shown

    def __init__(self, pages, icons, names_shown: bool):
        super().__init__()
        set_kind(self, "panel")
        self.pages = pages
        self.list = _Pages()
        self.list.setAccessibleName("Pages")
        set_kind(self.list, "sidelist")
        self.list.setIconSize(QtCore.QSize(20, 20))
        self.list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        for name, icon_name in zip(pages, icons):
            item = QtWidgets.QListWidgetItem(theme.page_icon(icon_name), name)
            item.setData(QtCore.Qt.ItemDataRole.AccessibleTextRole, name)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.button = QtWidgets.QPushButton()
        set_kind(self.button, "quiet")
        self.button.setIcon(theme.page_icon("sidebar"))
        self.button.setIconSize(QtCore.QSize(20, 20))
        self.button.setShortcut("Ctrl+B")
        self.button.clicked.connect(lambda: self._switch(not self.names_shown))
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, SIZE["gap"], 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.button, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.list, 1)
        self.show_names(names_shown)

    def _switch(self, on):
        self.show_names(on)
        self.switched.emit(on)

    def show_names(self, on: bool) -> None:
        self.names_shown = on
        for i, name in enumerate(self.pages):
            item = self.list.item(i)
            item.setText(name if on else "")
            item.setToolTip("" if on else name)
        self.setFixedWidth(186 if on else 68)
        self.button.setFixedWidth(68)  # in line with the icons below
        text = "Show icons only" if on else "Show the page names"
        self.button.setToolTip(f"{text} (Ctrl+B)")
        self.button.setAccessibleName(text)


class BaseWindow(QtWidgets.QMainWindow):
    """One engine. A subclass has PAGES, PAGE_ICONS and LIVE_TIP, builds its pages in __init__ (self.pages, in the order of
    PAGES; self.left for the panels of _group), and ends with _start(). It gives _params(), _record(), _live(), _snapshot(),
    _tick() and frames_saved()."""

    PAGES: tuple = ()
    PAGE_ICONS: tuple = ()
    LIVE_TIP = LOST_TEXT = ""  # LOST_TEXT: in the warning about lost frames

    closed = QtCore.Signal()  # the engine has ended
    open_windows = weakref.WeakSet()  # of this program

    def __init__(self, engine):
        super().__init__()
        self.open_windows.add(self)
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
        self._last_problem = ""
        self._n_msgs = 0
        self.next_profile = None  # set when the program is to start again with another profile
        self.cfg.setdefault("display", {})
        self.detach = Detacher(self)  # parts in windows of their own

        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        self.outer = QtWidgets.QVBoxLayout(central)
        self.outer.setContentsMargins(0, 0, 0, 0)
        self.outer.setSpacing(0)
        gap = SIZE["gap"]
        self.outer.addWidget(self._build_header())
        self.pages = QtWidgets.QStackedWidget()
        self.problems = ProblemStrip()  # errors and data problems stay here until acknowledged
        self.page_list = PageList(self.PAGES, self.PAGE_ICONS, bool(self.cfg["display"].get("page_names", False)))
        self.page_list.switched.connect(lambda on: self.cfg["display"].update(page_names=on))
        self.nav = self.page_list.list
        body = QtWidgets.QWidget()
        bl = QtWidgets.QVBoxLayout(body)
        bl.setContentsMargins(gap, gap, gap, gap)
        bl.setSpacing(gap)
        bl.addWidget(self.problems)
        bl.addWidget(self._build_toolbar())
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(gap)
        row.addWidget(self.page_list)
        row.addWidget(self.pages, 1)
        bl.addLayout(row, 1)
        self.outer.addWidget(body, 1)
        self._flash_timer = QtCore.QTimer(self, singleShot=True)  # goes with the window when a profile is changed
        self._flash_timer.timeout.connect(self.state_label.clear)

    def _start(self):
        """At the end of the subclass's __init__."""
        self.timer = QtCore.QTimer(self)
        self.pace = Pace(f"Window {rig_name(self.cfg)}".strip(), self._how_it_goes)
        self.timer.timeout.connect(self._timed_tick)
        self.timer.start(33)
        self._params()
        self._kept = profiles.comparable(profiles.snapshot(self.cfg))  # to see what was changed since
        self._show_profile()
        self.detach.place_main()
        QtCore.QTimer.singleShot(0, self.detach, self.detach.restore)  # once this window is on the screen

    def _timed_tick(self):
        self.pace.tick(self._tick)
        # images are recorded, or a loop with the animal is closed: nothing else may use many cores
        helpers.tell(self.engine, self._doing() not in ("starting", "idle", "live"))

    def _doing(self) -> str:
        return getattr(self.engine, "mode", "") or self.engine.state  # the VR controller has modes

    def _how_it_goes(self) -> tuple[str, int, str]:
        """For the log file: what the window does, frames that wait to be written, rate and dropped frames as in the footer."""
        state = self._doing()
        if state != "recording" or not hasattr(self, "f_queue"):
            return state, 0, ""
        waiting = self.f_queue.text().split()[0].replace(",", "")
        return state, int(waiting) if waiting.isdigit() else 0, f"rate {self.f_rate.text()}, dropped {self.f_dropped.text()}"

    def _page_changed(self, i):
        self.pages.setCurrentIndex(i)
        self.page_opened(i)
        self.detach.page_chosen(i)

    def page_opened(self, i):
        """A page came on the screen, here or in its own window: bring it up to date."""

    def contextMenuEvent(self, ev):
        self.detach.context_menu(self, ev)

    def _profile_optics(self):
        """The light path that is saved in a profile, None where a setup has none."""
        return None

    def _show_state(self, kind: str, words: str) -> None:
        if (kind, words) != getattr(self, "_state_shown", None):
            self._state_shown = (kind, words)
            self.state_dot.set_status(kind, words)

    def _show_clock(self, seconds: float) -> None:
        s = int(seconds)
        self.clock.setText(f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}")

    def _new_log_entries(self) -> bool:
        """Errors in the log go to the problem strip as well."""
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
        lay.addWidget(QtWidgets.QLabel(f"pyRIS {rig_name(self.cfg)}".strip() + simulated))
        self.state_dot = StatusDot("idle", "Idle")
        lay.addWidget(self.state_dot)
        self.rec_name = theme.RecordingName()
        lay.addWidget(self.rec_name)
        self.counter = theme.label("", "numbers")
        lay.addWidget(self.counter)
        lay.addStretch(1)
        self.resources = ResourcesBar(lambda: recording_folders(self.cfg) if self.cfg.get("save_folder") else [])
        lay.addWidget(self.resources)
        lay.addSpacing(SIZE["padding"])
        lay.addWidget(theme.label("Profile"))
        self.profile_btn = QtWidgets.QPushButton()
        self.profile_btn.setToolTip("Save all settings under a name, or change to the settings of another profile")
        menu = QtWidgets.QMenu(self.profile_btn)
        self.update_action = menu.addAction(icon("floppy-disk"), "", self._update_profile)
        menu.addAction("Save as new profile…", self._save_as_profile)
        menu.addSeparator()
        self.switch_action = menu.addAction("Open another profile or user…", self._switch_profile)
        self.theme_menu = menu.addMenu("Theme")
        for name, t in theme.THEMES.items():
            a = self.theme_menu.addAction(theme.theme_icon(name), t["title"], lambda n=name: self._choose_theme(n))
            a.setCheckable(True)
            a.setData(name)
        self.profile_btn.setMenu(menu)
        lay.addWidget(self.profile_btn)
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
        self.live_btn = QtWidgets.QPushButton("Live")
        self.live_btn.setIcon(icon("crosshair"))
        self.live_btn.setToolTip(self.LIVE_TIP)
        self.stop_btn = QtWidgets.QPushButton("Stop")
        self.stop_btn.setIcon(icon("stop"))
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

    def _flash(self, msg, ms=8000):
        """A short note next to the buttons, for things that are not problems (also in Devices, Log)."""
        self.state_label.setText(msg)
        self._flash_timer.start(ms)

    def state_shown(self) -> tuple[str, str]:
        """(status kind, words) as in the top bar."""
        return getattr(self, "_state_shown", None) or ("idle", "Starting")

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

    def _save_folder_tip(self, movie, settings):
        return (f"Gets only the movies ({movie}) with their settings ({settings}).\nEverything else about a recording is in "
                f"{records_folder(self.cfg)} (Settings, General).")

    def _group(self, title):
        g = theme.Panel(title)
        g.body.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.left.addWidget(g)
        return g

    def _stop(self):
        if self.engine.state == "recording" and self.engine.job:
            if StopDialog(self.frames_saved(), self).exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return
        self.engine.stop()
        self.engine.make_safe()

    def _error(self, error):
        self._problem(error)

    def _profile_changed(self) -> bool:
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
        self.profile_btn.setText((shown + (" (changed)" if self._profile_changed() else "")) if name else "None")
        self.update_action.setText(f"Update {shown} with the present settings" if name else "Update profile")
        self.update_action.setEnabled(bool(name))
        self.switch_action.setEnabled(self.engine.state in ("idle", "live"))
        self.theme_menu.setEnabled(bool(name) and self.engine.state in ("idle", "live"))  # it belongs to a user
        for a in self.theme_menu.actions():
            a.setChecked(a.data() == theme.worn())

    def _store_profile(self, name) -> bool:
        try:
            self._params()
            self.detach.store()
            profiles.save(name, self.cfg, self._profile_optics())
        except Exception as error:
            self._problem(f"Profile {profiles.title(name)} could not be saved: {error}")
            return False
        self.cfg["_profile"] = name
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
        """Of the present user, or of a new one if none is chosen."""
        user, path = profiles.split(self.cfg.get("_profile") or "")[0], self.cfg.get("_path")
        try:
            name = ask_name(self, "Save as new profile", path, user) if user else NewUser(self, path, preview=False).ask()
        except OSError as error:
            self._problem(f"The user could not be made: {error}")
            return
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

    def _choose_theme(self, name: str) -> None:
        """It is kept for the user on all setups. Plots and pictures have their colours from when they were made, so the window opens again."""
        profile, path = self.cfg["_profile"], self.cfg.get("_path")
        user, root = profiles.split(profile)[0], users.folder(path)
        self._show_profile()  # the tick stays at the theme that is seen
        try:
            if name != theme.known(users.theme(user, root)):
                users.save(user, name, root)
        except OSError as error:
            self._problem(f"The theme could not be saved: {error}")
            return
        if name == theme.worn():
            return
        words = f"{theme.THEMES[name]['title']} is the theme of {user} now, on every setup."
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

    def _keep_changes(self) -> bool:
        """Before closing: ask what to do with settings that are not in the profile. False: stay open."""
        name = self.cfg["_profile"]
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

    def may_close(self, recording_asked=False) -> bool:
        """Ask what has to be asked before closing. False: stay open."""
        touring = getattr(getattr(self.engine, "tour", None), "busy", "")  # on the way between two recordings
        if (self.engine.state == "recording" or touring) and not recording_asked:
            if QtWidgets.QMessageBox.question(self, "Recording", "A recording is running. Stop it and quit?") != \
                    QtWidgets.QMessageBox.StandardButton.Yes:
                return False
        self._may_close = not self.cfg.get("_profile") or self._keep_changes()
        return self._may_close

    def begin_end(self) -> Checklist:
        """First part of closing, in the thread of the window. The rest is done by the engine with the checklist."""
        self.ending = True
        if self.startup_panel is not None:
            self.startup_panel.leave(self)
        self.setEnabled(False)
        self.timer.stop()
        self.detach.store()
        self.detach.end()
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
            shut_down([self])
        ev.accept()
        if self in self.open_windows:
            self.open_windows.discard(self)
            self.closed.emit()
