"""Channels page: which inputs are recorded, in which order, and in what units."""

from __future__ import annotations

import copy

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...drivers import catalogue
from ...engine.auxrec.settings import START_IN
from ...engine.config import save_overrides
from ...engine.ephys.device import usual_channels
from ...engine.ephys.settings import UNITS, check, kind, of_person
from ...engine.profiles import not_saved
from .. import tables, theme
from ..borders import SIDE, Borders
from ..in_out import DEVICE_TIP, InOut
from ..input_tests import InputTests
from .devices_page import OutputTests

COLUMNS = (("name", "Name"), ("input", "Input"), ("units", "Units"))
AMPLIFIER = (("per_volt", "Units per volt"), ("gain", "Gain"))  # only of a board without headstages
NUMBERS = ("per_volt", "gain")
WORDS = {"patch": "Units per volt: for 1 V at the input with a gain of 1, as in the manual of the amplifier; empty if it is not known yet. The gain is "
                  "what is set at the amplifier. An amplifier that tells its settings (Settings, Amplifier) enters both for the potential and the current.",
         "electrodes": "Inputs: A1-7 is electrode 7 of the headstage A1 (XDAQ: 1-7 for HDMI port 1), in uV. With dc at the end, 1-7dc, the unfiltered signal "
                       "of a headstage for stimulation, in mV. ADC1 to ADC8 (some boards: ADC16) are the analog inputs of the board, in V. P1-7 is channel 7 of a Neuropixels "
                       "probe and P1-7lfp its LFP band, if it gives one by itself (1.0 and Opto), in uV."}
PERSON = ("Inputs: EEG1, EEG2 and so on are the electrodes of the amplifier, in uV; the name is the place on the head, such as Fp1 or O2. AUX1 and so on are the other channels that it "
          "sends, in their own units. Usual channels takes over what the amplifier tells once it is connected.")
NO_CHANNEL = "Line of the NI board (Settings)"


