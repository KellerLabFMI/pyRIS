"""The detectors and the rules: a list of them, and the settings of the chosen one below it."""

from __future__ import annotations

import copy
import time

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon

from ...engine.ephys.detectors import DEFAULTS, KINDS, channels_of, waits_ms
from ...engine.ephys.drawing import FULL_MS, WORDS
from ...engine.ephys.electrical import at_events
from ...engine.ephys.host import source_of
from ...engine.ephys.settings import COMMAND, LOWEST_MS, MODES, TOO_QUICK, electrodes, kind, latency_ms, tetrodes
from ...engine.ephys.timing import QUICK_MS, of_loop
from .. import tables, theme
from ..stim_timing import Needs
from .fields import Fields, Item

ACCEPTABLE = (f"Longest delay from an event to the pulses that your experiment accepts. Below {FULL_MS:g} ms less is drawn on the screen to reach "
              "it. All raw data are saved in any case")
REFUSED_S = 20.0  # so long the window says why it has not taken a value
CURRENT = "The current and the times of its pulses are set on the page Stimulation. It is given only in recordings, and only if it is armed there."
MS = {"suffix": " ms", "high": 60000.0}
TIMEOUT = Item("timeout_ms", "Then not again for", tip="So long after an event nothing new counts as one", **MS)
STAYS = Item("stay_ms", "Has to stay so for", tip="0: at once. The event comes later by this time", **MS)
LOW, HIGH = (Item(k, words, low=0.1, high=20000, suffix=" Hz", tip="Only this range of frequencies is looked at") for k, words in (("low_hz", "Band from"), ("high_hz", "to")))
LEARN = Item("learn_s", "Learns for", low=0.1, high=600, suffix=" s", tip="What is usual in this signal, from the start of listening on")
OTHERS = "others"  # in the place of channels: the user types them
INPUTS = {
    "crossing": (Item("direction", "Direction", "choice", options=(("rising", "Upwards"), ("falling", "Downwards"), ("both", "Both")), tip="In which direction the signal has to cross the threshold"),
                 Item("threshold", "Threshold", low=-1e5, high=1e5, decimals=3, tip="The event is where the signal crosses this value"),
                 Item("unit", "Threshold in", "choice", options=(("signal", "Units of the signal"), ("noise", "Times the noise, from its middle")),
                      tip="Times the noise follows a signal that is larger on one day than on another"),
                 STAYS, TIMEOUT),
    "band": (LOW, HIGH, Item("threshold", "Above the mean by", high=1000, suffix=" SD",
                              tip="How much stronger than usual the band has to be, in standard deviations. Higher finds fewer events"),
             Item("window_ms", "Strength over", tip="Root mean square of the last so many ms", **MS), STAYS, TIMEOUT, LEARN),
    "phase": (LOW, HIGH, Item("phase_deg", "Phase", low=-360, high=360, suffix="°", tip="0: peak, 90: falling, 180: trough, 270: rising"),
              Item("threshold", "Only above", high=1000, decimals=2, suffix=" × mean", tip="Amplitude of the oscillation"),
              Item("ahead_ms", "Tell it earlier by", tip="For the time that the output needs: see Delay on the page Closed loop", **MS), TIMEOUT, LEARN),
    "spikes": (LOW, HIGH, Item("threshold", "Below zero by", high=1000, suffix=" × noise",
                                tip="How deep a spike has to be. Higher misses small spikes, lower takes noise for spikes"), TIMEOUT, LEARN,
               Item("max_units", "Units at most", "whole", 1, 20, tip="Into how many cells the spikes are sorted at most"),
               Item("learn_spikes", "Learns from", "whole", 30, 100000, " spikes", tip="The shapes of the cells are learned from the first spikes, so many")),
}


