"""Omicron LuxX, LuxX+ and PhoxX lasers over USB (a COM port) or RS-232, switched by the board through an input of the laser.

Sources of the commands: Omicron's own adapter for Micro-Manager (DeviceAdapters/Omicron), navigate (TheDeanLab, LuxxLaser.py) and FreiCtrl. Omicron does not
publish its list. A command is ?ABC..., the answer !ABC...; !UK is an unknown command, a value that starts with x or err a refused one.
Inputs: data sheet of the LuxX+ (omicron-laser.de, 01.2019):
  digital       TTL (200 Ohm) or 0 to 1 V, as set in the laser. The diode's current is held, not its power
  enable        "Laser Enable (electronic shutter)", TTL (2 kOhm), full on and off up to 500 kHz. The laser holds its power
  analog        0 to 5 V (1.2 kOhm) or 0 to 1 V (50 Ohm), as set in the laser
For the plain LuxX Omicron's own program does not offer the digital input. The laser is asked whether it took the mode, and refused here if it did not.
200 Ohm at 5 V take 25 mA: more than the lines of many boards give.

Not yet run with a laser. CHECK there: what it answers to LOn, how long its start takes, and what GAS says while the enable input is low.
"""

from __future__ import annotations

from ..serial_laser import SerialLaser, wiring

APC, ANALOG, DIGITAL, LEVEL = 1 << 8, 1 << 7, 1 << 5, 1 << 4  # of the operating mode (GOM, SOM): power held, inputs, modulation level
TALKS, AUTOSTART = 1 << 13, 1 << 14  # it sends messages by itself; it shines when it gets power
FAULTS = {0: "interlock", 4: "CDRH delay", 5: "internal communication", 8: "supply voltage", 9: "interlock open", 10: "diode current", 11: "ambient temperature",
          12: "diode temperature", 14: "internal", 15: "diode power"}


class OmicronLaser(SerialLaser):
    driver, title = "omicron", "Omicron LuxX"
    wiring = wiring("digital", "digital_analog", "enable", "enable_analog")
    label = "Omicron"
    INPUTS = ("digital", "digital_analog", "enable", "enable_analog")
    BAUDS = (500000, 57600)  # USB, RS-232
    START_S = 8.0

    def _read(self, text: str) -> str:
        """The answer to this command; what the laser says by itself in between is passed over."""
        for _ in range(5):
            line = self.port.read_until(b"\r").decode("latin-1").strip()
            if not line or line[:4] in (f"!{text[1:4]}", "!UK"):
                return line
        return ""

    def _ask(self, text: str) -> str:
        """What follows !ABC. An error if the laser does not know the command or refuses it."""
        answer = self._talk(f"?{text}")
        value = answer[4:].strip()
        if answer.startswith("!UK") or value.lower().startswith(("x", "err")):
            raise RuntimeError(f"the laser refused {text!r} ({answer!r})")
        return value

    def _bits(self, text: str) -> int:
        value = self._ask(text)
        try:
            return int(value, 16)
        except ValueError:
            raise RuntimeError(f"asked for {text} the laser said {value!r}") from None

    # ------------------------------------------------------------------ who it is
    def _hello(self) -> str:
        for baud in self.BAUDS:
            name = self._connect(baud)
            try:
                parts = self._ask("GSI").split("\xa7")
                if len(parts) < 2 or not parts[0].strip().isdigit():
                    raise RuntimeError(f"it answered {parts!r}")
                self.nm = float(parts[0])
                return f"Omicron {parts[0].strip()} nm {parts[1].strip()} mW {self._ask('GSN')}"
            except RuntimeError as error:
                why = error
                self._disconnect()
        raise RuntimeError(f"the device on {name} is not an Omicron laser: {why}")

    def _limit(self) -> float:
        mode = self._bits("GOM")
        if mode & TALKS:  # its own messages would come between question and answer
            self._ask(f"SOM{mode & ~TALKS:04X}")
        self._rated = self._number(self._ask("GMP"), "highest power")
        if mode & AUTOSTART:
            self.message = "Auto-start is on: the laser emits by itself when it is switched on, without pyRIS."
        return self._rated

    # ------------------------------------------------------------------ light
    def _is_on(self) -> bool:
        return bool(self._bits("GAS") & 2)

    def _start(self) -> None:
        self._ask("LOn")

    def _stop(self) -> None:
        self._ask("LOf")

    def _why_not_on(self) -> str:
        return f": {why}" if (why := self._wrong()) else f": state {self._ask('GAS')}"

    # ------------------------------------------------------------------ input
    @staticmethod
    def _mode(chosen: str) -> tuple[int, int]:
        """(bits that must be set, bits that must not)"""
        yes = LEVEL | (DIGITAL if chosen.startswith("digital") else APC) | (ANALOG if chosen.endswith("_analog") else 0)
        return yes, (DIGITAL | ANALOG) & ~yes

    def _set_input(self, chosen: str) -> None:
        yes, no = self._mode(chosen)
        self._ask(f"SOM{self._bits('GOM') & ~no | yes:04X}")

    def _wrong_input(self, chosen: str) -> str:
        yes, no = self._mode(chosen)
        mode = self._bits("GOM")
        if mode & yes == yes and not mode & no:
            return ""
        hint = " A LuxX without a plus may have no digital input: choose the enable input." if chosen.startswith("digital") and not mode & DIGITAL else ""
        return f"The laser does not follow the input that is chosen in the settings (its mode is {mode:04X}).{hint}"

    def _wrong(self) -> str:
        faults = self._bits("GFB")
        return f"The laser reports a fault ({', '.join(FAULTS.get(b, f'number {b}') for b in range(16) if faults >> b & 1)})." if faults else ""

    # ------------------------------------------------------------------ power
    def _write_power(self, mw: float) -> None:
        self._ask(f"SLP{round(4095 * mw / self._rated):03X}")

    def _set_to(self) -> float:
        return self._bits("GLP") * self._rated / 4095

    def _measured(self) -> float:
        return self._number(self._ask("MDP"), "light")
