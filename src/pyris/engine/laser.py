"""Opto laser control (slow path). The light itself is switched by the board's TTL line,
so the laser must be in a digital modulation mode; this module only sets power and
emission, and reads the state.

Every laser driver (drivers/laser/) follows this interface.

The TTL line of some lasers moves a shutter in the beam (laser.switched_by: shutter). Then the light comes and goes some ms after its line:
shutter_open_ms and shutter_close_ms, from the edge of the TTL until the light is full, or gone. They are measured at the setup.

Safety: power above laser.max_power_mw (config) is refused, never clipped.
Emission is switched off when the program closes.
"""

from __future__ import annotations

from .config import has_opto
from .device import Driver, Wire

OPTO_FROM = Wire("hardware.opto_from", "Its pulses come from", "choice", start=True, applies=has_opto,
                 options=(("imaging", "the board of this computer"), ("aux", "the auxiliary computer: pyRIS leaves this laser alone")))


def shutter_ms(laser_cfg: dict) -> tuple[float, float]:
    """(opening, closing) time, (0, 0) for a laser that is switched directly. ValueError if a shutter was not measured yet."""
    if laser_cfg.get("switched_by", "modulation") != "shutter":
        return 0.0, 0.0
    times = tuple(float(laser_cfg.get(f"shutter_{k}_ms") or 0) for k in ("open", "close"))
    if not all(t > 0 for t in times):  # nor what is not a number
        raise ValueError(f"{laser_cfg.get('name') or 'This laser'} is switched by a shutter: measure and enter its opening and closing time "
                         "(laser.shutter_open_ms, shutter_close_ms).")
    return times


def shortest_pulse_us(laser_cfg: dict) -> float:
    """Of the TTL line. A shutter has to be fully open before it closes again."""
    return max(float(laser_cfg.get("min_pulse_us", 20)), 1000 * shutter_ms(laser_cfg)[0])


class Laser(Driver):
    label = "laser"
    START_S = 0.0  # the longest time from its command until the emission is on

    def __init__(self, cfg: dict):
        self.cfg = cfg["laser"]
        self._max_mw = float(self.cfg["max_power_mw"])
        self.connected = False
        self.emission = False
        self.power_mw = 0.0
        self.message = ""

    @property
    def max_mw(self) -> float:
        """The highest power that may be used now. Less while the first checks of an untested laser are not done (firstuse.py)."""
        share = self.first_use.most("percent") if self.first_use else None
        return self._max_mw if share is None else self._max_mw * share / 100

    @max_mw.setter
    def max_mw(self, mw: float) -> None:
        self._max_mw = float(mw)

    def open(self) -> None:
        self.connected = True

    def close(self) -> None:
        try:
            if self.connected:
                self.off()
        finally:
            self.connected = False

    def off(self) -> None:
        """Emission off. An error if the laser does not confirm it."""
        self.set_emission(False)

    def check_power(self, mw: float) -> None:
        if not 0 <= mw <= self.max_mw:  # nor what is not a number
            why = self.first_use.why("percent") if self.first_use and 0 <= mw <= self._max_mw else ""
            raise ValueError(f"{mw} mW is outside 0..{self.max_mw:g} mW. {why}" if why else
                             f"{mw} mW is outside 0..{self.max_mw} mW (laser.max_power_mw in the config).")

    def set_power(self, mw: float) -> None:
        self.check_power(mw)
        self.power_mw = float(mw)

    def set_emission(self, on: bool) -> None:
        self.emission = bool(on)

    def wait_for_light(self, lead_s: float = 0.0) -> None:
        """Returns once its TTL line can give light, or will within lead_s. Only for a laser whose set_emission returns before that; up to START_S.
        RuntimeError if the light does not come. Never while something is recorded: it holds the thread that calls it."""

    # what the laser itself says, for those that can be asked. Slow (USB)
    def check(self) -> str:
        """Why no light may be used now (mode, interlock, fault), or an empty text."""
        return ""

    def read_power(self) -> float:
        """The power setting, in mW."""
        return self.power_mw

    def read_emission(self) -> bool:
        return self.emission

    def status(self) -> dict:
        return {"label": self.label, "connected": self.connected, "emission": self.emission,
                "power_mw": self.power_mw, "max_mw": self.max_mw, "message": self.message}


class NoLaser(Laser):
    """A rig without opto stimulation: never connected, cannot be switched on."""

    label = "none"

    def open(self) -> None:
        pass

    def set_power(self, mw: float) -> None:
        raise RuntimeError("This rig has no opto stimulation (Settings, General).")

    def set_emission(self, on: bool) -> None:
        if on:
            raise RuntimeError("This rig has no opto stimulation (Settings, General).")


class MissingLaser(Laser):
    """The rig's laser when none was found: never connected, refuses to be used."""

    label = "not connected"

    def open(self) -> None:
        raise RuntimeError("not connected")

    def set_power(self, mw: float) -> None:
        raise RuntimeError("The laser is not connected. Check it on the Devices page.")

    def set_emission(self, on: bool) -> None:
        if on:
            raise RuntimeError("The laser is not connected. Check it on the Devices page.")
