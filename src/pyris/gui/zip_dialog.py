"""All data of a user as a zip file, and back (engine/userzip.py)."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6 import QtWidgets

from .. import rigs as rigs_mod
from ..engine import journal, profiles, rights, users, userzip
from ..engine.config import setup_id
from labstyle import SIZE, set_kind

from . import own_theme, theme
from .pin_dialog import ask_pin

LEAVE = "Leave out"
KIND = "pyRIS user (*.zip)"
SAFE = "Wiring, devices and the limits of lasers, stages and everything else always stay those of the setup here."


def save_zip(parent, user: str, root: Path) -> str:
    """What was done, in words, or an empty text. ValueError or OSError if it could not be saved."""
    usual = Path.home() / f"pyRIS {user} {time.strftime('%Y-%m-%d')}.zip"
    file, _ = QtWidgets.QFileDialog.getSaveFileName(parent, f"Save all data of {user}", str(usual), KIND)
    if not file:
        return ""
    file = file if file.lower().endswith(".zip") else f"{file}.zip"
    n = userzip.export(user, root, Path(file))
    without = ", without the PIN" if rights.pins() else ""
    return f"Saved: the theme and {n} profile{'' if n == 1 else 's'} of {user}{without}. The file names folders of this computer, so mind whom you send it."


def open_zip(parent, root: Path, rigs: dict, open_now: str = "") -> str:
    """The user who was brought in, or an empty text. open_now: the user whose profile is open, and so cannot be changed from outside."""
    file, _ = QtWidgets.QFileDialog.getOpenFileName(parent, "Bring in a user", str(Path.home()), KIND)
    if not file:
        return ""
    d = Bring(parent, userzip.read(Path(file)), root, rigs, open_now)
    done = d.exec() == QtWidgets.QDialog.DialogCode.Accepted
    d.deleteLater()
    return d.user if done else ""


class Bring(QtWidgets.QDialog):
    """Under which name, which profile for which setup, and what is left out. Nothing is written before Import is pressed."""

    def __init__(self, parent, bundle: userzip.Bundle, root: Path, rigs: dict, open_now: str = ""):
        super().__init__(parent)
        self.bundle, self.root, self.open_now, self.user = bundle, root, open_now, ""
        self.setups = {setup_id(r.path): r for r in rigs.values() if r.available and not r.programs}
        self.own, self.left = userzip.of_user(bundle, own_theme.wrong, list(theme.THEMES))
        self._plans: dict = {}  # (number of the profile, setup): Plan or why it cannot be used there
        self.setWindowTitle("Bring in a user")
        self.setMinimumSize(720, 560)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        self.edit = QtWidgets.QLineEdit(bundle.user)
        self.edit.setToolTip("Another name makes another user")
        lay.addWidget(theme.form_field("Name of the user here", self.edit))
        self.problem = theme.Status()
        lay.addWidget(self.problem)
        lay.addWidget(theme.label(SAFE, wrap=True))
        rows = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(rows)
        self.boxes = []
        for i, p in enumerate(bundle.profiles):
            box = QtWidgets.QComboBox()
            box.setToolTip("The setup here that gets this profile. Only setups of the same kind can be chosen")
            box.addItem(LEAVE, "")
            for name, r in self.setups.items():
                if r.engine == p.engine:
                    box.addItem(name, name)
            box.setCurrentIndex(max(0, box.findData(p.setup)))
            box.currentIndexChanged.connect(self._show)
            grid.addWidget(theme.label(f"{p.setup}: {p.name}", "primary"), i, 0)
            grid.addWidget(box, i, 1)
            self.boxes.append(box)
        grid.setRowStretch(len(bundle.profiles), 1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(rows)
        lay.addWidget(scroll, 1)
        self.what = QtWidgets.QPlainTextEdit(readOnly=True)
        self.what.setToolTip("Everything in the file that is not taken over, and why")
        lay.addWidget(theme.form_field("What is left out", self.what), 1)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        cancel, self.ok = QtWidgets.QPushButton("Cancel"), QtWidgets.QPushButton("Import")
        cancel.setToolTip("Goes back without a change")
        self.ok.setToolTip("Writes the user and the chosen profiles. What is replaced is kept in the folder .replaced of the user")
        set_kind(cancel, "quiet")
        set_kind(self.ok, "primary")
        self.ok.setDefault(True)
        cancel.clicked.connect(self.reject)
        self.ok.clicked.connect(self._bring)
        row.addWidget(cancel)
        row.addWidget(self.ok)
        lay.addLayout(row)
        self.edit.textChanged.connect(self._check)
        self._show()

    def _plan(self, i: int):
        setup = self.boxes[i].currentData()
        if not setup:
            return None
        if (i, setup) not in self._plans:
            try:
                self._plans[i, setup] = userzip.plan(self.bundle.profiles[i], self.setups[setup].path)
            except Exception as error:  # a file from elsewhere: whatever is wrong with it, only this profile is left out
                self._plans[i, setup] = f"cannot be used here: {error}"
        return self._plans[i, setup]

    def _name(self) -> str:
        """As it is written here already, if there is this user."""
        name = self.edit.text().strip()
        return next((n for n in users.names(self.root) if n.lower() == name.lower()), name)

    def _show(self, *_) -> None:
        lines = list(self.left)
        for i, p in enumerate(self.bundle.profiles):
            made, head = self._plan(i), f"{p.setup}: {p.name}"
            if made is None:
                lines.append(f"{head}: the whole profile" + ("" if self.boxes[i].findData(p.setup) >= 0 else ". This setup is not here; choose one of the same kind for it"))
            elif isinstance(made, str):
                lines.append(f"{head} {made}")
            else:
                lines += [f"{head}, {line}" for line in made.left]
        lines += [f"{name}: not a file of a pyRIS user" for name in self.bundle.ignored]
        self.what.setPlainText("\n".join(lines) or "Nothing.")
        self._check()

    def _targets(self) -> list[str]:
        """setup/profile of what would be written."""
        return [f"{self.boxes[i].currentData()}/{p.name}".lower() for i, p in enumerate(self.bundle.profiles) if self.boxes[i].currentData()]

    def _check(self, *_) -> None:
        name, targets = self._name(), self._targets()
        error = (users.check_name(name) if users.exists(name, self.root) else users.new_name().wrong(name)) or (f"The profile of {name} is open now. Choose another name." if self.open_now and name.lower() == self.open_now.lower() else "") \
            or ("Two profiles of the same name for one setup: leave one of them out." if len(set(targets)) < len(targets) else "")
        self.ok.setEnabled(not error)
        if error:
            return self.problem.set("error", error)
        if users.exists(name, self.root):
            have = {f"{setup}/{profiles.split(p)[1]}".lower() for setup, r in self.setups.items() for p in profiles.of_user(name, r.path)}
            n = len(have & set(targets))
            return self.problem.set("warning", f"There is already a user {name}. " + (f"{n} profile{' is' if n == 1 else 's are'} replaced, and the old ones kept. " if n else "")
                                    + "Theme and choices are replaced too. Another name keeps both.")
        self.problem.set("idle", f"A new user {name} is made." + (" The PIN is never in such a file: set one afterwards with the profile button." if rights.pins() else ""))

    def _bring(self) -> None:
        name = self._name()
        if not ask_pin(self, name, self.root):
            return
        plans = [(p, made) for i, p in enumerate(self.bundle.profiles) if isinstance(made := self._plan(i), userzip.Plan)]
        try:
            n = userzip.bring(self.bundle, name, self.root, self.own, plans)
        except (OSError, ValueError) as error:
            self.problem.set("error", f"Not everything could be written: {error}")
            return
        journal.write("INFO", f"A user was brought in from a zip file, with {n} profiles")
        self.user = name
        self.accept()
