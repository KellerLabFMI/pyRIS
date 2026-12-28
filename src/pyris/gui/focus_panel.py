"""Volumes with a tunable lens or a piezo on a setup with cameras (engine/focus.py)."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..engine import focus
from . import theme


class FocusPanel(theme.Panel):
    changed = QtCore.Signal()  # the timing has to be computed again

    def __init__(self, engine):
        self.engine, self.f = engine, engine.cfg["focus"]
        super().__init__(self.f["name"] or "Focus")
        self.planes = QtWidgets.QSpinBox()
        self.planes.setRange(1, focus.MAX_PLANES)
        self.planes.setToolTip("1: every frame is at the depth of the first plane. The focus gives no position back, so pyRIS cannot notice that something is in its way")
        self.first, self.last = self._depth("Depth of the first plane"), self._depth("Depth of the last plane. The others are equally far apart in between")
        self.shown = QtWidgets.QSpinBox()
        self.shown.setToolTip("The images on the screen are of this plane. All planes are recorded.")
        for box, key in ((self.planes, "planes"), (self.first, "from_um"), (self.last, "to_um"), (self.shown, "shown")):
            box.setKeyboardTracking(False)
            box.setMaximum(max(box.maximum(), self.f[key]))
            box.setValue(self.f[key])
        for box, key in ((self.planes, "planes"), (self.first, "from_um"), (self.last, "to_um")):
            box.valueChanged.connect(lambda value, key=key: self._set(key, value))
        self.shown.valueChanged.connect(engine.show_plane)
        self.body.addLayout(theme.side_by_side(theme.form_field("Planes", self.planes), theme.form_field("First plane", self.first)))
        self.body.addLayout(theme.side_by_side(theme.form_field("Plane on the screen", self.shown), theme.form_field("Last plane", self.last)))
        self.words = theme.ElidedLabel()
        self.body.addWidget(self.words)
        self.update_state(None)

    @staticmethod
    def _depth(tip):
        box = QtWidgets.QDoubleSpinBox()
        box.setToolTip(tip)
        box.setRange(-10000, 10000)
        box.setDecimals(1)
        box.setSuffix(" µm")
        return box

    def _set(self, key, value):
        self.f[key] = value
        self.changed.emit()

    def fixed(self) -> tuple:
        """Not to be changed while it records."""
        return (self.planes, self.first, self.last) if self.planes.value() > 1 else (self.planes, self.first)

    def update_state(self, sched) -> None:
        n = self.planes.value()
        self.last.setEnabled(n > 1)
        self.shown.setRange(1, n)
        self.shown.setEnabled(n > 1)
        if n == 1:
            self.words.setText("No volume: one depth")
        elif sched is not None and sched.ok:
            step = (self.last.value() - self.first.value()) / (n - 1)
            self.words.setText(f"{sched.fps / n:.2f} volumes per second, {abs(step):.1f} µm between planes",
                               detail=f"Each frame waits {self.f['settle_ms']:g} ms until the focus has settled, also after the return to the first plane.")
        else:
            self.words.setText("")
