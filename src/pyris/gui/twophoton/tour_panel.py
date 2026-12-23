"""Recording at several saved locations (engine: tour.py): a table with one line for each location and what is recorded there."""

from __future__ import annotations

import re

from PyQt6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.twophoton.stage import depth
from ...engine.twophoton.tour import MOVE_S, present_settings
from .. import theme

KINDS = {"time": ("Time series", "time-series", "Frames at one depth for the given time"),
         "z": ("Z series", "z-series", "One stack"),
         "stacks": ("Repeated stacks", "time-z-series", "The stack is repeated"),
         "depths": ("Time at each depth", "time-z-series", "A time series at every depth, for the given time")}
# key in Location.record, title, decimals, lowest, highest, kinds that use it, tooltip
FIELDS = (("time", "Time (s)", 1, 0.1, 86400, ("time", "depths"), "Duration of the time series; with Time at each depth: at every depth"),
          ("start_um", "z start", 1, -1e5, 1e5, ("z", "stacks", "depths"), "µm, fine + coarse z, from the origin of the stage"),
          ("stop_um", "z stop", 1, -1e5, 1e5, ("z", "stacks", "depths"), "µm, fine + coarse z, from the origin of the stage"),
          ("step_um", "Step", 1, 0.1, 1000, ("z", "stacks", "depths"), "µm between two depths"),
          ("frames", "Frames", 0, 1, 100000, ("z", "stacks"), "At every depth"),
          ("repeats", "Stacks", 0, 1, 100000, ("stacks",), "How many"),
          ("interval_s", "Every (s)", 1, 0, 86400, ("stacks",), "From the start of one stack to the start of the next. 0: without a pause"))
WIDTHS = (62, 62, 62, 48, 58, 56, 66)
PAIR = "One value, or two for a z series: 15 to 25 is 15 at its start and 25 at its stop. "


