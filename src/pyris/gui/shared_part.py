"""Settings, Main and Aux: the folder of the Main that the Listeners share (engine/shared.py). The Main shows what to share in Windows, a Listener
where it looks for it and whether that works. Below, on both: where the other machines save (others_folders.py)."""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from .. import rigs
from ..engine import linked, shared
from . import theme
from .others_folders import OthersFolders

NAME = "Main and Aux"
# as a section of the Settings page. It has no fields: what is entered is saved at once
SECTION = (NAME, (), "The Main has one shared folder with all that its Aux computers need: the running stack ID, where each machine saves, and which modules it has. "
           "A change of that folder counts when pyRIS is started again, one of the save folders below at once.", [])


class SharedPart(QtWidgets.QWidget):
    checked = QtCore.Signal(int, str, str)  # number of the question, status kind, words. From a thread
    listed = QtCore.Signal(list)  # the Listeners of this Main

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg, self._asked = cfg, 0
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.where = shared.of(cfg)
        self.role = theme.label("", wrap=True)
        lay.addWidget(self.role)
        self.main = QtWidgets.QComboBox()
        self.main.setToolTip("The setup whose start trigger this computer follows")
        self.main_field = theme.form_field("Main that starts the recordings", self.main)
        self.main.addItem("Not chosen", "")
        for r in rigs.rigs().values():
            if r.engine in shared.IMAGING and not r.is_part:
                self.main.addItem(f"{r.id}: {r.title}", r.id)
        self.main.activated.connect(self._entered)
        lay.addWidget(self.main_field)
        self.folder = QtWidgets.QLineEdit()
        self.folder.setToolTip("With it this computer finds the stack ID and the settings of the Main by itself")
        self.folder.editingFinished.connect(self._entered)
        row = QtWidgets.QWidget()
        row.setLayout(theme.folder_row(self.folder, self._browse))
        row.layout().setContentsMargins(0, 0, 0, 0)
        self.folder_field = theme.form_field("Shared folder of the Main, as this computer reaches it", row)
        lay.addWidget(self.folder_field)
        self.own = QtWidgets.QLineEdit()
        self.own.setToolTip("Enter this path at the Aux computers, as they reach it over the network")
        self.own.setReadOnly(True)
        self.own_field = theme.form_field("Shared folder on this computer", self.own)
        lay.addWidget(self.own_field)
        self.note = theme.Status()
        lay.addWidget(self.note)
        self.known = theme.StatusList()
        lay.addWidget(self.known)
        self.others = OthersFolders(cfg)
        self.others.setVisible(self.where is not None)
        lay.addWidget(self.others)
        self.listed.connect(self.known.set_rows)
        self.checked.connect(self._answer)
        self.load()

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self.load()
        self.check()

    def load(self) -> None:
        w = self.where = shared.of(self.cfg)
        for field, on in ((self.main_field, w is not None and not w.says), (self.folder_field, w is not None and not w.own), (self.own_field, w is not None and w.own)):
            field.setVisible(on)
        if w is None:
            self.role.setText("These settings belong to no setup, so there is no shared folder.")
            return
        self.role.setText("This computer is the Main." if w.own else f"The Main is {w.main}." if w.main else "")
        self.role.setVisible(bool(self.role.text()))
        self.main.setCurrentIndex(max(0, self.main.findData(w.main)))
        self.own.setText(w.root)
        self.folder.setText(w.root if w.entered else "")
        self.folder.setPlaceholderText(w.root or f"\\\\computer\\{shared.SHARE}")

    def check(self) -> None:
        """In a thread: a computer that is off takes long to answer."""
        if self.where is None:
            return
        self._asked += 1
        self._ask(self._asked, lambda where=self.where: shared.state(where, shared.elsewhere(self.cfg, where)))

    def _ask(self, number: int, do) -> None:
        self.note.set("busy", "Checking")

        def run():
            try:
                answer = do()
                if self.where.own:
                    self.listed.emit([("", "Aux computers of this Main:"), *rows] if (rows := shared.listeners(self.where.main, self._beside())) else [])
            except (OSError, ValueError) as error:
                answer = "error", str(error)
            except RuntimeError:  # the window is closed
                return
            try:
                self.checked.emit(number, *answer)
            except RuntimeError:  # the window is closed
                pass
        threading.Thread(target=run, name="shared folder of the Main", daemon=True).start()

    def _beside(self) -> Path | None:
        return linked.common_folder(self.cfg) if shared.elsewhere(self.cfg, self.where) else None

    def _answer(self, number: int, kind: str, words: str) -> None:
        if number == self._asked:
            self.where = shared.of(self.cfg)
            if not self.folder.hasFocus():
                self.load()
            self.note.set(kind, words)

    def _browse(self) -> None:
        if folder := QtWidgets.QFileDialog.getExistingDirectory(self, "Shared folder of the Main", self.folder.text()):
            self.folder.setText(folder)
            self._entered()

    def _entered(self, *_) -> None:
        """Kept at once, and then tried: the Main can be off while a Listener is set up."""
        w, text = self.where, self.folder.text().strip()
        main = w.main if w.says else self.main.currentData()
        if (main, text) == (w.main, w.root if w.entered else ""):
            return
        if not main:
            self.note.set("warning", "Choose the Main first")
            return
        own = rigs.read(Path(self.cfg["_path"])).setup
        self._asked += 1

        def save():
            root = text
            try:
                root = shared.look(text, main) if text else ""  # also if the whole pyRIS folder was entered
            except (OSError, ValueError):  # told by state()
                pass
            shared.enter(main, root, "" if w.says else own)
            now = shared.of(self.cfg)
            kind, words = shared.state(now)
            if kind == "ok" and not now.own:
                shared.tell(Path(self.cfg["_path"]), now)
                words += ". It counts when pyRIS is started again"
            return kind, words
        self._ask(self._asked, save)
