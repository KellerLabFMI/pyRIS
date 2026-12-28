"""Setups for another laboratory as a zip file, and setups from one (engine/setupzip.py)."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ..engine import journal, machines, setupzip
from . import theme

KIND = "Setups for pyRIS (*.zip)"
ROLE = QtCore.Qt.ItemDataRole.UserRole
CHECK = QtCore.Qt.CheckState


def _text(tip: str) -> QtWidgets.QPlainTextEdit:
    box = QtWidgets.QPlainTextEdit(readOnly=True)
    box.setToolTip(tip)
    box.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
    return box


def _sorted_out(left: list) -> str:
    """What is left out, below the reason for it."""
    lines = []
    for why, title in setupzip.WHY.items():
        places: dict = {}
        for kind, where, what in left:
            if kind == why:
                places.setdefault(where, []).append(what)
        if places:
            lines += [title, *(f"  {where + ': ' if where else ''}{', '.join(dict.fromkeys(what))}" for where, what in places.items()), ""]
    return "\n".join(lines).rstrip() or "Nothing."


def _buttons(d: QtWidgets.QDialog, words: str, tip: str) -> tuple[QtWidgets.QHBoxLayout, QtWidgets.QPushButton]:
    row = QtWidgets.QHBoxLayout()
    row.addStretch(1)
    cancel, ok = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton(words)
    cancel.setToolTip("Goes back without a change")
    ok.setToolTip(tip)
    set_kind(cancel, "quiet")
    set_kind(ok, "primary")
    ok.setDefault(True)
    cancel.clicked.connect(d.reject)
    row.addWidget(cancel)
    row.addWidget(ok)
    return row, ok


class Share(QtWidgets.QDialog):
    """Which setups, and everything that would be in the file. Nothing is written before Save as zip is pressed. ValueError if the file of a setup is damaged."""

    def __init__(self, parent=None, select: str = ""):
        """select: a setup (its folder in rigs/). Empty: all that were entered in this lab."""
        super().__init__(parent)
        self.bundle, self.saved = setupzip.Bundle(), ""
        self.groups = {g.id: g for g in setupzip.groups()}
        self.setWindowTitle("Share setups with another lab")
        self.resize(1000, 680)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.label("Devices, wiring and start values of the setups, for a lab with the same hardware. Computer names, addresses, folders, serial numbers, users, "
                                  "notes and what was measured at your devices stay here. Look through it before you give the file away.", wrap=True))
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setToolTip("Tick all, a room, or a single setup. A setup goes with all its machines")
        self._fill(select)
        self.tree.itemChanged.connect(self._show)
        self.words = QtWidgets.QLineEdit()
        self.words.setPlaceholderText("For example the name of your lab")
        self.words.setToolTip(f"Words, with a comma between them. In the file each becomes {setupzip.HIDDEN}")
        self._soon = QtCore.QTimer(self, singleShot=True, interval=400)  # not at every letter
        self._soon.timeout.connect(self._show)
        self.words.textChanged.connect(self._soon.start)
        side = QtWidgets.QWidget()
        left = QtWidgets.QVBoxLayout(side)
        left.setContentsMargins(0, 0, 0, 0)
        left.addWidget(self.tree, 1)
        left.addWidget(theme.form_field("Also take out these words", self.words))
        self.tabs = QtWidgets.QTabWidget()
        self.inside, self.stays = _text("Everything that will be in the file, word for word"), _text("What the other lab enters or measures itself")
        self.tabs.addTab(self.inside, "In the file")
        self.tabs.addTab(self.stays, "Stays here")
        split = QtWidgets.QSplitter()
        split.addWidget(side)
        split.addWidget(self.tabs)
        split.setSizes([330, 670])
        split.setChildrenCollapsible(False)
        lay.addWidget(split, 1)
        self.msg = theme.Status()
        lay.addWidget(self.msg)
        row, self.ok = _buttons(self, "Save as zip", "Asks where to, and writes the file. Nothing is sent")
        self.ok.clicked.connect(self._save)
        lay.addLayout(row)
        self._show()

    def _fill(self, select: str) -> None:
        self.items, rooms = {}, {}
        flags = QtCore.Qt.ItemFlag.ItemIsUserCheckable | QtCore.Qt.ItemFlag.ItemIsAutoTristate
        top = QtWidgets.QTreeWidgetItem(self.tree, ["All setups"])
        top.setFlags(top.flags() | flags)
        order = list(machines.rooms())
        for g in sorted(self.groups.values(), key=lambda g: (not g.room, order.index(g.room) if g.room in order else len(order), g.room)):
            if g.room not in rooms:
                rooms[g.room] = QtWidgets.QTreeWidgetItem(top, [machines.room_title(g.room) or "Other"])
                rooms[g.room].setFlags(rooms[g.room].flags() | flags)
            item = self.items[g.id] = QtWidgets.QTreeWidgetItem(rooms[g.room], [g.title])
            item.setToolTip(0, ", ".join(g.rigs))
            item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, CHECK.Checked if (select in g.rigs if select else g.own) else CHECK.Unchecked)
        self.tree.expandAll()

    def chosen(self) -> list:
        return [self.groups[name] for name, item in self.items.items() if item.checkState(0) == CHECK.Checked]

    def _show(self, *_) -> None:
        self._soon.stop()
        chosen = self.chosen()
        self.ok.setEnabled(False)
        self.bundle = setupzip.Bundle()
        if chosen:
            try:
                self.bundle = setupzip.collect(chosen, whole=len(chosen) == len(self.groups), more=self.words.text().split(","))
            except (OSError, ValueError) as error:
                self.inside.clear()
                self.stays.clear()
                return self.msg.set("error", f"These setups cannot be shared: {error}")
        names = ([setupzip.LAB] if self.bundle.lab else []) + list(self.bundle.files)
        self.inside.setPlainText("\n".join(f"----- {name} -----\n{self.bundle.text(name)}" for name in names))
        self.stays.setPlainText(_sorted_out(self.bundle.left) if chosen else "")
        self.ok.setEnabled(bool(chosen))
        if not chosen:
            return self.msg.set("idle", "Tick what you want to share.")
        self.msg.set("idle", f"{len(chosen)} setup{'' if len(chosen) == 1 else 's'}. What a user changed only in a profile is not in the file.")

    def _save(self) -> None:
        self._show()  # as it is now, also if the last word was typed a moment ago
        if not self.bundle.files:
            return
        usual = Path.home() / f"pyRIS setups {time.strftime('%Y-%m-%d')}.zip"
        file, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save the setups", str(usual), KIND)
        if not file:
            return
        file = file if file.lower().endswith(".zip") else f"{file}.zip"
        try:
            setupzip.write_zip(self.bundle, Path(file))
        except OSError as error:
            return self.msg.set("error", f"Could not save it: {error}")
        journal.write("INFO", f"{len(self.bundle.setups)} setups were saved for another laboratory")
        self.saved = file
        self.accept()


class Bring(QtWidgets.QDialog):
    """Which setups of the file, and their names and rooms here. Nothing is written before Import is pressed."""

    def __init__(self, parent, bundle: setupzip.Bundle, title: str = "Import setups from another lab"):
        super().__init__(parent)
        self.bundle, self.names = bundle, []
        self.setWindowTitle(title)
        self.resize(900, 640)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.label("Each becomes a new setup of this pyRIS, and none that is here is changed. They run with simulated devices until you have entered your own ports and "
                                  "confirmed the wiring in Change setup. Lines and start values are those of the other lab: check each of them.", wrap=True))
        rows = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(rows)
        for column, words in enumerate(("Setup in the file", "Name here", "Room here")):
            grid.addWidget(theme.label(words), 0, column)
        self.fields, free = {}, setupzip.free_names(bundle)
        for i, setup in enumerate(bundle.setups, 1):
            rig = bundle.main_of(setup)["rig"]
            box, name, room = QtWidgets.QCheckBox(str(rig.get("title") or setup)), QtWidgets.QLineEdit(free[setup]), QtWidgets.QComboBox()
            box.setChecked(True)
            box.setToolTip(f"{setup} in the file. Unticked, it is left out")
            name.setToolTip("Small letters, digits and hyphens, for example rig3-wf. It is the name of the folder in rigs/")
            room.setToolTip("The room in which this setup stands here")
            own = rig.get("machine") if isinstance(rig.get("machine"), dict) else {}
            there = str(rig.get("room") or own.get("room") or "")
            for value in dict.fromkeys((*([there] if there else []), *machines.rooms())):
                room.addItem(machines.room_title(value), value)
            room.setEnabled(bool(there))
            room.setVisible(bool(there))
            for column, widget in enumerate((box, name, room)):
                grid.addWidget(widget, i, column)
            box.toggled.connect(self._check)
            name.textChanged.connect(self._check)
            self.fields[setup] = box, name, room
        grid.setRowStretch(len(self.fields) + 1, 1)
        grid.setColumnStretch(1, 1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(rows)
        lay.addWidget(scroll, 1)
        self.tabs = QtWidgets.QTabWidget()
        self.inside, self.left = _text("The settings in the file, as pyRIS here understands them"), _text("What pyRIS here does not take over, and why")
        self.inside.setPlainText("\n".join(f"----- {name} -----\n{bundle.text(name)}" for name in bundle.files))
        self.left.setPlainText(_sorted_out(bundle.left))
        self.enter = _text("What only your lab knows. The same list is in TODO.md of each setup")
        self.enter.setPlainText(self._to_enter())
        self.tabs.addTab(self.enter, "To enter here")
        self.tabs.addTab(self.inside, "Settings")
        self.tabs.addTab(self.left, "Not taken over")
        lay.addWidget(self.tabs, 1)
        self.lab = setupzip.lab_new(bundle)
        words = " and ".join({"devices": "the list of devices", "formats": "the standard file formats"}[k] for k in self.lab)
        self.lab_box = QtWidgets.QCheckBox(f"Also take over {words} of that lab")
        self.lab_box.setToolTip("Adds them to lab.yaml in your lab-config, where they hold for all setups. Only what yours does not say yet can be added")
        self.lab_box.setVisible(bool(self.lab))
        lay.addWidget(self.lab_box)
        self.msg = theme.Status()
        lay.addWidget(self.msg)
        row, self.ok = _buttons(self, "Import", "Makes the ticked setups, with simulated devices")
        self.ok.clicked.connect(self._bring)
        lay.addLayout(row)
        self._check()

    def _to_enter(self) -> str:
        lines = ["For each computer, in Change setup or in your lab-config", "  its Windows name", "  the folders for recordings, mice and stack IDs", ""]
        for name in self.bundle.files:
            place, _, kind = name.rpartition("/")
            if kind == "rig.yaml" and (found := setupzip.to_enter(self.bundle, place)):
                lines += [place, *(f"  {what}" for what in found), ""]
        return "\n".join(lines).rstrip()

    def _names(self) -> dict:
        return {setup: name.text().strip() if box.isChecked() else "" for setup, (box, name, _) in self.fields.items()}

    def _check(self, *_) -> None:
        for box, name, room in self.fields.values():
            name.setEnabled(box.isChecked())
            room.setEnabled(box.isChecked() and room.count() > 0)
        problem = setupzip.names_problem(self._names())
        self.ok.setEnabled(not problem)
        if problem:
            self.msg.set("error", problem)
        else:
            self.msg.clear()

    def _bring(self) -> None:
        try:
            names = setupzip.bring(self.bundle, self._names(), {setup: room.currentData() for setup, (_, _, room) in self.fields.items()})
        except (OSError, ValueError) as error:
            return self.msg.set("error", str(error))
        self.names = names
        journal.write("INFO", f"Setups from another laboratory were brought in: {', '.join(names)}")
        if self.lab and self.lab_box.isChecked():
            try:
                setupzip.bring_lab(self.bundle)
            except (OSError, ValueError) as error:
                QtWidgets.QMessageBox.warning(self, self.windowTitle(), f"The setups are here, but lab.yaml of your lab-config could not be changed: {error}")
        self.accept()


def share(parent, select: str = "") -> str:
    """The file that was saved, or an empty text. ValueError if a setup here is damaged."""
    d = Share(parent, select)
    d.exec()
    d.deleteLater()
    return d.saved


def bring(parent) -> list[str]:
    """The names of the setups that were brought in. ValueError or OSError if the file cannot be used."""
    file, _ = QtWidgets.QFileDialog.getOpenFileName(parent, "Import setups", str(Path.home()), KIND)
    if not file:
        return []
    d = Bring(parent, setupzip.read(Path(file)))
    d.exec()
    d.deleteLater()
    return d.names


def take_over(parent, rig: str) -> list[str]:
    """The same with a setup that is here, such as one that came with pyRIS: a new one with its wiring, for a lab with the same hardware."""
    group = next(g for g in setupzip.groups() if rig in g.rigs)
    d = Bring(parent, setupzip.collect([group]), "Use this setup for your lab")
    d.exec()
    d.deleteLater()
    return d.names
