"""How much is in the pyRIS folder, and deleting what nobody needs (engine/cleanup.py): a section of Settings, and a window at the start."""

from __future__ import annotations

import threading

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import SIZE, set_kind

from ..engine import cleanup
from . import tables, theme

RULE = "Only log files of earlier starts and temporary files of programs that have ended are deleted. Recordings, measurements, users and profiles never are."
# as a section of the Settings page. It has no fields: the button acts at once
SECTION = ("Clean up", (), RULE, [])
WAITS = "Something is recorded on this computer. The folder is looked through when it has ended."


class CleanUp(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.found: cleanup.Found | None = None
        self._thread, self._answer, self._freed = None, None, None
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.table = QtWidgets.QTableWidget()
        self.table.setAccessibleName("What is in the pyRIS folder")
        tables.set_up(self.table, ("In the pyRIS folder", "Size", "Files"), numbers=("Size", "Files"), read_only=True)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.Stretch)
        for c in (1, 2):
            head.setSectionResizeMode(c, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._buttons)
        self._fill([(name, about, "", "", "") for name, _, about in cleanup.KINDS])  # so that the window has its size
        lay.addWidget(self.table)
        self.advice, self.status = theme.Status(), theme.Status()
        lay.addWidget(self.advice)
        lay.addWidget(self.status)
        row = QtWidgets.QHBoxLayout()
        self.open_btn = QtWidgets.QPushButton("Open folder")
        self.open_btn.setToolTip("Of the chosen line")
        self.open_btn.clicked.connect(self._open)
        self.delete_btn = QtWidgets.QPushButton("Clean up now")
        self.delete_btn.setToolTip(RULE)
        self.delete_btn.clicked.connect(self._delete)
        set_kind(self.delete_btn, "danger")
        for b in (self.open_btn, self.delete_btn):
            b.setAutoDefault(False)
        row.addWidget(self.open_btn)
        row.addStretch(1)
        row.addWidget(self.delete_btn)
        lay.addLayout(row)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self._look)
        self._buttons()

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self._freed = None
        self._begin()

    def hideEvent(self, ev) -> None:
        super().hideEvent(ev)
        self.timer.stop()

    def _begin(self, delete=()) -> None:
        """Look through the folder in a thread, after deleting these."""
        if self._thread is not None and self._thread.is_alive():
            self.timer.start(200)
            return
        self._answer = answer = []

        def run():
            try:
                freed = cleanup.delete(delete) if delete else None
                answer.append((cleanup.look(), freed))
            except InterruptedError:
                answer.append((None, None))
            except Exception as error:  # shown
                answer.append((error, None))
        self._thread = threading.Thread(target=run, name="look through the pyRIS folder", daemon=True)
        self._thread.start()
        self.status.set("busy", "Cleaning up" if delete else "Looking through the pyRIS folder")
        self._buttons()
        self.timer.start(200)

    def _look(self) -> None:
        if not self._answer:
            return
        (found, freed), self._answer = self._answer[0], None
        self.timer.stop()
        self._thread = None
        if found is None:
            self.status.set("warning", WAITS)
            self.timer.singleShot(5000, self, self._again)
        elif isinstance(found, Exception):
            self.status.set("error", f"The folder could not be looked through: {type(found).__name__}: {found}")
        else:
            self._freed = freed if freed is not None else self._freed
            self._show(found)
        self._buttons()

    def _again(self) -> None:
        if self.isVisible():
            self._begin()

    def _show(self, found) -> None:
        self.found = found
        chosen = self.table.currentRow()
        self._fill([(p.name, p.about, cleanup.size_words(p.size), f"{p.files:,}", f"\n{p.folder}") for p in found.parts])
        if chosen >= 0:
            self.table.selectRow(chosen)
        self.advice.set("warning" if found.problem() else "", found.problem())
        freed = "" if self._freed is None else f"{cleanup.size_words(self._freed)} deleted. "
        can_go = f"{cleanup.size_words(found.can_go)} can be deleted" if found.leftovers else "Nothing to clean up"
        self.status.set("ok" if self._freed is not None else "idle", f"{freed}All together {cleanup.size_words(found.size)}. {can_go}.")

    def _fill(self, rows) -> None:
        self.table.setRowCount(len(rows))
        for r, (name, about, size, files, folder) in enumerate(rows):
            for c, words in enumerate((name, size, files)):
                item = QtWidgets.QTableWidgetItem(words)
                item.setToolTip(about + folder)
                self.table.setItem(r, c, item)
        self.table.setFixedHeight(self.table.horizontalHeader().sizeHint().height() + self.table.verticalHeader().length() + 2 * self.table.frameWidth())

    def _buttons(self) -> None:
        self.open_btn.setEnabled(self.found is not None and self.table.currentRow() >= 0)
        self.delete_btn.setEnabled(self._thread is None and self.found is not None and bool(self.found.leftovers))

    def _open(self) -> None:
        folder = self.found.parts[self.table.currentRow()].folder
        if not QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(folder))):
            self.status.set("warning", f"It cannot be opened: {folder}")

    def _delete(self) -> None:
        self._begin(self.found.leftovers)


class CleanUpDialog(QtWidgets.QDialog):
    """In the start window, before a setup is chosen."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Clean up")
        self.setMinimumWidth(620)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(theme.label(RULE, wrap=True))
        self.part = CleanUp()
        lay.addWidget(self.part)
        row = QtWidgets.QHBoxLayout()
        close = QtWidgets.QPushButton("Close")
        close.setToolTip(theme.CLOSE)
        close.clicked.connect(self.accept)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
