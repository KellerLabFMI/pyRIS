"""CrestOptics X-Light V2 and V3, and the CARV II, which has the same commands. V3 with 115200 baud, V2 and CARV II with 9600 (devices/).

A command is a letter and a position: B emission wheel, C dichroic, A excitation wheel, D slider of the disk (0: out of the light path), N motor of the disk,
P slider of the cameras. The unit repeats the command when the part has arrived, which can take 15 s. r before the letter asks for the position, and N after it for the
number of positions; both, and v for its name, are only known of the V3. For the others the numbers stand in devices/. CARV II does not wait until a part has
arrived: disk.settle_s. The speed of the disk is fixed. The facts are those that Micro-Manager's adapters for these units use; its code is not used here.

Not yet run with a unit. CHECK there: the answers. Do not use the touch screen of the unit while pyRIS moves something: this can stop its program.
"""

import time

from ...engine.confocal.device import SerialDisk
from ...engine.device import Need
from ...engine.follows import UNKNOWN
from ..disk_wires import COM_PORT, FIXED, IMAGES
from ..needs import one_photon, value


class CrestOptics(SerialDisk):
    driver, title = "crestoptics", "CrestOptics X-Light or CARV II"
    position_is = UNKNOWN
    needs = (Need("A laser of 400 to 750 nm: the light path of an X-Light is not made for two photons.", one_photon, "imaging_laser",
                  applies=lambda cfg: "X-Light" in str(value(cfg, "disk", "disk", "name"))),)
    wiring = (COM_PORT, FIXED, IMAGES)
    can = ("spin", "in_beam")
    LETTERS = {"emission": "B", "excitation": "A", "dichroic": "C", "camera_mirror": "P"}
    FROM_0 = ("camera_mirror",)  # positions counted from 0 in its commands
    TIMEOUT_S = 15.0

    def open(self):
        self.open_port()
        try:
            known = self.d["positions"]
            name = self.ask("v", 5) if not known else self.d["name"]
            if not known and not name.startswith("Crest driver Ver"):
                raise RuntimeError(f"the device on {self.d['com_port']} is not an X-Light V3: it answered {name!r}")
            self._number("N")
            if self.d["has_shutter"]:
                self.can = (*self.can, "shutter")
                self._shutter(False)
            self.disks = int(known["disk"]) if known else self._number("D", "N") - 1  # one position is without a disk
            for part, letter in self.LETTERS.items():
                if known and part not in known or self._get(letter) is None:
                    continue
                self.parts[part] = int(known[part]) if known else self._number(letter, "N")
            if self.disks > 1:
                self.parts["disk"] = self.disks
            self.disk = self._get("D") or 1
        except Exception:
            self.close_port()
            raise
        self.label = f"{name} ({self.d['com_port']})"
        self.connected = True

    def _get(self, letter, what=""):
        """None: the unit does not have this part."""
        answer = self.ask(f"r{letter}{what}")
        if not answer:
            return None
        if not answer.startswith(f"r{letter}{what}"):
            raise RuntimeError(f"the disk unit answered {answer!r} to r{letter}{what}")
        try:
            return int(answer[len(f"r{letter}{what}"):])
        except ValueError:
            raise RuntimeError(f"the disk unit answered {answer!r} to r{letter}{what}") from None

    def _number(self, letter, what=""):
        value = self._get(letter, what)
        if value is None:
            raise RuntimeError(f"the disk unit gave no answer to r{letter}{what}")
        return value

    def _do(self, command):
        answer = self.ask(command)
        if not answer.startswith(command):
            raise RuntimeError(f"the disk unit answered {answer!r} to {command}")
        time.sleep(float(self.d["settle_s"]))

    def _spin(self, on):
        self._do(f"N{int(on)}")

    def _shutter(self, is_open):
        self._do(f"S{int(is_open)}")

    def _in_beam(self, on):
        self._do(f"D{self.disk if on else 0}")

    def _part(self, name, position):
        if name == "disk":
            self.disk = position
            self._in_beam(True)
        else:
            self._do(f"{self.LETTERS[name]}{position - (name in self.FROM_0)}")

    def status(self):
        at, on = self._get("D"), self._get("N")
        parts = {n: self._number(self.LETTERS[n]) + (n in self.FROM_0) for n in self.parts if n != "disk"}
        if "disk" in self.parts:
            parts["disk"] = at or None
        turning = None if on is None else bool(on)
        return {"rpm": self.highest if turning else 0.0 if turning is False else None, "wanted": self.highest, "spinning": turning, "in_beam": None if at is None else at > 0,
                "shutter": bool(self._number("S")) if "shutter" in self.can else None, "parts": parts}
