"""What the drivers of the two-photon devices have in common (drivers/<kind>/).

Every limit is checked here, in the base class: a value outside is refused, never clipped. `world` is a small shared
array in which the simulated devices tell the simulated digitizer what it would see; real drivers ignore it.
"""

from __future__ import annotations

import math

import numpy as np

from ..device import Driver

WORLD = ("x", "y", "z_fine", "z_coarse", "rotation", "power", "gain0", "gain1", "on0", "on1", "shutter", "beam", "nm")
AXES = ("x", "y", "z_fine", "z_coarse", "rotation")


class Device(Driver):
    """open() raises with words that say what is wrong. close() leaves the device in a safe state."""

    label = ""

    def __init__(self, cfg: dict, world=None):
        self.cfg = cfg
        self.world = world
        self.connected = False

    def open(self) -> None:
        self.connected = True

    def close(self) -> None:
        self.connected = False

    def _tell(self, **values) -> None:
        if self.world is not None:
            for k, v in values.items():
                self.world[WORLD.index(k)] = float(v)

    def _sim_open(self, kind: str) -> None:
        if kind in self.cfg["simulation"]["not_connected"]:
            raise RuntimeError(f"no {kind.replace('_', ' ')} (simulated)")
        self.connected = True

    @staticmethod
    def need(section: dict, name: str, *keys) -> None:
        """Refuse to work with a setting that nobody has entered."""
        missing = [k for k in keys if section.get(k) in (None, "", [], {})]
        if missing:
            raise RuntimeError(f"not entered in the rig file: {', '.join(f'{name}.{k}' for k in missing)}")


def do_all(*steps) -> None:
    """Every step, also after one that failed: switching off must not end halfway. The first error is raised at the end."""
    first = None
    for step in steps:
        try:
            step()
        except Exception as error:
            first = first or error
    if first is not None:
        raise first


class Scanner(Device):
    """Resonant scanner, y galvo, piezo and laser shutter: what follows the line clock."""

    problem = ""  # why it cannot go on; the acquisition then ends

    def start(self, plan, pulses=None) -> None:
        """Resonance on, galvo and piezo armed: they move with the first line of the digitizer. pulses (opto.Pulses): of the
        opto laser, counted from that line on; dark before, after, and without them."""
        raise NotImplementedError

    def set_shutter(self, is_open: bool) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        """Shutter closed, opto laser dark, galvo parked, resonance off."""
        raise NotImplementedError

    def close(self) -> None:
        if self.connected:
            self.stop()
        super().close()


