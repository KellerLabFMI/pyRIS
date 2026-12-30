"""The laser by hand: light, mirrors parked, and its power with four presets."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from labstyle import icon

from ...engine.optics import laser_label
from .. import theme

HOLD_MS = 1000  # a preset that is held this long takes the present power
SAVED_MS = 1500
STEPS = 200  # of the slider


class LaserPanel(theme.Panel):
    problem = QtCore.Signal(str)
    choice_wanted = QtCore.Signal()

    def __init__(self, engine):
        name = laser_label(engine.cfg)
        super().__init__(f"Laser · {name}" if name != "Laser" else name)
        self.engine = engine
        self.state = theme.Status(short=True)
        self.body.addWidget(self.state)
        self.light_btn = theme.LitButton("Light on")
        self.light_btn.setIcon(theme.own_icon("power"))
        self.light_btn.setToolTip("Laser light where the mirrors point, at the power below. The emission needs a few seconds to come on.")
        self.light_btn.clicked.connect(lambda _=False: self._do(self.engine.set_light, not self.engine.hand_laser))
        self.park_btn = QtWidgets.QPushButton("Park")
        self.park_btn.setIcon(theme.own_icon("letter-circle-p"))
        self.park_btn.setToolTip("Send the mirrors to the park position")
        self.park_btn.clicked.connect(lambda _=False: self._do(self.engine.park))
        self.choose_btn = theme.icon_button("gear", "Choose another laser. Opens Settings", self.choice_wanted.emit, own=False)
        self.body.addLayout(theme.side_by_side(self.light_btn, self.park_btn, (self.choose_btn, 0)))
        self.slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.slider.setToolTip("Sets the power of the laser when you let go")
        self.slider.setRange(0, STEPS)
        self.slider.setAccessibleName("Laser power")
        self.box = QtWidgets.QDoubleSpinBox()
        self.box.setToolTip("Power of the laser. More than the limit in Settings is refused")
        self.box.setDecimals(2)
        self.box.setSingleStep(0.05)
        self.box.setSuffix(" mW")
        self.box.setKeyboardTracking(False)  # typing 2.5 does not send 2 first
        self.box.setFixedWidth(110)
        # not SliderWithBox: the slider sends the power when it is let go, and shows one that was set elsewhere
        self.slider.valueChanged.connect(self._slid)
        self.slider.sliderReleased.connect(self._send)
        self.box.valueChanged.connect(self._send)
        self.body.addWidget(theme.form_field("Power", theme.side_by_side((self.slider, 1), (self.box, 0))))
        self.presets, self._hold, self._saved = [], QtCore.QTimer(self, singleShot=True, interval=HOLD_MS), None
        self._hold.timeout.connect(self._keep)
        self._note = QtCore.QTimer(self, singleShot=True, interval=SAVED_MS)
        self._note.timeout.connect(self.show_power)
        for k in range(len(self._mw())):
            b = QtWidgets.QPushButton()
            b.setCheckable(True)
            b.pressed.connect(lambda k=k: self._pressed(k))
            b.released.connect(self._hold.stop)
            b.clicked.connect(lambda _=False, k=k: self._preset(k))
            self.presets.append(b)
        self.body.addLayout(theme.side_by_side(*self.presets))
        self.max_mw = None
        self.update_state()

    def _mw(self) -> list:
        return self.engine.cfg["fiber"]["presets_mw"]

    def _do(self, what, *args):
        try:
            what(*args)
        except Exception as error:
            self.problem.emit(f"Laser: {error}")
        self.update_state()

    # ------------------------------------------------------------------ power
    def _send(self, *_):
        self._do(self.engine.set_laser_power, round(self.box.value(), 2))
        self.show_power()

    def _slid(self, step):
        self.box.blockSignals(True)
        self.box.setValue(self.box.maximum() * step / STEPS)
        self.box.blockSignals(False)
        if not self.slider.isSliderDown():  # a click on the bar, or an arrow key
            self._send()

    def show_power(self) -> None:
        """What the engine has."""
        mw, top = float(self.engine.cfg["fiber"]["power_mw"]), self.box.maximum()
        for w, value in ((self.box, mw), (self.slider, round(STEPS * mw / top) if top else 0)):
            w.blockSignals(True)
            w.setValue(value)
            w.blockSignals(False)
        for b, preset in zip(self.presets, self._mw()):
            fits, on = preset <= top, abs(preset - mw) < 0.005
            b.setText(f"{preset:g} mW")
            b.setChecked(on)
            b.setIcon(icon("check") if on and fits else icon("warning", "warning") if not fits else QtGui.QIcon())
            b.setToolTip("Click: set this power. Hold for 1 s: keep the present power here." if fits else
                         f"Above the maximum of {top:g} mW (Settings, Laser). Hold for 1 s to keep the present power here.")

    def _pressed(self, k):
        self._saved, self._held = None, k
        self._hold.start()

    def _keep(self):
        self._saved = self._held
        self._mw()[self._held] = float(self.engine.cfg["fiber"]["power_mw"])
        self.presets[self._held].setText("Saved")
        self._note.start()

    def _preset(self, k):
        if self._saved == k:  # the end of a long hold
            self._saved = None
            return
        self._do(self.engine.set_laser_power, self._mw()[k])  # refused above the maximum, not cut to it
        self.show_power()

    # ------------------------------------------------------------------ state
    def update_state(self) -> None:
        e = self.engine
        laser, said = e.laser, e.laser_state
        if self.max_mw != laser.max_mw:
            self.max_mw = laser.max_mw
            self.box.blockSignals(True)
            self.box.setRange(0, laser.max_mw)
            self.box.blockSignals(False)
            self.show_power()
        by_program = e.state == "calibrating" or bool((e.job or {}).get("protocol"))
        if not laser.connected:
            state = "error", laser.message or "Laser not connected"
        elif said["problem"]:
            state = "warning", said["problem"]
        elif by_program:
            state = "active", f"Used by the {'fiber scan' if e.state == 'calibrating' else 'protocol'}, {said['power_mw']:g} mW"
        elif e.hand_laser:
            state = ("active", "Light on") if said["emission"] else ("busy", "Light on, emission starting")
        else:
            state = "idle", "Light off"
        if state != getattr(self, "_shown", None):
            self._shown = state
            self.state.set(*state)
        self.light_btn.set_lit(e.hand_laser)
        self.light_btn.setText("Light off" if e.hand_laser else "Light on")
        self.light_btn.setEnabled(e.hand_laser or laser.connected and not by_program and e.state in ("idle", "live", "recording"))
        self.park_btn.setEnabled(not by_program and e.state in ("idle", "live", "recording"))
        can = not by_program and not e.hand_laser
        for w in (self.slider, self.box, *self.presets):
            w.setEnabled(can)
        for w in (self.slider, self.box):
            w.setToolTip(f"Power setting of the laser, up to {laser.max_mw:g} mW, not the power at the fiber tip. "
                         "It can be changed while the light is off.")
