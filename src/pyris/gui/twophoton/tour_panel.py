"""Recording at several saved locations (engine: tour.py): a table with one line for each location and what is recorded there."""

from __future__ import annotations

import math
import re

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.twophoton.devices import LOCKED
from ...engine.twophoton.stage import depth
from ...engine.twophoton.tour import MOVE_S, present_settings, rounds_wrong
from .. import tables, theme

KINDS = {"time": ("Time series", "time-series", "Frames at one depth for the given time"),
         "z": ("Z series", "z-series", "One stack"),
         "stacks": ("Repeated stacks", "time-z-series", "The stack is repeated"),
         "depths": ("Time at each depth", "time-z-series", "A time series at every depth, for the given time")}
# key in Location.record, title, decimals, lowest, highest, kinds that use it, tooltip
FIELDS = (("time", "Time (s)", 1, 0.1, 86400, ("time", "depths"), "Duration of the time series; with Time at each depth: at every depth"),
          ("start_um", "z start", 1, -1e5, 1e5, ("z", "stacks", "depths"), "Take the present depth as z start of this location"),
          ("stop_um", "z stop", 1, -1e5, 1e5, ("z", "stacks", "depths"), "Take the present depth as z stop of this location"),
          ("step_um", "Step", 1, 0.1, 1000, ("z", "stacks", "depths"), "µm between two depths"),
          ("frames", "Frames", 0, 1, 100000, ("z", "stacks"), "At every depth"),
          ("repeats", "Stacks", 0, 1, 100000, ("stacks",), "How many"),
          ("interval_s", "Every (s)", 1, 0, 86400, ("stacks",), "From the start of one stack to the start of the next. 0: without a pause"))
WIDTHS = (60, 88, 88, 46, 54, 52, 62)
ENDS = {4: "start_um", 5: "stop_um"}  # columns with a button in place of a number
AWAY_UM = 5.0  # in x and y: farther away from a location the stage may be at another one
PAIR = "One value, or two for a z series: 15 to 25 is 15 at its start and 25 at its stop. "


