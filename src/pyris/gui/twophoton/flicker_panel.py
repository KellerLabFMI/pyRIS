"""Monitor flicker: the monitor in front of the animal is dark while pixels are recorded."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.twophoton import flicker
from .. import theme

TIMES = (("Lit", "From the pulse of the resonant scanner until the monitor goes dark for the first line of a period"),
         ("Dark", "While the pixels of the first line are recorded. Longer if light of the monitor is seen on one side of the image"),
         ("Lit", "While the scanner turns round between the two lines"),
         ("Dark", "While the pixels of the second line are recorded. After it the monitor is lit until the next period"))


class FlickerPanel(theme.Panel):
    changed = QtCore.Signal()  # opto pulses are only possible without the flicker

    def __init__(self, engine, problem):
        super().__init__("Monitor flicker")
        self.engine, self.problem = engine, problem
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.buttons = {}
        for mode, words, tip in (("flicker", "Flicker", "The monitor is dark while pixels are recorded and lit while the scanner turns round, also between "
                                  "scans, so that its brightness stays the same. This turns the resonant scanner on."),
                                 ("dark", "Dark", "The monitor is dark all the time")):
            b = self.buttons[mode] = QtWidgets.QPushButton(words)
            b.setCheckable(True)
            b.setIcon(theme.own_icon("power"))
            b.setToolTip(f"{tip}. Off: it is lit all the time." if mode == "dark" else tip)
            b.clicked.connect(lambda on, mode=mode: self._switch(mode if on else "off"))
        self.state = theme.ElidedLabel()
        v.addLayout(theme.side_by_side((self.buttons["flicker"], 2), (self.buttons["dark"], 2), (self.state, 3)))
        self.times = []
        for words, tip in TIMES:
            w = QtWidgets.QSpinBox()
            w.setRange(0, int(flicker.period_us(engine.cfg)))
            w.setSuffix(" µs")
            w.setKeyboardTracking(False)
            w.setToolTip(tip)
            w.valueChanged.connect(self._timed)
            self.times.append(w)
        self.calculate = QtWidgets.QPushButton("Calculate")
        self.calculate.setToolTip("Times from the start delay of the digitizer. A good start: then make the lit times as long as no light of the "
                                  "monitor is seen in the images.")
        self.calculate.clicked.connect(lambda: self._set(None))
        v.addLayout(theme.side_by_side(*(theme.form_field(words, w) for (words, _), w in zip(TIMES, self.times)),
                                       theme.form_field("Times", self.calculate)))
        self._show_times()

    def _show_times(self):
        try:
            times = flicker.times_of(self.engine.cfg)
        except ValueError:
            return  # said when the flicker is switched on
        for w, t in zip(self.times, times):
            w.blockSignals(True)
            w.setValue(t)
            w.blockSignals(False)

    def _switch(self, mode):
        try:
            self.engine.set_flicker(mode)
        except Exception as error:
            self.problem(str(error))
        self.changed.emit()
        self.update_state()

    def _timed(self, *_):
        self._set([w.value() for w in self.times])

    def _set(self, times):
        try:
            self.engine.set_flicker_times(times)
        except Exception as error:
            self.problem(str(error))
        self._show_times()

    def update_state(self):
        e = self.engine
        mode = e.flicker["mode"]
        connected = bool(e.device_state("scanner")["connected"])
        possible = flicker.possible(e.cfg)
        if not possible:
            for w in (self.buttons["flicker"], *self.times, self.calculate):
                w.setToolTip("Only with a resonant mirror: its pulses are the clock of the flicker")
        for name, b in self.buttons.items():
            b.setEnabled(connected and (possible or name == "dark"))
            b.setChecked(mode == name)
        for w in (*self.times, self.calculate):
            w.setEnabled(possible and e.state != "recording")
        lit = 100 * flicker.lit_share([w.value() for w in self.times], e.cfg)
        self.state.setText({"flicker": f"Lit {lit:.0f} % of the time", "dark": "Dark all the time"}.get(mode, "Lit all the time")
                           if connected else "Scanner not connected")
