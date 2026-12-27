"""Piezo layers, or the planes of a focus lens, and line offset: what the scan does within one round of frames."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.twophoton import lens
from ...engine.twophoton.scan import STEADY, STEPS
from .. import theme


def _spin(low, high, value, suffix, step, decimals, tip):
    w = QtWidgets.QDoubleSpinBox() if decimals else QtWidgets.QSpinBox()
    if decimals:
        w.setDecimals(decimals)
    w.setRange(low, high)
    w.setSingleStep(step)
    w.setValue(value)
    w.setSuffix(suffix)
    w.setKeyboardTracking(False)
    w.setToolTip(tip)
    return w


class PiezoPanel(theme.Panel):
    """images(): the live images of all channels that are shown."""

    changed = QtCore.Signal()  # the scan has to start anew

    def __init__(self, engine, images, problem):
        self.lens = lens.present(engine.cfg)
        one_plane = self.lens and not lens.played(engine.cfg)
        super().__init__("Lines" if one_plane else "Planes and lines" if self.lens else "Piezo and lines")
        self.part_kind = "Piezo and lines"
        self.engine, self.images, self.problem = engine, images, problem
        a, piezo = engine.cfg["acquisition"], engine.cfg["piezo"]
        low, high = (float(v) for v in piezo["limit_v"])
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.layers = _spin(1, int(piezo["max_layers"]), int(a["layers"]), "", 1, 0,
                            "Planes that the piezo visits in turn, frame by frame. Each is seen at the frame rate divided by "
                            "their number. 1: the piezo is off." if not self.lens else
                            "Planes that the focus lens visits in turn, frame by frame: the first at the focus, the others deeper. Each is seen at the frame rate "
                            "divided by their number.")
        self.apart = _spin(0.5, 1000, float(a["plane_um"]), " µm", 5, 1, "From each plane to the next deeper one. Planes beyond the reach of the lens are refused.")
        self.amplitude = _spin(0, 2 * (high - low), float(a["piezo_amplitude_v"]), " V", 0.1, 2,
                               "Volts by which the piezo would move in one whole round of layers, as in the LabVIEW program. The layers are "
                               "this divided by their number apart. Volts outside the limits of the setup are refused.")
        self.offset = _spin(low, high, float(a["piezo_offset_v"]), " V", 0.1, 2,
                            "Volts where the movement through the layers begins. With one layer the piezo stands there.")
        cells = [theme.form_field("Amplitude", self.amplitude), theme.form_field("Offset", self.offset)]
        apart = theme.form_field("Distance", self.apart)
        layers = theme.form_field("Planes" if self.lens else "Piezo layers", self.layers)
        v.addLayout(theme.side_by_side(layers, apart, *cells))
        if one_plane:
            self.layers.setValue(1)
        for w in cells:
            w.setVisible(not self.lens)
        layers.setVisible(not one_plane)
        apart.setVisible(self.lens and not one_plane)
        self.steps = QtWidgets.QCheckBox("Stand still at each layer")
        self.steps.setChecked(a["piezo_movement"] == STEPS)
        lines = int(piezo["retrace_lines"])
        self.steps.setToolTip(f"Off: the piezo moves at one speed through all layers and goes back in the last {lines} lines of the last layer, so "
                              "the images are slightly tilted in z. "
                              f"On: it goes to the next layer in the first {lines} lines of each image and then stands still. "
                              "The layers are at the same depths, on and off.")
        self.steps.setVisible(not self.lens)
        v.addWidget(self.steps)
        self.words = theme.ElidedLabel()
        v.addWidget(self.words)
        self.line = _spin(-1000, 1000, int(a["line_offset"]), " samples", 1, 0,
                          "Brings the lines of the two scan directions in line: change it until edges are smooth. "
                          f"{int(engine.cfg['digitizer']['samples_per_pixel'])} samples are one pixel. It is added to the start "
                          "delay of the setup. Not during a recording.")
        self.auto = QtWidgets.QPushButton("Measure")
        self.auto.setToolTip("Measure the line offset in the live images and use it. Needs cells in view.")
        self.auto.clicked.connect(self._measure)
        v.addLayout(theme.side_by_side((theme.form_field("Line offset", self.line), 2),
                                       (theme.form_field("From the live image", self.auto), 1)))
        for w in (self.layers, self.amplitude, self.offset, self.apart):
            w.valueChanged.connect(self._changed)
        self.steps.toggled.connect(self._changed)
        self.line.valueChanged.connect(self._line)
        self.store()

    def store(self) -> None:
        self.engine.cfg["acquisition"].update(layers=self.layers.value(), piezo_amplitude_v=self.amplitude.value(),
                                              piezo_offset_v=self.offset.value(),
                                              piezo_movement=STEPS if self.steps.isChecked() else STEADY)
        if self.lens:
            self.engine.cfg["acquisition"]["plane_um"] = self.apart.value()
        for w in (self.amplitude, self.steps, self.apart):
            w.setEnabled(self.layers.value() > 1)

    def _changed(self, *_):
        self.store()
        self.changed.emit()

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

    def show_plan(self, scan):
        if scan is None:
            self.words.setText("")  # what is wrong is said below the acquisition
        elif self.lens:
            self.words.setText(f"{scan.rate_hz:.4g} Hz" + (f" each, down to {scan.planes_um[-1]:g} µm below the focus" if scan.layers > 1 else ""))
        elif scan.depths == 1:
            self.words.setText(f"Piezo off, it stands at {scan.piezo_v[0]:g} V. {scan.rate_hz:.4g} Hz")
        else:
            apart = f", {scan.layer_um:.1f} µm apart" if scan.layer_um else ", µm not measured"
            at = "Middle of the layers at " if scan.piezo_movement == STEADY else "Layers at "
            self.words.setText("Layers at " + ", ".join(f"{x:.2f}".rstrip("0").rstrip(".") for x in scan.piezo_v[::scan.lasers]) + f" V{apart}. {scan.rate_hz:.4g} Hz each", detail=at + ", ".join(f"{x:g}" for x in scan.piezo_v[::scan.lasers]) + f" V{apart}. "
                               f"{scan.frame_rate_hz:.4g} frames per second, {scan.rate_hz:.4g} of each layer")

    def update_state(self):
        e = self.engine
        free = e.state != "recording" and not e.busy_with
        for w in (self.layers, self.offset, self.line):
            w.setEnabled(free)
        for w in (self.amplitude, self.steps, self.apart):
            w.setEnabled(free and self.layers.value() > 1)
        self.auto.setEnabled(free and e.state == "live")
