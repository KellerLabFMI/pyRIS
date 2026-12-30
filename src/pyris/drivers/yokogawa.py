"""Commands that the Yokogawa units CSU-X1 and CSU-W1 share (drivers/disk/yokogawa_x1.py, yokogawa_w1.py).

115200 baud, 8 data bits, no parity, 1 stop bit, null modem cable. A command ends with CR. The answer ends with ":A" when it was done and with ":N" when it
was refused; before that stands the value of a query. The facts are those that Micro-Manager's adapters for these units use (its code is not used here), and the
CSU-X1 user's manual, IM 85A7C25-02E, section 8.

The shutter may break if it opens and closes more than 3 times a second (manual, 7.1.2 and 7.4). So it opens later if it was opened just before; it always
closes at once.

Not yet run with a unit. CHECK there: the exact form of the answers, and how long the motor needs for another speed.
"""

import re
import time

from ..engine.confocal.device import SerialDisk
from ..engine.follows import UNKNOWN
from .disk_wires import COM_PORT, IMAGES

WIRING = (COM_PORT, IMAGES)


class Yokogawa(SerialDisk):
    can = ("speed", "spin", "shutter", "in_beam")
    position_is = UNKNOWN
    simulated = False
    SET: dict = {}  # part -> the command without its position
    wiring = WIRING
    SHUTTER_S = 0.35  # from one opening to the next
    _opened = float("-inf")
    wanted, AGAIN = None, 15  # while the motor changes its speed the unit refuses a new one: asked again for so many seconds

    def open(self):
        self.open_port()
        try:
            top = self._number("MS_MAX, ?")
            if self.highest is None or top < self.highest:  # a basic model, or one with a lower limit
                self.d["max_rpm"] = top
            self.wanted = self._number("MS, ?")
            self._shutter(False)
            for name, command in self.SET.items():
                try:
                    self._place(command)
                except RuntimeError:
                    continue  # this unit does not have it
                self.parts[name] = int(self.d["positions"].get(name) or self.POSITIONS[name])
        except Exception:
            self.close_port()
            raise
        self.label = f"{self.title} ({self.d['com_port']})"
        self.connected = True

    def tell(self, command):
        answer = self.ask(command)
        done = re.fullmatch(r"(.*?):?\s*([AN])", answer, re.S)
        if done is None:
            raise RuntimeError(f"the disk unit answered {answer!r} to {command}")
        if done[2] == "N":
            raise RuntimeError(f"the disk unit refused {command}")
        return done[1].strip()

    def _number(self, query):
        value = self.tell(query)
        found = re.search(r"(-?\d+)\D*$", value)
        if found is None:
            raise RuntimeError(f"the disk unit answered {value!r} to {query}")
        return int(found[1])

    def _place(self, command):
        return self._number(f"{command}, ?")

    def _speed(self, rpm):
        for left in reversed(range(self.AGAIN)):
            try:
                self.tell(f"MS, {round(rpm)}")
                break
            except RuntimeError:
                if not left:
                    raise
                time.sleep(1)
        self.wanted = round(rpm)

    def _spin(self, on):
        self.tell("MS_RUN" if on else "MS_STOP")

    def _shutter(self, is_open):
        if is_open:
            time.sleep(max(0.0, self._opened + self.SHUTTER_S - time.monotonic()))
            self._opened = time.monotonic()
        self.tell("SHO" if is_open else "SHC")

    def _in_beam(self, on):
        self.tell("BF_OFF" if on else "BF_ON")  # bright field: without the disk

    def _part(self, name, position):
        self.tell(f"{self.SET[name]}, {position}")

    def status(self):
        rpm = self._number("MS, ?")
        # these two are read by their words: OPEN ends with the letter of a refusal
        shutter, aside = self.ask("SH, ?").upper(), self.ask("BF_POS, ?").upper()
        return {"rpm": rpm, "wanted": self.wanted, "spinning": rpm > 0, "shutter": True if "OPEN" in shutter else False if "CLOSE" in shutter else None,
                "in_beam": True if "OFF" in aside else False if "ON" in aside else None, "parts": {n: self._place(self.SET[n]) for n in self.parts}}