class _List(QtWidgets.QWidget):
    """rows of cfg, a table of them and the inputs of the chosen one. A subclass knows what a row is."""

    HEAD: tuple = ()
    WIDTHS: tuple = ()  # of the columns but the last one, which gets the rest
    TITLE = ADD = CHOSEN = ""

    def __init__(self, engine, change):
        super().__init__()
        self.engine, self.cfg, self.change = engine, engine.cfg, change
        self.lay = QtWidgets.QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(SIZE["gap"])
        self.above()
        p = theme.Panel(self.TITLE)
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, self.HEAD, numbers=("Found",), read_only=True)
        self.table.setMinimumHeight(170)
        self.table.horizontalHeader().setStretchLastSection(True)
        for c, width in enumerate(self.WIDTHS):
            self.table.setColumnWidth(c, width)
        self.table.itemSelectionChanged.connect(self._chosen)
        p.body.addWidget(self.table)
        row = self.buttons = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.add_btn, self.remove_btn = QtWidgets.QPushButton(self.ADD), QtWidgets.QPushButton("Remove")
        self.add_btn.setToolTip("A new row in this list, with usual settings to begin with")
        self.remove_btn.setToolTip("Takes the chosen row out of this list")
        self.add_btn.clicked.connect(self._add)
        self.remove_btn.clicked.connect(self._remove)
        row.addWidget(self.add_btn)
        row.addWidget(self.remove_btn)
        row.addStretch(1)
        p.body.addLayout(row)
        self.lay.addWidget(p)
        self.form = theme.Panel(self.CHOSEN)
        self.lay.addWidget(self.form)
        self.lay.addStretch(1)
        self.fields = None
        self.fill(0)

    def above(self) -> None:
        """Panels above the list."""

    def rows(self) -> list[dict]:
        raise NotImplementedError

    def store(self, rows: list[dict]) -> bool:
        raise NotImplementedError

    def words(self, row: dict) -> tuple:
        raise NotImplementedError

    def make_fields(self, row: dict) -> Fields:
        raise NotImplementedError

    def new(self) -> dict:
        raise NotImplementedError

    def whole(self, row: dict) -> dict:
        """The row with what the engine takes for settings that it does not name."""
        return row

    @property
    def at(self) -> int:
        return self.table.currentRow()

    def fill(self, choose: int) -> None:
        rows = self.rows()
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, text in enumerate(self.words(row)):
                self.table.setItem(r, c, QtWidgets.QTableWidgetItem(text))
        self.table.blockSignals(False)
        self.table.selectRow(min(choose, len(rows) - 1))
        self._chosen()

    def _chosen(self) -> None:
        rows = self.rows()
        self.remove_btn.setEnabled(0 <= self.at < len(rows))
        self.form.setVisible(0 <= self.at < len(rows))
        if self.fields is not None:
            self.form.body.removeWidget(self.fields)
            self.fields.hide()
            self.fields.deleteLater()
            self.fields = None
        if 0 <= self.at < len(rows):
            row = rows[self.at]
            self.fields = self.make_fields(row)
            self.fields.show_values(self.whole(row))
            self.fields.changed.connect(self._changed)
            self.form.body.addWidget(self.fields)

    def _changed(self, key, value) -> None:
        rows = copy.deepcopy(self.rows())
        self.edit(rows[self.at], key, value)
        self.store(rows)
        at = self.at
        QtCore.QTimer.singleShot(0, self, lambda: self.fill(at))  # not while the input that has changed is still at it

    def edit(self, row: dict, key: str, value) -> None:
        row[key] = value

    def _add(self) -> None:
        rows = [*copy.deepcopy(self.rows()), self.new()]
        if self.store(rows):
            self.fill(len(rows) - 1)

    def _remove(self) -> None:
        rows = copy.deepcopy(self.rows())
        del rows[self.at]
        if self.store(rows):
            self.fill(max(0, self.at - 1))

    def _free(self, words: str) -> str:
        names = [r["name"] for r in self.rows()]
        return next(n for n in (words if k == 1 else f"{words} {k}" for k in range(1, 1000)) if n not in names)


