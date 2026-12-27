"""A new setup, chosen from the devices that pyRIS supports; the same window changes a setup that was made here.

Four pages: what it is, its devices, their lines and ports, and saving. Several kinds can be mixed, such as widefield, two-photon and patch clamp: each is a
program with settings of its own, the first one is the setup and the others are its parts (rigs.py). Devices and lines are asked for one kind after the other.
To a setup whose rig file was written by hand equipment can only be added; its own file is not touched. All that can be chosen comes from drivers/catalogue.py, and
the files are written by engine/newrig.py. No device is opened here.
"""

from __future__ import annotations

import copy
import html
import threading
from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, Panel, set_kind

from .. import rigs as rigs_mod
from ..drivers import NONE, SIMULATED, catalogue, devices, found, lab_devices, needs, ni_models, optional
from ..engine import computer, lightpath, newrig, shared, streams
from ..engine.behaviour import several as several_cameras
from ..engine.config import defaults, installed_cameras, kind_of, load_config
from . import settings_tips, theme
from .device_details import BoardLines, DeviceLines, NeedsWindow, board_hover, hover_in
from .machine_panel import MachinePanel
from .report_window import RequestButton

PAGES = ("Setup", "Devices", "Lines and ports", "Save")
NOT_CHOSEN = "Not chosen yet"
NOT_SET = "Not set, not used"
UNKNOWN = "Not known yet"
NONE_OF_LAB = "None of these is known in this lab. Untick Only hardware of this lab to see all that pyRIS supports."


# engine -> module of the machine that has it (engine/machines.py)
MODULE = {engine: module for module, s in streams.STREAMS.items() for engine in s.engines}


def _words(kind: str) -> str:
    return rigs_mod.program_words(kind)