class TourPanel(theme.Panel):
    changed = QtCore.pyqtSignal()

    def __init__(self, engine, problem):
        super().__init__("Record at several locations")
        self.engine, self.tour, self.problem = engine, engine.tour, problem
        self.ready, self.bytes, self._t = False, 0, None
        cfg = engine.cfg
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.words = theme.Status(short=True)
        self.rounds = QtWidgets.QSpinBox()
        self.rounds.setRange(1, 1000)
        self.rounds.setPrefix("Rounds: ")
        self.rounds.setAccessibleName("Rounds")
        self.rounds.setToolTip("How often all ticked locations are visited, one after the other")
        self.rounds.valueChanged.connect(self.check)
        self.take = QtWidgets.QPushButton("Take present")
        self.take.setToolTip("Give the selected locations the present settings: kind of recording, times and z positions of the Acquisition panel, "
                             "laser power and gain. If the z range does not reach a location, it is moved to have that location in its middle.")
        self.take.clicked.connect(self._take)
        self.same = QtWidgets.QPushButton("Same for all")
        self.same.setToolTip("Give all locations the settings of the selected one. A z range is moved along with the depth of the location.")
        self.same.clicked.connect(self._same)
        self.traces = QtWidgets.QPushButton("Traces")
        self.traces.setCheckable(True)
        self.traces.setToolTip("Show the traces of the ROIs in place of the table")
        v.addLayout(theme.side_by_side((self.words, 1), (self.rounds, 0), (self.take, 0), (self.same, 0), (self.traces, 0)))
        self.table = QtWidgets.QTableWidget(0, 0)
        self.light = [("Laser (%)", "Laser power. " + PAIR), *((f"{d['name']} (%)", "Gain. " + PAIR) for d in cfg["detectors"])]
        titles = ["", "Location", "Recording", *(f[1] for f in FIELDS), *(w for w, _ in self.light), "State"]
        self.table.setColumnCount(len(titles))
        self.table.setHorizontalHeaderLabels(titles)
        for c, tip in enumerate(("Tick the locations to record at", "In the order of the saved locations", "What is recorded there",
                                 *(f[6] for f in FIELDS), *(t for _, t in self.light), "")):
            self.table.horizontalHeaderItem(c).setToolTip(tip)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.DoubleClicked | QtWidgets.QAbstractItemView.EditTrigger.EditKeyPressed
                                   | QtWidgets.QAbstractItemView.EditTrigger.AnyKeyPressed | QtWidgets.QAbstractItemView.EditTrigger.SelectedClicked)
        head = self.table.horizontalHeader()
        for c, w in enumerate((30, 62, 168, *WIDTHS, *(72 for _ in self.light), 0)):
            self.table.setColumnWidth(c, w)
        head.setSectionResizeMode(len(titles) - 1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        head.setMinimumSectionSize(24)
        self.table.verticalHeader().setDefaultSectionSize(SIZE["control_height"] + 4)
        self.table.itemChanged.connect(self._edited)
        self.table.itemSelectionChanged.connect(self.update_state)
        v.addWidget(self.table, 1)
        self.show_table(True)

    def show_table(self, on):
        self.table.setVisible(on)
        for w in (self.rounds, self.take, self.same):
            w.setVisible(on)
        self.setMinimumHeight(0)
        self.setMaximumHeight(16777215)
        self.layout().activate()
        self.setFixedHeight(250 if on else self.minimumSizeHint().height())

    # ------------------------------------------------------------------ table
    @property
    def places(self) -> list:
        return self.engine.map.locations

    def chosen(self) -> list:
        return [p for p in self.places if p.record.get("on")]

    def _origin(self) -> float:
        return depth(self.engine.map.origin)

    def _key(self, r: dict, key: str) -> str:
        return ("depth_duration_s" if r["kind"] == "depths" else "duration_s") if key == "time" else key

    def fill(self):
        self.tour.complete()
        t = self.table
        t.blockSignals(True)
        t.setRowCount(len(self.places))
        for i, p in enumerate(self.places):
            self._fill_row(i, p)
        t.blockSignals(False)
        self.check()

    def _fill_row(self, i, p):
        t, r = self.table, p.record
        tick = t.cellWidget(i, 0)
        if tick is None:
            tick = QtWidgets.QCheckBox()
            tick.clicked.connect(lambda on, i=i: self._ticked(i, on))
            t.setCellWidget(i, 0, tick)
        tick.setAccessibleName(f"Record at {p.name}")
        tick.setChecked(r["on"])
        name = QtWidgets.QTableWidgetItem(p.name)
        name.setFlags(name.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
        name.setToolTip(p.name)
        t.setItem(i, 1, name)
        box = t.cellWidget(i, 2)
        if box is None:
            box = theme.ShortCombo()
            box.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
            for key, (words, icon, tip) in KINDS.items():
                box.addItem(theme.own_icon(icon), words, key)
                box.setItemData(box.count() - 1, tip, QtCore.Qt.ItemDataRole.ToolTipRole)
            box.wheelEvent = lambda ev: ev.ignore()  # the wheel scrolls the table
            box.activated.connect(lambda _=0, i=i: self._kind(i))
            t.setCellWidget(i, 2, box)
        box.setAccessibleName(f"Recording at {p.name}")
        box.setCurrentIndex(box.findData(r["kind"]))
        texts = []
        for key, _, decimals, _, _, kinds, _ in FIELDS:
            v = r[self._key(r, key)]
            if key in ("start_um", "stop_um") and v is not None:
                v -= self._origin()
            texts.append(None if r["kind"] not in kinds else "not set" if v is None else f"{v:.{decimals}f}")
        for pair in (r["power"], *r["gains"]):
            one = pair is None or r["kind"] == "time" or pair[0] == pair[1]
            texts.append("–" if pair is None else f"{pair[0]:g}" if one else f"{pair[0]:g} to {pair[1]:g}")
        for c, text in enumerate((*texts, ""), 3):
            item = QtWidgets.QTableWidgetItem(text or "")
            if text is None or c == t.columnCount() - 1:
                item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
            if c < t.columnCount() - 1:
                item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            t.setItem(i, c, item)

    def _show_row(self, i):
        self.table.blockSignals(True)
        self._fill_row(i, self.places[i])
        self.table.blockSignals(False)

    def _kept(self, *rows):
        """What the table says is saved with the locations."""
        try:
            self.engine.map.save()
        except OSError as error:
            self.problem(f"The saved locations could not be written: {error}")
        for i in rows:
            self._show_row(i)
        self.check()

    def _kind(self, i):
        self.places[i].record["kind"] = self.table.cellWidget(i, 2).currentData()
        self._kept(i)

    def _ticked(self, i, on):
        self.places[i].record["on"] = on
        self._kept()

    def _edited(self, item):
        i, c, r = item.row(), item.column(), self.places[item.row()].record
        try:
            if c - 3 < len(FIELDS):
                key, words, decimals, low, high, _, _ = FIELDS[c - 3]
                v, = self._numbers(item.text(), 1, words)
                if not low <= v <= high or (not decimals and v != int(v)):
                    raise ValueError(f"{words}: {'a whole number, ' if not decimals else ''}{low:g} to {high:g}.")
                r[self._key(r, key)] = int(v) if not decimals else v + (self._origin() if key in ("start_um", "stop_um") else 0.0)
            else:
                k = c - 3 - len(FIELDS)
                v = self._numbers(item.text(), 1 if r["kind"] == "time" else 2, self.light[k][0])
                v = [v[0], v[-1]]
                if k == 0:
                    r["power"] = v
                else:
                    r["gains"][k - 1] = v
        except ValueError as error:
            self.problem(f"{self.places[i].name}: {error}")
        self._kept(i)

    @staticmethod
    def _numbers(text, at_most, words) -> list[float]:
        parts = [p for p in re.split(r"\s*(?:to|>|→|–)\s*|\s+", text.replace(",", ".").strip()) if p]
        try:
            out = [float(p) for p in parts]
        except ValueError:
            out = []
        if not 1 <= len(out) <= at_most:
            raise ValueError(f"{words}: enter a number" + (", or two such as 15 to 25." if at_most > 1 else "."))
        return out

    # ------------------------------------------------------------------ several at once
    def _rows(self) -> list[int]:
        return sorted({x.row() for x in self.table.selectionModel().selectedRows()})

    def _take(self):
        rows = self._rows()
        for i in rows:
            p = self.places[i]
            p.record = {"on": p.record["on"], **present_settings(self.engine, p.at)}
        self._kept(*rows)

    def _same(self):
        i = self._rows()[0]
        a = self.places[i]
        for p in self.places:
            if p is not a:
                by = depth(p.at) - depth(a.at)
                p.record = {**a.record, "on": p.record["on"], "gains": [g and list(g) for g in a.record["gains"]], "power": a.record["power"] and list(a.record["power"]),
                            **{k: None if a.record[k] is None else a.record[k] + by for k in ("start_um", "stop_um")}}
        self._kept(*range(len(self.places)))

    # ------------------------------------------------------------------ what it gives
    def check(self, *_):
        """Errors in the line of their location; frames, time and size of all together."""
        self._errors, seconds, size = {}, 0.0, 0
        chosen = self.chosen()
        for p in chosen:
            scan, plan, errors = self.tour.plan(p)
            if errors:
                self._errors[p.name] = errors
                continue
            seconds += plan.seconds + MOVE_S
            size += self.engine.bytes_of(scan, plan)
        n = self.rounds.value()
        self.bytes, self.ready = size * n, bool(chosen) and not self._errors
        if not self.places:
            shown = ("warning", "Save locations first: go to each and press Save here")
        elif not chosen:
            shown = ("warning", "Tick the locations to record at")
        elif self._errors:
            shown = ("error", "Not possible yet: " + "; ".join(f"{k}: {' '.join(v)}" for k, v in self._errors.items()))
        else:
            minutes = seconds * n / 60
            shown = ("ok", f"{len(chosen)} location{'s' if len(chosen) > 1 else ''}, {len(chosen) * n} recording{'s' if len(chosen) * n > 1 else ''}, each with "
                     f"its own stack ID. About " + (f"{seconds * n:.0f} s" if minutes < 2 else f"{minutes:.0f} min") + f", {self.bytes / 1e9:.1f} GB")
        if not self.tour.busy:
            self.words.set(*shown)
        self.update_state()
        self.changed.emit()

    def update_state(self):
        e, t = self.engine, self.tour
        busy = bool(t.busy) or e.state == "recording"
        if busy and self.table.state() == QtWidgets.QAbstractItemView.State.EditingState:
            self.table.setCurrentCell(-1, -1)
        self.table.setEnabled(not busy)
        rows = self._rows()
        self.rounds.setEnabled(not busy)
        self.take.setEnabled(not busy and bool(rows))
        self.same.setEnabled(not busy and len(rows) == 1 and len(self.places) > 1)
        if t.busy != self._t:
            self._t = t.busy
            if t.busy:
                self.words.set("active", t.busy)
            else:
                self.words.set("warning" if t.error == "Stopped." else "error" if t.error else "ok",
                               t.error if t.error and t.error != "Stopped." else f"{'Stopped after' if t.error else 'Done,'} {t.number} of {t.total} recordings")
        last = self.table.columnCount() - 1
        for i, p in enumerate(self.places[:self.table.rowCount()]):
            item = self.table.item(i, last)
            text = ("Now" if t.busy and p.name == t.place.name else ", ".join(t.saved.get(p.name, []))
                    or " ".join(getattr(self, "_errors", {}).get(p.name, [])))
            if item is not None and item.text() != text:
                self.table.blockSignals(True)
                item.setText(text)
                item.setToolTip(text)
                self.table.blockSignals(False)
