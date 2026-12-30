"""Cobolt 06 lasers (06-MLD, 06-DPL) over USB or RS-232, switched by the board through the laser's own modulation input.

There are two generations, told apart by the model number as in pycobolt (github.com/cobolt-lasers/pycobolt, Cobolt's own Python package):
  12 V  ...-06-...-1nnn: the commands of the manual D0951-C, Cobolt 06-01 Series 12 V (hubner-photonics.com), chapter on the serial commands
  5 V   ...-06-01-... and -06-03-... (06-MLD): em, sdmes, sames, slmp of pycobolt and of Cobolt's adapter for Micro-Manager
The older 06-DPL (5 V, ...-06-5n-, -06-9n-) is refused: its modulated light can only be set as a current, so nobody would know the power.

In power modulation with the digital input enabled the laser "needs a high signal to emit" (manual). Digital input of a 12 V laser: off below 0.8 V, on above
2 V, 2 kOhm; of a 5 V one: off below 1.5 V, on above 3.5 V, 1 kOhm (manual D0136-P), so an output of 3.3 V is not enough for it.
06-MLD follows it up to 10 MHz, 06-DPL up to 1 kHz (rise below 0.1 ms). Between the pulses the diode of an 06-DPL stays just below its threshold.
A 5 V laser starts with constant light, of up to its nominal power, when its key is turned (D0136-P, 06-MLD: "constant current mode at its nominal maximum power
level"). `@cob1` is the same start. The manual does not say whether the laser then follows its input at once, although it was told to before. So it is told again
right after the start, its constant power is never left above the power that was asked for, and the beam has to be blocked until somebody has seen it stay dark.

Not used here: modulation of the current (faster, but the power is then not held and not known) and modulation by commands.
Not yet run with a laser. CHECK there: how long it takes from Standby to Laser On, and that it stays dark meanwhile.
"""

from __future__ import annotations

import re

from ..serial_laser import SerialLaser, wiring

NO = ("error", "illegal", "invalid", "unknown")


