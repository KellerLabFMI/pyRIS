"""Piezo layers, or the planes of a focus lens: what the scan does within one round of frames."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from ...engine.follows import PIEZO
from ...engine.twophoton import lens
from ...engine.twophoton.piezo import volts_of
from ...engine.twophoton.scan import STEADY, STEPS
from ...engine.twophoton.settings import with_piezo
from .. import theme


def spin(low, high, value, suffix, step, decimals, tip):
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
    changed = QtCore.Signal()  # the scan has to start anew

    def __init__(self, engine):
        self.lens = lens.present(engine.cfg)
        one_plane = self.lens and not lens.played(engine.cfg)
        self.none = bool(engine.cfg["rig"].get("made_in_pyris")) and not self.lens and not with_piezo(engine.cfg)  # the stage alone moves the focus
        one_plane = one_plane or self.none
        super().__init__("Frame rate" if one_plane else "Planes" if self.lens else "Piezo")
        self.part_kind = "Piezo and lines"  # its first name: user profiles keep its own window under it
        self.engine = engine
        a, piezo = engine.cfg["acquisition"], engine.cfg["piezo"]
        low, high = (float(v) for v in piezo["limit_v"])
        v = self.body
        v.setContentsMargins(SIZE["padding"], SIZE["gap"], SIZE["padding"], SIZE["gap"])
        self.layers = spin(1, int(piezo["max_layers"]), int(a["layers"]), "", 1, 0,
                           "Planes that the piezo visits in turn, frame by frame. Each is seen at the frame rate divided by "
                           "their number. 1: the piezo is off." if not self.lens else
                           "Planes that the focus lens visits in turn, frame by frame: the first at the focus, the others deeper. Each is seen at the frame rate "
                           "divided by their number.")
        self.apart = spin(0.5, 1000, float(a["plane_um"]), " µm", 5, 1, "From each plane to the next deeper one. Planes beyond the reach of the lens are refused.")
        self.amplitude = spin(0, 2 * (high - low), float(a["piezo_amplitude_v"]), " V", 0.1, 2,
                              "Volts by which the piezo would move in one whole round of layers, as in the LabVIEW program. The layers are "
                              "this divided by their number apart. Volts outside the limits of the setup are refused.")
        self.offset = spin(low, high, float(a["piezo_offset_v"]), " V", 0.1, 2,
                           "Volts where the movement through the layers begins. With one layer the piezo stands there. " + PIEZO)
        cells = [theme.form_field("Amplitude", self.amplitude), theme.form_field("Offset", self.offset)]
        apart = theme.form_field("Distance", self.apart)
        layers = theme.form_field("Planes" if self.lens else "Piezo layers", self.layers)
        self.layers_cell = layers  # on the viewer, beside the layer that is shown
        theme.set_aside(self, layers)
        v.addLayout(theme.side_by_side(apart, *cells))
        if one_plane:
            self.layers.setValue(1)
        for w in cells:
            w.setVisible(not self.lens and not self.none)
        layers.setVisible(not one_plane)
        apart.setVisible(self.lens and not one_plane)
        self.steps = QtWidgets.QCheckBox("Stand still at each layer")
        self.steps.setChecked(a["piezo_movement"] == STEPS)
        lines = int(piezo["retrace_lines"])
        self.steps.setToolTip(f"On: each layer is flat, because the piezo moves only in the first {lines} lines of an image. Off: it moves all the "
                              "time, so the images are slightly tilted in z")
        v.addWidget(self.steps)
        self.steps.setVisible(not self.lens and not self.none)
        self.words = theme.ElidedLabel()
        v.addWidget(self.words)
        self.not_counted = theme.ElidedLabel()
        v.addWidget(self.not_counted)
        self.not_counted.hide()
        for w in (self.layers, self.amplitude, self.offset, self.apart):
            w.valueChanged.connect(self._changed)
        self.steps.toggled.connect(self._changed)
        self._offset_v = a["piezo_offset_v"]  # as this panel knows it
        self.store()

    def take_offset(self) -> None:
        """The focus finder has moved the piezo: the field follows, and nothing starts anew because of it."""
        a = self.engine.cfg["acquisition"]
        if a["piezo_offset_v"] != self._offset_v:
            self.offset.blockSignals(True)
            self.offset.setValue(a["piezo_offset_v"])
            self.offset.blockSignals(False)
            self._offset_v = a["piezo_offset_v"]

    def store(self) -> None:
        self.take_offset()
        self._offset_v = self.offset.value()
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

    def show_plan(self, scan):
        self._show_not_counted(scan)
        if scan is None:
            self.words.setText("")  # what is wrong is said below the acquisition
        elif self.lens:
            self.words.setText(f"{scan.rate_hz:.4g} Hz" + (f" each, down to {scan.planes_um[-1]:g} µm below the focus" if scan.layers > 1 else ""))
        elif self.none:
            self.words.setText(f"{scan.rate_hz:.4g} Hz")
        elif scan.depths == 1:
            self.words.setText(f"Piezo off, it stands at {scan.piezo_v[0]:g} V. {scan.rate_hz:.4g} Hz")
        else:
            guess = scan.piezo_amplitude_v / scan.depths * float(self.engine.cfg["piezo"]["um_per_v_estimate"] or 0)
            apart = f", {scan.layer_um:.1f} µm apart" if scan.layer_um else f", about {guess:.0f} µm apart (estimate, not measured)" if guess else ", µm not measured"
            at = "Middle of the layers at " if scan.piezo_movement == STEADY else "Layers at "
            self.words.setText("Layers at " + ", ".join(f"{x:.2f}".rstrip("0").rstrip(".") for x in scan.piezo_v[::scan.lasers]) + f" V{apart}. {scan.rate_hz:.4g} Hz each", detail=at + ", ".join(f"{x:g}" for x in scan.piezo_v[::scan.lasers]) + f" V{apart}. "
                               f"{scan.frame_rate_hz:.4g} frames per second, {scan.rate_hz:.4g} of each layer")

    def _show_not_counted(self, scan):
        """Then only a person can say if there is space below the objective."""
        missing = self.engine.piezo_not_counted() if scan is not None and any(volts_of(scan)) else ""
        on = bool(missing)
        self.not_counted.setVisible(on)
        if on:
            self.not_counted.setText("Not counted in the travel of the stage",
                                     detail=f"Look yourself if there is space below the objective. pyRIS does not know: {missing}")

    def update_state(self):
        e = self.engine
        self.take_offset()
        free = e.state != "recording" and not e.busy_with
        for w in (self.layers, self.offset):
            w.setEnabled(free)
        for w in (self.amplitude, self.steps, self.apart):
            w.setEnabled(free and self.layers.value() > 1)
