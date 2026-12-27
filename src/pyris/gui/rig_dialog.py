"""A new setup, chosen from the devices that pyRIS supports; the same window changes a setup that was made here.

Four pages: what it is, its devices, their lines and ports, and saving. All that can be chosen comes from drivers/catalogue.py, and
the files are written by engine/newrig.py. No device is opened here.
"""

from __future__ import annotations

import copy
import threading
from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, Panel, set_kind

from .. import rigs as rigs_mod
from ..drivers import NONE, OPTIONAL, SIMULATED, catalogue, devices, found
from ..engine import computer, newrig, shared
from ..engine.config import installed_cameras
from . import theme
from .machine_panel import MachinePanel

PAGES = ("Setup", "Devices", "Lines and ports", "Save")
NOT_CHOSEN = "Not chosen yet"
NOT_SET = "Not set, not used"
UNKNOWN = "Not known yet"


class RigDialog(QtWidgets.QDialog):
    """After accept(), name is the setup that was saved."""

    def __init__(self, parent=None, path: Path | None = None):
        super().__init__(parent)
        self.path = path  # of the setup to change; None: a new one
        self.name = path.parent.name if path else ""
        self.cfg = newrig.read(path) if path else None
        self.before = newrig.wiring(self.cfg) if path else None  # what was checked, if it was
        self.fields = {}  # path of a wire -> (place, input, its status)
        self.wrong = {}  # path of a wire -> what is wrong with what is typed there
        self.on_computer: dict = {}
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
        set_kind(self.cancel_btn, "quiet")
        set_kind(self.next_btn, "primary")
        self.next_btn.setDefault(True)
        self.cancel_btn.clicked.connect(self.reject)
        self.back_btn.clicked.connect(self._back)
        self.next_btn.clicked.connect(self._next)
        row.addWidget(self.cancel_btn)
        row.addStretch(1)
        row.addWidget(self.back_btn)
        row.addWidget(self.next_btn)
        lay.addLayout(row)
        self._show(0 if path is None else 1)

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
        for engine, made in rigs_mod.ENGINES.items():
            if made is not None:
                words = rigs_mod.ENGINE_NAMES[engine]
                self.engine_box.addItem(words[0].upper() + words[1:], engine)
        self.name_edit = QtWidgets.QLineEdit(self.name)
        self.name_edit.setPlaceholderText("e.g. rig5-wf-1c")
        self.title_edit = QtWidgets.QLineEdit(self.cfg["rig"].get("title", "") if self.cfg else "")
        self.title_edit.setPlaceholderText("e.g. Widefield, one camera, 470 nm")
        if self.cfg:
            self.engine_box.setCurrentIndex(self.engine_box.findData(self.cfg["rig"]["engine"]))
            self.engine_box.setEnabled(False)
            self.name_edit.setEnabled(False)
        self.name_edit.textChanged.connect(self._check)
        self.title_edit.textChanged.connect(self._check)
        self.machine = MachinePanel(self.name, self.cfg["rig"] if self.cfg else None)
        self.machine.changed.connect(self._check)
        lay.addWidget(self.machine)
        lay.addWidget(theme.form_field("What its devices are for (one kind at a time; the others of this machine are setups that it opens as pages)", self.engine_box))
        lay.addWidget(theme.form_field("Short name, also the name of its folder", self.name_edit))
        lay.addWidget(theme.form_field("Title in the list of setups", self.title_edit))
        lay.addStretch(1)
        return page

    def _devices_page(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.devices_area, self.devices_lay = self._scroll()
        lay.addWidget(self.devices_area, 1)
        lay.addWidget(self._computer_panel())  # below the list, so that it is seen while devices are chosen
        return page

    # ------------------------------------------------------------------ the computer for these devices
    def _computer_panel(self) -> Panel:
        panel = Panel("Recommended computer")
        panel.setToolTip("For this setup alone, at the highest speed of its devices. Nothing is refused because of it")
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
        wanted = computer.wanted(self.cfg)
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
        row = QtWidgets.QHBoxLayout()
        self.look_btn = QtWidgets.QPushButton("Look on this computer")
        self.look_btn.setToolTip("Lists the NI boards and COM ports of this computer as choices. Nothing is opened or switched")
        self.look_btn.clicked.connect(self._look)
        self.found = theme.Status()
        row.addWidget(self.look_btn)
        row.addWidget(self.found, 1)
        lay.addLayout(row)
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
        self.help.setText(("Everything can be changed later, except the kind of setup and its short name.",
                           "Choose the hardware from what pyRIS supports. What you do not know yet can stay open.",
                           "Enter only what you know. What is empty is shown as not set, and pyRIS does not use it.",
                           "")[page])
        self.help.setVisible(bool(self.help.text()))
        self.back_btn.setEnabled(page > 0)
        self.next_btn.setText("Next" if page < len(PAGES) - 1 else "Save setup")
        if page == 1:
            self._fill_devices()
        elif page == 2:
            self._fill_wires()
        elif page == 3:
            self._fill_save()
        self._check()

    def _back(self):
        self._show(self.page - 1)

    def _next(self):
        if self.page == 0:
            engine = self.engine_box.currentData()
            if self.cfg is None or self.cfg["rig"]["engine"] != engine:
                self.cfg = newrig.empty(engine)
            self.name = self.name_edit.text().strip()
            self.cfg["rig"]["title"] = self.title_edit.text().strip()
            for key, value in self.machine.about().items():
                self.cfg["rig"].pop(key, None)
                if value is not None:
                    self.cfg["rig"][key] = value
        if self.page < len(PAGES) - 1:
            self._show(self.page + 1)
        else:
            self._save()

    def _check(self, *_) -> None:
        """Whether the page can be left, and why not."""
        problem = ""
        if self.page == 0:
            name, title = self.name_edit.text().strip(), self.title_edit.text().strip()
            problem = "" if self.path else newrig.check_name(name, rigs_mod.RIG_FOLDER)
            quiet = not name  # nothing was typed yet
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
            wrong = catalogue.problems(self.cfg)
            problem = wrong[0] if wrong else ""
        self.next_btn.setEnabled(not problem)
        self.msg.set("error", problem) if problem else self.msg.clear()

    # ------------------------------------------------------------------ devices
    def _fill_devices(self):
        self._empty(self.devices_lay)
        engine = self.cfg["rig"]["engine"]
        known = catalogue.for_engine(engine)
        for kind in catalogue.engine_kinds(engine):
            self.devices_lay.addWidget(self._kind_panel(kind, known[kind]))
        for kind in ("led", "signal"):
            if known.get(kind):
                self.devices_lay.addWidget(self._entries_panel(kind, known[kind]))
        self.devices_lay.addStretch(1)
        self._recommend()

    def _kind_panel(self, kind, known) -> Panel:
        panel = Panel(catalogue.kind_name(kind))
        box = QtWidgets.QComboBox()
        box.setObjectName(f"device {kind}")
        opto = kind == "laser" and "opto" in self.cfg["hardware"]
        box.addItem("None" if kind in OPTIONAL else NOT_CHOSEN, "")
        if opto:
            box.addItem("None: no opto stimulation", None)
        for d in known:
            box.addItem(d.name, d.id)
        now = self.cfg["hardware"][kind]
        if opto and not self.cfg["hardware"]["opto"]:
            box.setCurrentIndex(1)
        elif now not in (SIMULATED, NONE):
            if box.findData(now) < 0:  # chosen in the settings: found automatically, or a driver alone
                box.addItem(now, now)
            box.setCurrentIndex(box.findData(now))
        what = theme.label("", wrap=True)
        box.currentIndexChanged.connect(lambda _i: self._choose(kind, box, what))
        self._describe(box, what)
        panel.body.addWidget(box)
        panel.body.addWidget(what)
        if kind == "camera" and len(self.cfg["cameras"]) > 1:
            number = QtWidgets.QComboBox()
            number.setObjectName("number of cameras")
            for n in range(1, len(self.cfg["cameras"]) + 1):
                number.addItem(f"{n} camera" + ("s" if n > 1 else ""), n)
            number.setCurrentIndex(number.findData(len(installed_cameras(self.cfg))))
            number.currentIndexChanged.connect(lambda _i: self._set_cameras(number.currentData()))
            panel.body.addWidget(theme.form_field("How many of them", number))
        return panel

    def _choose(self, kind, box, what):
        chosen = box.currentData()
        if kind == "laser" and "opto" in self.cfg["hardware"]:
            self.cfg["hardware"]["opto"] = chosen is not None
        newrig.choose(self.cfg, kind, chosen or "")
        self._describe(box, what)
        self._recommend()

    def _set_cameras(self, n):
        newrig.set_cameras(self.cfg, n)
        self._recommend()

    @staticmethod
    def _describe(box, what):
        d = devices().get(box.currentData() or "")
        what.setText("" if d is None else f"{d.what}. " + ("Used with pyRIS before." if d.tried else "pyRIS has not been used with a real one yet."))
        what.setVisible(d is not None)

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
        row = QtWidgets.QHBoxLayout()
        box = QtWidgets.QComboBox()
        box.setObjectName(f"add {kind}")
        for d in known:
            box.addItem(d.name, d.id)
            box.setItemData(box.count() - 1, d.what, QtCore.Qt.ItemDataRole.ToolTipRole)
        button = QtWidgets.QPushButton("Add")
        button.setObjectName(f"add {kind} button")
        nm = QtWidgets.QSpinBox()
        nm.setObjectName("wavelength")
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
        return panel

    def _add(self, device_id, nm=None):
        try:
            newrig.add(self.cfg, devices()[device_id], nm)
        except ValueError as error:
            self.msg.set("warning", str(error))
            return
        self._refill()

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
        self.fields, self.wrong = {}, {}
        groups: dict = {}
        for p in catalogue.places(self.cfg):
            groups.setdefault(p.kind, []).append(p)
        for kind, places in groups.items():
            panel = Panel(catalogue.kind_name(kind))
            for note in catalogue.notes(self.cfg, kind):
                panel.body.addWidget(theme.Status("warning", note))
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

    def _wire_row(self, grid, r, p):
        value, status = p.value(self.cfg), theme.Status()
        name = theme.label(p.label, "", wrap=True)
        name.setToolTip(p.wire.hint)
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
            edit.addItems(self.on_computer.get(p.wire.kind, []))
            edit.setCurrentText("" if value is None else str(value))
            edit.lineEdit().setPlaceholderText(f"e.g. {p.wire.example}")
            edit.currentTextChanged.connect(lambda text: self._entered(p, text))
        else:
            edit = QtWidgets.QLineEdit("" if value is None else str(value))
            if p.wire.example:
                edit.setPlaceholderText(f"e.g. {p.wire.example}")
            edit.textChanged.connect(lambda text: self._entered(p, text))
        edit.setToolTip(p.wire.hint)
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
                edit.addItems(self.on_computer[p.wire.kind])
                edit.setCurrentText(text)  # nothing is chosen for the user
                edit.blockSignals(False)

    # ------------------------------------------------------------------ save
    def _path(self) -> Path:
        return self.path or rigs_mod.RIG_FOLDER / self.name / "rig.yaml"

    def _fill_save(self):
        path = self._path()
        open_ = newrig.not_ready(self.cfg)
        _, problem = newrig.private_place(path)
        self.where.setText(f"The setup is saved in {path.parent}, as rig.yaml and TODO.md. It is on this computer only. For the other computers of "
                           "the lab, commit this folder and open a pull request.")
        self.here_box.setEnabled(not problem)
        self.private.setText(problem)
        self.private.setVisible(bool(problem))
        if not problem and self.path is not None:
            here = any(r.id == self.name for r in rigs_mod.for_computer(rigs_mod.rigs(), newrig.host()))
            self.here_box.setChecked(here)
            self.here_box.setEnabled(not here)
        self.checked_box.setEnabled(not open_)
        self.checked_box.setChecked(not open_ and bool(self.cfg["rig"].get("ready")) and newrig.wiring(self.cfg) == self.before)
        rows = [("", f"{len(open_)} still open. Until then the setup runs with simulated devices only:")] if open_ else \
            [("ok", "Everything that the devices need is entered.")]
        self.todo.set_rows(rows + [("warning", text) for text in open_])

    def _save(self):
        cfg, path = copy.deepcopy(self.cfg), self._path()
        cfg["rig"]["ready"] = self.checked_box.isEnabled() and self.checked_box.isChecked()
        if self.path is None and path.parent.exists():  # made meanwhile
            self.msg.set("error", newrig.check_name(self.name, rigs_mod.RIG_FOLDER))
            return
        try:
            newrig.write(path, cfg)
            self.path = path  # saved: another try after an error below changes it
            newrig.write_private(path, self.here_box.isEnabled() and self.here_box.isChecked())
            if self.machine.listener and self.machine.root:
                shared.enter(cfg["rig"]["machine"]["of"], self.machine.root)
                shared.tell_in_thread(path)
        except (OSError, ValueError) as error:
            self.msg.set("error", f"Not everything could be saved: {error}")
            return
        self.accept()
