"""Search FPbase for a protein or dye and add its spectra to the Optics page."""

from __future__ import annotations

import queue
import threading
from pathlib import Path

from PySide6 import QtCore, QtWidgets

from ..engine import fpbase
from . import theme

SHOWN = 300


class FPbaseDialog(QtWidgets.QDialog):
    """Stays beside the main window, so that a recording can be watched and stopped meanwhile. The network is only
    used in a thread; its answers are fetched with a timer."""

    added = QtCore.Signal(object, str)  # entry, file

    def __init__(self, folder: Path, parent=None):
        super().__init__(parent)
        self.folder = Path(folder)
        self.setWindowTitle("Spectra from FPbase")
        self.resize(620, 560)
        self._entries: list[fpbase.Entry] = []
        self._hits: list[fpbase.Entry] = []
        self._answers: queue.Queue = queue.Queue()
        self._busy = False
        lay = QtWidgets.QVBoxLayout(self)
        self.text = QtWidgets.QLineEdit()
        self.text.setToolTip("Type a part of the name. The list below shows what fits")
        self.text.setPlaceholderText("Protein or dye, for example GCaMP6f or Alexa Fluor 594")
        self.text.setClearButtonEnabled(True)
        self.text.textChanged.connect(self._show)
        lay.addWidget(theme.label("Search"))
        lay.addWidget(self.text)
        self.list = QtWidgets.QTreeWidget()
        self.list.setHeaderLabels(["Name", "State", "Kind", "Spectra"])
        self.list.setRootIsDecorated(False)
        self.list.setColumnWidth(0, 240)
        self.list.setColumnWidth(1, 160)
        self.list.itemSelectionChanged.connect(self._buttons)
        self.list.itemDoubleClicked.connect(lambda *_: self._add())
        lay.addWidget(self.list, 1)
        self.status = theme.Status()
        lay.addWidget(self.status)
        lay.addWidget(theme.label("Data from fpbase.org. Please cite the authors named on the page of the protein.", wrap=True))
        row = QtWidgets.QHBoxLayout()
        self.update_btn = QtWidgets.QPushButton("Update list")
        self.update_btn.setToolTip("Ask FPbase for the present list. It is kept for "
                                   f"{fpbase.LIST_DAYS} days, also for use without internet.")
        self.update_btn.clicked.connect(lambda: self._load(True))
        self.add_btn = QtWidgets.QPushButton("Add spectra")
        self.add_btn.setToolTip("Adds the measured spectra of the chosen entry to your list on the page Optics")
        self.add_btn.setDefault(True)
        self.add_btn.clicked.connect(self._add)
        close = QtWidgets.QPushButton("Close")
        close.setToolTip(theme.CLOSE)
        close.setAutoDefault(False)
        close.clicked.connect(self.close)
        self.update_btn.setAutoDefault(False)
        row.addWidget(self.update_btn)
        row.addStretch(1)
        row.addWidget(self.add_btn)
        row.addWidget(close)
        lay.addLayout(row)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._poll)
        self._buttons()

    def open_with(self, text: str) -> None:
        if text:
            self.text.setText(text)
        self.show()
        self.raise_()
        self.text.setFocus()
        if not self._entries and not self._busy:
            self._load(False)

    def _run(self, words, do, then) -> None:
        self._busy = True
        self.status.set("busy", words)
        self._buttons()

        def work():
            try:
                self._answers.put((then, do()))
            except Exception as error:
                self._answers.put((None, error))
        threading.Thread(target=work, name="FPbase", daemon=True).start()
        self.timer.start(50)

    def _poll(self) -> None:
        try:
            then, answer = self._answers.get_nowait()
        except queue.Empty:
            return
        self.timer.stop()
        self._busy = False
        if then is None:
            self.status.set("error", str(answer))
        else:
            then(answer)
        self._buttons()

    def _load(self, fresh: bool) -> None:
        def loaded(answer):
            self._entries, problem = answer
            self._show()
            if problem:
                self.status.set("warning", problem)
        self._run("Asking FPbase for its list", lambda: fpbase.index(self.folder / "fpbase_index.json", fresh), loaded)

    def _show(self) -> None:
        self._hits = fpbase.search(self._entries, self.text.text())
        self.list.clear()
        for e in self._hits[:SHOWN]:
            self.list.addTopLevelItem(QtWidgets.QTreeWidgetItem(
                [e.name, e.state, "Opsin" if e.is_opsin else fpbase.KINDS[e.kind],
                 "activation" if e.is_opsin else "excitation, emission" if e.em else "excitation"]))
        if self._hits:
            self.list.setCurrentItem(self.list.topLevelItem(0))
        if self._entries and not self._busy:
            n = len(self._hits)
            if not self.text.text().strip():
                self.status.setText(f"{len(self._entries):,} proteins and dyes with spectra.")
            elif not n:
                self.status.setText("Nothing with this name has a spectrum on FPbase.")
            else:
                self.status.setText(f"{n:,} found" + (f", the first {SHOWN} are shown." if n > SHOWN else "."))
        self._buttons()

    def _buttons(self) -> None:
        self.add_btn.setEnabled(not self._busy and bool(self.list.selectedItems()))
        self.update_btn.setEnabled(not self._busy)

    def _add(self) -> None:
        at = self.list.indexOfTopLevelItem(self.list.currentItem()) if self.list.selectedItems() else -1
        if at < 0 or self._busy:
            return
        entry = self._hits[at]

        def done(file):
            self.added.emit(entry, str(file))
            self.status.set("ok", f"{entry.label} was added.")
        self._run(f"Loading {entry.name}", lambda: fpbase.download(entry, self.folder), done)
