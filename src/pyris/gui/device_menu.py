"""The button of the Acquire page for other devices: it names camera, LEDs and laser, and each leads to its choice in Settings."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from labstyle import icon

from ..drivers import catalogue, devices
from ..engine.optics import laser_label


def named(engine) -> list[tuple[str, tuple]]:
    """(words, path of the setting) for each camera, LED and laser of the setup."""
    cfg, out = engine.cfg, []
    used = cfg.get("_devices") or {}
    for i in engine.installed:
        d = devices().get(used.get(f"camera {i}") or catalogue.expected(cfg, "camera"))
        out.append((f"Camera {i}: {d.words if d else (engine.cam_info[i] or {}).get('model') or 'not found yet'}", ("hardware", "camera")))
    for j, led in enumerate(cfg["leds"]):
        nm = f"{float(led.get('center_nm') or 0):.0f}"
        out.append((f"Light source {j}: {led['name']}{'' if nm in led['name'] else f', {nm} nm'}", ("leds", j)))
    if engine.has_opto:
        out.append((f"Laser: {laser_label(cfg)}", ("hardware", "laser")))
    return out


class DeviceMenu(QtWidgets.QPushButton):
    wanted = QtCore.Signal(tuple)  # path of the setting

    def __init__(self, engine):
        super().__init__()
        self.engine = engine
        self.setIcon(icon("gear"))
        self.setFixedWidth(40)  # no arrow as with setMenu: the row is full
        self.setToolTip("Camera and light sources: which they are, and choose others. Opens Settings")
        self.setAccessibleName("Camera and light sources")
        self.names = QtWidgets.QMenu(self)
        self.clicked.connect(self._open)

    def _open(self) -> None:
        self.fill()
        self.names.popup(self.mapToGlobal(QtCore.QPoint(0, self.height())))

    def fill(self) -> None:
        """Anew each time: a camera is known by its name only when it has answered."""
        self.names.clear()
        for words, path in named(self.engine):
            self.names.addAction(words, lambda p=path: self.wanted.emit(p))
