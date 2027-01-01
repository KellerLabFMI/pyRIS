"""Where the other computers of a setup save, as this one reaches it (engine/linked.py). For Settings, Main and Aux, and as a window of the data viewer.

What a computer says of itself is found without this. Here it can be seen, and corrected at any time: an entry is saved at once and counts at once."""

from __future__ import annotations

import threading

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ..engine import linked, shared
from . import theme


class _Row(QtWidgets.QWidget):
    def __init__(self, other: linked.Other, entered, browse):
        super().__init__()
        self.other, self.asked = other, 0
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.edit = QtWidgets.QLineEdit(shared.saves().get(other.setup, ""))
        self.edit.setToolTip("Its folder with the recordings, as this computer reaches it over the network. Empty: what that computer says itself counts")
        self.edit.editingFinished.connect(lambda: entered(self))
        holder = QtWidgets.QWidget()
        holder.setLayout(theme.folder_row(self.edit, lambda: browse(self)))
        holder.layout().setContentsMargins(0, 0, 0, 0)
        self.title = theme.label("")
        lay.addWidget(theme.form_field(self.title, holder))
        self.note = theme.Status()
        lay.addWidget(self.note)
        self.tell(other)

    def tell(self, other: linked.Other) -> None:
        self.other = other
        name = ", ".join(filter(None, dict.fromkeys((other.words, other.setup, other.computer))))
        self.title.setText(f"Save folder of {name}")
        self.edit.setAccessibleName(self.title.text())
        self.edit.setPlaceholderText(other.example)


class OthersFolders(QtWidgets.QWidget):
    found = QtCore.Signal(list)  # linked.Other. From a thread, as is the next one
    checked = QtCore.Signal(str, int, str, str)  # setup, number of the question, status kind, words

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg, self.rows = cfg, {}
        self._lay = QtWidgets.QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(SIZE["gap"])
        self.note = theme.Status()
        self._lay.addWidget(self.note)
        self.found.connect(self._found)
        self.checked.connect(self._checked)

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self.look()

    def look(self) -> None:
        """Who there is, and then what each folder answers. A computer that is off takes long: each is asked in a thread of its own."""
        if not self.rows:
            self.note.set("busy", "Looking for the other computers")
        self._in_thread(lambda: self.found.emit(linked.others(self.cfg)))

    @staticmethod
    def _in_thread(do) -> None:
        def run():
            try:
                do()
            except RuntimeError:  # the window is closed
                pass
        threading.Thread(target=run, name="folders of the other computers", daemon=True).start()

    def _found(self, others: list) -> None:
        self.note.setVisible(not others)
        self.note.set("idle", "No other computer is known in this setup")
        now = {o.setup for o in others}
        for setup in [s for s in self.rows if s not in now]:
            row = self.rows.pop(setup)
            row.hide()
            row.deleteLater()
        for other in others:
            if other.setup in self.rows:
                self.rows[other.setup].tell(other)
            else:
                row = self.rows[other.setup] = _Row(other, self._entered, self._browse)
                self._lay.addWidget(row)
            self._ask(self.rows[other.setup])

    def _ask(self, row: _Row) -> None:
        row.asked += 1
        row.note.set("busy", "Checking")
        other, number, entered = row.other, row.asked, shared.saves().get(row.other.setup, "")
        self._in_thread(lambda: self.checked.emit(other.setup, number, *linked.state(other, entered)))

    def _checked(self, setup: str, number: int, kind: str, words: str) -> None:
        row = self.rows.get(setup)
        if row is not None and row.asked == number:
            row.note.set(kind, words)

    def _browse(self, row: _Row) -> None:
        if folder := QtWidgets.QFileDialog.getExistingDirectory(self, row.title.text(), row.edit.text()):
            row.edit.setText(folder)
            self._entered(row)

    def _entered(self, row: _Row) -> None:
        text = row.edit.text().strip().strip('"').strip()  # Windows copies a path with quotes
        if text == shared.saves().get(row.other.setup, ""):
            return
        if text and (problem := linked.wrong(self.cfg, row.other, text)):
            row.asked += 1  # an answer that is still under way is about the last entry
            row.note.set("error", problem)
            return
        row.edit.setText(text)
        try:
            shared.enter_saves(row.other.setup, text)
        except OSError as error:
            row.asked += 1
            row.note.set("error", f"Not saved: {error}")
            return
        self._ask(row)


class OthersDialog(QtWidgets.QDialog):
    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Folders of the other computers")
        self.setMinimumWidth(620)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.label("The data viewer reads the recordings of the other computers of this setup from here. It never changes them. "
                                  "An entry is saved on this computer and counts at once.", wrap=True))
        self.folders = OthersFolders(cfg)
        lay.addWidget(self.folders)
        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        self.close_btn = QtWidgets.QPushButton("Close")
        self.close_btn.setAutoDefault(False)  # Enter ends an entry, not the window
        self.close_btn.clicked.connect(self.accept)
        set_kind(self.close_btn, "quiet")
        row.addWidget(self.close_btn)
        lay.addLayout(row)

    def event(self, ev) -> bool:
        """The rows and their words come after the window is there: it grows with them."""
        done = super().event(ev)
        if ev.type() == QtCore.QEvent.Type.LayoutRequest and (need := self.layout().totalHeightForWidth(self.width())) > self.height():
            self.resize(self.width(), need)
        return done
