"""Several setups on one computer in one window (rigs/<setup>/A, B, ...): an overview to start them together, and for
each setup its own page, which is the whole usual window with its own engine.

The setups do not know of each other: own processes, own board and clock, own files and stack IDs. Only the space on a
shared drive is counted together. Started together means one after the other within about a second, not on the same clock.
"""

from __future__ import annotations

import math

from PySide6 import QtCore, QtWidgets

from ..engine import journal, profiles, users
from ..engine.config import load_config, top_count
from ..engine.engine import Engine
from ..engine.files import camera_folder, check_disks, recording_folders, records_folder, shared_drives
from ..engine.timing import move_roi
from ..rigs import beside_problems, unit_problems
from labstyle import SIZE, icon, set_kind

from . import backup_panel, theme
from .detach import Detacher, FewPages, OwnPlace, mark, seen
from .devices_page import StopDialog
from .image_panel import ImagePanel
from .main_window import MainWindow
from .problem_strip import ProblemStrip
from .report_window import RequestButton
from .resources_bar import ResourcesBar
from .shutdown_panel import shut_down
from .startup_panel import opened, start_up


class _Tile(QtWidgets.QFrame):
    """One setup in the overview: chosen or not, its state in words, its image."""

    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.setProperty("kind", "panel")
        mark(self, f"Setup {name}")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        lay.setSpacing(SIZE["gap"])
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(2 * SIZE["gap"])
        self.box = QtWidgets.QCheckBox(f"Setup {name}")
        self.box.setChecked(True)
        self.box.setToolTip("Included when Record, Live or Stop is pressed here")
        self.dot = theme.StateDot("busy", "Starting")
        self.name_label = theme.RecordingName()
        self.facts = theme.ElidedLabel(kind="secondary")
        self.facts.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.box)
        row.addWidget(self.dot)
        row.addWidget(self.name_label)
        row.addWidget(self.facts, 1)
        lay.addLayout(row)
        # with its contrast beside the image, which gives the image more height; the name is in the row above
        self.panel = ImagePanel("", vertical_lut=True)
        self.panel.detachable = False  # all of this is
        self.panel.title.hide()
        self.panel.info.hide()
        self.panel.vb.setMouseEnabled(False, False)
        self.panel.vb.setMenuEnabled(False)
        lay.addWidget(self.panel, 1)
        self.disk = theme.Status(short=True)
        lay.addWidget(self.disk)
        self.problem = theme.Status(short=True)
        lay.addWidget(self.problem)
        row = QtWidgets.QHBoxLayout()  # the footer of the setup's own page in one line
        row.setSpacing(2 * SIZE["gap"])
        self.progress = QtWidgets.QProgressBar()
        self.progress.setTextVisible(False)
        self.frames = theme.label("", "numbers")
        self.frames.setToolTip("Frames written to disk, of all frames of the recording")
        self.dropped = theme.Status()
        self.dropped.setToolTip("Frames the camera made that did not arrive, or triggers that gave no frame")
        self.queue = theme.label("")
        self.queue.setToolTip("Frames waiting in memory to be written")
        row.addWidget(self.progress, 1)
        for x in (self.frames, self.dropped, self.queue):
            row.addWidget(x)
        lay.addLayout(row)
        self._shown = None
        self._said_lost = None
        self.moving = None  # the region that is being moved

    def start_move(self, win: MainWindow) -> None:
        roi = win.begin_region_move()
        if roi is None:
            return
        self.moving = roi
        binning = win.cfg["acquisition"]["binning"]

        def place(x, y):
            self.moving = move_roi(roi, x, y, win.engine.sensor, binning)
            return self.moving.x0, self.moving.y0
        self.panel.start_region_move(roi.as_list(), place)

    def end_move(self, win: MainWindow, live_again: bool = True) -> None:
        if self.moving is not None:
            roi, self.moving = self.moving, None
            self.panel.stop_roi_drawing()
            win.end_region_move(roi, live_again)

    def main_panel(self, win: MainWindow) -> ImagePanel:
        """The panel on the page of the setup that shows the same images."""
        return win.panels[min(win._by_slot, default=0)]

    def update_from(self, win: MainWindow) -> None:
        self.dot.set_status(*win.state_shown())
        self.name_label.set(win.recording, win.rec_name.ids() if win.recording else ())
        self._show_progress(win)
        sched, e = win._sched, win.engine
        mouse = e.session.get("subject_id")
        facts = [f"Subject {mouse}" if mouse else "No subject ID"]
        if self.moving is not None:
            r = self.moving
            facts.append(f"Region {r.width} x {r.height} at {r.x0}, {r.y0}: drag the box")
        elif sched is not None:
            a = win.cfg["acquisition"]
            size = (a.get("roi") or (0, 0, e.sensor.width, e.sensor.height))[2:]
            facts += [f"{sched.fps:.1f} Hz, {sched.light_s * 1e3:.1f} ms",
                      f"{size[0] // a['binning']} x {size[1] // a['binning']} px", f"{win.duration.value():g} s"]
        self.facts.setText("  ·  ".join(facts))
        text = win.problem_text()
        self.problem.setVisible(bool(text))
        if text and text != self.problem.text():
            self.problem.set("error", text)
        main = self.main_panel(win)
        self.panel.set_channel(main.channel, main.color)
        size = (e.sensor.width, e.sensor.height)
        if self.panel.sensor_size != size:
            self.panel.set_sensor_size(*size)
        self.panel.set_top_count(top_count(win.cfg))
        a = win.cfg["acquisition"]
        self.panel.set_region(a.get("roi"))
        slot = min(win._by_slot, default=0)
        self.panel.set_mark(win.mark_of(slot))
        frame = win._last_frames.get(slot)
        if frame is None and self._shown is not None:  # not saved, and no new images come
            self._shown = None
            self.panel.clear_frame()
        roi, b = a.get("roi") or (0, 0, *size), a["binning"]
        if frame is None or frame is self._shown or frame.shape != (roi[3] // b, roi[2] // b):
            return
        self._shown = frame
        self.panel.show_frame(frame, roi, b)

    def _show_progress(self, win: MainWindow) -> None:
        """Of the running or the last recording; empty before the first one and in Live."""
        on = bool(win.recording)
        self.progress.setMaximum(max(1, win.progress.maximum()))
        self.progress.setValue(win.progress.value() if on else 0)
        self.frames.setText(win.f_frames.text() if on else "–")
        lost = win.f_dropped.text().split()[0] if on else ""
        said = ("error" if lost not in ("0", "–") else "ok", f"{lost} dropped") if on else ("idle", "– dropped")
        if said != self._said_lost:
            self._said_lost = said
            self.dropped.set(*said)
        self.queue.setText(f"queue {win.f_queue.text().split()[0]}" if on else "queue –")


class UnitsWindow(FewPages, QtWidgets.QMainWindow):
    """Widefield setups. Those of another kind have a subclass with their own overview (vrcontrol/units_window.py)."""

    TILE = _Tile
    SHARED_VR = True  # one view VR controller for all of them
    ALL = "All setups"  # the tab of the overview
    PAGES = (ALL,)  # of its own; each setup has a whole window with pages

    @staticmethod
    def units_of(rig) -> dict:
        return rig.units

    @staticmethod
    def words(name: str) -> str:
        """What one of them is called."""
        return f"Setup {name}"

    def __init__(self, rig, simulate: bool, user: str | None = None, step=lambda words: None):
        """step: told what begins. user: each setup opens with the profile of this user ("": of no user); None: with what it had last."""
        super().__init__()
        self.rig, self.simulate = rig, simulate
        self.units = self.units_of(rig)  # name -> rig file
        self.setWindowTitle(f"pyRIS {rig.id}")
        self.resize(1700, 1000)
        self.place = OwnPlace(self, rig.id, profiles.split(user or "")[0], users.folder(rig.path))  # the profiles are those of the single setups
        self._closing = self._closed_all = False
        self.guests: list = []  # windows of the view VR controller, which all setups have together
        self.vr_page = None
        self.wins: dict[str, MainWindow] = {}
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer = QtWidgets.QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        bar = QtWidgets.QFrame()
        bar.setProperty("kind", "bar")
        row = QtWidgets.QHBoxLayout(bar)
        row.setContentsMargins(SIZE["padding"], 0, SIZE["padding"], 0)
        self.tabs = theme.Tabs()
        row.addWidget(self.tabs)
        row.addStretch(1)
        self.resources = ResourcesBar(lambda: list(dict.fromkeys(f for w in self.wins.values() if w.cfg.get("save_folder")
                                                                   for f in recording_folders(w.cfg))))
        row.addWidget(self.resources)
        row.addSpacing(SIZE["padding"])
        self.title = QtWidgets.QLabel(f"pyRIS {rig.id}" + (" (simulated)" if simulate else ""))
        row.addWidget(self.title)
        self.request_btn = RequestButton(lambda: next((w.cfg for w in self.wins.values()), None))
        row.addWidget(self.request_btn)
        outer.addWidget(bar)
        self.pages = QtWidgets.QStackedWidget()
        outer.addWidget(self.pages, 1)
        self.tiles = {name: self.TILE(name) for name in self.units}
        self.pages.addWidget(self._build_overview())
        self.detach = Detacher(self, self.place.display)
        QtCore.QTimer.singleShot(0, self.detach, self._restore)
        self.tabs.addTab(self.ALL)
        for name in self.units:
            self.tabs.addTab(self.words(name))
            step(self.words(name))
            self._open_or_plain(name, self._profile_of(user, self.units[name]))
        self.tabs.currentChanged.connect(self._tab_changed)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(100)

    def _restore(self) -> None:
        if self.isWindow():  # otherwise its parts are those of the window around it
            self.detach.restore()

    def problem_text(self) -> str:
        return "" if self.problems.isHidden() else self._last_problem

    def _build_overview(self):
        w = QtWidgets.QWidget()
        gap = SIZE["gap"]
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(gap, gap, gap, gap)
        lay.setSpacing(gap)
        self.problems = ProblemStrip()
        lay.addWidget(self.problems)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(gap)
        self.rec_btn = QtWidgets.QPushButton("Record")
        set_kind(self.rec_btn, "primary")
        self.rec_btn.setIcon(icon("record", "on_accent"))
        self.rec_btn.setToolTip("Record with every ticked setup, each with its own settings and its own stack ID")
        self.live_btn = QtWidgets.QPushButton("Live")
        self.live_btn.setIcon(icon("crosshair"))
        self.live_btn.setToolTip("Live view of every ticked setup; nothing is saved")
        self.stop_btn = QtWidgets.QPushButton("Stop")
        self.stop_btn.setIcon(icon("stop"))
        self.stop_btn.setToolTip("Stop every ticked setup")
        self.copy_btn = QtWidgets.QPushButton("Copy settings")
        self.copy_btn.setToolTip("Copy the Imaging page of one setup to the other ticked setups: timing, channels, region "
                                 "and duration.\nSave folder, subject ID, note and everything on the other pages "
                                 "stay as they are.")
        menu = QtWidgets.QMenu(self.copy_btn)
        for name in self.units:
            menu.addAction(f"From setup {name} to the other ticked setups", lambda n=name: self._copy_settings(n))
        menu.addSeparator()
        self.undo_action = menu.addAction("Undo the last copy", self._undo_copy)
        self.undo_action.setEnabled(False)
        self._before_copy = {}  # setup: (its page, its settings)
        self.copy_btn.setMenu(menu)
        self.move_btn = QtWidgets.QPushButton("Move regions")
        self.move_btn.setCheckable(True)
        self.move_btn.setToolTip("Drag the recording region of each ticked setup to its place; the size stays. Live shows "
                                 "the whole sensor meanwhile.\nPress again to use the regions.")
        self.move_btn.toggled.connect(self._move_regions)
        self.note = theme.ElidedLabel()
        self._note_timer = QtCore.QTimer(self, singleShot=True)
        self._note_timer.timeout.connect(self.note.clear)
        self.auto = QtWidgets.QCheckBox("Auto contrast")
        self.auto.setToolTip("For all setups, here and on their pages")
        self.disk = theme.Status(short=True)
        for b, do in ((self.rec_btn, self._record), (self.live_btn, self._live), (self.stop_btn, self._stop)):
            b.clicked.connect(do)
            row.addWidget(b)
        self.auto.toggled.connect(self._auto_contrast)
        row.addWidget(self.copy_btn)
        row.addWidget(self.move_btn)
        row.addWidget(self.auto)
        row.addWidget(self.disk, 1)
        row.addWidget(self.note, 1)
        lay.addLayout(row)
        grid = QtWidgets.QGridLayout()
        grid.setSpacing(gap)
        columns = math.ceil(math.sqrt(len(self.tiles)))
        for i, tile in enumerate(self.tiles.values()):
            tile.box.toggled.connect(self._show_disk)
            tile.panel.color_chosen.connect(lambda suffix, color, n=tile.name: self.wins[n]._color_chosen(suffix, color))
            grid.addWidget(tile, i // columns, i % columns)
            grid.setRowStretch(i // columns, 1)  # all the same size, whatever each of them asks for
            grid.setColumnStretch(i % columns, 1)
        lay.addLayout(grid, 1)
        return w

    # ------------------------------------------------------------------ the setups
    def _open(self, name: str, profile: str) -> None:
        """Start the engine and the page of one setup, the first time or again with another profile."""
        path = self.units[name]
        cfg = profiles.load(profile, path) if profile else load_config(path)
        cfg["_simulate"] = self.simulate
        profiles.remember(profile, path)
        win = self.new_page(name, cfg)
        win.setParent(self.pages, QtCore.Qt.WindowType.Widget)  # both at once: Qt works out the style of the whole page each time
        win.resources.hide()  # it is above the pages, for all setups
        at = 1 + list(self.units).index(name)
        self.wins[name] = win
        self.pages.insertWidget(at, win)
        win.closed.connect(lambda: self._closed(name))
        if self.SHARED_VR and getattr(win, "vr", None) is not None:
            win.vr.share = lambda: (self._vr_page(), name)
        self.page_made(name, win)
        if self.tabs.currentIndex() == at:
            self.pages.setCurrentIndex(at)

    def new_page(self, name: str, cfg: dict):
        """The engine of one setup, and its window."""
        engine = Engine(cfg)
        engine.meanwhile = lambda: self._look_after(name)
        engine.other_needs = lambda: [n for k, w in self.wins.items() if k != name for n in w.engine.still_needs()]
        return MainWindow(engine)

    def _vr_page(self):
        """One for all setups, on the page of the one that is looked at."""
        if self.vr_page is None:
            from .vr.page import VRPage
            self.vr_page = VRPage(self, next(iter(self.wins.values())).cfg, "imaging")
            self.detach.add("VR", self.vr_page)
        return self.vr_page

    def _problem(self, message) -> None:
        self._last_problem = str(message)
        self.problems.add(self._last_problem)

    def page_made(self, name: str, win) -> None:
        self.tiles[name].main_panel(win).copy_contrast(self.tiles[name].panel)

    def _closed(self, name: str) -> None:
        """Another profile was chosen on the page of a setup: only this one starts again."""
        if not self._closing:
            QtCore.QTimer.singleShot(0, lambda: self._reopen(name))

    def _reopen(self, name: str) -> None:
        old = self.wins.pop(name)
        if self.SHARED_VR and getattr(old, "vr", None) is not None:
            old.vr.let_go()
        self.pages.removeWidget(old)
        old.deleteLater()
        profile = old.next_profile if old.next_profile is not None else old.cfg.get("_profile", "")
        self._open_or_plain(name, profile)
        start_up(self.wins[name].windows, self)

    def _profile_of(self, user: str | None, path) -> str:
        if user is None:
            return profiles.last_used(path)
        if user and not profiles.last_of(user, path) and (why := profiles.why_not(user, path)):
            journal.write("INFO", f"{path.parent.name}: opened with the settings of the setup. {why}")
            return ""
        try:
            return profiles.last_of(user, path) or (profiles.create(user, path) if user else "")
        except (OSError, ValueError) as error:
            self._problem(f"{path.parent.name}: the profile of {user} could not be made: {error}")
            return ""

    def _open_or_plain(self, name: str, profile: str) -> None:
        try:
            self._open(name, profile)
        except ValueError as error:
            if not profile:
                raise
            # a damaged profile must not leave the setup without its page
            self._problem(f"{self.words(name)}: {error} It was opened without a profile.")
            self._open(name, "")

    def chosen(self) -> dict:
        return {n: w for n, w in self.wins.items() if self.tiles[n].box.isChecked()}

    def _tab_changed(self, i: int) -> None:
        """The contrast of a setup is the same here and on its page."""
        self._regions_done()
        old = self.pages.currentIndex()
        for at, (name, tile) in enumerate(self.tiles.items(), 1):
            panel = tile.main_panel(self.wins[name])
            if self.wins[name].detach.is_out(panel):  # in its own window it was in use all the time
                tile.panel.copy_contrast(panel)
            elif old == 0:
                panel.copy_contrast(tile.panel)
            elif old == at:
                tile.panel.copy_contrast(panel)
        self.pages.setCurrentIndex(i)

    # ------------------------------------------------------------------ together
    def _move_regions(self, on: bool) -> None:
        if not on:
            for name, tile in self.tiles.items():
                tile.end_move(self.wins[name], self._live_after_move)
            self.move_btn.setText("Move regions")
            self._show_disk()
            return
        for name, w in self.chosen().items():
            if w.engine.state in ("idle", "live"):
                self.tiles[name].start_move(w)
        if any(t.moving is not None for t in self.tiles.values()):
            self.move_btn.setText("Use these regions")
            self._say("Drag each box to its place. Live shows the whole sensor meanwhile.")
        else:
            self.move_btn.setChecked(False)
            self._say("Nothing to move: the ticked setups use the full frame or are recording.")

    _live_after_move = True

    def _regions_done(self, live_again: bool = True) -> None:
        """Whatever is done next uses the regions where the boxes are now."""
        self._live_after_move = live_again
        self.move_btn.setChecked(False)
        self._live_after_move = True

    def _record(self) -> None:
        """All ticked setups or none: what one of them would refuse is found before the first one starts."""
        self._regions_done(live_again=False)
        wins, problems = self.chosen(), []
        if not wins:
            self._problem("No setup is ticked.")
            return
        needs = [n for w in self.wins.values() for n in w.engine.still_needs()]
        for name, w in wins.items():
            if w.engine.state not in ("idle", "live"):
                problems.append(f"Setup {name} is busy ({w.engine.state}).")
                continue
            w._update_timing()
            problems += [f"Setup {name}: {e}" for e in w._sched.errors]
            if w._sched.ok and not w._loads:
                problems.append(f"Setup {name}: no channel is ticked, so nothing would be recorded.")
            try:
                w.engine._require_devices({c["camera"] for c in w._sched.cameras})
            except (RuntimeError, ValueError) as error:
                problems.append(f"Setup {name}: {error}")
            needs += [(camera_folder(w.cfg, c), size) for c, (size, _) in w._loads.items()]
        try:  # the folder is the same for all
            next(iter(wins.values())).engine.check_stack_ids()
        except (RuntimeError, OSError) as error:
            problems.append(str(error))
        full = check_disks(needs, max(float(w.cfg["min_free_disk_gb"]) for w in wins.values()),
                           also=[records_folder(w.cfg) for w in wins.values()], meanwhile=self._look_after)
        if full:
            problems.append(full)
        if problems:
            self._problem("Nothing was started. " + "\n".join(problems))
            return
        unnamed = [n for n, w in wins.items() if not w.engine.session.get("subject_id")]
        if unnamed:
            box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, "No subject",
                                        f"No subject ID is entered for setup {', '.join(unnamed)}, so nothing in these recordings will "
                                        "say whose they are. Record anyway?", parent=self)
            go = box.addButton("Record anyway", QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Cancel", QtWidgets.QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is not go:
                return
        for w in wins.values():
            w._record(asked=True)

    def _live(self) -> None:
        for w in self.chosen().values():
            if w.engine.state == "idle":
                w._live()

    def _stop(self) -> None:
        wins = self.chosen()
        recording = {n: w for n, w in wins.items() if w.engine.state == "recording"}
        if recording:
            done = min(w.frames_saved() for w in recording.values())
            words = f"Setup {', '.join(recording)}: recording. Stop now?"
            if StopDialog(done, self, words).exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return
        for w in wins.values():
            w.nothing_waits()
            if w.engine.state != "idle":
                w.engine.stop()
                w.engine.make_safe()

    def _copy_settings(self, source: str) -> None:
        """All other ticked setups get the Acquire page of this one, or none. Then their regions can be moved."""
        self._regions_done()
        wins = {n: w for n, w in self.chosen().items() if n != source}
        src = self.wins[source]
        problems = [] if wins else [f"No setup other than {source} is ticked."]
        for name, w in {source: src, **wins}.items():
            if w.engine.state == "starting" or name != source and w.engine.state not in ("idle", "live"):
                problems.append(f"Setup {name} is busy ({w.engine.state}).")
            elif not src.same_hardware(w):
                problems.append(f"Setup {name} has another camera, sensor or LEDs than setup {source}.")
        if problems:
            self._problem("No settings were copied. " + "\n".join(problems))
            return
        settings = src.acquire_settings()
        self._before_copy = {n: (w, w.acquire_settings()) for n, w in wins.items()}
        for w in wins.values():
            w.use_acquire_settings(settings)
        self.undo_action.setEnabled(True)
        moving = bool(settings["acquisition"]["roi"])
        self.move_btn.setChecked(moving)
        self._say(f"Settings of setup {source} copied to {', '.join(wins)}."
                  + (" Drag the boxes, then press Use these regions." if moving else ""))

    def _undo_copy(self) -> None:
        self._regions_done()
        # a page that was opened again with another profile has its own settings now
        back = {n: b for n, b in self._before_copy.items() if self.wins.get(n) is b[0]}
        busy = [n for n, (w, _) in back.items() if w.engine.state not in ("idle", "live")]
        if busy:
            self._problem(f"Nothing was undone. Setup {', '.join(busy)} is busy.")
            return
        for w, settings in back.values():
            w.use_acquire_settings(settings)
        self._before_copy = {}
        self.undo_action.setEnabled(False)
        self._say(f"Setup {', '.join(back)} has its earlier settings again." if back else "Nothing to undo.")

    def _say(self, text: str) -> None:
        self.note.setText(text)
        self._note_timer.start(8000)
        self._show_disk()

    def _auto_contrast(self, on: bool) -> None:
        for name, w in self.wins.items():
            for p in [self.tiles[name].panel, *w.panels]:
                if p.auto.isChecked() != on:
                    p.auto.click()

    def _look_after(self, but: str = "") -> None:
        """The recordings of the setups go on while a file server is asked for another one."""
        for name, w in self.wins.items():
            if name != but and w.engine.state == "recording":
                w.engine.poll()

    def _show_disk(self, *_) -> None:
        """Free space: above for the ticked setups together, below each image for the drive of that setup.
        Setups that save to the same drive share its space and its speed."""
        def writers(wins):
            out = {}
            for n, w in wins.items():
                left = {}  # a recording that runs has already used a part of its space
                for folder, size in w.engine.still_needs():
                    left[folder] = left.get(folder, 0) + size
                for c, (size, rate) in getattr(w, "_loads", {}).items():
                    folder = camera_folder(w.cfg, c)
                    out[n, c] = (folder, left.get(folder, 0) if w.engine.state == "recording" else size, rate)
            return out
        # what is ticked, and what records without being ticked
        together = {n: w for n, w in self.wins.items() if self.tiles[n].box.isChecked() or w.engine.state == "recording"}
        limit = min(float(w.cfg["storage"].get("disk_mb_per_s", 1000)) for w in self.wins.values())
        reserve = max(float(w.cfg["min_free_disk_gb"]) for w in self.wins.values()) * 1e9
        use = shared_drives(writers(together), limit)
        for n, w in self.wins.items():
            own = use if n in together else shared_drives(writers({n: w}), limit)
            lines = {d["dev"]: d for (name, _), d in own.items() if name == n}
            kind, text = self._space(lines.values(), reserve)
            self.tiles[n].disk.set(kind, f"{text}  ·  {w.cfg['save_folder']}" if text else "")
        drives = {d["dev"]: d for d in use.values()}
        if not drives:
            self.disk.setText("No setup is ticked.")
            return
        kind, text = self._space(drives.values(), reserve)
        slow = [d for d in drives.values() if d["waits"] > 10e9]
        if slow and kind != "error":
            kind, text = "warning", (f"{slow[0]['rate'] / 1e6:,.0f} MB/s together, but {slow[0]['drive']} writes "
                                     f"{limit:,.0f} MB/s: up to {slow[0]['waits'] / 1e9:,.0f} GB wait in memory, and frames "
                                     "are lost when it is full. Use binning, a smaller region, a lower rate or a second "
                                     f"drive. {text}")
        self.disk.set(kind, text)

    @staticmethod
    def _space(drives, reserve: float) -> tuple[str, str]:
        """(status kind, words) on the free space of these drives."""
        kind, parts = "ok", []
        for d in drives:
            if d["free"] is None:
                kind = "error"
                parts.append(f"{d['drive']} cannot be reached")
                continue
            text = f"{d['drive']} {d['free'] / 1e9:,.0f} GB free"
            if d["free"] - d["need"] < reserve:
                kind = "error"
                text += f", not enough: {d['need'] / 1e9:,.1f} GB needed plus {reserve / 1e9:.0f} GB reserve"
            elif d["rate"] > 0:
                left = (d["free"] - reserve) / d["rate"]
                text += (f", lasts {left / 3600:,.1f} h" if left >= 5400 else f", lasts {left / 60:.1f} min")
                text += f" at {d['rate'] / 1e6:,.0f} MB/s"
            parts.append(text)
        return kind, "  ".join(parts)

    # ------------------------------------------------------------------ timer, end
    def _tick(self) -> None:
        if seen(self.pages.widget(0)):
            for name, w in self.wins.items():
                self.tiles[name].update_from(w)
        self._show_states()
        self.auto.blockSignals(True)  # each setup has its own, this one stands for all
        self.auto.setChecked(all(t.panel.auto.isChecked() for t in self.tiles.values()))
        self.auto.blockSignals(False)
        wins = self.chosen().values()
        states = {w.engine.state for w in wins}
        self.live_btn.setEnabled("idle" in states)
        self.rec_btn.setEnabled(bool(states & {"idle", "live"}))
        self.stop_btn.setEnabled(bool(states - {"idle", "starting"}))
        self._ticks = getattr(self, "_ticks", 0) + 1
        if self._ticks % 10 == 1:
            self._show_disk()

    def _show_states(self) -> None:
        """What the others do is seen on every page."""
        for i, (name, w) in enumerate(zip(self.units, map(self.wins.get, self.units)), 1):
            if w is not None:
                words = w.state_shown()[1]
                text = self.words(name) + (f": {words}" if not words.startswith("Idle") else "")
                if self.tabs.tabText(i) != text:
                    self.tabs.setTabText(i, text)

    def ask_before_closing(self) -> tuple[str, str] | None:
        """(title, question), or None if nothing runs."""
        recording = [n for n, w in self.wins.items() if any(x.engine.state == "recording" for x in w.windows)]
        return ("Recording", f"Setup {', '.join(recording)}: recording. Stop and quit?") if recording else None

    def closeEvent(self, ev) -> None:
        if self._closing or any(w.ending for w in self.wins.values()):  # one is being closed for another profile
            ev.setAccepted(self._closed_all)
            return
        question = self.ask_before_closing()
        if question and QtWidgets.QMessageBox.question(self, *question) != QtWidgets.QMessageBox.StandardButton.Yes:
            ev.ignore()
            return
        if not backup_panel.may_close(self, self.wins.values()):
            ev.ignore()
            return
        self._regions_done(live_again=False)
        # everything is asked before the first one is closed
        if not all(w.may_close(recording_asked=True, backup_asked=True) for w in self.wins.values()):
            for w in self.wins.values():
                w._may_close = False
            ev.ignore()
            return
        if not all(g.may_close() for g in self.guests):
            ev.ignore()
            return
        self._closing = True
        self.detach.store()
        self.detach.end()
        self.place.keep()
        self.timer.stop()
        shut_down([*(x for w in self.wins.values() for x in w.windows), *self.guests], self)
        if self.vr_page is not None:
            self.vr_page.end()
        for w in self.wins.values():
            w.close()
        self._closed_all = True
        ev.accept()


def window_of(rig):
    """The class of the window for this setup, which opens several programs."""
    if rig.beside:
        from .mixed_window import MixedWindow
        return MixedWindow
    return window_class(rig.engine)


def window_class(engine: str):
    if engine == "vrcontrol":
        from .vrcontrol.units_window import VRUnitsWindow
        return VRUnitsWindow
    if engine == "vr":
        from .vr.units_window import VRSceneUnitsWindow
        return VRSceneUnitsWindow
    return UnitsWindow


def start(app, rig, simulate: bool, steps, user: str | None = None, opening=None) -> int:
    """Check that the setups do not share a device, open them, and run until the window is closed. opening: what is seen until then (opening.py)."""
    if not simulate:
        problems = unit_problems({n: load_config(p) for n, p in rig.units.items()}) if rig.units else beside_problems(rig)
        if problems:
            if opening is not None:
                opening.hide()
            QtWidgets.QMessageBox.critical(None, f"pyRIS {rig.id}", "\n".join(problems)
                                           + (f"\nEnter it in {rig.folder}/<setup>/rig.yaml." if rig.units else ""))
            return 1
    steps("modules of the setups loaded")
    win = window_of(rig)(rig, simulate, user, opening.step if opening is not None else lambda words: None)
    steps("windows made, processes of the devices started")
    win.place.open()
    win.show()
    start_up([x for w in win.wins.values() for x in w.windows], win)
    opened(win, steps)
    if opening is not None:
        opening.end()
    return app.exec()
