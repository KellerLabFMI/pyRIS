"""Cooling of the cameras on the Devices page: fan and sensor temperature, as far as each camera can be set."""

from __future__ import annotations

import time

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE

from . import theme

AS_IT_IS = "As the camera has it"


class _Temperature(QtWidgets.QDoubleSpinBox):
    """Its lowest value means that the camera is left as it is."""

    def wheelEvent(self, ev):
        ev.ignore()


class _Camera(QtWidgets.QWidget):
    """One camera: how it is, and what it is asked for."""

    def __init__(self, engine, i: int, problem):
        super().__init__()
        self.engine, self.i, self.problem = engine, i, problem
        self._offered = None  # what the fields were built for
        self.lay = QtWidgets.QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(4)
        self.name = QtWidgets.QLabel(f"Camera {i} · {engine.cfg['cameras'][i]['suffix']}")
        self.now = theme.label("", "numbers")
        self.lay.addLayout(theme.side_by_side((self.name, 1), (self.now, 0)))
        self.words = theme.Status()
        self.lay.addWidget(self.words)
        self.fields = None
        self.fan = self.temperature = self.set_btn = None

    def _build(self, can: dict) -> None:
        if self.fields is not None:
            self.fields.hide()
            self.fields.deleteLater()
        self.fields, self.fan, self.temperature, self.set_btn = QtWidgets.QWidget(), None, None, None
        row, cells = QtWidgets.QHBoxLayout(self.fields), []
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SIZE["gap"])
        asked = self.engine.cfg["cameras"][self.i]
        if can.get("fans"):
            self.fan = QtWidgets.QComboBox()
            self.fan.setToolTip("Speed of the fan in the camera. Slower shakes the image less and cools less. As it is: pyRIS does not change it")
            self.fan.addItem(AS_IT_IS, "")
            for word in can["fans"]:
                self.fan.addItem(word, word)
            self.fan.setCurrentIndex(max(0, self.fan.findData(asked.get("fan_speed", ""))))
            self.fan.currentIndexChanged.connect(self._changed)
            cells.append(theme.form_field("Fan", self.fan))
        wanted = asked.get("temperature_c", "")
        if can.get("setpoints_c"):
            self.temperature = QtWidgets.QComboBox()
            self.temperature.setToolTip("The sensor is cooled to this temperature. Colder gives less noise in long exposures. As it is: pyRIS does "
                                        "not change it")
            self.temperature.addItem(AS_IT_IS, "")
            for c in can["setpoints_c"]:
                self.temperature.addItem(f"{c:g} °C", float(c))
            self.temperature.setCurrentIndex(max(0, self.temperature.findData("" if wanted in ("", None) else float(wanted))))
            self.temperature.currentIndexChanged.connect(self._changed)
        elif can.get("range_c"):
            lo, hi = can["range_c"]
            w = self.temperature = _Temperature()
            w.setDecimals(0)
            w.setRange(lo - 1, hi)
            theme.word_at_lowest(w, AS_IT_IS)
            w.setSuffix(" °C")
            w.setToolTip(f"{lo:g} to {hi:g} °C, or one step below: the camera is left as it is")
            w.setValue(lo - 1 if wanted in ("", None) else float(wanted))
            w.valueChanged.connect(self._changed)
        if self.temperature is not None:
            cells.append(theme.form_field("Sensor temperature", self.temperature))
        for c in cells:
            row.addWidget(c, 1)
        self.set_btn = QtWidgets.QPushButton("Set")
        self.set_btn.setToolTip("Now, and at every start of the program")
        self.set_btn.clicked.connect(lambda _=False: self.apply())
        row.addWidget(self.set_btn, 0, QtCore.Qt.AlignmentFlag.AlignBottom)
        self.lay.insertWidget(1, self.fields)
        self.fields.setVisible(bool(cells))

    def wanted(self) -> dict:
        def value(w):
            if w is None:
                return ""
            if isinstance(w, QtWidgets.QComboBox):
                return w.currentData()
            return "" if w.value() == w.minimum() else w.value()
        return {"fan_speed": value(self.fan), "temperature_c": value(self.temperature)}

    def _changed(self, *_):
        self.update_state()

    def apply(self) -> None:
        try:
            self.engine.set_cooling(self.i, **self.wanted())
        except Exception as error:
            self.problem(f"Cooling of camera {self.i}: {error}")
        self.update_state()

    def update_state(self) -> None:
        info = self.engine.cam_info[self.i]
        if not info:
            self.now.setText("")
            self.words.set("idle", "Not connected")
            if self.fields is not None:
                self.fields.hide()
            self._offered = None
            return
        can = info.get("cooling") or {}
        offered = tuple(can.get("fans") or ()), tuple(can.get("setpoints_c") or can.get("range_c") or ())
        if offered != self._offered:
            self._offered = offered
            self._build(can)
        parts = [f"sensor {can['sensor_c']:.1f} °C"] if "sensor_c" in can else []
        if "setpoint_c" in can:
            parts.append(f"set to {can['setpoint_c']:g} °C")
        if "fan" in can:
            parts.append(f"fan {str(can['fan']).lower()}")
        self.now.setText(", ".join(parts))
        if not any(offered):
            self.words.set("idle", "The cooling of this camera cannot be set")
        elif can.get("problem"):
            self.words.set("warning", f"Not cooled as asked: {can['problem']}")
        else:
            self.words.clear()
        asked = self.engine.cfg["cameras"][self.i]
        new = {k: asked.get(k) if asked.get(k) is not None else "" for k in ("fan_speed", "temperature_c")} != self.wanted()
        self.set_btn.setEnabled(new and self.engine.state == "idle")


class CoolingPanel(theme.Panel):
    ASK_S = 5.0

    def __init__(self, engine):
        super().__init__("Camera cooling")
        self.engine = engine
        self._asked = 0.0
        v = theme.body_layout(self)
        v.addWidget(theme.label("The temperature takes some minutes to change. It is read, and can be set, while no camera runs.", wrap=True))
        self.error = theme.Status()
        self.cameras = [_Camera(engine, i, self._problem) for i in engine.installed]
        for c in self.cameras:
            v.addWidget(c)
        v.addWidget(self.error)
        self.update_state()

    def _problem(self, words: str) -> None:
        self.error.set("error", words)

    def update_state(self) -> None:
        """Called a few times a second while the page is open."""
        if self.engine.state == "idle" and time.monotonic() - self._asked > self.ASK_S:
            self._asked = time.monotonic()
            self.engine.ask_cooling()
        for c in self.cameras:
            c.update_state()