class TourPanel(theme.Panel):
    changed = QtCore.Signal()

    def __init__(self, engine, problem):
        super().__init__("Record at several locations")
        self.engine, self.tour, self.problem = engine, engine.tour, problem
        self.ready, self.bytes, self._t = False, 0, ""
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
        self.take.setToolTip("Gives the selected locations the present settings: kind, times, z positions, laser power and gain. A z range that "
                             "does not reach a location is moved to have it in the middle")
        self.take.clicked.connect(self._take)
        self.same = QtWidgets.QPushButton("Same for all")
        self.same.setToolTip("Give all locations the settings of the selected one. A z range is moved along with the depth of the location.")
        self.same.clicked.connect(self._same)
        self.follow = QtWidgets.QCheckBox("Follow drift")
        self.follow.setToolTip("Images are taken around each location in the first round. In later rounds the stage first goes to where the tissue is now. "
                               "This needs Calibrate at Find reference once, and gives each location some more seconds of light.")
        self.follow.toggled.connect(self.check)
        self.pulses = QtWidgets.QPushButton("Take pulses")
        self.pulses.setToolTip("Give the selected locations the targets and pulses that the Stimulation page shows now, for example uncaging at some spines. "
                               "As soon as one location has its own, nothing is stimulated at the others. Clear the field to remove them.")
        self.pulses.clicked.connect(self._take_pulses)
        self.go = QtWidgets.QPushButton("Go to")
        self.go.setIcon(theme.own_icon("go-to"))
        self.go.setToolTip("Move x, y and fine z to the selected location, for example to set its z start and z stop")
        self.go.clicked.connect(lambda: self._go_to(self._rows()[0]))
        self.traces = QtWidgets.QPushButton("Traces")
        self.traces.setCheckable(True)
        self.traces.setToolTip("Show the traces of the ROIs in place of the table")
        v.addLayout(theme.side_by_side((self.words, 1), (self.rounds, 0), (self.follow, 0), (self.go, 0), (self.take, 0), (self.pulses, 0), (self.same, 0), (self.traces, 0)))
        self.table = QtWidgets.QTableWidget()
        self.light = [("Laser (%)", "Laser power. " + PAIR), *((f"{d['name']} (%)", "Gain. " + PAIR) for d in cfg["detectors"])]
        aimed = [("Pulses", "Rounds in which this location is stimulated with its own targets and pulses: 2, or 2 to 4. Empty: never")]
        self.own = aimed if engine.has_scan_head else []  # else the light reaches the whole field, and one plan serves all
        titles = ["", "Location", "Recording", *(f[1] for f in FIELDS), *(w for w, _ in self.light + self.own), "State"]
        tables.set_up(self.table, titles, titles[3:-1])
        for c, tip in enumerate(("Tick the locations to record at", "In the order of the saved locations", "What is recorded there",
                                 *(f[6] for f in FIELDS), *(t for _, t in self.light + self.own), "")):
            self.table.horizontalHeaderItem(c).setToolTip(tip)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.DoubleClicked | QtWidgets.QAbstractItemView.EditTrigger.EditKeyPressed
                                   | QtWidgets.QAbstractItemView.EditTrigger.AnyKeyPressed | QtWidgets.QAbstractItemView.EditTrigger.SelectedClicked)
        head = self.table.horizontalHeader()
        for c, w in enumerate((30, 62, 168, *WIDTHS, *(66 for _ in self.light), *(58 for _ in self.own), 0)):
            self.table.setColumnWidth(c, w - 12 if self.own and w in (88, 168) else w)  # room for one more
        head.setSectionResizeMode(len(titles) - 1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        head.setMinimumSectionSize(24)
        self.table.verticalHeader().setDefaultSectionSize(SIZE["control_height"] + 4)
        self.table.itemChanged.connect(self._edited)
        self.table.itemSelectionChanged.connect(self.update_state)
        v.addWidget(self.table, 1)
        self.show_table(True)

    def show_table(self, on):
        self.table.setVisible(on)
        for w in (self.rounds, self.go, self.take, self.same):
            w.setVisible(on)
        self.follow.setVisible(on and bool(self.engine.cfg["drift"]["offered"]))
        self.pulses.setVisible(on and bool(self.own))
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
            tick.setToolTip("With the tick this location is part of the next round")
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
            box.help = "What is recorded at this location"
            box.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
            for key, (words, icon, tip) in KINDS.items():
                box.addItem(theme.own_icon(icon), words, key)
                box.setItemData(box.count() - 1, tip, QtCore.Qt.ItemDataRole.ToolTipRole)
            box.wheelEvent = lambda ev: ev.ignore()  # the wheel scrolls the table
            box.activated.connect(lambda _=0, i=i: self._kind(i))
            t.setCellWidget(i, 2, box)
        box.setAccessibleName(f"Recording at {p.name}")
        box.setCurrentIndex(box.findData(r["kind"]))
        for c, key in ENDS.items():
            b = t.cellWidget(i, c)
            if b is None:
                b = QtWidgets.QPushButton()
                b.setIcon(theme.own_icon("z-start" if key == "start_um" else "z-stop"))
                b.clicked.connect(lambda _=False, i=i, key=key: self._end_here(i, key))
                t.setCellWidget(i, c, b)
            v, used, end = r[key], r["kind"] != "time", "start" if key == "start_um" else "stop"
            b.setEnabled(used)
            b.setText("" if not used else "Set" if v is None else f"{v - self._origin():.1f}")
            b.setAccessibleName(f"z {end} of {p.name}: the present depth")
            b.setToolTip(f"Take the present depth (fine + coarse z) as z {end} of {p.name}. "
                         + ("Not set yet." if v is None else f"Now {v - self._origin():.1f} µm from the origin of the stage.")
                         if used else "Only for a z series")
        texts = []
        for key, _, decimals, _, _, kinds, _ in FIELDS:
            shown = r["kind"] in kinds and key not in ENDS.values()
            texts.append(f"{r[self._key(r, key)]:.{decimals}f}" if shown else None)
        for pair in (r["power"], *r["gains"]):
            one = pair is None or r["kind"] == "time" or pair[0] == pair[1]
            texts.append("–" if pair is None else f"{pair[0]:g}" if one else f"{pair[0]:g} to {pair[1]:g}")
        if self.own:
            first, last = r["opto"]["rounds"] if r.get("opto") else (0, 0)
            texts.append(None if not last else f"{first}" if first == last else f"{first} to {last}")  # nothing to enter without pulses
        for c, text in enumerate((*texts, ""), 3):
            item = QtWidgets.QTableWidgetItem(text or "")
            if text is None or c == t.columnCount() - 1:
                item.setFlags(item.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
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

    # ------------------------------------------------------------------ z start and stop
    def _elsewhere(self, p) -> str:
        """Why the stage may not be at this location. Its depth does not count: that is what is being set."""
        at = self.engine.position()
        far = math.hypot(*(at.get(a, 0.0) - p.at.get(a, 0.0) for a in ("x", "y")))
        turned = abs(at.get("rotation", 0.0) - p.at.get("rotation", 0.0))
        if far <= AWAY_UM and turned <= 0.5:
            return ""
        near = next((x.name for x in self.places if x is not p
                     and math.hypot(*(at.get(a, 0.0) - x.at.get(a, 0.0) for a in ("x", "y"))) <= AWAY_UM), "")
        return ("The stage is " + (f"at {near}, " if near else "") + f"{far:.0f} µm away from {p.name}"
                + (f" and turned by {turned:.1f}°" if turned > 0.5 else "") + ".")

    def _end_here(self, i, key):
        e, p = self.engine, self.places[i]
        at = e.position()
        if "z_fine" not in at or not e.links["stage"].connected:
            return self.problem("The stage gives no position.")
        if e.busy_with or e._way is not None:
            return self.problem("The stage is still moving: press the button again when it stands.")
        self.table.selectRow(i)
        why = self._elsewhere(p)
        if why:
            end = "z start" if key == "start_um" else "z stop"
            answer = self._ask(p, f"You may be at a different ROI. {why}\n\nTake the depth of this place as {end} of {p.name}?")
            if answer == "go":
                return self._go_to(i)
            if answer != "set":
                return
        p.record[key] = round(depth(e.position()), 3)
        self._kept(i)

    def _ask(self, p, words) -> str:
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning, "Different ROI?", words, parent=self)
        choices = {box.addButton("Set anyway", QtWidgets.QMessageBox.ButtonRole.AcceptRole): "set",
                   box.addButton(f"Go to {p.name}", QtWidgets.QMessageBox.ButtonRole.ActionRole): "go"}
        box.setDefaultButton(box.addButton("Cancel", QtWidgets.QMessageBox.ButtonRole.RejectRole))
        box.exec()
        return choices.get(box.clickedButton(), "")

    def _go_to(self, i):
        try:
            self.engine.go_to(self.places[i].at)
        except Exception as error:
            self.problem(str(error))

    def _edited(self, item):
        i, c, r = item.row(), item.column(), self.places[item.row()].record
        try:
            if c - 3 < len(FIELDS):
                key, words, decimals, low, high, _, _ = FIELDS[c - 3]
                v, = self._numbers(item.text(), 1, words)
                if not low <= v <= high or (not decimals and v != int(v)):
                    raise ValueError(f"{words}: {'a whole number, ' if not decimals else ''}{low:g} to {high:g}.")
                r[self._key(r, key)] = v if decimals else int(v)
            elif c - 3 - len(FIELDS) >= len(self.light):
                self._pulses_in(r, item.text())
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

    def _pulses_in(self, r, text):
        words = self.own[0][0]
        if not text.strip():
            del r["opto"]
            return
        v = self._numbers(text, 2, words)
        if any(x != int(x) or x < 1 for x in v) or v[0] > v[-1]:
            raise ValueError(f"{words}: enter a round, or two such as 2 to 4.")
        r["opto"] = {**r["opto"], "rounds": [int(v[0]), int(v[-1])]}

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
            p.record = {"on": p.record["on"], **self._aimed(p), **present_settings(self.engine, p.at)}
        self._kept(*rows)

    @staticmethod
    def _aimed(p) -> dict:
        """Targets belong to one location: they are never taken over from another."""
        return {"opto": p.record["opto"]} if p.record.get("opto") else {}

    def _take_pulses(self):
        plan, n = self.engine.opto_plan, self.rounds.value()
        if not plan.events:
            return self.problem("The Stimulation page has no events yet. Add targets and events there first.")
        rows = self._rows()
        for i in rows:
            r = self.places[i].record
            r["opto"] = {"plan": plan.to_dict(), "rounds": r["opto"]["rounds"] if r.get("opto") else [min(2, n), min(2, n)]}
        self._kept(*rows)

    def _same(self):
        i = self._rows()[0]
        a = self.places[i]
        for p in self.places:
            if p is not a:
                by = depth(p.at) - depth(a.at)
                p.record = {**{k: v for k, v in a.record.items() if k != "opto"}, **self._aimed(p), "on": p.record["on"], "gains": [g and list(g) for g in a.record["gains"]], "power": a.record["power"] and list(a.record["power"]),
                            **{k: None if a.record[k] is None else a.record[k] + by for k in ("start_um", "stop_um")}}
        self._kept(*range(len(self.places)))

    # ------------------------------------------------------------------ what it gives
    def check(self, *_):
        """Errors in the line of their location; frames, time and size of all together."""
        self._errors, seconds, size = {}, 0.0, 0
        chosen = self.chosen()
        for p in chosen:
            scan, plan, errors = self.tour.plan(p, chosen)
            errors += [w for w in [rounds_wrong(p, self.rounds.value())] if w]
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
            aimed = [p.name for p in chosen if p.record.get("opto")]
            shown = ("ok", f"{len(chosen)} location{'s' if len(chosen) > 1 else ''}, {len(chosen) * n} recording{'s' if len(chosen) * n > 1 else ''}, each with "
                     f"its own stack ID. About " + (f"{seconds * n:.0f} s" if minutes < 2 else f"{minutes:.0f} min") + f", {self.bytes / 1e9:.1f} GB" + (f". Stimulation at {', '.join(aimed)}" if aimed else ""))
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
        self.follow.setEnabled(not busy)
        self.pulses.setEnabled(not busy and bool(rows))
        self.go.setEnabled(not busy and len(rows) == 1 and self.engine.links["stage"].connected)
        theme.lock([self.go], LOCKED if self.engine.stage_locked else "")
        self.take.setEnabled(not busy and bool(rows))
        self.same.setEnabled(not busy and len(rows) == 1 and len(self.places) > 1)
        if t.busy != self._t:
            self._t = t.busy
            if t.busy:
                self.words.set("busy", t.busy)
            else:
                self.words.set("warning" if t.error == "Stopped." else "error" if t.error else "ok",
                               t.error if t.error and t.error != "Stopped." else f"{'Stopped after' if t.error else 'Done,'} {t.number} of {t.total} recordings")
        last = self.table.columnCount() - 1
        for i, p in enumerate(self.places[:self.table.rowCount()]):
            item = self.table.item(i, last)
            text = ("Now" if t.busy and not t.ending and p.name == t.place.name else ", ".join(t.saved.get(p.name, []))
                    or " ".join(getattr(self, "_errors", {}).get(p.name, [])))
            if item is not None and item.text() != text:
                self.table.blockSignals(True)
                item.setText(text)
                item.setToolTip(text)
                self.table.blockSignals(False)
