"""A disk unit without commands for a program, or whose maker does not publish them: Yokogawa CSU-MP, CSU-10, own builds. Its speed is typed in, and
somebody says that the disk turns. pyRIS cannot see whether that is true."""

from ...engine.confocal.device import Disk
from ...engine.follows import NOTHING_MOVES
from ..disk_wires import HIGHEST, IMAGES, LOWEST


class ByHand(Disk):
    driver, title = "by_hand", "Disk unit that is set by hand"
    position_is = NOTHING_MOVES
    wiring = (LOWEST, HIGHEST, IMAGES)
    can = ("speed", "spin")
    rpm, turning = None, False

    def open(self):
        self.label = f"{self.d['name']}, set by hand"
        self.rpm = self.d["rpm"] or self.highest
        self.connected = True

    def _speed(self, rpm):
        self.rpm = rpm

    def _spin(self, on):
        self.turning = on

    def status(self):
        return {"rpm": self.rpm if self.turning else 0.0, "wanted": self.rpm, "spinning": self.turning, "shutter": None, "in_beam": None, "parts": {}}