class RigDialog(QtWidgets.QDialog):
    """After accept(), name is the setup that was saved."""

    def __init__(self, parent=None, path: Path | None = None):
        super().__init__(parent)
        self.path = path  # of the setup to change; None: a new one
        self.name = path.parent.name if path else ""
        self.main = ""  # engine of the setup itself
        self.kind = ""  # the one that is asked for now
        self.cfgs: dict = {}  # engine -> settings, of what is made or changed here: the setup itself first
        self.paths: dict = {}  # engine -> rig file, of those that exist already
        self.kept: dict = {}  # engine -> settings, of what was written by hand and is only compared with
        if path:
            self._read(path)
        self.before = {kind: newrig.wiring(cfg) for kind, cfg in self.cfgs.items()}  # what was checked, if it was
        self.fields = {}  # path of a wire -> (place, input, its status)
        self.wrong = {}  # path of a wire -> what is wrong with what is typed there
        self.on_computer: dict = {}
        self.lines: dict = {}  # kind -> DeviceLines, on the page Devices
        self.board_lines: list = []
        self.models: dict = {}  # kind -> field for the model of its NI board
        self.missing: list = []  # of needs.Missing, of the kind that is asked for
        self.needs_window = None
        self.this_computer = None  # computer.Here, as soon as it is known
        self.setWindowTitle(f"pyRIS: change the setup {self.name}" if path else "pyRIS: new setup")
        self.setMinimumSize(860, 640)
        gap = SIZE["gap"]
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(2 * gap, 2 * gap, 2 * gap, 2 * gap)
        lay.setSpacing(gap)
        self.head = QtWidgets.QLabel()
        self.help = theme.label("", wrap=True)
        lay.addWidget(self.head)
        lay.addWidget(self.help)
        self.pages = QtWidgets.QStackedWidget()
        for make in (self._setup_page, self._devices_page, self._wires_page, self._save_page):
            self.pages.addWidget(make())
        lay.addWidget(self.pages, 1)
        self.msg = theme.Status()
        lay.addWidget(self.msg)
        row = QtWidgets.QHBoxLayout()
        self.cancel_btn, self.back_btn, self.next_btn = (QtWidgets.QPushButton(t) for t in ("Cancel", "Back", "Next"))
        self.cancel_btn.setToolTip("Closes this window. No setup is made or changed")
        self.back_btn.setToolTip("To the page before. What you have entered stays")
        self.next_btn.setToolTip("To the next page. The setup is made on the last one")
        set_kind(self.cancel_btn, "quiet")
        set_kind(self.next_btn, "primary")
        self.next_btn.setDefault(True)
        self.cancel_btn.clicked.connect(self.reject)
        self.back_btn.clicked.connect(self._back)
        self.next_btn.clicked.connect(self._next)
        row.addWidget(self.cancel_btn)
        self.request_btn = RequestButton(words="Not listed? Request it")
        row.addWidget(self.request_btn)
        row.addStretch(1)
        row.addWidget(self.back_btn)
        row.addWidget(self.next_btn)
        lay.addLayout(row)
        self._kinds_changed()
        self._show(0 if path is None or not self.cfgs or self.kept else 1)

    # ------------------------------------------------------------------ the kinds
    @property
    def cfg(self) -> dict | None:
        """The settings of the kind that is asked for now."""
        return self.cfgs.get(self.kind)

    def _read(self, path: Path) -> None:
        for r in rigs_mod.rigs().values():
            if r.setup == self.name:
                folder = r.path.parent.name
                key = folder if r.is_part and folder != kind_of(folder) else r.engine  # widefield-2
                self.paths[key] = r.path
                if r.made:
                    self.cfgs[key] = newrig.read(r.path)
                else:
                    self.kept[key] = load_config(r.path)
        self.main = rigs_mod.read(path).engine
        self.kind = next(iter(self.cfgs), "")

    @property
    def by_hand(self) -> bool:
        """The rig file of the setup was written by hand."""
        return self.main in self.kept

    def _more(self) -> list[str]:
        """The kinds that are ticked beside the first one."""
        return [k for k, (box, _) in self.more.items() if box.isChecked() and k != self.main_kind()]

    def main_kind(self) -> str:
        return self.main or self.engine_box.currentData()

    def _called(self, kind: str) -> str:
        """In words, also of a second one of the same kind."""
        return rigs_mod.program_words(kind, {"called": self.names[kind].text()} if kind in self.names else None)

    def _placing(self) -> dict:
        """How each further kind goes with the setup, see newrig.placing. Those that exist already stay as they are, but for the optical path."""
        own = self.kept.get(self.main)
        recorder = own is not None and any(place == "imaging" for place in streams.named(own, "auxrec").values())
        out = newrig.placing(self.main_kind(), self._more(), recorder)
        for kind in out:
            rig = (self.cfgs.get(kind) or self.kept.get(kind) or {}).get("rig") or {}
            if kind in self.paths:
                out[kind] = ("beside", rig["beside"]) if rig.get("beside") else ("page", rig.get("page"))
            if out[kind][0] == "beside" and kind not in self.kept:
                out[kind] = "beside", self.more[kind][1].currentData() if self._asks_path(kind) else lightpath.SEPARATE
        return out

    def _asks_path(self, kind: str) -> bool:
        return kind_of(kind) in newrig.IMAGING and self.main_kind() in newrig.IMAGING

    def _kinds_changed(self, *_) -> None:
        """What can be ticked depends on the first kind, and the modules of the machine follow."""
        main = self.main_kind()
        for kind, (box, path) in self.more.items():
            box.setVisible(kind != main)
            path.setVisible(kind != main and box.isChecked() and self._asks_path(kind))
        modules = {MODULE[kind_of(k)] for k in (main, *self._more())}
        for module in modules ^ self._ticked:
            if (box := self.machine.boxes[module]).isEnabled():
                box.setChecked(module in modules)
        self._ticked = modules
        self._check()

    def _together(self):
        """The computer for all kinds."""
        sharing = [self.main_kind(), *(k for k, (how, path) in self._placing().items() if how == "beside" and lightpath.path_of(path) == lightpath.SHARED)]
        cfgs = {}
        for kind, cfg in {**self.kept, **self.cfgs}.items():
            hardware = cfg["hardware"]
            usual = hardware.get("usual_camera")
            cfgs[kind] = {**cfg, "hardware": {**hardware, "camera": usual}} if hardware.get("camera") == "auto" and usual else cfg
        return computer.together(list(cfgs.values()), [c for k, c in cfgs.items() if k in sharing])

    def _tabs(self) -> QtWidgets.QTabBar:
        """Which kind is asked for, if there are several."""
        tabs = QtWidgets.QTabBar()
        tabs.setDrawBase(False)
        tabs.setExpanding(False)
        tabs.currentChanged.connect(self._to_kind)
        return tabs

    def _fill_tabs(self) -> None:
        for tabs in self.kind_tabs:
            tabs.blockSignals(True)
            while tabs.count():
                tabs.removeTab(0)
            for kind in self.cfgs:
                tabs.addTab(self._called(kind))
            tabs.setCurrentIndex(list(self.cfgs).index(self.kind))
            tabs.setVisible(len(self.cfgs) > 1)
            tabs.blockSignals(False)

    def _to_kind(self, i: int) -> None:
        kind = list(self.cfgs)[i]
        if self.page == 2 and self.wrong:  # it is said beside the field; leaving it would lose it
            self._fill_tabs()
            return
        self.kind = kind
        self._show(self.page)

    # ------------------------------------------------------------------ pages
    def _scroll(self) -> tuple[QtWidgets.QScrollArea, QtWidgets.QVBoxLayout]:
        area = QtWidgets.QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        inside = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(inside)
        lay.setContentsMargins(0, 0, SIZE["gap"], 0)
        lay.setSpacing(SIZE["gap"])
        area.setWidget(inside)
        return area, lay

    @staticmethod
    def _empty(lay) -> None:
        while lay.count():
            item = lay.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()

    def _setup_page(self):
        page, lay = self._scroll()
        self.engine_box = QtWidgets.QComboBox()
        self.engine_box.setToolTip("What the setup records first of all. Other kinds can be added below")
        for engine, made in rigs_mod.ENGINES.items():
            if made is not None:
                self.engine_box.addItem(_words(engine), engine)
        self.name_edit = QtWidgets.QLineEdit(self.name)
        self.name_edit.setToolTip("A short name for folders and files, without spaces. It cannot be changed later")
        self.name_edit.setPlaceholderText("e.g. rig5-wf-1c")
        own = self.cfgs.get(self.main) or self.kept.get(self.main)
        self.title_edit = QtWidgets.QLineEdit(own["rig"].get("title", "") if own else "")
        self.title_edit.setToolTip("What it says in the start window beside the name")
        self.title_edit.setPlaceholderText("e.g. Widefield, one camera, 470 nm")
        if own:
            self.engine_box.setCurrentIndex(self.engine_box.findData(self.main))
            self.engine_box.setEnabled(False)
            self.name_edit.setEnabled(False)
            self.title_edit.setEnabled(not self.by_hand)
        self.name_edit.textChanged.connect(self._check)
        self.title_edit.textChanged.connect(self._check)
        self.machine = MachinePanel(self.name, own["rig"] if own else None)
        self.machine.setVisible(not self.by_hand)
        self.machine.changed.connect(self._check)
        lay.addWidget(self.machine)
        lay.addWidget(theme.form_field("What it is for", self.engine_box))
        lay.addWidget(self._more_panel())
        lay.addWidget(theme.form_field("Short name, also the name of its folder", self.name_edit))
        lay.addWidget(theme.form_field("Title in the list of setups", self.title_edit))
        lay.addStretch(1)
        return page

    def _more_panel(self) -> Panel:
        """Everything else that this computer records or controls."""
        panel = Panel("Also on this computer")
        panel.setToolTip("Any combination. Each kind has its own devices, lines and settings")
        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(2 * SIZE["gap"])
        grid.setColumnStretch(1, 1)
        self.more = {}  # engine -> (tick box, optical path)
        self._ticked = {MODULE[kind_of(k)] for k in self.paths}  # modules of the kinds; what else is ticked is the user's
        self.names = {}  # engine and number -> what a second one of the same kind is called
        self._more_grid = grid
        for kind in (*(k for k, made in rigs_mod.ENGINES.items() if made is not None), *(k for k in self.paths if k != kind_of(k) and k != self.main)):
            self._more_row(kind)
        panel.body.addLayout(grid)
        self.again_btn = QtWidgets.QPushButton("Add a second one")
        self.again_btn.setToolTip("Another one of the same kind, such as a second widefield microscope, with devices and settings of its own")
        menu = QtWidgets.QMenu(self.again_btn)
        for kind in newrig.AGAIN:
            menu.addAction(_words(kind)).triggered.connect(lambda _=False, k=kind: self.add_again(k))
        self.again_btn.setMenu(menu)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.again_btn)
        row.addStretch(1)
        panel.body.addLayout(row)
        self.engine_box.currentIndexChanged.connect(self._kinds_changed)
        return panel

    def _more_row(self, kind: str) -> None:
        """One kind that can be ticked. kind: an engine, with a number if it is a second one."""
        box, path, r = QtWidgets.QCheckBox(_words(kind)), QtWidgets.QComboBox(), self._more_grid.rowCount()
        path.addItem("Shares the optical path: only one of them at a time", lightpath.SHARED)
        path.addItem("Optical path of its own: both can record at the same time", lightpath.SEPARATE)
        path.setAccessibleName(f"Optical path of {_words(kind)}")
        path.setToolTip("On a shared path the light of one can destroy the detectors of the other. pyRIS then refuses to start one while the other is in use")
        rig = (self.cfgs.get(kind) or self.kept.get(kind) or {}).get("rig") or {}
        if kind in self.paths:
            box.setChecked(True)
            box.setEnabled(False)
            box.setToolTip("Part of this setup already" + (". Its rig file was written by hand and is not changed here" if kind in self.kept else ""))
            path.setCurrentIndex(path.findData(lightpath.path_of(rig.get("beside"))))
            path.setEnabled(kind in self.cfgs)
        self._more_grid.addWidget(box, r, 0)
        self._more_grid.addWidget(path, r, 1)
        if kind != kind_of(kind):
            name = self.names[kind] = QtWidgets.QLineEdit(str(rig.get("called") or ""))
            name.setPlaceholderText("Name, e.g. Left microscope")
            name.setAccessibleName(f"Name of {_words(kind)}")
            name.setToolTip("Tells two microscopes of the same kind apart in pyRIS")
            name.setEnabled(kind not in self.kept)
            name.textChanged.connect(self._check)
            self._more_grid.addWidget(name, r, 2)
        self.more[kind] = box, path
        box.toggled.connect(self._kinds_changed)
        path.currentIndexChanged.connect(self._check)

    def add_again(self, kind: str) -> str:
        """Another one of this kind: its key, for example widefield-2. Empty: there are nine already."""
        for n in range(2, 10):
            if (key := f"{kind}-{n}") not in self.more:
                self._more_row(key)
                self.more[key][0].setChecked(True)
                return key
        return ""

    def _devices_page(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.kind_tabs = [self._tabs(), self._tabs()]
        lay.addWidget(self.kind_tabs[0])
        lay.addWidget(self._lab_box())
        self.devices_area, self.devices_lay = self._scroll()
        lay.addWidget(self.devices_area, 1)
        lay.addWidget(self._computer_panel())  # below the list, so that it is seen while devices are chosen
        return page

    def _lab_box(self) -> QtWidgets.QCheckBox:
        """On whenever the lab-config says what the lab has."""
        self.lab = lab_devices.of_lab()
        self.lab_box = QtWidgets.QCheckBox("Only hardware of this lab")
        self.lab_box.setEnabled(bool(self.lab.devices))
        self.lab_box.setChecked(bool(self.lab.devices))
        tip = ("From the lab-config: the devices of the lab's setups, and the list devices in pyris/rigs/lab.yaml. Without the tick all that pyRIS supports is shown"
               if self.lab.devices else "The lab-config of this computer does not say what your lab has, so all that pyRIS supports is shown. "
               "Enter the list devices in its pyris/rigs/lab.yaml")
        self.lab_box.setToolTip("<qt>" + "<br>".join(html.escape(words) for words in (tip, *self.lab.problems)) + "</qt>")
        self.lab_box.toggled.connect(lambda _on: self._refill())
        return self.lab_box

    def _offered(self, known: list) -> list:
        return [d for d in known if self.lab.has(d.id)] if self.lab_box.isChecked() else known

    # ------------------------------------------------------------------ the computer for these devices
    def _computer_panel(self) -> Panel:
        panel = Panel("Recommended computer")
        panel.setToolTip("For all devices of this setup on this computer together, at their highest speed. Nothing is refused because of it")
        self.no_camera = theme.label("Shown when the camera is chosen.")
        panel.body.addWidget(self.no_camera)
        self.computer_table = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(self.computer_table)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(2 * SIZE["gap"])
        grid.setVerticalSpacing(4)
        for c, stretch in enumerate((2, 5, 4)):
            grid.setColumnStretch(c, stretch)
        for c, words in enumerate(("Recommended", "This computer"), 1):
            grid.addWidget(theme.label(words), 0, c)
        self.computer_rows = []
        for r in range(1, 4):
            row = theme.label(), QtWidgets.QLabel(), theme.Status("busy", "")
            for c, w in enumerate(row):
                grid.addWidget(w, r, c)
            self.computer_rows.append(row)
        panel.body.addWidget(self.computer_table)
        self._in_thread(computer.here, self._know_computer, "this computer")
        return panel

    def _know_computer(self, here):
        self.this_computer = here or computer.Here()
        if self.cfg is not None:
            self._recommend()

    def _recommend(self):
        wanted = self._together()
        self.no_camera.setVisible(wanted is None)
        self.computer_table.setVisible(wanted is not None)
        if wanted is None:
            return
        here = self.this_computer.rows(wanted) if self.this_computer else [("busy", "")] * 3
        for (what, words, status), (name, text, why), now in zip(self.computer_rows, wanted.rows, here):
            what.setText(name)
            words.setText(text)
            status.set(*now)
            for w in (what, words):
                w.setToolTip(why)

    def _in_thread(self, ask, take, name: str) -> None:
        """take(what ask() gave), in the thread of the window. None if it failed."""
        out: list = []
        thread = threading.Thread(target=lambda: out.append(ask()), name=name, daemon=True)
        thread.start()
        timer = QtCore.QTimer(self)

        def look():
            if not thread.is_alive():
                timer.stop()
                timer.deleteLater()
                take(out[0] if out else None)
        timer.timeout.connect(look)
        timer.start(50)

    def _wires_page(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(self.kind_tabs[1])
        row = QtWidgets.QHBoxLayout()
        self.look_btn = QtWidgets.QPushButton("Look on this computer")
        self.look_btn.setToolTip("Lists the NI boards and COM ports of this computer as choices. Nothing is opened or switched")
        self.look_btn.clicked.connect(self._look)
        self.found = theme.Status()
        row.addWidget(self.look_btn)
        row.addWidget(self.found, 1)
        lay.addLayout(row)
        self.boards = theme.Status("warning", "")  # two kinds on one board
        lay.addWidget(self.boards)
        area, self.wires_lay = self._scroll()
        lay.addWidget(area, 1)
        return page

    def _save_page(self):
        area, lay = self._scroll()
        self.where = theme.label("", wrap=True)
        self.here_box = QtWidgets.QCheckBox("This computer belongs to the setup")
        self.here_box.setToolTip("pyRIS then selects the setup here by itself. The name of the computer goes into the lab's private settings")
        self.private = theme.label("", wrap=True)
        self.checked_box = QtWidgets.QCheckBox("I have checked these lines and ports at the setup: pyRIS may use its hardware")
        self.checked_box.setToolTip("Without the tick pyRIS works with simulated devices only, so that a wrong line does no harm")
        self.checked_box.toggled.connect(self._check)
        self.todo = theme.StatusList()
        for w in (self.where, self.here_box, self.private, self.checked_box, self.todo):
            lay.addWidget(w)
        lay.addStretch(1)
        return area

    # ------------------------------------------------------------------ steps
    @property
    def page(self) -> int:
        return self.pages.currentIndex()

    def _show(self, page: int) -> None:
        self.pages.setCurrentIndex(page)
        self.head.setText(f"{page + 1} of {len(PAGES)}: {PAGES[page]}")
        self.help.setText(("Everything can be changed later, except the first kind and the short name. Equipment can be added at any time.",
                           "Choose the hardware from what pyRIS supports. What you do not know yet can stay open.",
                           "Enter only what you know. What is empty is shown as not set, and pyRIS does not use it.",
                           "")[page])
        self.help.setVisible(bool(self.help.text()))
        self.back_btn.setEnabled(page > 0)
        if page in (1, 2):
            self._fill_tabs()
        self.next_btn.setText("Next" if page < len(PAGES) - 1 else "Save setup")
        if page == 1:
            self._fill_devices()
        elif page == 2:
            self._fill_wires()
        elif page == 3:
            self._fill_save()
        self._check()

    def _back(self):
        """One kind after the other, then the page before."""
        kinds, page = list(self.cfgs), self.page
        if page in (1, 2) and self.kind != kinds[0]:
            self.kind = kinds[kinds.index(self.kind) - 1]
        else:
            page, self.kind = page - 1, kinds[-1] if page > 1 else kinds[0]
        self._show(page)

    def _next(self):
        kinds, page = list(self.cfgs), self.page
        if page == 0:
            self._take_setup()
            page, self.kind = 1, next(iter(self.cfgs))
        elif page in (1, 2) and self.kind != kinds[-1]:
            self.kind = kinds[kinds.index(self.kind) + 1]
        elif page < len(PAGES) - 1:
            page, self.kind = page + 1, kinds[0]
        else:
            return self._save()
        self._show(page)

    def _take_setup(self) -> None:
        """What the first page says: the setup itself, and a part for each further kind."""
        main, placing, old = self.main_kind(), self._placing(), self.cfgs
        self.name = self.name_edit.text().strip()
        title = self.title_edit.text().strip()
        self.cfgs = {k: old.get(k) or newrig.empty(kind_of(k)) for k in (main, *placing) if k not in self.kept}
        for kind, cfg in self.cfgs.items():
            rig = cfg["rig"]
            if kind == main:
                rig["title"] = title
                for key, value in self.machine.about().items():
                    rig.pop(key, None)
                    if value is not None:
                        rig[key] = value
            else:
                how, value = placing[kind]
                rig.update({"title": rig["title"] or f"{title}: {self._called(kind)}", how: value})
                rig.pop("page" if how == "beside" else "beside", None)
                rig.pop("called", None)
                if kind in self.names and self.names[kind].text().strip():
                    rig["called"] = self.names[kind].text().strip()

    def _check(self, *_) -> None:
        """Whether the page can be left, and why not."""
        problem = ""
        if self.page == 0:
            name, title = self.name_edit.text().strip(), self.title_edit.text().strip()
            problem = "" if self.path else newrig.check_name(name, rigs_mod.RIG_FOLDER)
            quiet = not name  # nothing was typed yet
            called = [self._called(k) for k in (self.main_kind(), *self._more())]
            twice = next((c for c in called if called.count(c) > 1), "")
            named = f"Two are called {twice}. Give each its own name." if twice else next(filter(None, (newrig.check_public(c) for c in called)), "")
            if self.by_hand:
                if not self.cfgs and not set(self._more()) - set(self.kept):
                    quiet, problem = True, "Tick what is new."
                self.next_btn.setEnabled(not (problem or named))
                self.msg.set("error", named) if named else self.msg.clear()
                return
            if not problem and named:
                quiet, problem = False, named
            if not problem:
                quiet, problem = not title, "Enter a title." if not title else newrig.check_public(title)
            if not problem:
                quiet, problem = False, self.machine.wrong()
            self.next_btn.setEnabled(not problem)
            self.msg.set("error", problem) if problem and not quiet else self.msg.clear()
            return
        if self.page == 2 and self.wrong:
            problem = f"{len(self.wrong)} {'entry' if len(self.wrong) == 1 else 'entries'} cannot be used: see beside the fields."
        elif self.page == 2:
            all_ = {self._called(k): c for k, c in {**self.kept, **self.cfgs}.items()}
            wrong = catalogue.problems(self.cfg) + (catalogue.clashes(all_) if self._last_kind() else [])
            problem = wrong[0] if wrong else ""
            boards = catalogue.same_boards(all_)
            self.boards.setVisible(bool(boards))
            self.boards.setText(" ".join(boards))
        self.next_btn.setEnabled(not problem)
        self.msg.set("error", problem) if problem else self.msg.clear()

    def _last_kind(self) -> bool:
        """Nothing more is asked after this one: before, a line that two kinds have can still be changed at the other one."""
        return self.kind == list(self.cfgs)[-1]

    # ------------------------------------------------------------------ devices
    def _fill_devices(self):
        self._empty(self.devices_lay)
        self.lines, self.models = {}, {}
        engine = self.cfg["rig"]["engine"]
        known = catalogue.for_engine(engine)
        for kind in catalogue.engine_kinds(engine):
            self.devices_lay.addWidget(self._kind_panel(kind, known[kind]))
        for kind in ("led", "signal"):
            if known.get(kind):
                self.devices_lay.addWidget(self._entries_panel(kind, known[kind]))
        self.devices_lay.addStretch(1)
        self._recommend()
        self._show_needs()

    def _kind_panel(self, kind, known) -> Panel:
        panel = Panel(catalogue.kind_name(kind))
        box = QtWidgets.QComboBox()
        box.setObjectName(f"device {kind}")
        box.setToolTip("Choose the model of this setup. What pyRIS knows about it is filled in")
        opto = kind == "laser" and "opto" in self.cfg["hardware"]
        box.addItem("None" if optional(defaults(self.cfg["rig"]["engine"])["hardware"], kind) else NOT_CHOSEN, "")
        if opto:
            box.addItem("None: no opto stimulation", None)
        offered = self._offered(known)
        for d in offered:
            box.addItem(d.words, d.id)
        now = self.cfg["hardware"][kind]
        if opto and not self.cfg["hardware"]["opto"]:
            box.setCurrentIndex(1)
        elif now not in (SIMULATED, NONE):
            if box.findData(now) < 0:  # not of this lab; or chosen in the settings: found automatically, or a driver alone
                box.addItem(devices()[now].words if now in devices() else now, now)
            box.setCurrentIndex(box.findData(now))
        hover_in(box)
        what = self.lines[kind] = DeviceLines(lambda: self.cfg)
        what.show_device(box.currentData())
        box.currentIndexChanged.connect(lambda _i: self._choose(kind, box))
        panel.body.addWidget(box)
        panel.body.addWidget(self._model_field(kind))
        panel.body.addWidget(what)
        if known and not offered:
            panel.body.addWidget(theme.label(NONE_OF_LAB, wrap=True))
        if kind == "camera" and self.cfg["rig"]["engine"] == "widefield":
            number = QtWidgets.QComboBox()
            number.setObjectName("number of cameras")
            number.setToolTip("How many cameras of this model record at the same time")
            for n in range(1, newrig.MOST_CAMERAS + 1):
                number.addItem(f"{n} camera" + ("s" if n > 1 else ""), n)
            number.setCurrentIndex(number.findData(len(installed_cameras(self.cfg))))
            number.currentIndexChanged.connect(lambda _i: self._set_cameras(number.currentData()))
            panel.body.addWidget(theme.form_field("How many of them", number))
        return panel

    def _model_field(self, kind) -> QtWidgets.QWidget:
        """Which NI board it will be, so that its rates can be compared with what the other devices need. Only for this window: the setup finds its board by its name."""
        box = QtWidgets.QComboBox()
        box.setObjectName(f"model {kind}")
        box.setToolTip("Which board it will be. pyRIS then compares its rates with what the devices need. The setup finds the board by its name")
        box.addItem("Not known yet", "")
        for model in sorted(ni_models.MODELS):
            box.addItem(f"NI {model}", model)
        box.setCurrentIndex(max(0, box.findData(self.cfg.get("_models", {}).get(kind, ""))))
        box.currentIndexChanged.connect(lambda _i: self._choose_model(kind, box.currentData()))
        field = self.models[kind] = theme.form_field("Model of the NI board", box)
        self._show_model(kind)
        return field

    def _show_model(self, kind) -> None:
        d = devices().get(self.cfg["hardware"].get(kind) or "")
        self.models[kind].setVisible(d is not None and not d.match and (kind, d.driver) in ni_models.TASKS and kind != "digitizer")  # that is the scanner's board

    def _choose_model(self, kind, model) -> None:
        self.cfg.setdefault("_models", {})[kind] = model
        for lines in self.lines.values():
            lines.again()
        self._look_at_needs(kind)

    def _choose(self, kind, box):
        chosen = box.currentData()
        if kind == "laser" and "opto" in self.cfg["hardware"]:
            self.cfg["hardware"]["opto"] = chosen is not None
        newrig.choose(self.cfg, kind, chosen or "")
        self._show_model(kind)
        self.lines[kind].show_device(chosen)
        for lines in self.lines.values():  # opto stimulation, for example, needs more of the board
            lines.again()
        self._recommend()
        self._look_at_needs(kind)

    def _show_needs(self) -> list:
        """What the chosen devices need of each other stands below each of them."""
        self.missing = needs.missing(self.cfg, [c for k, c in {**self.kept, **self.cfgs}.items() if k != self.kind])
        for kind, lines in self.lines.items():
            lines.show_needs([m for m in self.missing if m.kind == kind])
        return self.missing

    def _look_at_needs(self, kind: str) -> None:
        """After a choice: a window says what this device needs, and what another one has lost by it."""
        before = self.missing
        new = [m for m in self._show_needs() if m.kind == kind or m not in before]
        if new:
            # not inside the signal of the list, which is still closing
            QtCore.QTimer.singleShot(0, self, lambda: self._tell_needs(kind, new))

    def _tell_needs(self, kind: str, missing: list) -> None:
        if self.page != 1 or kind not in self.lines or not self.isVisible():
            return
        self.needs_window = NeedsWindow(missing, self)
        self.needs_window.fixed.connect(self._fix)
        self.needs_window.open_below(self.lines[kind])

    def _fix(self, fix) -> None:
        (section, key), value, _ = fix
        self.cfg[section][key] = value
        self._show_needs()

    def _set_cameras(self, n):
        newrig.set_cameras(self.cfg, n)
        self._recommend()

    def _entries_panel(self, kind, known) -> Panel:
        """Light sources, or signals: as many as the setup has."""
        place = catalogue.entry(known[0])[0]
        panel = Panel("Light sources" if kind == "led" else "Signals")
        for i, e in enumerate(self.cfg[place]):
            row = QtWidgets.QHBoxLayout()
            row.addWidget(QtWidgets.QLabel(str(e["name"])), 1)
            row.addWidget(theme.icon_button("trash", f"Take {e['name']} out", lambda i=i: self._remove(place, i), own=False))
            panel.body.addLayout(row)
        if not self.cfg[place]:
            panel.body.addWidget(theme.label(NOT_CHOSEN))
        known = self._offered(known)
        if not known:
            panel.body.addWidget(theme.label(NONE_OF_LAB, wrap=True))
            return panel
        row = QtWidgets.QHBoxLayout()
        box = QtWidgets.QComboBox()
        box.setObjectName(f"add {kind}")
        box.setToolTip("Choose what the setup has, then press Add")
        for d in known:
            box.addItem(d.words, d.id)
        hover_in(box)
        what = self.lines[kind] = DeviceLines(lambda: self.cfg)
        what.show_device(box.currentData())
        box.currentIndexChanged.connect(lambda _i: what.show_device(box.currentData()))
        button = QtWidgets.QPushButton("Add")
        button.setObjectName(f"add {kind} button")
        button.setToolTip("Puts it on the list above. Its line is entered on the next page")
        nm = QtWidgets.QSpinBox()
        nm.setObjectName("wavelength")
        nm.setToolTip("Its colour in nm, as written on the device")
        nm.setRange(300, 1100)
        nm.setSuffix(" nm")
        theme.word_at_lowest(nm, "Wavelength")  # nothing was entered
        nm.setAccessibleName("Wavelength")
        box.currentIndexChanged.connect(lambda _i: nm.setVisible(newrig.asks_wavelength(devices()[box.currentData()])))
        button.clicked.connect(lambda _=False: self._add(box.currentData(), nm.value() if nm.value() > nm.minimum() else None))
        row.addWidget(box, 1)
        row.addWidget(nm)
        nm.setVisible(newrig.asks_wavelength(devices()[box.currentData()]))
        row.addWidget(button)
        panel.body.addLayout(row)
        panel.body.addWidget(what)
        return panel

    def _add(self, device_id, nm=None):
        try:
            newrig.add(self.cfg, devices()[device_id], nm)
        except ValueError as error:
            self.msg.set("warning", str(error))
            return
        kind = devices()[device_id].kind
        before = self.missing
        self._refill()
        if new := [m for m in self.missing if m not in before]:
            QtCore.QTimer.singleShot(0, self, lambda: self._tell_needs(kind, new))

    def _remove(self, place, index):
        newrig.remove(self.cfg, place, index)
        self._refill()

    def _refill(self):
        bar = self.devices_area.verticalScrollBar()
        at = bar.value()
        self._fill_devices()
        self._check()
        QtCore.QTimer.singleShot(0, bar, lambda: bar.setValue(at))

    # ------------------------------------------------------------------ lines and ports
    def _fill_wires(self):
        self._empty(self.wires_lay)
        self.fields, self.wrong, self.board_lines = {}, {}, []
        groups: dict = {}
        for p in catalogue.places(self.cfg):
            groups.setdefault(p.kind, []).append(p)
        for kind, places in groups.items():
            panel = Panel(catalogue.kind_name(kind))
            for note in catalogue.notes(self.cfg, kind):
                panel.body.addWidget(theme.Status("warning", note))
            self.board_lines.append(BoardLines(kind))
            panel.body.addWidget(self.board_lines[-1])
            grid = QtWidgets.QGridLayout()
            grid.setHorizontalSpacing(SIZE["gap"])
            grid.setColumnStretch(0, 3)
            grid.setColumnStretch(1, 4)
            grid.setColumnStretch(2, 3)
            # what is needed comes first; the rest is folded away while there is much of it
            more = [p for p in places if not p.needed]
            for r, p in enumerate(p for p in places if p.needed):
                self._wire_row(grid, r, p)
            panel.body.addLayout(grid)
            if more:
                fold = theme.Fold("Optional")
                rest = QtWidgets.QGridLayout()
                rest.setHorizontalSpacing(SIZE["gap"])
                rest.setColumnStretch(0, 3)
                rest.setColumnStretch(1, 4)
                rest.setColumnStretch(2, 3)
                for r, p in enumerate(more):
                    self._wire_row(rest, r, p)
                fold.body.addLayout(rest)
                fold.caret.setChecked(len(more) == len(places) or any(p.value(self.cfg) is not None for p in more))
                panel.body.addWidget(fold)
            self.wires_lay.addWidget(panel)
        if not groups:
            self.wires_lay.addWidget(theme.label("Choose devices first: there is nothing to enter yet."))
        self.wires_lay.addStretch(1)
        self._look_at_boards()

    def _look_at_boards(self):
        """What the boards that are entered can do for each kind, if this computer has them."""
        for lines in self.board_lines:
            lines.look(self.cfg, self.on_computer.get("about", {}))

    def _fill_names(self, edit, kind):
        """The boards or ports of this computer as choices, with what they are on hover."""
        about = self.on_computer.get("about", {})
        for name in self.on_computer.get(kind, []):
            edit.addItem(name)
            edit.setItemData(edit.count() - 1, board_hover(about.get(name)), QtCore.Qt.ItemDataRole.ToolTipRole)

    def _wire_row(self, grid, r, p):
        value, status = p.value(self.cfg), theme.Status()
        name = theme.label(p.label, "", wrap=True)
        hint = p.wire.hint or settings_tips.tip(p.path)
        name.setToolTip(hint)
        if p.wire.kind == "choice":
            edit = QtWidgets.QComboBox()
            if not p.wire.start:
                edit.addItem(UNKNOWN, None)
            for v, words in p.wire.options:
                edit.addItem(words, v)
            edit.setCurrentIndex(next((i for i in range(edit.count()) if edit.itemData(i) == value), 0))
            edit.currentIndexChanged.connect(lambda _i: self._entered(p, edit.currentData()))
        elif p.wire.kind in ("board", "com"):
            edit = QtWidgets.QComboBox()
            edit.setEditable(True)
            self._fill_names(edit, p.wire.kind)
            edit.setCurrentText("" if value is None else str(value))
            edit.lineEdit().setPlaceholderText(f"e.g. {p.wire.example}")
            edit.currentTextChanged.connect(lambda text: self._entered(p, text))
        else:
            edit = QtWidgets.QLineEdit("" if value is None else str(value))
            if p.wire.example:
                edit.setPlaceholderText(f"e.g. {p.wire.example}")
            edit.textChanged.connect(lambda text: self._entered(p, text))
        edit.setToolTip(hint)
        edit.setAccessibleName(p.label)
        cell = edit
        if p.wire.kind == "file":
            cell = QtWidgets.QWidget()
            row = theme.folder_row(edit, lambda: self._browse(edit))
            row.setContentsMargins(0, 0, 0, 0)
            edit.browse.setToolTip("Choose the file")
            cell.setLayout(row)
        self.fields[p.path] = (p, edit, status)
        for c, w in enumerate((name, cell, status)):
            grid.addWidget(w, r, c)
        self._tell(p)

    def _browse(self, edit):
        file, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Choose the file", edit.text())
        if file:
            edit.setText(file)

    def _entered(self, p, text):
        """Every change is taken at once; what cannot be used is said beside the field and is not kept."""
        self.wrong.pop(p.path, None)
        try:
            newrig.enter(self.cfg, p, text)
        except ValueError as error:
            self.wrong[p.path] = str(error)
        self._tell(p)
        self._look_at_boards()
        if p.wire.kind == "choice" and [q.path for q in catalogue.places(self.cfg)] != list(self.fields) \
                or {q.path: q.needed for q in catalogue.places(self.cfg)} != {q.path: q.needed for q, *_ in self.fields.values()}:
            QtCore.QTimer.singleShot(0, self, self._fill_again)  # another choice needs other lines; not inside the signal of this field
        self._check()

    def _fill_again(self):
        self._fill_wires()
        self._check()

    def _tell(self, p):
        _, edit, status = self.fields[p.path]
        problem = self.wrong.get(p.path, "")
        theme.set_error(edit, bool(problem))
        if problem:
            status.set("error", problem)
        elif p.value(self.cfg) is None:
            status.set("warning" if p.needed else "idle", NOT_SET)
        elif p.wire.start:
            status.set("idle", "Start value: check it")
        else:
            status.set("ok", "Entered")

    def _look(self):
        """In a thread: the drivers may take some seconds to answer."""
        self.look_btn.setEnabled(False)
        self.found.set("busy", "Looking for NI boards and COM ports")
        self._in_thread(found.here, self._looked, "look on this computer")

    def _looked(self, here):
        self.look_btn.setEnabled(True)
        self.on_computer = here or {"board": [], "com": []}
        boards, ports = self.on_computer["board"], self.on_computer["com"]
        self.found.setText(f"NI boards: {', '.join(boards) or 'none'}. COM ports: {', '.join(ports) or 'none'}.")
        for p, edit, _ in self.fields.values():
            if p.wire.kind in ("board", "com"):
                text = edit.currentText()
                edit.blockSignals(True)
                edit.clear()
                self._fill_names(edit, p.wire.kind)
                edit.setCurrentText(text)  # nothing is chosen for the user
                edit.blockSignals(False)
        self._look_at_boards()

    # ------------------------------------------------------------------ save
    def _path(self) -> Path:
        return self.path or rigs_mod.RIG_FOLDER / self.name / "rig.yaml"

    def _fill_save(self):
        path = self._path()
        missing = {k: newrig.not_ready(cfg) for k, cfg in self.cfgs.items()}
        several = len(self.cfgs) > 1
        open_ = [f"{self._called(k)}: {text}" if several else text for k, texts in missing.items() for text in texts]
        complete = [k for k, texts in missing.items() if not texts]
        _, problem = newrig.private_place(path)
        self.where.setText(f"The setup is saved in {path.parent}, as rig.yaml and TODO.md. It is on this computer only. For the other computers of "
                           "the lab, commit this folder and open a pull request.")
        self.here_box.setEnabled(not problem)
        self.here_box.setVisible(not self.by_hand)
        self.private.setText(problem)
        self.private.setVisible(bool(problem))
        if not problem and self.path is not None:
            here = any(r.id == self.name for r in rigs_mod.for_computer(rigs_mod.rigs(), newrig.host()))
            self.here_box.setChecked(here)
            self.here_box.setEnabled(not here)
        self.checked_box.setEnabled(bool(complete))
        self.checked_box.setText("I have checked these lines and ports at the setup: pyRIS may use its hardware" if not several or not open_ else
                                 f"I have checked the lines and ports of {', '.join(map(self._called, complete)) or 'none'}: pyRIS may use this hardware")
        self.checked_box.setChecked(bool(complete) and all(self.cfgs[k]["rig"].get("ready") and newrig.wiring(self.cfgs[k]) == self.before.get(k) for k in complete))
        rows = [("", f"{len(open_)} still open. Until then {'what they belong to' if several else 'the setup'} runs with simulated devices only:")] if open_ else \
            [("ok", "Everything that the devices need is entered.")]
        for k, cfg in self.cfgs.items():
            others = [c for other, c in {**self.kept, **self.cfgs}.items() if other != k]
            rows += [("warning", f"{f'{self._called(k)}: ' if several else ''}{m.title}{f': NI {m.board} does not fit.' if m.board else ' needs:'} {m.words}") for m in needs.missing(cfg, others)]
        self.todo.set_rows(rows + [("warning", text) for text in open_])

    def _save(self):
        cfgs, path = copy.deepcopy(self.cfgs), self._path()
        checked = self.checked_box.isEnabled() and self.checked_box.isChecked()
        whole = self._together() if len({**self.kept, **self.cfgs}) > 1 else None
        if self.path is None and path.parent.exists():  # made meanwhile
            self.msg.set("error", newrig.check_name(self.name, rigs_mod.RIG_FOLDER))
            return
        all_ = {**self.kept, **cfgs}  # the setup itself first
        newrig.tell_boards_apart({self.main_kind(): all_[self.main_kind()], **all_}, [k for k in cfgs if k not in self.paths])
        several_cameras.tell_apart(all_, [k for k in cfgs if k not in self.paths])
        try:
            for kind, cfg in cfgs.items():
                cfg["rig"]["ready"] = checked and not newrig.not_ready(cfg)
                newrig.write(self.paths.get(kind) or (path if kind == self.main_kind() else path.parent / kind / "rig.yaml"), cfg, whole)
                self.path = path  # saved: another try after an error below changes it
            if not self.by_hand:
                newrig.write_private(path, self.here_box.isEnabled() and self.here_box.isChecked())
            if self.machine.listener and self.machine.root:
                shared.enter(all_[self.main_kind()]["rig"]["machine"]["of"], self.machine.root)
                shared.tell_in_thread(path)
        except (OSError, ValueError) as error:
            self.msg.set("error", f"Not everything could be saved: {error}")
            return
        self.accept()