class ChannelsPage(QtWidgets.QWidget):
    def __init__(self, engine):
        super().__init__()
        self.cfg, self.engine = engine.cfg, engine
        self.kind = kind(self.cfg)
        self.cell = self.kind == "patch"
        self._person = of_person(self.cfg)  # looks at every channel, so not for each row
        self.columns = COLUMNS + AMPLIFIER * self.cell
        self.new = {"units": "V", "per_volt": 1.0, "gain": 1.0} if self.cell else {"units": "uV"}
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        panel = columns.add(theme.Panel("Channels"), share=1)
        self.inputs = columns.add(InputTests(engine, self._read, "Changed channels: after a restart."), 460)
        self.tests = OutputTests(engine)
        self.parts = InOut((engine,), columns, self.tests if self.tests.rows else None, 580)
        lay.addWidget(self.parts)
        panel.body.addWidget(theme.label(
            "In the order in which they are in the file. " + (PERSON if self._person else WORDS[self.kind]), wrap=True))
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, [*(words for _, words in self.columns), "Device"], numbers=("Units per volt", "Gain"))
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        for c, width in enumerate((200, 160, 90, 130, 110)[:len(self.columns)]):
            self.table.setColumnWidth(c, width)
        self.at_device = len(self.columns)  # shown beside the input
        self.device = catalogue.device_of(self.cfg, self.kind) or "not entered"
        self.table.horizontalHeaderItem(self.at_device).setToolTip(DEVICE_TIP)
        self.table.horizontalHeader().moveSection(self.at_device, 2)
        self.table.setColumnWidth(self.at_device, 200)
        panel.body.addWidget(self.table, 1)
        self.boxes = {}
        trigger = QtWidgets.QHBoxLayout()
        trigger.setSpacing(SIZE["gap"])
        cell = (("vm", "Membrane potential", "For the seal test and the sweeps"), ("im", "Membrane current", "For the seal test and the sweeps"),
                ("readback", "Command, read back", "The input that records the command output. Protocols are timed by it"))
        trigger_tip = "The channel with the start trigger of the Main. A recording runs while it is high" if self.cell else "A channel, a digital input of the board (TTL1 is the first), or a line of an NI board beside it"
        for key, words, tip in (*(cell if self.cell else ()), ("trigger", START_IN, trigger_tip)):
            box = self.boxes[key] = QtWidgets.QComboBox()
            box.setMinimumWidth(170)
            box.setToolTip(tip)
            trigger.addWidget(theme.form_field(words, box))
        self.threshold = QtWidgets.QDoubleSpinBox()
        self.threshold.setToolTip("Above this value the start trigger counts as high. About half of its height")
        self.threshold.setRange(-1e5, 1e5)
        trigger.addWidget(theme.form_field("High above", self.threshold))
        trigger.addStretch(1)
        panel.body.addLayout(trigger)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.msg = theme.Status()
        usual = () if self.cell else (("Usual channels", self._usual, "Fills the table with the channels that this board usually has"),)
        for words, do, tip in (("Add channel", self._add, "A new row at the end of the table. It is recorded after Apply"),
                               ("Remove channel", self._remove, "Takes the chosen row out of the table. Files that were recorded keep it"), *usual):
            b = QtWidgets.QPushButton(words)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, do=do: do())
            row.addWidget(b)
        row.addWidget(self.msg, 1)
        for words, do, tip in (("Cancel", self.load, theme.CANCEL), ("Apply", self.apply, theme.APPLY)):
            b = QtWidgets.QPushButton(words)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, do=do: do())
            row.addWidget(b)
        panel.body.addLayout(row)
        self.table.itemChanged.connect(lambda item: self._names(True) if item.column() == 0 else None)
        self.table.currentCellChanged.connect(lambda r, *_: self.inputs.choose(self._text(r, 1)))
        self.load()

    def _read(self, seconds: float, column: int | None):
        """Every sample, not the picture for the screen: that is kept for the signals on the first page."""
        return self.engine.latest(seconds, columns=None if column is None else [column])[:2]

    def update_state(self) -> None:
        self.inputs.update_state()
        self.tests.update_state()

    def _wanted(self) -> dict:
        return {**self.cfg, **(self.cfg.get("_pending") or {})}

    def load(self) -> None:
        cfg = self._wanted()
        self.table.setRowCount(0)
        for c in cfg["channels"]:
            self._add(c)
        self._names()
        for key, box in self.boxes.items():
            box.setCurrentText(cfg["patch"][key] if key != "trigger" else cfg["trigger"]["channel"] or NO_CHANNEL)
        self.threshold.setValue(float(cfg["trigger"]["threshold"]))
        self.msg.clear()

    def _add(self, channel: dict | None = None) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, (key, _) in enumerate(self.columns):
            value = (channel or self.new).get(key)
            self.table.setItem(r, c, QtWidgets.QTableWidgetItem("" if value is None else f"{value:g}" if key in NUMBERS else str(value)))
        device = QtWidgets.QTableWidgetItem(self.device)
        device.setFlags(device.flags() & ~QtCore.Qt.ItemFlag.ItemIsEditable)
        device.setToolTip(self.device)
        self.table.setItem(r, self.at_device, device)
        if channel is None:
            self.table.setCurrentCell(r, 0)

    def _remove(self) -> None:
        for r in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(r)
        self._names()

    def _usual(self) -> None:
        """All electrodes of the headstage if the board tells them, else those that a new setup with this board gets, in place of all that are in the table."""
        filling = QtCore.QSignalBlocker(self.table)  # the chosen channels are looked for once, when all are there
        self.table.setRowCount(0)
        name = self._wanted()["hardware"]["electrodes"]
        found = self.engine.about.get("electrodes", {}) if name == self.cfg["hardware"]["electrodes"] else {}
        found_all = self.engine.about.get("channels", []) if name == self.cfg["hardware"]["electrodes"] else []
        inputs = [f"{headstage}-{k}" for headstage, count in found.items() for k in range(1, count + 1)]
        for c in found_all or [{"name": f"CH{k}", "input": i, "units": UNITS["amp"]} for k, i in enumerate(inputs, 1)] or usual_channels(name):
            self._add(c)
        filling.unblock()
        self._names()

    def _text(self, r: int, c: int) -> str:
        item = self.table.item(r, c)
        return item.text().strip() if item is not None else ""

    def _names(self, renamed: bool = False) -> None:
        """A chosen channel is followed when it gets another name. When it is taken out, nothing is chosen, which cannot be applied."""
        names = [n for r in range(self.table.rowCount()) if (n := self._text(r, 0))]
        pulses = [] if self._person else [f"TTL{k}" for k in range(1, 17)]
        for key, box in self.boxes.items():
            now, at = box.currentText(), box.currentIndex()
            words = names if self.cell or key != "trigger" else [*pulses, NO_CHANNEL, *names]
            same = renamed and len(words) == box.count()
            box.clear()
            box.addItems(words)
            box.setCurrentIndex(at if same else words.index(now) if now in words else -1)

    def _channel(self, r: int) -> dict:
        out = {}
        for c, (key, words) in enumerate(self.columns):
            text = self._text(r, c)
            if key in NUMBERS:
                try:
                    out[key] = float(text) if text else None
                except ValueError:
                    raise ValueError(f"{words} of {self._text(r, 0) or f'channel {r + 1}'}: {text} is not a number.") from None
            else:
                out[key] = text
        return out

    def apply(self) -> None:
        if self.engine.state == "recording":
            self.msg.set("error", "Not during a recording.")
            return
        new = copy.deepcopy(self._wanted())
        try:
            if any(box.currentIndex() < 0 for box in self.boxes.values()):
                raise ValueError("A channel that was chosen below is not in the table any more: choose another one.")
            new["channels"] = [self._channel(r) for r in range(self.table.rowCount())]
            trigger = self.boxes["trigger"].currentText()
            new["trigger"] = {"channel": "" if trigger == NO_CHANNEL else trigger, "threshold": self.threshold.value()}
            if self.cell:
                new["patch"].update({k: b.currentText() for k, b in self.boxes.items() if k != "trigger"})
            check(new)
            changed = {k: new[k] for k in ("channels", "trigger", *(("patch",) if self.cell else ()))}
            path = save_overrides(self.cfg, changed)
        except (ValueError, OSError) as error:
            self.msg.set("error", str(error))
            return
        self.cfg.setdefault("_pending", {}).update(changed)
        self.msg.set("warning", not_saved(self.cfg) or f"Saved to {path.name}. Restart the program to use them.")
