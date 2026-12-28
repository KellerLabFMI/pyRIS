"""What every spinning disk unit has in common. The drivers are in drivers/disk/.

A value outside the limits is refused, never clipped. A unit can have wheels and sliders (`parts`: name -> number of positions, counted from 1 as at the
unit itself). What a unit cannot do is not there: `can` names what it can.
"""

from __future__ import annotations

import time
from contextlib import contextmanager

from ..follows import Blocked
from ..twophoton.devices import Device, do_all

PART_NAMES = {"emission": "Emission filter", "emission_2": "Emission filter 2", "excitation": "Excitation filter", "dichroic": "Dichroic", "disk": "Disk",
              "port": "Camera port", "aperture": "Aperture", "frap": "FRAP", "magnifier": "Magnifier", "camera_mirror": "Camera slider",
              "iris": "Iris", "filter_t": "Filter T", "neutral": "Neutral filter (1: 10 %)"}
SWITCHED = {"spinning": ("The disk began to turn", "The disk stopped"), "shutter": ("The shutter opened", "The shutter closed"),
            "in_beam": ("The disk went into the light path", "The disk went out of the light path")}


class Disk(Device):
    PART_S, SPIN_S, SHUTTER_S = 20.0, 60.0, 5.0  # it is there by then, after the unit has taken the order
    can: tuple = ()  # speed, spin, shutter, in_beam

    def __init__(self, cfg: dict, world=None):
        super().__init__(cfg, world)
        self.d = dict(cfg["disk"])  # a copy: what the unit tells is not a setting of the user
        self.parts: dict[str, int] = {}

    @property
    def lowest(self) -> float:
        return float(self.d["min_rpm"] or 0)

    @property
    def highest(self) -> float | None:
        """None: the maker does not say it, and nobody has entered it."""
        return float(self.d["max_rpm"]) if self.d["max_rpm"] else None

    def _need(self, what: str) -> None:
        if what not in self.can:
            raise RuntimeError(f"{self.title} cannot do this from pyRIS: use its own controls.")

    @contextmanager
    def _told(self, name: str, value, wait_s: float, words: str):
        """Around an order: it is followed until the unit says that it is done."""
        try:
            yield
        except (RuntimeError, OSError) as error:
            self.watch.forget(name)
            raise Blocked(f"{words}, but did not do it: {error}.") from error
        self.watch.order(name, value, wait_s, f"{words}, but the unit does not say that it is there. It may be blocked.")

    def follow_up(self, status):
        for name, (on, off) in SWITCHED.items():
            self.watch.look(name, status.get(name), lambda was, now, on=on, off=off: on if now else off)
        for name in self.parts:
            self.watch.look(name, (status.get("parts") or {}).get(name), lambda was, now, name=name: f"{PART_NAMES.get(name, name)} went from position {was} to {now}")
        return [*self.watch.late(), *self.watch.moved()]

    def set_speed(self, rpm: float) -> None:
        self._need("speed")
        if self.highest is None:
            raise ValueError("The highest speed of the disk is not entered (disk.max_rpm).")
        if not self.lowest <= rpm <= self.highest:
            raise ValueError(f"{rpm:g} rpm is outside {self.lowest:g} to {self.highest:g} rpm.")
        self._speed(float(rpm))
        self.watch.forget("spinning")  # a unit may stop for a moment on the way to another speed

    def spin(self, on: bool) -> None:
        self._need("spin")
        with self._told("spinning", bool(on), self.SPIN_S, f"The disk was told to {'turn' if on else 'stop'}"):
            self._spin(bool(on))

    def set_shutter(self, is_open: bool) -> None:
        self._need("shutter")
        with self._told("shutter", bool(is_open), self.SHUTTER_S, f"The shutter was told to {'open' if is_open else 'close'}"):
            self._shutter(bool(is_open))

    def set_in_beam(self, on: bool) -> None:
        """False: the disk is out of the light path, for an image of the whole field."""
        self._need("in_beam")
        with self._told("in_beam", bool(on), self.PART_S, f"The disk was told to go {'into' if on else 'out of'} the light path"):
            self._in_beam(bool(on))

    def set_part(self, name: str, position: int) -> None:
        if name not in self.parts:
            raise ValueError(f"{self.title} has no {PART_NAMES.get(name, name).lower()}.")
        if int(position) != position or not 1 <= position <= self.parts[name]:
            raise ValueError(f"{PART_NAMES[name]}: there is no position {position}, only 1 to {self.parts[name]}.")
        with self._told(name, int(position), self.PART_S, f"{PART_NAMES[name]} was sent to position {position}"):
            self._part(name, int(position))

    def _speed(self, rpm):
        raise NotImplementedError

    def _spin(self, on):
        raise NotImplementedError

    def _shutter(self, is_open):
        raise NotImplementedError

    def _in_beam(self, on):
        raise NotImplementedError

    def _part(self, name, position):
        raise NotImplementedError

    def status(self) -> dict:
        """rpm: now, None if the unit does not tell it; wanted: the speed that was set; spinning, shutter, in_beam: None if not known; parts: name -> position."""
        raise NotImplementedError

    def close(self) -> None:
        """The shutter first: light must not stay on one place of a disk that stands."""
        try:
            if self.connected:
                do_all(*([lambda: self.set_shutter(False)] if "shutter" in self.can else []), *([lambda: self.spin(False)] if "spin" in self.can else []))
        finally:
            super().close()


class SerialDisk(Disk):
    """A unit that answers every command on a serial port. No command is sent twice: a wheel that did move must not be told to move again unseen."""

    port, END, TIMEOUT_S = None, b"\r", 8.0

    def open_port(self) -> None:
        import serial
        self.need(self.d, "disk", "com_port")
        self.port = serial.Serial(self.d["com_port"], int(self.d["baud"]), timeout=0.05, write_timeout=1)

    def close_port(self) -> None:
        port, self.port = self.port, None
        if port is not None:
            port.close()

    def ask(self, command: str, seconds: float | None = None) -> str:
        """Its next line. RuntimeError if there is none in time."""
        self.port.reset_input_buffer()
        self.port.write(command.encode("ascii") + self.END)
        got, end = b"", time.monotonic() + (seconds or self.TIMEOUT_S)
        while time.monotonic() < end:
            got += self.port.read_until(self.END)
            if got.endswith(self.END):
                return got[:-len(self.END)].decode("latin-1").strip()
        raise RuntimeError(f"no answer to {command}" if not got else f"the answer to {command} was cut off: {got!r}")

    def close(self) -> None:
        try:
            super().close()
        finally:
            self.close_port()
