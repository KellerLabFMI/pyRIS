"""What is at the electrodes: the headstages that were found, their filters, the reference and the sync pulse, and in a panel of its own the impedances."""

from __future__ import annotations

import re
import textwrap

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import COLOR, SIZE

from ...engine.ephys.device import GROUND, is_open
from ...engine.ephys.settings import REFERENCES, electrodes, of_person, reference
from .. import tables, theme
from .fields import Fields, Item


def ohms(value: float | None) -> str:
    if value is None:
        return "–"
    return f"{value / 1e6:.2f} MΩ" if value >= 1e6 else f"{value / 1e3:.0f} kΩ"


def in_order(name: str) -> list:
    """For sorting: in alphabetical order, and CH2 before CH10."""
    return [int(part) if n % 2 else part.lower() for n, part in enumerate(re.split(r"(\d+)", name))]


def partners(names) -> str:
    """The first ones of the electrodes with which one has a shunt, and how many more there are."""
    names = ["Ground" if name == GROUND else name for name in sorted(names, key=in_order)]
    return ", ".join(names) if len(names) < 4 else f"{names[0]}, {names[1]} and {len(names) - 2} more"


class ElectrodePanel(QtWidgets.QWidget):
    """change(sections) gives new settings to the engine; it returns False if they cannot be used. listen() starts listening again."""

    def __init__(self, engine, change, tell, listen):
        super().__init__()
        self.engine, self.cfg, self.change, self.tell, self.listen = engine, engine.cfg, change, tell, listen
        self._again = False  # listen again when the impedances are measured
        self._shown, self._shunts = None, ()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(self._headstages())
        lay.addWidget(self._reference())
        lay.addStretch(1)
        self.impedance_panel = self._impedances()  # the window has a tab for it
        self.load()

    # ------------------------------------------------------------------ parts
    def _headstages(self):
        person = of_person(self.cfg)
        p = theme.Panel("Amplifier" if person else "Headstages")
        self.found = theme.Status()
        p.body.addWidget(self.found)
        grid = QtWidgets.QGridLayout()
        self.values = {}
        for n, (key, words, tip) in enumerate((
                ("low_hz", "Band from", "What the amplifiers in the headstage are set to: the nearest to the wish in Settings, Board"), ("high_hz", "to", ""),
                ("dsp_hz", "Offset filter", "The headstage takes out what is slower than this, after the numbers are made"))):
            v = self.values[key] = theme.label("–", "numbers")
            cell = theme.form_field(words, v)
            cell.setToolTip(tip)
            if person:  # such an amplifier does not tell its band
                cell.hide()
            grid.addWidget(cell, 0, n)
        p.body.addLayout(grid)
        self.sync = theme.Status()
        self.sync.setToolTip("Pulses of random length on this line, recorded here and by the auxiliary recorder: they tell afterwards which sample "
                             "of the one belongs to which of the other")
        p.body.addWidget(self.sync)
        return p

    def _reference(self):
        p = theme.Panel("Reference and view")
        kinds = {**REFERENCES, **({"": "Its reference electrode (as recorded)"} if of_person(self.cfg) else {})}
        self.kind = Fields([Item("kind", "Reference of the electrodes", "choice", options=tuple(kinds.items()),
                                 tip="A mean is taken off all electrodes for the display, the detectors and the closed loop. The file always has "
                                     "each electrode against its reference input")], 1)
        self.kind.changed.connect(self._kind_changed)
        self.some = Fields([Item("names", "Electrodes, with commas between them", "text", tip="The mean of these is taken off all, for example CH1, CH5")], 1)
        self.some.changed.connect(lambda key, value: self._set(value))
        p.body.addWidget(self.kind)
        p.body.addWidget(self.some)
        only = "Only for the view, and only the electrodes. The file, the detectors and the closed loop are not filtered"
        most = float(self.cfg["electrodes"]["sample_rate_hz"]) / 2
        self.band = Fields([Item("low", "Drawn from", high=most, suffix=" Hz", tip=only), Item("high", "to", high=most, suffix=" Hz", tip=only),
                            Item("negative_up", "Negative upwards", "tick", tip="As is usual for EEG. Only in the live view")])
        for key, words in (("low", "Lowest"), ("high", "Highest")):
            theme.word_at_lowest(self.band.inputs[key], words)  # 0: no limit
            self.band.inputs[key].setStepType(QtWidgets.QAbstractSpinBox.StepType.AdaptiveDecimalStepType)
        self.band.changed.connect(self._view_changed)
        p.body.addWidget(self.band)
        return p

    def _impedances(self):
        p = theme.Panel("Impedances")
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.measure_btn = QtWidgets.QPushButton("Measure")
        self.measure_btn.setToolTip("With a small current at each electrode, one after the other. Listening stops meanwhile")
        self.measure_btn.clicked.connect(self._measure)
        self.measure_words = theme.Status()
        self.limit = QtWidgets.QSpinBox()
        self.limit.setRange(0, 20000)
        self.limit.setSuffix(" kΩ")
        theme.word_at_lowest(self.limit, "None")
        self.limit.setStepType(QtWidgets.QAbstractSpinBox.StepType.AdaptiveDecimalStepType)
        self.limit.setKeyboardTracking(False)
        self.limit.setToolTip("The highest impedance that you want. The names of the electrodes below it are green, and the others come first. "
                              "Those with a shunt are red and never green. 0: no limit")
        self.limit.setAccessibleName("Upper limit")
        self.limit.setValue(int(self.cfg["display"].get("impedance_limit_kohm") or 0))
        self.limit.valueChanged.connect(self._limit_changed)
        row.addWidget(self.measure_btn)
        row.addWidget(self.measure_words, 1)
        row.addWidget(theme.label("Upper limit"))
        row.addWidget(self.limit)
        p.body.addLayout(row)
        self.table = QtWidgets.QTableWidget()
        tables.set_up(self.table, ("Electrode", "Input", "Impedance", "Phase", "Shunted with"), numbers=("Impedance", "Phase"), read_only=True)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.NoSelection)  # it would hide the colour of a name
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        head.setStretchLastSection(True)
        self.table.horizontalHeaderItem(4).setToolTip(
            "Electrodes that are connected with each other, for example by moisture: they record nearly the same. If they are many at once, look "
            "at the ground first")
        self.table.setMinimumHeight(200)
        names = electrodes(self.cfg)
        self.rows = [c for c in self.cfg["channels"] if c["name"] in names]
        self.table.setRowCount(len(self.rows))
        for r in range(len(self.rows)):
            for k in range(self.table.columnCount()):
                self.table.setItem(r, k, QtWidgets.QTableWidgetItem())
        self._fill()
        p.body.addWidget(self.table, 1)
        return p

    # ------------------------------------------------------------------ what the user does
    def _kind_changed(self, key, value):
        if value == "some":
            self.some.setVisible(True)
            self._set(", ".join(reference(self.cfg)[:1] or electrodes(self.cfg)[:1]))
        else:
            self._set(value)

    def _view_changed(self, key, value):
        shown = self.cfg["display"]
        if key == "negative_up":
            shown["negative_up"] = bool(value)
        else:
            shown["band_hz"] = [float(self.band.inputs[k].value()) for k in ("low", "high")]

    def _set(self, value: str) -> None:
        self.change({"reference": value})
        self.load()

    def _limit_changed(self, value: int) -> None:
        self.cfg["display"]["impedance_limit_kohm"] = value
        self._fill()

    def _measure(self) -> None:
        try:
            again = self.engine.listening
            self.engine.stop()
            self.engine.start_impedances()
            self._again = again
        except Exception as error:
            self.tell(error)

    # ------------------------------------------------------------------ display
    def load(self) -> None:
        now = str(self.cfg["reference"]).strip()
        kind = now.lower() if now.lower() in ("", "all") else "some"
        self.kind.show_values({"kind": kind})
        self.some.show_values({"names": now if kind == "some" else ""})
        self.some.setVisible(kind == "some")
        shown = self.cfg["display"]
        low, high = shown.get("band_hz") or (0.0, 0.0)
        self.band.show_values({"low": low, "high": high, "negative_up": shown.get("negative_up")})

    def update_status(self) -> None:
        e, about = self.engine, self.engine.about
        found = about.get("headstages", ())
        self.found.set(*(("ok", ", ".join(found)) if found else ("idle", "Not looked for yet") if e.starting or not e.label else
                         ("warning", "No headstage was found")))
        for key, v in self.values.items():
            hz = about.get(key)
            v.setText("–" if hz is None else "Off" if hz == 0 else f"{hz:.2f} Hz" if hz < 100 else f"{hz:,.0f} Hz")
        line = str(self.cfg["lines"]["sync"]).strip()
        self.sync.set(*(("active", f"Sync pulse on {line}") if line and e.listening else ("idle", f"Sync pulse on {line} while listening") if line
                        else ("idle", "No line for a sync pulse")))
        self.measure_btn.setEnabled(bool(e.label) and not e.measuring and e.state != "recording")
        if e.measuring:
            self.measure_words.set("busy", "Measuring")
        elif self._again:
            self._again = False
            self.listen()
        else:
            shunted = len({name for a, b, _ in e.shunts for name in (a, b)} - {GROUND})
            kind, more = ("idle", ", not while recording") if e.state == "recording" else ("error", f", {shunted} shunted") if shunted else (
                "idle", "" if not e.impedances else ", no shunts" if e.about.get("finds_shunts", True) else ", shunts are not looked for")
            self.measure_words.set(kind, f"At {float(self.cfg['electrodes']['impedance_hz']):g} Hz{more}")
        if e.impedances is not self._shown and not e.measuring:
            self._shown, self._shunts = e.impedances, e.shunts
            self._fill()

    def _fill(self) -> None:
        """At the top the electrodes with a shunt, their names are red. Then those that are not below the limit, and last those that are, their names are green.
        Each group is in the order of the names. The tooltip of a row that is not green says what the issue is."""
        found, limit, shunted = self._shown or {}, 1000 * self.limit.value(), {}
        for a, b, share in self._shunts:
            for one, other in ((a, b), (b, a)):
                shunted.setdefault(one, {})[other] = share
        group = {c["name"]: 0 if c["name"] in shunted else 2 if found.get(c["name"], (limit,))[0] < limit else 1 for c in self.rows}
        for r, c in enumerate(sorted(self.rows, key=lambda c: (group[c["name"]], in_order(c["name"])))):
            size, phase = found.get(c["name"], (None, None))
            others = shunted.get(c["name"], {})
            tip = "" if group[c["name"]] == 2 else self._issue(size, others)
            for k, text in enumerate((c["name"], c["input"], ohms(size), "–" if phase is None else f"{phase:.0f}°", partners(others))):
                self.table.item(r, k).setText(text)
                self.table.item(r, k).setToolTip(tip)
            color = (COLOR["error"], None, COLOR["ok"])[group[c["name"]]]
            self.table.item(r, 0).setData(QtCore.Qt.ItemDataRole.ForegroundRole, color and QtGui.QBrush(QtGui.QColor(color)))
        self.table.scrollToTop()

    def _issue(self, size: float | None, others: dict) -> str:
        """Why the name of an electrode is red, or not green. others: with which ones it has a shunt."""
        lines, near = [], sorted(set(others) - {GROUND}, key=in_order)
        if GROUND in others:
            lines.append("Shunted with the ground or the reference: less than 100 Ω to it, so it records next to nothing.")
        if near:
            least, most = (f"{100 * pick(others[other] for other in near):.0f}" for pick in (min, max))
            lines.append(f"Shunted with {', '.join(near)}: {least if least == most else f'{least} to {most}'} % of the voltage is at both, so their signals mix.")
            look = "look for moisture, solder or wires that touch."
            # Without a good contact at the ground, all electrodes show the same.
            lines.append(f"Check the contact of the ground first, then {look}" if 2 * len(near) >= len(self.rows) else look.capitalize())
        if size is None:
            lines.append("It could not be measured." if self._shown else "Not measured yet.")
        else:
            limit = 1000 * self.limit.value()
            if too_high := 0 < limit <= size:
                lines.append(f"Too high: {ohms(size) if size > 1.01 * limit else f'{size / 1e3:.1f} kΩ'}, the upper limit is {self.limit.text()}.")
            if is_open(size, float(self.cfg["electrodes"]["impedance_hz"])):
                lines.append(f"{'That' if too_high else ohms(size)} is as high as with nothing connected: look for a broken wire or a loose plug.")
        return "\n".join(textwrap.fill(line, 100) for line in lines or ["No issue found. With an upper limit you see which impedances are too high."])
