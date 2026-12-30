"""Where a new setup belongs: its room, whether this is its Main machine or a Listener and which one, and the modules of this machine.

Part of the window for setups (rig_dialog.py). The other machines of the setup can have a pyRIS folder of their own: with its path the modules that are taken
there are known (engine/machines.py). Of the Main it can be its shared folder (engine/shared.py), which a Listener remembers. Nothing is written there
before the setup is saved."""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from .. import rigs as rigs_mod
from ..engine import machines, shared
from . import theme


class MachinePanel(QtWidgets.QWidget):
    changed = QtCore.Signal()

    def __init__(self, name: str = "", about: dict | None = None):
        """name, about: the setup that is changed, and the section rig of its file."""
        super().__init__()
        self.name, about = name, about or {}
        own = about.get("machine") or {}
        self.setups: dict = {}  # id -> Setup: those here, and those of the other folder
        self.problem = ""  # of the other folder
        self.root = ""  # the shared folder of the Main, once it was found there
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.role = QtWidgets.QComboBox()
        self.role.setToolTip("The Main starts every recording. An Aux computer records along on its start trigger")
        self.role.addItem("Main machine: starts the recordings", False)
        self.role.addItem("Aux: follows the start signal of the Main", True)
        self.role.setCurrentIndex(int(bool(own)))
        self.number = QtWidgets.QSpinBox()
        self.number.setToolTip("Each Aux computer of a setup has its own number, which stands in the names of the computers and files")
        self.number.setRange(1, 99)
        self.number.setValue(int(own.get("number") or 1))
        self.number_field = theme.form_field("Number of the Aux computer", self.number)
        self.room = QtWidgets.QComboBox()
        self.room.setToolTip("The room of the setup. It sorts the list in the start window")
        for room, words in machines.rooms().items():
            self.room.addItem(words, room)
        self.room.addItem("Other", "")
        self.room.setCurrentIndex(max(0, self.room.findData(about.get("room") or "")))
        self.room_field = theme.form_field("Room", self.room)
        self.of = QtWidgets.QComboBox()
        self.of.setToolTip("The setup whose recordings this computer records along")
        self.of_field = theme.form_field("Setup that it belongs to", self.of)
        self._first = str(own.get("of") or "")
        lay.addLayout(theme.side_by_side((theme.form_field("This computer is", self.role), 2), (self.number_field, 1)))
        lay.addWidget(self.room_field)
        self.folder = QtWidgets.QLineEdit()
        self.folder.setToolTip("With it this computer finds the settings of the Main. Empty if this is the first computer of the setup")
        self.folder.setPlaceholderText(f"\\\\computer\\{shared.SHARE}, only if another machine of this setup has pyRIS already")
        self.folder.setAccessibleName("Shared folder of the Main")
        self.folder.editingFinished.connect(self.look)
        row = QtWidgets.QWidget()
        row.setLayout(theme.folder_row(self.folder, self._browse))
        row.layout().setContentsMargins(0, 0, 0, 0)
        lay.addWidget(theme.form_field("Shared folder of the Main, or pyRIS folder of another machine, as this computer reaches it", row))
        self.found = theme.Status()
        lay.addWidget(self.found)
        lay.addWidget(self.of_field)
        lay.addWidget(QtWidgets.QLabel("Modules of this machine"))
        grid = QtWidgets.QGridLayout()
        self.boxes = {}
        for k, (module, (_page, words)) in enumerate(machines.DEVICES.items()):
            box = self.boxes[module] = QtWidgets.QCheckBox(words)
            box.setToolTip("Tick it if the devices for it are connected to this computer. Its page then opens here")
            box.toggled.connect(self.changed)
            grid.addWidget(box, k // 2, k % 2)
        lay.addLayout(grid)
        lay.addWidget(theme.label("Data viewer, Recordings, Channels, Devices and Settings are on every machine.", wrap=True))
        for module in own.get("modules") or self._of_main(about):
            self.boxes[module].setChecked(True)
        self._others(self._here())
        self.role.currentIndexChanged.connect(self._arrange)
        self.of.currentIndexChanged.connect(self._arrange)
        self.number.valueChanged.connect(self.changed)
        self.room.currentIndexChanged.connect(self.changed)
        self._arrange()

    @staticmethod
    def _of_main(about: dict) -> list:
        entry = (about.get("machines") or {}).get("main") or []
        return list(entry.get("modules") or []) if isinstance(entry, dict) else list(entry)

    @staticmethod
    def _here() -> dict:
        try:
            return rigs_mod.setups()
        except ValueError:  # a wrong rig file: the start window says so
            return {}

    # ------------------------------------------------------------------ the other machines
    @property
    def listener(self) -> bool:
        return bool(self.role.currentData())

    def _others(self, setups: dict) -> None:
        """More setups are known."""
        now = self.of.currentData() or self._first
        for s in setups.values():
            old = self.setups.get(s.id)
            have = {m.number: m for m in (*(old.machines if old else ()), *s.machines)}  # the same machine from both folders: that of the other one
            self.setups[s.id] = machines.Setup(s.id, s.room, s.title, tuple(have[n] for n in sorted(have)))
        self.of.blockSignals(True)
        self.of.clear()
        for s in sorted(self.setups.values(), key=lambda s: (s.room, s.title)):
            if s.id != self.name:
                self.of.addItem(f"{machines.room_title(s.room)}: {s.title}", s.id)
        self.of.setCurrentIndex(max(0, self.of.findData(now)))
        self.of.blockSignals(False)

    def _browse(self) -> None:
        if folder := QtWidgets.QFileDialog.getExistingDirectory(self, "Shared folder of the Main", self.folder.text()):
            self.folder.setText(folder)
            self.look()

    def look(self) -> None:
        """Read its rig files, in a thread: a computer that is off takes long to answer."""
        text, self.problem, self.root = self.folder.text().strip(), "", ""
        if not text:
            self.found.clear()
            return self._arrange()
        self.found.set("busy", "Reading the setups of the other machine")
        self.problem = "The setups of the other machine are still being read."
        got: dict = {}

        def read():
            try:
                folder = Path(text) / "rigs"
                there = machines.read(folder) if folder.is_dir() else {}
                try:
                    got["root"] = shared.look(text)
                    there.update(shared.setups_in(got["root"]))  # newer: it has the Listeners, too
                except (OSError, ValueError):
                    if not there:
                        raise
                got["setups"] = there
            except (OSError, ValueError) as error:
                got["error"] = str(error)
        thread = threading.Thread(target=read, name="setups of the other machine", daemon=True)
        thread.start()
        timer = QtCore.QTimer(self)

        def ready():
            if thread.is_alive():
                return
            timer.stop()
            timer.deleteLater()
            if text != self.folder.text().strip():
                return  # another folder is being read
            self.problem = got.get("error", "")
            if self.problem:
                self.found.set("error", self.problem)
            else:
                self.root = got.get("root", "")
                self._others(got["setups"])
                self.found.set("ok", f"{len(got['setups'])} setups read")
            self._arrange()
        timer.timeout.connect(ready)
        timer.start(50)
        self.changed.emit()

    def others(self) -> list:
        """The other machines of this setup."""
        s = self.setups.get(self.of.currentData() if self.listener else self.name)
        return [m for m in s.machines if m.opens != self.name] if s else []

    def _arrange(self, *_) -> None:
        """What is asked depends on the role; a module that another machine has cannot be ticked."""
        for field in (self.number_field, self.of_field):
            field.setVisible(self.listener)
        self.room_field.setVisible(not self.listener)
        taken = {module: m for m in self.others() for module in m.modules}
        for module, box in self.boxes.items():
            words = machines.DEVICES[module][1]
            m = taken.get(module)
            if m is not None:
                box.setChecked(False)
            box.setEnabled(m is None)
            box.setText(f"{words} (on {m.words})" if m else words)
            box.setToolTip(f"Only one machine of a setup can have it. It is on {m.words}: {m.opens}" if m else
                           "Tick it if the devices for it are connected to this computer. Its page then opens here")
        numbers = [m.number for m in self.others()]
        if self.listener and self.number.value() in numbers and not self.name:
            self.number.setValue(next(n for n in range(1, 100) if n not in numbers))
        self.changed.emit()

    # ------------------------------------------------------------------ the answer
    def modules(self) -> list[str]:
        return [m for m, box in self.boxes.items() if box.isChecked()]

    def wrong(self) -> str:
        """Why this cannot be saved, or an empty text."""
        if self.problem:
            return self.problem
        if not self.listener:
            return ""
        if self.of.currentData() is None:
            return "Make the setup of the Main machine first, or enter the shared folder of the Main."
        if m := next((m for m in self.others() if m.number == self.number.value()), None):
            return f"There is a {m.role} already: {m.opens}. Choose another number."
        return ""

    def about(self) -> dict:
        """For the section rig of the file: what is not said any more is None."""
        others = {("main" if m.number == machines.MAIN else m.number): {"opens": m.opens, "modules": list(m.modules)} for m in self.others()}
        if self.listener:
            s = self.setups[self.of.currentData()]
            return {"room": None, "setup": None, "machines": None,
                    "machine": {"of": s.id, "number": self.number.value(), "modules": self.modules(), "room": s.room, "setup": s.title, "others": others}}
        room = self.room.currentData()
        return {"room": room or None, "setup": None, "machine": None, "machines": {"main": self.modules(), **others} if room else None}
