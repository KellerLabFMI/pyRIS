"""Phase offset: how the lines of the two scan directions lie to each other."""

from __future__ import annotations

from PySide6 import QtWidgets

from labstyle import SIZE

from .. import theme
from .piezo_panel import spin


class PhasePanel(theme.Panel):
    """images(): the live images of all channels that are shown."""

    def __init__(self, engine, images, problem):
        super().__init__("Phase offset")
        self.engine, self.images, self.problem = engine, images, problem
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.line = spin(-1000, 1000, int(engine.cfg["acquisition"]["line_offset"]), " samples", 1, 0,
                         "Brings the lines of the two scan directions in line: change it until edges are smooth. "
                         f"{int(engine.cfg['digitizer']['samples_per_pixel'])} samples are one pixel. It is added to the start "
                         "delay of the setup. Not during a recording.")
        self.auto = QtWidgets.QPushButton("Measure phase")
        self.auto.setToolTip("Measure the phase offset between the two scan directions in the live images and use it. Needs cells in view.")
        self.auto.clicked.connect(self._measure)
        v.addLayout(theme.side_by_side((theme.form_field("Phase offset (Line)", self.line), 2),
                                       (theme.form_field("From the live image", self.auto), 1)))
        self.line.valueChanged.connect(self._line)

    def _line(self, samples):
        try:
            self.engine.set_line_offset(samples)
        except Exception as error:
            self.problem(str(error))
            self.line.blockSignals(True)
            self.line.setValue(int(self.engine.cfg["acquisition"]["line_offset"]))
            self.line.blockSignals(False)

    def _measure(self):
        try:
            self.line.setValue(self.engine.line_offset_from(self.images()))
        except Exception as error:
            self.problem(str(error))

    def update_state(self):
        e = self.engine
        free = e.state != "recording" and not e.busy_with
        self.line.setEnabled(free)
        self.auto.setEnabled(free and e.state == "live")