class DetectorList(_List):
    HEAD, WIDTHS = ("Name", "Channel", "Found", "State"), (120, 100, 60)
    TITLE, ADD, CHOSEN = "What is looked for", "Add detector", "The chosen detector"

    def __init__(self, engine, change):
        super().__init__(engine, change)
        self.tetrodes_btn = QtWidgets.QPushButton("Add one for each tetrode")
        self.tetrodes_btn.setToolTip("A detector for the spikes of electrodes 1 to 4, one for 5 to 8, and so on, in the order of the page Channels. Other "
                                     "electrodes can be chosen for each of them")
        self.tetrodes_btn.clicked.connect(self._add_tetrodes)
        self.buttons.insertWidget(1, self.tetrodes_btn)
        self.show_kind()

    def show_kind(self) -> None:
        """For what the board records now."""
        self.tetrodes_btn.setVisible(source_of(self.cfg) == "tetrode")

    def rows(self):
        return self.cfg["event_detectors"]

    def store(self, rows):
        return self.change({"event_detectors": rows})

    def words(self, row):
        return row["name"], self._short(channels_of(row)), "", "" if row["on"] else "Off"

    def _tetrodes(self) -> list[list[str]]:
        """Four electrodes each, in the order of the channels."""
        return tetrodes(self.cfg)

    def _short(self, channels: list[str]) -> str:
        return f"{channels[0]} to {channels[-1]}" if channels in self._tetrodes() else ", ".join(channels)

    def _add_tetrodes(self) -> None:
        rows = copy.deepcopy(self.rows())
        have = [channels_of(r) for r in rows if r["kind"] == "spikes"]
        for four in self._tetrodes():
            if four not in have:
                names = [r["name"] for r in rows]
                name = next(n for k in range(1, 1000) if (n := f"Tetrode {k}") not in names)
                rows.append({"name": name, "kind": "spikes", "channel": ", ".join(four), "on": True, **DEFAULTS["spikes"]})
        if self.store(rows):
            self.fill(len(rows) - 1)

    def _channel_item(self, row) -> Item:
        names, own = [c["name"] for c in self.cfg["channels"]], channels_of(row)
        options = [(n, n) for n in names]
        if row["kind"] != "spikes" or not electrodes(self.cfg):
            return Item("channel", "Channel", "choice", options=tuple(options), tip="The signal in which it is looked for")
        options += [(", ".join(four), f"{self._short(four)} (tetrode)") for four in self._tetrodes()]
        if len(own) > 1 and own not in self._tetrodes():
            options.append((", ".join(own), ", ".join(own)))
        return Item("channel", "Electrodes", "choice", options=(*options, (OTHERS, "Others…")),
                    tip="Of several electrodes that see the same cells the spikes are sorted together. A tetrode has four")

    def new(self):
        first = self.cfg["patch"]["vm"] if kind(self.cfg) == "patch" else self.cfg["channels"][0]["name"]
        return {"name": self._free("Detector"), "kind": "crossing", "channel": first, "on": True, **DEFAULTS["crossing"]}

    def whole(self, row):
        return {**DEFAULTS[row["kind"]], **row, "channel": ", ".join(channels_of(row))}

    def make_fields(self, row):
        return Fields([Item("name", "Name", "text", tip="What the detector is called, here and in the files"),
                       Item("on", "On", "tick", tip="Without the tick it finds nothing. Its settings stay"),
                       Item("kind", "Looks for", "choice", options=tuple(KINDS.items()), tip="What counts as an event in the signal"),
                       self._channel_item(row), *INPUTS[row["kind"]]])

    def _typed(self, row) -> str:
        text, _ = QtWidgets.QInputDialog.getText(self, "Electrodes", "Electrodes whose spikes are sorted together, with a comma between them:",
                                                 text=", ".join(channels_of(row)))
        return text

    def edit(self, row, key, value):
        if key == "kind" and value != row["kind"]:
            keep = {k: row[k] for k in ("name", "channel", "on")}
            if value != "spikes":  # these look at one channel
                keep["channel"] = channels_of(row)[0]
            row.clear()
            row.update(keep, kind=value, **DEFAULTS[value])
        elif key == "channel" and value == OTHERS:
            row[key] = ", ".join(channels_of({key: self._typed(row)})) or row[key]
        else:
            if key == "name":  # the rules name it
                self._renamed = row[key], value
            row[key] = value

    def _changed(self, key, value):
        self._renamed = None
        rows = copy.deepcopy(self.rows())
        self.edit(rows[self.at], key, value)
        sections = {"event_detectors": rows}
        if self._renamed:
            old, new = self._renamed
            loop = copy.deepcopy(self.cfg["closed_loop"])
            for rule in loop["rules"]:
                rule["detector"] = new if rule["detector"] == old else rule["detector"]
            sections["closed_loop"] = loop
        self.change(sections)
        at = self.at
        QtCore.QTimer.singleShot(0, self, lambda: self.fill(at))

    def update_status(self) -> None:
        views = {v["name"]: v for v in self.engine.now.get("detectors", ())}
        for r, row in enumerate(self.rows()):
            v = views.get(row["name"])
            texts = ("", "" if row["on"] else "Off") if v is None else (
                f"{v['count']:,}", "Learning" if not v["ready"] else v["sorting"]["state"].removesuffix(" spikes").capitalize() if "sorting" in v else "On")
            for c, text in zip((2, 3), texts):
                item = self.table.item(r, c)
                if item is not None and item.text() != text:
                    item.setText(text)


