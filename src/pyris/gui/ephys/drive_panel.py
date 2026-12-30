"""Tetrodes that are turned by hand: the user enters each turn, and sees how deep every one is (engine/ephys/drive.py). Nothing here moves a tetrode."""

from __future__ import annotations

import datetime
import threading

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, set_kind

from ...engine.ephys.drive import BACK, BEGIN, DEEPEST_UM, TURN, electrodes_of, read_turns, turns_words
from ...engine.ephys.settings import MOST_TETRODES
from .. import tables, theme

USUAL = ("1/8", "1/4", "1/2", "1")
SHOWN = 500  # entries of the log


def said(entry: dict) -> str:
    """What was entered."""
    if entry["kind"] == BEGIN:
        return f"Log begins: {entry['tetrodes']} tetrodes at {entry['depth_um']:g} µm, {entry['um_per_turn']:g} µm per turn"
    if entry["kind"] == TURN:
        return f"{turns_words(abs(entry['turns']))} {'deeper' if entry['turns'] > 0 else 'back up'}"
    return f"Depth set to {entry['depth_um']:g} µm"


class DrivePanel(QtWidgets.QWidget):
    """tell(problem) shows what could not be done."""

    def __init__(self, engine, tell):
        super().__init__()
        self.engine, self.cfg, self.drive, self.tell = engine, engine.cfg, engine.drive, tell
        self._work: dict | None = None  # what waits for the server, in a thread
        self._shown = None
        self._followed = ""  # the mouse of the program around this page, as it was taken over last
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        for part in (self._mouse(), self._first(), self._tetrodes(), self._log()):
            lay.addWidget(part)
        lay.addStretch(1)
        self.update_status()

    # ------------------------------------------------------------------ parts
    def _mouse(self):
        p = theme.Panel("Subject")
        self.id = QtWidgets.QLineEdit()
        self.id.setPlaceholderText("e.g. AB_261224_001")
        self.id.setAccessibleName("Subject ID")
        self.id.setToolTip("Whose tetrodes they are. Empty at every start of the program")
        self.id.returnPressed.connect(self._open)
        self.open_btn = QtWidgets.QPushButton("Open log")
        self.open_btn.setToolTip("Read how far the tetrodes of this subject were turned until now")
        self.open_btn.clicked.connect(self._open)
        p.body.addLayout(theme.side_by_side((theme.form_field("Subject ID", self.id), 1), (self.open_btn, 0)))
        self.state = theme.Status()
        p.body.addWidget(self.state)
        return p

    def _first(self):
        """For a mouse without a log."""
        p = self.first = theme.Panel("Begin the log")
        self.count = QtWidgets.QSpinBox()
        self.count.setRange(0, MOST_TETRODES)
        theme.word_at_lowest(self.count, "Not entered")
        self.pitch, self.start = QtWidgets.QDoubleSpinBox(), QtWidgets.QDoubleSpinBox()
        self.pitch.setRange(0, 5000)
        theme.word_at_lowest(self.pitch, "Not entered")
        self.start.setRange(-DEEPEST_UM, DEEPEST_UM)
        cells = []
        for box, words, tip in ((self.count, "Tetrodes", "How many can be moved"),
                                (self.pitch, "One turn moves", "The pitch of the screws, as the maker of the drive says"),
                                (self.start, "Depth now", "Of all of them. 0: at the surface of the brain. Single ones can be set afterwards")):
            box.setAccessibleName(words)
            box.setToolTip(tip)
            cells.append((theme.form_field(words, box), 1))
        for box in (self.pitch, self.start):
            box.setDecimals(1)
            box.setSuffix(" µm")
        p.body.addLayout(theme.side_by_side(*cells))
        self.begin_btn = QtWidgets.QPushButton("Begin the log")
        self.begin_btn.setToolTip("Starts the log of the depths for this subject, with the numbers above")
        self.begin_btn.clicked.connect(lambda: self._try(lambda: self.drive.begin(self.count.value(), self.pitch.value(), self.start.value())))
        p.body.addLayout(theme.side_by_side((theme.label(""), 1), (self.begin_btn, 0)))
        return p

    def _tetrodes(self):
        p = self.now = theme.Panel("Tetrodes")
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, ("Tetrode", "Electrodes", "Today", "Turns", "Depth", "Last turned"), numbers=("Today", "Turns", "Depth"), read_only=True)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAccessibleName("Tetrodes")
        self.table.setToolTip("Click on the one that you turn. With Ctrl or Shift: several")
        self._stretch(self.table)
        self.table.setMinimumHeight(300)
        self.table.itemSelectionChanged.connect(self._chosen_changed)
        self.amount = QtWidgets.QComboBox()
        self.amount.setEditable(True)
        self.amount.addItems(USUAL)
        self.amount.setAccessibleName("Turns")
        self.amount.setToolTip("How far you turned the screw: 1/8, 1 1/4 or 0.25")
        self.deeper_btn, self.up_btn, self.set_btn = (QtWidgets.QPushButton(w) for w in ("Turned deeper", "Turned back up", "Set depth…"))
        set_kind(self.deeper_btn, "primary")
        self.deeper_btn.setToolTip("Enter it for the chosen tetrodes. pyRIS moves nothing: turn the screw yourself")
        self.up_btn.setToolTip(self.deeper_btn.toolTip())
        self.set_btn.setToolTip("If you know where the chosen tetrodes really are. Later turns count from there")
        self.deeper_btn.clicked.connect(lambda: self._turned(1))
        self.up_btn.clicked.connect(lambda: self._turned(-1))
        self.set_btn.clicked.connect(self._set_depth)
        p.body.addLayout(theme.side_by_side((theme.form_field("Turns", self.amount), 1), (self.deeper_btn, 0), (self.up_btn, 0), (self.set_btn, 0)))
        self.done = theme.Status()
        p.body.addWidget(self.done)
        p.body.addWidget(self.table, 1)
        return p

    def _log(self):
        p = self.past = theme.Panel("Log")
        self.list = QtWidgets.QTableWidget()
        tables.set_up(self.list, ("Time", "Tetrode", "What", "By"), read_only=True)
        self.list.setAccessibleName("Log")
        self.list.setToolTip("Newest first. Of the chosen tetrodes, or of all if none is chosen")
        self._stretch(self.list)
        self.list.setMinimumHeight(180)
        self.list.itemSelectionChanged.connect(self._buttons)
        p.body.addWidget(self.list, 1)
        self.back_btn = QtWidgets.QPushButton("Take back")
        self.back_btn.setToolTip("The chosen entry was wrong: it stays in the log, but does not count any more")
        self.back_btn.clicked.connect(self._take_back)
        p.body.addLayout(theme.side_by_side((theme.label(""), 1), (self.back_btn, 0)))
        return p

    @staticmethod
    def _stretch(table) -> None:
        head = table.horizontalHeader()
        head.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        head.setStretchLastSection(True)

    # ------------------------------------------------------------------ which mouse. Can take seconds: in a thread
    def _do(self, words, do, then) -> None:
        work = self._work = {"then": then}

        def run():
            try:
                work["value"] = do()
            except Exception as error:
                work["error"] = error
        work["thread"] = threading.Thread(target=run, name="subject of the tetrodes", daemon=True)
        work["thread"].start()
        self.state.set("busy", words)
        self._buttons()

    def _finish(self) -> None:
        work = self._work
        if work is None or work["thread"].is_alive():
            return
        self._work, self._shown = None, None
        if "error" in work:
            self.tell(work["error"])
        else:
            work["then"](work["value"])

    def _open(self) -> None:
        text = self.id.text().strip()
        if self._work is not None or not text:
            return

        def looked(found):
            if len(found.owners) == 1:
                user = found.owners[0]
            else:
                from ..twophoton.mouse_field import OwnerDialog
                dialog = OwnerDialog(found, self)
                if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                    return
                user = dialog.chosen()
            self._do("Reading the log", lambda: self.drive.open(found, user), lambda _: self.id.setText(self.drive.mouse))
        self.drive.leave()
        self.done.clear()
        self._do("Looking for the folder of the subject", lambda: self.drive.look(text), looked)

    # ------------------------------------------------------------------ entries
    def _try(self, do) -> bool:
        try:
            do()
        except ValueError as error:
            self.tell(error)
            return False
        self.update_status()
        return True

    def chosen(self) -> list[str]:
        return [self.table.item(i.row(), 0).text() for i in sorted(self.table.selectionModel().selectedRows(), key=lambda i: i.row())]

    def _turned(self, way: int) -> None:
        names = self.chosen()

        def do():
            self.drive.turn(names, way * read_turns(self.amount.currentText()))
        if self._try(do):
            now = {t.name: t for t in self.drive.table()}
            what = said(self.drive.log.entries[-1])
            self.done.set("ok", f"{names[0]}: {what}, now at {now[names[0]].depth_um:,.0f} µm" if len(names) == 1 else f"{len(names)} tetrodes: {what}")

    def _set_depth(self) -> None:
        names = self.chosen()
        now = {t.name: t.depth_um for t in self.drive.table()}
        depth, ok = QtWidgets.QInputDialog.getDouble(self, "Set depth", f"Depth of {', '.join(names)} in µm:", now[names[0]], -DEEPEST_UM, DEEPEST_UM, 1)
        if ok and self._try(lambda: self.drive.set_depth(names, depth)):
            self.done.set("ok", f"{', '.join(names)}: depth set to {depth:g} µm")

    def _entry(self) -> str:
        """The number of the chosen entry of the log, empty if there is none that counts."""
        rows = self.list.selectionModel().selectedRows()
        number = self.list.item(rows[0].row(), 0).data(QtCore.Qt.ItemDataRole.UserRole) if rows else ""
        return "" if number in self.drive.log.back else number

    def _take_back(self) -> None:
        if self._try(lambda: self.drive.take_back(self._entry())):
            self.done.set("ok", "Taken back")

    # ------------------------------------------------------------------ display
    def update_status(self) -> None:
        self._finish()
        self.drive.save_again()
        mouse = self.drive.mouse_of_the_program
        if mouse != self._followed and not self.id.hasFocus():
            self._followed = mouse
            if mouse:
                self.id.setText(mouse)
        now = self.drive.changes, mouse, self._work is None, str(self.cfg["event_detectors"])
        if now != self._shown:
            self._shown = now
            self._fill()

    def _fill(self) -> None:
        d = self.drive
        begun = d.log.begin is not None
        if (new := bool(d.mouse) and not begun) and self.first.isHidden():
            usual = self.cfg["tetrode_drive"]
            self.count.setValue(int(float(usual["tetrodes"] or 0)))
            self.pitch.setValue(float(usual["um_per_turn"] or 0))
            self.start.setValue(0)
        self.first.setVisible(new)
        self.now.setVisible(begun)
        self.past.setVisible(bool(d.log.entries))
        if self._work is None:
            self.state.set(*self._words(begun))
        rows, today = d.table(), datetime.date.today()
        self.table.setRowCount(len(rows))
        for r, t in enumerate(rows):
            wires = electrodes_of(self.cfg, r + 1)
            texts = (t.name, f"{wires[0]} to {wires[-1]}" if len(wires) > 1 else ", ".join(wires) or "–", turns_words(t.today) if t.today else "–",
                     turns_words(t.turns), f"{t.depth_um:,.0f} µm", "–" if t.last is None else f"{t.last:%H:%M}" if t.last.date() == today else f"{t.last:%Y-%m-%d}")
            self._row(self.table, r, texts, ", ".join(wires))
        self._fill_log()

    def _words(self, begun: bool) -> tuple[str, str]:
        d, now = self.drive, self.drive.mouse_of_the_program
        if not d.mouse:
            return "idle", "No log is open: recordings get no depths"
        if d.error:
            return "error", f"The last entries are not saved yet: {d.error}"
        if now and not d.is_of(now):
            return "warning", f"This is the log of {d.mouse}, but the subject is {now}: recordings get no depths"
        if not d.server:
            return "warning", f"{d.mouse}: the server does not answer. What was entered at other computers is missing here"
        if not begun:
            return "idle", f"{d.mouse} has no log of tetrodes yet"
        return "ok", f"{d.mouse}: the depths are saved with every recording"

    @staticmethod
    def _row(table, r: int, texts, tip: str = "", number=None) -> None:
        for c, text in enumerate(texts):
            item = table.item(r, c)
            if item is None:
                item = QtWidgets.QTableWidgetItem()
                table.setItem(r, c, item)
            item.setText(text)
            item.setToolTip(tip)
        table.item(r, 0).setData(QtCore.Qt.ItemDataRole.UserRole, number)

    def _chosen_changed(self) -> None:
        self._fill_log()

    def _fill_log(self) -> None:
        names, back = set(self.chosen()), self.drive.log.back
        shown = [e for e in reversed(self.drive.log.entries) if e["kind"] != BACK and (not names or e.get("tetrode", "") in names)][:SHOWN]
        self.list.clearSelection()
        self.list.setRowCount(len(shown))
        for r, e in enumerate(shown):
            what = said(e) + (" (taken back)" if e["number"] in back else "")
            self._row(self.list, r, (e["at"][:16].replace("T", " "), e.get("tetrode", "All"), what, e.get("by") or "–"), what, e["number"])
        self._buttons()

    def _buttons(self) -> None:
        free, chosen = self._work is None, bool(self.chosen())
        self.open_btn.setEnabled(free)
        for b in (self.deeper_btn, self.up_btn, self.set_btn):
            b.setEnabled(free and chosen)
        self.back_btn.setEnabled(free and bool(self._entry()))
