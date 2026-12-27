"""The Motion Card of Scientifica, version 2 or 3, which runs their microscope stages and their micromanipulators: how it is found and asked.

Commands: as in ACQ4 (acq4/drivers/Scientifica) and Micro-Manager (Scientifica), which both run them; Scientifica's own list was not available. Each ends
with a return and is answered with one line: "scientifica" with Y519, "ver" with the version of the card, "type" with what it runs, PX, PY and PZ with a
position, "abs x y z" and "absz z" (a move) and STOP with A, S with 0 when nothing moves. Errors begin with E.

The size of a count depends on the version: 0.1 µm for 2, 0.01 µm for 3. Micro-Manager goes by the baud rate instead, but a card of version 3 goes back to
9600 baud when its power was off (ACQ4), and would then be moved ten times too little. So the version is asked for, and both baud rates are tried.

Speeds and accelerations are not set: the two versions read the same number differently, and ACQ4 warns that a wrong one can damage a device.

LinLab must be closed: only one program can have the port.
"""

import time

BAUDS = (9600, 38400)
PER_UM = {2: 10, 3: 100}  # version of the card -> counts per µm
MANIPULATORS = {"5": "PatchStar", "1.05": "PatchStar", "3.05": "PatchStar", "3.16": "extended PatchStar", "1.08": "MicroStar", "3.08": "MicroStar",
                "1.14": "IVM", "3.14": "IVM", "3.17": "IVM Mini", "3.19": "IVM 3000", "3.22": "IVM 3000"}  # what it answers to "type" (ACQ4)


class MotionCard:
    """For a driver with a serial port (port), a name (title) and _ask(command) -> answer."""

    what = "device"  # in messages

    def _find(self, first: int) -> str:
        """Also sets COUNTS, the counts per µm of this card. Returns the version of the card."""
        heard = []
        for baud in (first, *(b for b in BAUDS if b != first)):
            self.port.baudrate = baud
            for _ in range(2):  # what was sent with the other baud rate can spoil the first answer
                try:
                    heard.append(self._ask("scientifica"))
                except RuntimeError:
                    continue
                if heard[-1] == "Y519":
                    break
            else:
                continue
            break
        else:
            raise RuntimeError(f"no Scientifica controller answered on {self.d['com_port']}" + (f", only {heard[-1]!r}" if heard else ""))
        version = self._ask("ver")
        try:
            self.COUNTS = PER_UM[int(float(version))]
        except (KeyError, ValueError):
            raise RuntimeError(f"pyRIS does not know version {version!r} of the Scientifica controller, so not how long its counts are") from None
        return version

    def _number(self, command: str) -> int:
        answer = self._ask(command)
        try:
            return int(float(answer))
        except ValueError:
            raise RuntimeError(f"the {self.what} answered {answer!r} to {command}") from None

    def _count(self, motor) -> int:
        return self._number("P" + "XYZ"[int(motor) - 1])

    def _order(self, command: str) -> None:
        answer = self._ask(command)
        if answer != "A":
            raise RuntimeError(f"the {self.what} answered {answer!r} to {command}")

    def _stand_still(self) -> None:
        self._order("STOP")
        end = time.monotonic() + 1.0
        while self._number("S"):
            if time.monotonic() > end:
                raise RuntimeError(f"the {self.what} still moves after Stop. Switch the controller off")
            time.sleep(0.05)