class RuleList(_List):
    HEAD, WIDTHS = ("Name", "Output", "State"), (180, 100)
    TITLE, ADD, CHOSEN = "What is done", "Add rule", "The chosen rule"

    def above(self):
        p = theme.Panel("Closed loop")
        self.on_btn = theme.LitButton("Closed loop off")
        self.on_btn.setToolTip("While it is on, the rules below answer the events. It is always off when the program starts")
        self.on_btn.clicked.connect(lambda: self.change({"closed_loop": {**self.cfg["closed_loop"], "on": not self.cfg["closed_loop"]["on"]}}))
        self.state = theme.Status()
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.needs_btn = QtWidgets.QPushButton("Requirements…")
        self.needs_btn.setToolTip("What the computer, the board and the detectors need for answers within 1 ms")
        self.needs_btn.clicked.connect(lambda: self.what_it_needs(latency_ms(self.cfg)).agreed())
        row.addWidget(self.on_btn)
        row.addWidget(self.state, 1)
        row.addWidget(self.needs_btn)
        p.body.addLayout(row)
        ask = QtWidgets.QHBoxLayout()
        ask.setSpacing(SIZE["gap"])
        self.asked = QtWidgets.QDoubleSpinBox()
        self.asked.setAccessibleName("Acceptable delay")
        self.asked.setRange(0.01, 1000)
        self.asked.setDecimals(2)
        self.asked.setSingleStep(0.5)
        self.asked.setSuffix(" ms")
        self.asked.setKeyboardTracking(False)
        self.asked.setToolTip(ACCEPTABLE)
        self.asked.setValue(latency_ms(self.cfg))
        self.asked.valueChanged.connect(self._ask)
        ask.addWidget(theme.label("Acceptable delay"))
        ask.addWidget(self.asked)
        ask.addWidget(theme.label(f"Shortest possible: {LOWEST_MS:g} ms"))
        ask.addStretch(1)
        p.body.addLayout(ask)
        self.ask_note, self._refused, self._until = theme.Status(), "", 0.0  # what was refused, and how long that is said
        self.ask_note.hide()
        p.body.addWidget(self.ask_note)
        cells = QtWidgets.QGridLayout()
        self.values = {}
        for n, (key, words, tip) in enumerate((
                ("done", "Given", ""), ("sham", "Left out by chance", "Decided by the probability of the rule; written down like the others"),
                ("failed", "Failed", "The output was still busy"),
                ("delay_ms", "Delay", "Median, from the event to the start of the output, without the delay that is set. As this computer sees it: "
                                      "the recorded pulses tell the true time"), ("slowest_ms", "Longest delay", "Of the last 200"),
                ("late", "Too late", "Answers that began later than the acceptable delay"),
                ("reached_ms", "Reached", "Measured all the time, also without events: 99 of 100 answers would begin within this. The way through the cables "
                                          "and the board comes on top"),
                ("start_ms", "Start of the output", "The part of the delay that the board of the output needs to start it, median. Boards in a slot of the "
                                                    "computer start more quickly than those at a USB port"))):
            v = self.values[key] = theme.label("–", "numbers")
            cell = theme.form_field(words, v)
            cell.setToolTip(tip)
            cells.addWidget(cell, n // 4, n % 4)
        p.body.addLayout(cells)
        self.lay.addWidget(p)
        self._were = self.outputs

    @property
    def outputs(self) -> tuple:
        """(name, words) of what a rule can start. The electrodes among them are chosen on the page Stimulation."""
        return (*((o["name"], o["name"]) for o in self.cfg["pulse_outputs"]),
                *(((COMMAND, "Command of the amplifier"),) if kind(self.cfg) == "patch" else ((n, f"{n} (current)") for n in at_events(self.cfg))))

    def what_it_needs(self, ms: float, use: str = "") -> Needs:
        box = Needs(f"Closed loop: answers within {ms:g} ms", f"To answer an event within {ms:g} ms, the closed loop needs:", use, self)
        box.show_needs(of_loop(self.engine))
        return box

    def _ask(self, ms: float) -> None:
        """Another acceptable delay. What is not possible is refused, and the field shows again what counts. Before it gets 1 ms or shorter, it is
        said what that needs."""
        if ms < LOWEST_MS:
            self._refused, self._until = TOO_QUICK.format(ms), time.monotonic() + REFUSED_S
            self._show_asked()
            self.show_acceptable()
            return
        self._refused = ""
        if ms > QUICK_MS or ms >= latency_ms(self.cfg) or self.what_it_needs(ms, f"Use {ms:g} ms").agreed():
            self.change({"closed_loop": {**self.cfg["closed_loop"], "latency_ms": ms}})
        self.show_acceptable()
        self._show_asked()

    def show_acceptable(self) -> None:
        """What is set, here or on the page Settings."""
        self.asked.blockSignals(True)
        self.asked.setValue(latency_ms(self.cfg))
        self.asked.blockSignals(False)

    def _show_asked(self) -> None:
        """What is refused, what this computer does not reach, or what is not drawn for it."""
        d, on = self.engine.drawing, self.cfg["closed_loop"]["on"]
        if time.monotonic() > self._until:
            self._refused = ""
        kind_, words = ("error", self._refused) if self._refused else \
            ("error", f"{latency_ms(self.cfg):g} ms are not reached, the answers come within {d.missed:.1f} ms. See the log") if on and d.missed is not None else \
            ("active", f"{WORDS[d.level]}, so that this is reached. Switch the closed loop off and on for the full view") if on and d.level else ("", "")
        self.ask_note.set(kind_, words)
        self.ask_note.setVisible(bool(words))

    def rows(self):
        return self.cfg["closed_loop"]["rules"]

    def store(self, rows):
        return self.change({"closed_loop": {**self.cfg["closed_loop"], "rules": rows}})

    def words(self, row):
        return row["name"], row["output"], "On" if row["on"] else "Off"

    def new(self):
        first = next(iter(self.cfg["event_detectors"]), {"name": ""})
        return {"name": self._free("Rule"), "on": False, "detector": first["name"], "spike_unit": 0, "output": self.outputs[0][0],
                "delay_ms": 0.0, "width_ms": 10.0, "pulses": 1, "frequency_hz": 20.0, "amplitude": 0.0, "probability": 1.0, "wait_s": 1.0,
                "most": 0, "gate": "", "gate_above": 0.0, "recording_only": True}

    def make_fields(self, row):
        kinds = {d["name"]: d["kind"] for d in self.cfg["event_detectors"]}
        items = [Item("name", "Name", "text", tip="What the rule is called, here and in the files"),
                 Item("on", "On", "tick", tip="Without the tick it gives nothing. Its settings stay"),
                 Item("detector", "When this happens", "choice", options=tuple((n, n) for n in kinds), tip="The detector whose events give the pulses"),
                 Item("output", "Give pulses at", "choice", options=self.outputs, tip="The output that gets the pulses")]
        if kinds.get(row["detector"]) == "spikes":
            items.append(Item("spike_unit", "Only for unit", "whole", 0, 20, tip="0: for every spike"))
        if row["output"] == COMMAND:
            items.append(Item("amplitude", "Height", low=-1e4, high=1e4, suffix=f" {MODES[self.cfg['command']['mode']][0]}",
                              tip="Added to the holding value"))
        current = row["output"] in at_events(self.cfg)
        items += [Item("delay_ms", "Delay", high=60000, decimals=2, suffix=" ms", tip="Waits so long after the event before the first pulse"),
                  *([] if current else [
                      Item("width_ms", "Length of a pulse", low=0.01, high=60000, decimals=2, suffix=" ms", tip="How long the output is on for each pulse"),
                      Item("pulses", "Pulses", "whole", 1, 10000, tip="How many pulses each event gives"),
                      Item("frequency_hz", "Frequency", low=0.01, high=10000, suffix=" Hz", tip="How fast the pulses of one event follow each other")]),
                  Item("probability", "Probability", high=1, decimals=2, tip="Below 1, some events are left out by chance: control trials"),
                  Item("wait_s", "At least between two", high=3600, suffix=" s", tip="Events that come sooner after the last pulses give nothing"),
                  Item("most", "At most in a recording", "whole", 0, 100000, tip="0: no limit"),
                  Item("gate", "Only while", "choice", options=(("", "Always"), *((c["name"], c["name"]) for c in self.cfg["channels"])),
                       tip="Pulses are given only while this signal is high enough, for example the running speed"),
                  *([Item("gate_above", "is above", low=-1e5, high=1e5, decimals=3, tip="In the units of this signal")] if row["gate"] else []),
                  *([] if current else [Item("recording_only", "Only during recordings", "tick", tip="Off: pulses are also given while the board only listens")])]
        return Fields(items)

    def _chosen(self):
        super()._chosen()
        if self.fields is not None:
            b = QtWidgets.QPushButton("Give it now")
            b.setIcon(icon("play"))
            b.setToolTip("Once, without an event. The rule has to be on")
            name, on = self.rows()[self.at]["name"], self.rows()[self.at]["on"]
            b.clicked.connect(lambda: self.give(name))
            b.setEnabled(on)
            self.fields.layout().addWidget(b, self.fields.layout().rowCount(), 0)
            for words in filter(None, (self.current(self.rows()[self.at]), self.waiting(self.rows()[self.at]))):
                self.fields.layout().addWidget(theme.label(words, wrap=True), self.fields.layout().rowCount(), 0, 1, -1)

    def current(self, rule: dict) -> str:
        return CURRENT if rule["output"] in at_events(self.cfg) else ""

    def waiting(self, rule: dict) -> str:
        """What takes time before an answer can begin, besides the computer."""
        d = next((d for d in self.cfg["event_detectors"] if d["name"] == rule["detector"]), None)
        ms = waits_ms(d, int(rule["spike_unit"])) if d else 0.0
        if not ms:
            return ""
        return (f"The unit of a spike is known {ms:g} ms after it. Unit 0, every spike, is answered as soon as a spike begins." if d["kind"] == "spikes" else
                f"{d['name']} waits {ms:g} ms until it is sure. Only then the delay begins.")

    def give(self, name):
        try:
            self.engine.give(name)
            self.state.set("", "")
        except Exception as error:
            self.state.set("error", str(error))

    def update_status(self) -> None:
        if self._were != self.outputs:  # an electrode was chosen on the page Stimulation
            self._were = self.outputs
            self.state.set("", "")
            self.fill(max(0, self.at))
        on, now = self.cfg["closed_loop"]["on"], self.engine.now.get("loop", {})
        self.on_btn.setEnabled(self.engine.listening)
        self.add_btn.setEnabled(bool(self.outputs))
        if not self.outputs:
            self.state.set("idle", "No output yet. An electrode is one if its pulses start at events (page Stimulation)" if self.engine.stim.electrical else
                           "This setup has no output for pulses")
        self.on_btn.set_lit(on)
        self.on_btn.setText(f"Closed loop {'on' if on else 'off'}")
        for key, v in self.values.items():
            value = now.get(key)
            v.setText("–" if value is None else f"{value:,}" if not key.endswith("_ms") else f"{value:.{2 if value < 10 else 1}f} ms")
        self._show_asked()
