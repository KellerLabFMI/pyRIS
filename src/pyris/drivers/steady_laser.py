"""The power of a visible laser that takes it over its cable, as laser power control of a scan head: for one photon, without a modulator.

The laser gives constant light, and the shutter of the microscope opens and closes the beam, as with every other imaging laser. 0 % is the emission off, which
the laser itself has to say. 100 % is the highest power that the laser says it has, so that a % is always the same light with the same laser.

Nothing is left to chance before there is light: the way of working and the power are set and read back while the laser is dark, then the emission is switched
on. A laser that measures clearly more light than was set, or that went off by itself, is switched off, and pyRIS says why.

The emission of many lasers comes 5 s after its command, a rule for laser safety: the power is only shown as reached (arrived) once there is light. Nothing waits
for it in between, so 0 % is possible at any time.

A laser belongs here only if it stays dark until its constant power is known. Left out for that reason: Cobolt 06-MLD with 5 V (its start gives constant light of up to its
full power) and Vortran Stradus (it takes a power only once its emission is on)."""

from __future__ import annotations

import math
import time

from ..engine.device import Need, Wire
from ..engine.follows import NOTHING_MOVES
from ..engine.twophoton.devices import Power
from . import needs as _needs

STEADY = "steady"  # what laser.input is called for these: the light follows no input
WIRING = (Wire("power.com_port", "COM port of the laser", "com"),)
NOTE = ("Constant light: the shutter of the microscope opens and closes the beam. Switch the auto-start of the laser off in its maker's program, else it shines as soon as it has "
        "power.")


def _by_hand(cfg, beside=()) -> bool:
    laser = _needs.driver_of(cfg, "imaging_laser")
    return laser is None or not laser.talks


NEEDS = (Need("A shutter that pyRIS can close, because this laser gives constant light: enter the shutter line of the scanner on the next page.", _needs.shutter),
         Need("\"Laser of one wavelength, or run by hand\" as the imaging laser. There you enter its wavelength.", _by_hand, "imaging_laser"))


class SteadyLaser(Power):
    """laser_class: a driver of drivers/laser/ that is set to constant light. It has _ready, _wrong, _hold, _start, off, _is_on, _measured,
    _least and _why_not_on."""

    laser_class: type
    position_is = NOTHING_MOVES
    needs, wiring, note = NEEDS, WIRING, NOTE
    ON_AGAIN_S = 0.5  # asked so often while it starts
    LOOK_S = 2.0  # and so often later
    MORE_PART, MORE_MW = 1.25, 1.0  # so much more light than was set is a fault
    laser, full_mw, least_mw = None, 0.0, 0.0
    AFTER_S = 0.5  # until its own reading follows a new power, and between two looks before too much light counts as a fault
    started = None  # when its emission was switched on. None: it is off
    problem = ""
    _lit, _next, _too_much = False, 0.0, False

    def open(self):
        self.need(self.d, "power", "com_port")
        nm = self.cfg["imaging_laser"]["fixed_nm"]
        if not nm:
            raise RuntimeError("enter the wavelength of the imaging laser first (imaging_laser.fixed_nm)")
        if not (self.cfg["scanner"]["shutter_line"] or self.cfg["imaging_laser"]["shutter_line"]):
            raise RuntimeError("not connected, because this laser gives constant light and pyRIS has no shutter to close: enter the line of the shutter (Settings, Scanner)")
        self.laser = self.laser_class({"laser": {"com_port": self.d["com_port"], "wavelength_nm": nm, "input": STEADY, "max_power_mw": math.inf}})
        self.laser.match = self.match
        self.laser.open()  # dark, before anything else is set
        self.connected = True
        self.full_mw = float(self.laser.max_mw)
        if not 0 < self.full_mw < math.inf:
            raise RuntimeError("the laser does not say what its highest power is")
        self.least_mw = self.laser._least()
        self.label = f"{self.laser.label}, {self.full_mw:g} mW ({self.d['com_port']})"
        self.set_percent(0.0)

    @property
    def least_percent(self):
        return 100 * self.least_mw / self.full_mw if self.full_mw else 0.0

    def check(self, percent):
        super().check(percent)
        mw = percent / 100 * self.full_mw
        if 0 < mw < self.least_mw * (1 - 1e-9):
            raise ValueError(f"{percent:g} % are {mw:.3g} mW, and this laser gives at least {self.least_mw:.3g} mW ({self.least_percent:.3g} %). For less put a filter in its beam.")

    def _write(self, fraction):
        mw = fraction * self.full_mw
        self.problem, self._too_much = "", False
        try:
            if not mw:
                self._off()
                return
            self.laser._ready(STEADY)
            if why := self.laser._wrong():
                raise RuntimeError(why)
            self.laser._hold(mw)
            if self.started is None:
                self.started, self._lit = time.monotonic(), False
                self.laser._start()
            self._next = time.monotonic() + self.AFTER_S
        except Exception:
            self._give_up()
            raise

    def _off(self):
        self.laser.off()
        self.started, self._lit, self._next = None, False, time.monotonic() + self.LOOK_S

    def _give_up(self, why: str = ""):
        """Dark, whatever has happened. The caller says why."""
        self.problem, self.percent = why, 0.0
        try:
            self._off()
        except Exception as error:
            self.problem = f"{why}{'. ' if why else ''}THE LASER DOES NOT SAY THAT IT IS OFF ({error}): switch it off at its key"
            raise RuntimeError(self.problem) from error

    def arrived(self):
        if self.problem:
            raise RuntimeError(self.problem)
        if time.monotonic() < self._next:
            return self.started is None or self._lit
        is_on, wrong = self.laser._is_on(), ""
        if self.started is None:
            wrong = "the laser is on, although 0 % is set" if is_on else ""
        elif not is_on and (self._lit or time.monotonic() > self.started + max(self.laser.START_S, 1.0)):
            wrong = f"the laser went off by itself. {self.laser._wrong()}".strip() if self._lit else f"the laser did not switch its emission on{self.laser._why_not_on()}"
        elif is_on and (light := self.laser._measured()) > self.MORE_PART * (mw := self.percent / 100 * self.full_mw) + self.MORE_MW:
            if not self._too_much:  # its reading may still be that of the power before
                self._too_much, self._next = True, time.monotonic() + self.AFTER_S
                return self._lit
            wrong = f"the laser gives {light:.3g} mW, and {mw:.3g} mW are set"
        if wrong:
            self._give_up(wrong)
            raise RuntimeError(wrong)
        self._lit, self._too_much = is_on, False
        self._next = time.monotonic() + (self.LOOK_S if is_on or self.started is None else self.ON_AGAIN_S)
        return self.started is None or is_on

    def still_dark(self):
        return "" if self.started is None or self._lit else "The laser still starts, and gives light only some seconds after its power was set"

    def close(self):
        try:
            super().close()
        finally:
            if self.laser is not None:
                laser, self.laser = self.laser, None
                laser.close()