class Digitizer(Device):
    line_offset = 0  # samples, on top of digitizer.start_delay
    pulses = None  # of the opto laser in this run: only the simulated one looks at them

    def set_line_offset(self, samples: int) -> None:
        """Brings the two scan directions in line. Also while it runs."""
        self.line_offset = int(samples)

    def start(self, plan) -> None:
        raise NotImplementedError

    def read(self, timeout_s: float):
        """(number of the frame since start, int16 array [channel, line, pixel]) or None. Lines of the way back are
        already turned round. A number that is left out is a lost frame."""
        raise NotImplementedError

    def waiting(self) -> int:
        """Frames that are ready and not read."""
        return 0

    def stop(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        if self.connected:
            self.stop()
        super().close()


def turn_lines(lines: np.ndarray, first_line: int = 0) -> np.ndarray:
    """Every second line was scanned from right to left."""
    out = lines.copy()
    k = 1 - first_line % 2
    out[..., k::2, :] = lines[..., k::2, ::-1]
    return out


class Detector(Device):
    """The PMTs. Gain in % of the highest control voltage, as the lab's present program gives it."""

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d = cfg["detectors"]
        self.max_percent = float(cfg["detector"]["max_percent"])
        self.gain = [0.0] * len(self.d)
        self.on = [False] * len(self.d)

    def check_gain(self, percent: float) -> None:
        if not 0 <= percent <= self.max_percent:
            raise ValueError(f"PMT gain {percent:g} % is outside 0 to {self.max_percent:g} % (detector.max_percent).")

    def set_gain(self, k: int, percent: float) -> None:
        self.check_gain(percent)
        self._write_gain(k, float(percent))
        self.gain[k] = float(percent)

    def set_on(self, k: int, on: bool) -> None:
        self._write_on(k, bool(on))
        self.on[k] = bool(on)

    def all_off(self) -> None:
        do_all(*(lambda k=k: self.set_on(k, False) for k in range(len(self.d))),
               *(lambda k=k: self.set_gain(k, 0.0) for k in range(len(self.d))))

    def _write_gain(self, k, percent):
        raise NotImplementedError

    def _write_on(self, k, on):
        raise NotImplementedError

    def status(self) -> dict:
        return {"gain": list(self.gain), "on": list(self.on)}

    def close(self) -> None:
        try:
            if self.connected:
                self.all_off()
        finally:
            super().close()


class ImagingLaser(Device):
    """The tuneable laser: wavelength and its own shutter. It is not switched off when the program closes, because it
    needs long to warm up; its shutter is closed."""

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d = cfg["imaging_laser"]

    def check_wavelength(self, nm: float) -> None:
        if not float(self.d["min_nm"]) <= nm <= float(self.d["max_nm"]):
            raise ValueError(f"{nm:g} nm is outside {self.d['min_nm']:g} to {self.d['max_nm']:g} nm.")

    def set_wavelength(self, nm: float) -> None:
        self.check_wavelength(nm)
        self._write_wavelength(float(nm))

    def _write_wavelength(self, nm):
        raise NotImplementedError

    def set_shutter(self, is_open: bool) -> None:
        raise NotImplementedError

    def status(self) -> dict:
        """wavelength_nm, shutter, ready (warm, locked), output_w (None: not known), text."""
        raise NotImplementedError

    def close(self) -> None:
        try:
            if self.connected:
                self.set_shutter(False)
        finally:
            super().close()


class Power(Device):
    """Laser power at the sample, in % of what the modulator lets through at most.

    Both kinds in the lab follow a squared sine: a half-wave plate on a rotation stage in front of a polariser over its
    angle, a Pockels cell over its voltage."""

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d = cfg["power"]
        self.percent = 0.0

    def check(self, percent: float) -> None:
        if not 0 <= percent <= float(self.d["max_percent"]):
            raise ValueError(f"Laser power {percent:g} % is outside 0 to {float(self.d['max_percent']):g} % "
                             "(power.max_percent).")

    def set_percent(self, percent: float) -> None:
        self.check(percent)
        self._write(float(percent) / 100)
        self.percent = float(percent)

    @staticmethod
    def phase(fraction: float) -> float:
        """0 to 1: how far from the least to the most light (45 degrees of the plate, or the voltage of the cell)."""
        return 2 / math.pi * math.asin(math.sqrt(fraction))

    def _write(self, fraction):
        raise NotImplementedError

    def arrived(self) -> bool:
        return True

    def status(self) -> dict:
        return {"percent": self.percent, "arrived": self.arrived()}

    def close(self) -> None:
        try:
            if self.connected:
                self.set_percent(0.0)
        finally:
            super().close()


class Stage(Device):
    """Positions in µm (rotation: degrees) as the controller counts them. z is depth: larger is deeper."""

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d = cfg["stage"]
        self.axes = tuple(a for a in AXES if a in self.d["axes"])

    def check(self, target: dict) -> None:
        for a, v in target.items():
            lo, hi = self.d["axes"][a].get("min"), self.d["axes"][a].get("max")
            if not math.isfinite(v) or (lo is not None and v < lo) or (hi is not None and v > hi):
                raise ValueError(f"Stage {a.replace('_', ' ')}: {v:g} is outside the allowed travel "
                                 f"{'' if lo is None else format(lo, 'g')} to {'' if hi is None else format(hi, 'g')}.")

    def move_to(self, target: dict) -> None:
        """Starts the move and returns."""
        self.check(target)
        self._move(target)

    def _move(self, target):
        raise NotImplementedError

    def position(self) -> dict:
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        try:
            if self.connected:
                self.stop()
        finally:
            super().close()


def mw_at_full(power: dict, nm: float) -> float | None:
    """Measured power at the sample at 100 %, for this wavelength; between two measured ones a straight line. None
    outside what was measured."""
    table = sorted((float(k), float(v)) for k, v in (power.get("mw_at_full") or {}).items())
    if not table or not table[0][0] <= nm <= table[-1][0]:
        return None
    return float(np.interp(nm, *zip(*table)))


def check_power(power: dict, percent: float, nm: float) -> None:
    """The limit in mW at the sample, where it is known what 100 % is. At a wavelength that was not measured (or is not
    known, because the laser does not answer) the highest measured value counts."""
    full = mw_at_full(power, nm)
    if full is None and power.get("mw_at_full"):
        full = max(float(v) for v in power["mw_at_full"].values())
    if full is not None and percent / 100 * full > float(power["max_power_mw"]) + 1e-9:
        raise ValueError(f"Laser power {percent:g} % is {percent / 100 * full:.1f} mW at {nm:g} nm, more than the "
                         f"allowed {float(power['max_power_mw']):g} mW (power.max_power_mw).")
