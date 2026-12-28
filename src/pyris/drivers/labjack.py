"""A LabJack T4, T7 or T8, one connection for its pulses (valves/labjack.py) and its analog inputs (analog_in/labjack.py): the library of LabJack gives the same handle to everybody in a
program, so the first one that closed it would close it for all.

Needs the extra analog-in-labjack (labjack-ljm, MIT licence) and the library LJM of LabJack, installed on the computer.
"""

from __future__ import annotations

import threading

PULSE_PINS = {4: (6, 7), 7: (0, 2, 3, 4, 5), 8: (2, 3, 4, 5, 6, 7, 8, 11, 12)}  # DIO that can give "Pulse Out": T-series datasheet, 13.2.4
CORE_HZ = {4: 80e6, 7: 80e6, 8: 100e6}
DIVISOR = {4: 8, 7: 8, 8: 16}  # as in the examples of LabJack: 0.1 or 0.16 µs

_open: dict[str, LabJack] = {}
_lock = threading.Lock()


def _library():
    try:
        from labjack import ljm
    except ImportError as error:
        raise RuntimeError("the package for LabJack is missing (uv sync --extra analog-in-labjack)") from error
    except Exception as error:
        raise RuntimeError(f"the library LJM of LabJack is not installed on this computer: {error}") from error
    return ljm


class LabJack:
    def __init__(self, which: str):
        self.ljm, self.users, self.which = _library(), 0, which
        self.handle = self.ljm.openS("ANY", "ANY", which)
        info = self.ljm.getHandleInfo(self.handle)
        self.model, self.serial = int(info[0]), int(info[2])
        self.name = f"LabJack T{self.model} ({self.serial})"
        if self.model not in PULSE_PINS:
            self.ljm.close(self.handle)
            raise RuntimeError(f"pyRIS knows the LabJack T4, T7 and T8, not the device that answers (type {self.model}).")

    def write(self, *pairs) -> None:
        """(name of a register, value) ...: in one packet, in this order."""
        self.ljm.eWriteNames(self.handle, len(pairs), [n for n, _ in pairs], [float(v) for _, v in pairs])

    def read(self, name: str) -> float:
        return self.ljm.eReadName(self.handle, name)


def take(cfg: dict) -> LabJack:
    which = str(cfg["labjack"]["device"]).strip() or "ANY"
    with _lock:
        if which not in _open:
            _open[which] = LabJack(which)
        _open[which].users += 1
        return _open[which]


def leave(device: LabJack) -> None:
    with _lock:
        device.users -= 1
        if device.users <= 0 and _open.get(device.which) is device:
            del _open[device.which]
            device.ljm.close(device.handle)
