"""The lights of the fibre photometry: the board that switches them in turn, and the lasers whose power pyRIS sets.

A light without a `device` gets its power by hand; it is dark as long as its modulation input is at 0 V. A laser with one also has its
emission switched off whenever the lights are off.
"""

from __future__ import annotations

import copy
import threading

from ... import drivers
from ..config import DEFAULTS
from .pattern import Pattern
from .settings import LIGHT, check


class Lights:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.board = None  # drivers/modulation/
        self.lasers: dict = {}  # name of the light -> drivers/laser/
        self.label = ""
        self.error = "not connected yet"
        self.is_on = False  # or not certain to be off
        self._lock = threading.RLock()
        self.simulated = drivers.is_simulated(cfg, "modulation")

    def entries(self) -> list[dict]:
        return [{**LIGHT, **light} for light in self.cfg["lights"]]

    @property
    def ready(self) -> bool:
        return not self.error

    def _laser_cfg(self, light: dict) -> dict:
        """As the drivers of lasers want it."""
        laser = {**copy.deepcopy(DEFAULTS["laser"]), "name": light["name"], "com_port": light["com_port"],
                 "max_power_mw": float(light["max_power_mw"])}
        return {"laser": laser, "hardware": {"laser": light["device"]}, "_simulate": self.simulated}

    def open(self) -> str:
        """All of them or none. Everything is dark afterwards."""
        with self._lock:
            self.close()
            try:
                check(self.cfg)
                self.board, self.label, _ = drivers.connect(self.cfg, "modulation")
                for light in self.entries():
                    if light["device"]:
                        try:
                            self.lasers[light["name"]] = drivers.connect(self._laser_cfg(light), "laser")[0]
                        except Exception as error:
                            raise RuntimeError(f"{light['name']}: {error}") from None
                self.error = ""
            except Exception as error:
                why = str(error) or type(error).__name__
                try:
                    self.close()
                except Exception as also:
                    why += f"; {also}"
                self.error = why
                raise RuntimeError(why) from None
            return self.label

    def limit(self, name: str) -> float | None:
        """Highest power of a light, None if its power is set by hand."""
        light = next(e for e in self.entries() if e["name"] == name)
        if not light["device"]:
            return None
        laser = self.lasers.get(name)
        return laser.max_mw if laser is not None else float(light["max_power_mw"])

    def on(self) -> dict:
        """Start the pattern. Returns what was set, for the .ach file."""
        with self._lock:
            if self.error:
                raise RuntimeError(f"The lights cannot be used: {self.error}")
            check(self.cfg)
            p = self.cfg["photometry"]
            powers = {}
            for name, laser in self.lasers.items():
                mw = float(p["power_mw"].get(name) or 0)
                if mw <= 0:
                    raise ValueError(f"Enter a power for {name}.")
                laser.check_power(mw)
                powers[name] = mw
            self.is_on = True
            try:
                for name, laser in self.lasers.items():
                    laser.set_power(powers[name])
                    laser.set_emission(True)  # still dark: its modulation input is at 0 V
                self.board.start(Pattern.of(self.cfg))
            except Exception as error:
                try:
                    self.off()
                except Exception as also:
                    raise RuntimeError(f"{error}; {also}") from None
                raise
            said = {f"photometry.{k}": p[k] for k in ("detector", "on_ms", "gap_ms", "settle_ms", "threshold_v")}
            for k, light in enumerate(self.entries()):
                here = f"photometry.light{k}"
                said.update({here: light["name"], f"{here}.channel": light["channel"], f"{here}.wavelength_nm": light["wavelength_nm"],
                             f"{here}.control": int(bool(light["control"])), f"{here}.power_mw": powers.get(light["name"], "set by hand")})
            return said

    def check(self) -> None:
        """An error if the lights should be on and are not."""
        if self.is_on:
            self.board.check()

    def off(self) -> None:
        """All dark. Every light is tried; an error if one of them does not confirm it, and then is_on stays."""
        with self._lock:
            problems = []
            for what, device, do in [("board", self.board, "stop"), *((n, laser, "off") for n, laser in self.lasers.items())]:
                if device is not None:
                    try:
                        getattr(device, do)()
                    except Exception as error:
                        problems.append(f"{what}: {error}")
            if problems:
                raise RuntimeError("The lights may still be on, switch them off by hand. " + "; ".join(problems))
            self.is_on = False

    def close(self) -> None:
        with self._lock:
            try:
                self.off()
            finally:
                devices, self.board, self.lasers = [self.board, *self.lasers.values()], None, {}
                self.error = "not connected"
                problems = []
                for d in devices:
                    try:
                        if d is not None:
                            d.close()
                    except Exception as error:
                        problems.append(str(error) or type(error).__name__)
                if problems:
                    raise RuntimeError("; ".join(problems))

    def wires(self, name: str, t):
        """For simulated inputs: what the simulated lights put on them."""
        board = self.board
        return board.wires(name, t) if board is not None and board.simulated else None
