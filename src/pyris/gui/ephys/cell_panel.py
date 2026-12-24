"""What is given to the cell: mode of the amplifier, holding value, seal test, protocols."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon

from ...engine.config import save_overrides
from ...engine.ephys.settings import MODES
from .. import theme
from .fields import Fields, Item

SHAPES = (("steps", "Steps"), ("ramp", "Ramps"), ("pulses", "Trains of pulses"))


def resistance(mohm: float | None) -> str:
    if mohm is None:
        return "–"
    return f"{mohm / 1000:.2f} GΩ" if abs(mohm) >= 1000 else f"{mohm:.1f} MΩ"


class CellPanel(QtWidgets.QWidget):
    """change(section, values) gives new settings to the engine; it returns False and shows them as before if they cannot be used."""

    def __init__(self, engine, change, tell):
        super().__init__()
        self.engine, self.cfg, self.change, self.tell = engine, engine.cfg, change, tell
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        lay.addWidget(self._amplifier())
        lay.addWidget(self._seal())
        lay.addWidget(self._protocol())
        lay.addStretch(1)
        self.load()

    # ------------------------------------------------------------------ parts
    def _amplifier(self):
        p = theme.Panel("Amplifier")
        c, names = self.cfg["command"], self.cfg["patch"]
        self.mode = Fields([Item("mode", "Mode, as set at the amplifier", "choice", options=(("current", "Current clamp"), ("voltage", "Voltage clamp")))], 1)
        self.mode.changed.connect(lambda key, value: self._set("command", mode=value))
        p.body.addWidget(self.mode)
        self.holding = {}
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        for mode, (units, end) in MODES.items():
            f = self.holding[mode] = Fields([Item(
                f"holding_{end}", f"Holding {'current' if mode == 'current' else 'potential'}", low=-float(c[f"limit_{end}"]),
                high=float(c[f"limit_{end}"]), suffix=f" {units}", tip="Given all the time while the program listens; protocols are added to it. "
                "0 when the program starts, and after Stop")], 1)
            f.changed.connect(lambda key, value: self._set("command", **{key: value}))
            row.addWidget(f, 1)
        self.gains = Fields([Item(names[k], f"Gain of {names[k]}", low=0.001, high=10000, decimals=2,
                                  tip="As set at the amplifier. It is kept for the next start") for k in ("vm", "im")])
        self.gains.changed.connect(self._gain)
        row.addWidget(self.gains, 2)
        p.body.addLayout(row)
        return p

    def _seal(self):
        p = theme.Panel("Seal test")
        self.seal_btn = theme.LitButton("Seal test off")
        self.seal_btn.setToolTip("A small pulse again and again, to see the resistance of the pipette, the seal and the cell")
        self.seal_btn.clicked.connect(lambda: self._do(lambda: self.engine.set_seal(not self.engine.now.get("sealing"))))
        self.pulse = {}
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        row.addWidget(self.seal_btn, 1, QtCore.Qt.AlignmentFlag.AlignBottom)
        for mode, (units, end) in MODES.items():
            f = self.pulse[mode] = Fields([Item(end, "Pulse", low=-1000, high=1000, suffix=f" {units}"),
                                           Item(f"{end}_ms", "Length", low=0.5, high=1000, suffix=" ms")])
            f.changed.connect(lambda key, value: self._set("seal", **{key: value}))
            row.addWidget(f, 2)
        p.body.addLayout(row)
        grid = QtWidgets.QGridLayout()
        self.values = {}
        for n, (key, words, tip) in enumerate((
                ("resistance", "Resistance", "Of all that is between the pipette and the bath: from the end of the pulse"),
                ("series", "Series resistance", "From the peak at the start of the pulse. The filter of the amplifier makes the peak smaller, so the "
                                                "real one is lower. Voltage clamp only"),
                ("vm", "Potential", "Before the pulse"), ("im", "Current", "Before the pulse"))):
            value = self.values[key] = theme.label("–", "numbers")
            cell = theme.form_field(words, value)
            cell.setToolTip(tip)
            grid.addWidget(cell, 0, n)
        p.body.addLayout(grid)
        self.seal_words = theme.Status()
        p.body.addWidget(self.seal_words)
        return p

    def _protocol(self):
        p = theme.Panel("Protocol")
        self.shape = Fields([Item("shape", "Shape", "choice", options=SHAPES), Item("sweeps", "Sweeps", "whole", 1, 1000)])
        self.value = Fields([Item("first", "First sweep", low=-10000, high=10000, tip="Added to the holding value"),
                             Item("increment", "From sweep to sweep", low=-10000, high=10000)])
        self.train = Fields([Item("pulses", "Pulses", "whole", 1, 10000), Item("frequency_hz", "Frequency", low=0.01, high=5000, suffix=" Hz")])
        self.times = Fields([Item("before_ms", "Before", high=60000, suffix=" ms"), Item("on_ms", "On", low=0.05, high=60000, suffix=" ms", decimals=2),
                             Item("after_ms", "After", high=60000, suffix=" ms")], 3)
        self.when = Fields([Item("start", "Start", "choice", options=(("now", "At once"), ("recording", "With the next recording"))),
                            Item("start_after_s", "After its start trigger", high=3600, suffix=" s"),
                            Item("repeats", "Repeats of all sweeps", "whole", 1, 1000)], 3)
        for f in (self.shape, self.value, self.train, self.times, self.when):
            f.changed.connect(lambda key, value: self._set("protocol", **{key: value}))
            p.body.addWidget(f)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(SIZE["gap"])
        self.run_btn = QtWidgets.QPushButton("Run protocol")
        self.run_btn.setIcon(icon("play"))
        self.run_btn.clicked.connect(self._run)
        self.run_words = theme.Status()
        row.addWidget(self.run_btn)
        row.addWidget(self.run_words, 1)
        p.body.addLayout(row)
        return p

    # ------------------------------------------------------------------ what the user does
    def _set(self, section, **values):
        self.change({section: {**self.cfg[section], **values}})
        self.load()

    def _gain(self, name, value):
        def do():
            self.engine.set_gain(name, value)
            save_overrides(self.cfg, {"channels": self.cfg["channels"]})
        self._do(do)
        self.load()

    def _do(self, what):
        try:
            what()
        except Exception as error:
            self.tell(error)

    def _run(self):
        now = self.engine.now
        self._do(self.engine.stop_protocol if now.get("protocol") or now.get("armed") else self.engine.start_protocol)

    # ------------------------------------------------------------------ display
    def load(self) -> None:
        c, units = self.cfg["command"], MODES[self.cfg["command"]["mode"]][0]
        self.mode.show_values(c)
        for mode in MODES:
            for fields, values in ((self.holding, c), (self.pulse, self.cfg["seal"])):
                fields[mode].show_values(values)
                fields[mode].setVisible(mode == c["mode"])
        self.gains.show_values({ch["name"]: ch["gain"] for ch in self.cfg["channels"]})
        p = self.cfg["protocol"]
        for f in (self.shape, self.value, self.train, self.times, self.when):
            f.show_values(p)
        for w in self.value.inputs.values():
            w.setSuffix(f" {units}")
        self.train.setVisible(p["shape"] == "pulses")
        self.when.cells["start_after_s"].setEnabled(p["start"] == "recording")

    def update_status(self) -> None:
        e, now = self.engine, self.engine.now
        sealing, busy, armed = (bool(now.get(k)) for k in ("sealing", "protocol", "armed"))
        self.seal_btn.setEnabled(e.listening and not busy)
        self.seal_btn.set_lit(sealing)
        self.seal_btn.setText(f"Seal test {'on' if sealing else 'off'}")
        s = now.get("seal") or {}
        for key, words in (("resistance", resistance(s.get("resistance"))), ("series", resistance(s.get("series"))),
                           ("vm", f"{s['vm']:.1f} mV" if "vm" in s else "–"), ("im", f"{round(s['im'])} pA" if "im" in s else "–")):
            self.values[key].setText(words)
        self.seal_words.set("error" if s.get("problem") else "", s.get("problem", ""))
        self.seal_words.setVisible(bool(s.get("problem")))
        self.run_btn.setEnabled(e.listening)
        self.run_btn.setText("Stop protocol" if busy or armed else "Run protocol")
        self.run_btn.setIcon(icon("stop" if busy or armed else "play"))
        self.run_words.set(*(("active", "Running") if busy else ("active", "Waits for the next recording") if armed else ("", "")))
        for w in (self.mode, self.gains):
            w.setEnabled(e.state != "recording")