class Cobolt06(SerialLaser):
    driver, title = "cobolt_06", "Cobolt 06"
    wiring = wiring("digital", "digital_analog")
    label = "Cobolt 06"
    note = "Its key has to be turned after each power-up. Turn it only while the beam is blocked: an older laser (5 V) then shines at once, with up to its full power, until pyRIS has connected."
    GAP_S = 0.1  # as in pycobolt
    INPUTS = ("digital", "digital_analog")
    START_S = 10.0
    new = True

    # ------------------------------------------------------------------ words
    def _can(self, text: str) -> str:
        """The answer, or an empty text if this laser does not know the command."""
        answer = self._talk(text)
        return "" if any(w in answer.lower() for w in NO) else answer

    def _ask(self, text: str) -> str:
        if not (answer := self._can(text)):
            raise RuntimeError(f"the laser does not know {text!r}")
        return answer

    def _do(self, text: str) -> None:
        if (answer := self._talk(text)).upper() != "OK":
            raise RuntimeError(f"the laser answered {answer!r} to {text!r}")

    # ------------------------------------------------------------------ who it is
    def _hello(self) -> str:
        name = self._connect()
        model = self._can("glm?")
        if "-06-" not in model:
            raise RuntimeError(f"the device on {name} is not a Cobolt 06 laser ({model or 'it does not know its model'!r})")
        self.new = bool(re.search(r"-06-.*-1\d{3}(-C)?$", model))
        if not self.new and not re.search(r"-06-0", model):
            raise RuntimeError(f"{model} is an older 06-DPL: its modulated light can only be set as a current in mA, not as a power. "
                               "Set it in Cobolt's program and choose the device \"Laser with TTL only\" here")
        self.nm = float(re.match(r"\d*", model)[0] or 0)  # 0473-06-01-...
        return f"Cobolt {model} {self._can('gsn?') or self._can('sn?')}".strip()

    def _limit(self) -> float:
        if not self.new:
            return self._number(self._ask("gmlp?"), "highest power")
        return self._number(self._can("laser:power:setpoint:max?") or self._ask("laser:pm:power:setpoint? max"), "highest power")

    def open(self) -> None:
        super().open()
        if not self.new and 1000 * self._number(self._ask("p?"), "constant power") > (now := min(self._set_to(), self.max_mw)):
            self._do(f"p {now / 1000:.6f}")  # what it shines with when somebody turns the key

    # ------------------------------------------------------------------ light
    def _state(self) -> str:
        """Of a 12 V laser: standby, waitingforkeyon, waitingforremote, waitingfortecs, warmingup, laseron, aborted, fault."""
        return self._ask("state?").replace("_", "").replace(" ", "").lower().removeprefix("autostart")

    def _is_on(self) -> bool:
        return self._state() == "laseron" if self.new else self._ask("l?") != "0"

    def _start(self) -> None:
        self._do("start" if self.new else "@cob1")
        if not self.new:
            self._do("em")

    def _stop(self) -> None:
        self._do("stop" if self.new else "l0")  # stop: Standby, the temperatures are kept

    def _why_not_on(self) -> str:
        if not self.new:
            return f": state {self._ask('gom?')}"
        state = self._state()
        return {"warmingup": ": it is warming up, which can take 3 minutes. Try again later", "waitingfortecs": ": its temperatures are not reached yet. Try again later",
                "waitingforkeyon": ": its key is off", "waitingforremote": ": its remote switch is off"}.get(state, f": state {state}")

    # ------------------------------------------------------------------ input
    def _set_input(self, chosen: str) -> None:
        analog = int(chosen == "digital_analog")
        if not self.new:
            for text in ("sdmes 1", f"sames {analog}", "em"):
                self._do(text)
            return
        for text in ("laser:runmode PowerModulation", "laser:pm:digital:enabled 1", f"laser:pm:analog:enabled {analog}"):
            self._do(text)
        if self._can("laser:pm:digital:modulator?"):  # else it has no modulation by commands
            self._do("laser:pm:digital:modulator External")

    def _wrong_input(self, chosen: str) -> str:
        analog = str(int(chosen == "digital_analog"))
        if self.new:
            mode, right = self._ask("laser:runmode?"), "powermodulation"
            digital, volts = self._ask("laser:pm:digital:enabled?"), self._ask("laser:pm:analog:enabled?")
            by = self._can("laser:pm:digital:modulator?")
        else:
            mode, right = self._ask("gam?"), "2"
            digital, volts, by = self._ask("gdmes?"), self._ask("games?"), ""
        if mode.replace(" ", "").lower() != right:
            return f"The laser is not in modulation mode (it says {mode!r})."
        if digital != "1" or by and by.lower() != "external":
            return "The digital input of the laser is not enabled."
        if volts != analog:
            return f"The analog input of the laser is {'on' if volts == '1' else 'off'}, not as chosen in the settings."
        return ""

    def _wrong(self) -> str:
        if not self.new:
            if self._ask("ilk?") != "0":
                return "The interlock of the laser is open."
            fault = self._ask("f?")
            return "" if fault == "0" else f"The laser reports a fault ({ {'1': 'temperature', '3': 'interlock', '4': 'constant power'}.get(fault, fault) })."
        if self._ask("interlock?") != "1":  # the other way round than in the 5 V lasers
            return "The interlock of the laser is open."
        if self._can("keyswitch:enabled?") == "1" and self._ask("keyswitch?") != "1":
            return "The key of the laser is off."
        return "" if self._ask("fault:state?") == "0" else f"The laser reports a fault ({self._can('fault?') or 'without a name'})."

    # ------------------------------------------------------------------ power
    def _write_power(self, mw: float) -> None:
        if self.new:
            self._do(f"laser:pm:power:setpoint {mw:.3f}")
        else:
            self._do(f"p {mw / 1000:.6f}")  # of the constant power mode, in W
            self._do(f"slmp {mw:.3f}")

    def _set_to(self) -> float:
        return self._number(self._ask("laser:pm:power:setpoint?" if self.new else "glmp?"), "power")

    def _measured(self) -> float:
        return self._number(self._ask("laser:power?"), "light") if self.new else 1000 * self._number(self._ask("pa?"), "light")
