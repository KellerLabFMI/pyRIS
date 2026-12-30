"""What is given to the cell: mode of the amplifier, holding value, seal test, and the start of the protocol, which is set on the page Stim."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.config import save_overrides
from ...engine.ephys.amplifier import words as told_words
from ...engine.ephys.protocol import about
from ...engine.ephys.settings import MODES
from .. import theme
from .fields import Fields, Item
from .protocol_view import RunProtocol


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
        self.mode = Fields([Item("mode", "Mode, as set at the amplifier", "choice", options=(("current", "Current clamp"), ("voltage", "Voltage clamp")),
                                  tip="Has to be the same as at the amplifier: units and gain of the signals follow it")], 1)
        self.mode.changed.connect(lambda key, value: self._mode(value))
        p.body.addWidget(self.mode)
        self.told = theme.Status()  # an amplifier that tells its settings
        p.body.addWidget(self.told)
        self.told.setVisible(self.engine.amplifier is not None)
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
            f = self.pulse[mode] = Fields([Item(end, "Pulse", low=-1000, high=1000, suffix=f" {units}", tip="Height of the test pulse, added to the holding value"),
                                           Item(f"{end}_ms", "Length", low=0.5, high=1000, suffix=" ms", tip="Longer than the cell needs to charge, so that the end of the pulse is flat")])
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
        self.protocol = theme.label("", wrap=True)
        self.protocol.setToolTip("It is set on the page Stimulation")
        p.body.addWidget(self.protocol)
        self.run = RunProtocol(self.engine, self.tell)
        p.body.addWidget(self.run)
        return p

    # ------------------------------------------------------------------ what the user does
    def _set(self, section, **values):
        self.change({section: {**self.cfg[section], **values}})
        self.load()

    def _mode(self, value):
        a = self.engine.amplifier
        if a is None:
            self._set("command", mode=value)
        elif a.simulated and a.device is not None:  # in place of the hand at a real one
            a.device.turn(value)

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

    # ------------------------------------------------------------------ display
    def load(self) -> None:
        c = self.cfg["command"]
        self._loaded = c["mode"], [ch["gain"] for ch in self.cfg["channels"]]
        self.mode.show_values(c)
        for mode in MODES:
            for fields, values in ((self.holding, c), (self.pulse, self.cfg["seal"])):
                fields[mode].show_values(values)
                fields[mode].setVisible(mode == c["mode"])
        self.gains.show_values({ch["name"]: ch["gain"] for ch in self.cfg["channels"]})

    def update_status(self) -> None:
        e, now = self.engine, self.engine.now
        sealing, busy = bool(now.get("sealing")), bool(now.get("protocol"))
        self.seal_btn.setEnabled(e.listening and not busy)
        self.seal_btn.set_lit(sealing)
        self.seal_btn.setText(f"Seal test {'on' if sealing else 'off'}")
        s = now.get("seal") or {}
        for key, words in (("resistance", resistance(s.get("resistance"))), ("series", resistance(s.get("series"))),
                           ("vm", f"{s['vm']:.1f} mV" if "vm" in s else "–"), ("im", f"{round(s['im'])} pA" if "im" in s else "–")):
            self.values[key].setText(words)
        self.seal_words.set("error" if s.get("problem") else "", s.get("problem", ""))
        self.seal_words.setVisible(bool(s.get("problem")))
        self.protocol.setText(about(self.cfg))
        self.run.update_status()
        a = e.amplifier
        self.mode.setEnabled(a.simulated if a else e.state != "recording")
        self.gains.setEnabled(a is None and e.state != "recording")
        if a is None:
            return
        if (self.cfg["command"]["mode"], [ch["gain"] for ch in self.cfg["channels"]]) != self._loaded:
            self.load()
        if a.told is None:
            self.told.set("error" if a.error else "busy", a.error or "Waiting for the amplifier")
        else:
            self.told.set("error" if e.amplifier_wrong else "ok", e.amplifier_wrong or f"{a.label}: {told_words(a.told)}")
