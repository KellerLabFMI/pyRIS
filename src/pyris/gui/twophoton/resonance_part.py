"""On/off button of the resonant scanner, below its amplitude in Settings, Scanner."""

from __future__ import annotations

import time

from PySide6 import QtCore, QtWidgets

from .. import theme


class ResonancePart(QtWidgets.QWidget):
    """A scan turns it on by itself. This is to warm it up before, and for the rare case that it has to go off."""

    def __init__(self, engine, problem):
        super().__init__()
        self.engine, self.problem = engine, problem
        self.button = theme.LitButton("Resonant scanner off")
        self.button.setCheckable(True)
        self.button.setIcon(theme.own_icon("power"))
        self.button.setToolTip("Works at once, with the amplitude that the program was started with. The first scan turns the scanner on, too, and it stays on until it is "
                               "turned off here or the program closes. Its frequency changes for minutes while it warms up.")
        self.button.clicked.connect(self._switch)
        self.state = theme.ElidedLabel()
        row = theme.side_by_side((self.button, 1), (self.state, 1))
        row.setContentsMargins(0, 0, 0, 0)
        self.setLayout(row)
        self.update_state()

    def _switch(self, on):
        try:
            self.engine.set_resonance(on)
        except Exception as error:
            self.problem(str(error))
            self.update_state()

    def update_state(self):
        e = self.engine
        connected, since = bool(e.device_state("scanner")["connected"]), e.resonance_since
        self.button.setEnabled(connected and (since is None or e.state == "idle"))
        self.button.setChecked(since is not None)
        self.button.set_lit(since is not None)
        self.button.setText(f"Resonant scanner {'on' if since is not None else 'off'}")
        if not connected:
            words = "Scanner not connected"
        elif since is None:
            words = "Needs minutes to warm up"
        else:
            minutes = int((time.monotonic() - since) / 60)
            words = f"For {minutes} min" if minutes else "For less than a minute"
        self.state.setText(words)
