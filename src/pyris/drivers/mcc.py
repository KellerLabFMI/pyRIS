"""A board of Measurement Computing (Digilent), such as the USB-1808X, one connection for its pulses (valves/mcc.py) and its analog inputs (analog_in/mcc.py).

Two libraries of the maker, both under the MIT licence, in the extra analog-in-mcc: mcculw on Windows (needs InstaCal with the Universal Library on the computer) and uldaq elsewhere (needs
libuldaq). What pyRIS uses of them is here in the same words.
"""

from __future__ import annotations

import sys
import threading

KNOWN = {"USB-1808X": (200e3, 1.6e6, True), "USB-1808": (50e3, 400e3, True)}  # one input, all together, at the same moment: from the source of uldaq

_open: dict = {}
_lock = threading.Lock()


class _Common:
    users, which = 0, ""
    name = serial = ""

    def pulse(self, timer: int, seconds: float) -> None:
        """High for so long, once, then low. Its period is twice as long, the second half low."""
        got_hz, got_duty = self._pulse(timer, 1 / (2 * seconds))
        if abs(got_duty / got_hz - seconds) > max(1e-6, 1e-3 * seconds):
            self.pulse_off(timer)
            raise RuntimeError(f"The {self.name} would give {1000 * got_duty / got_hz:g} ms in place of {1000 * seconds:g} ms. The pulse was stopped.")


class Windows(_Common):
    """mcculw"""

    def __init__(self, which: str):
        try:
            from mcculw import enums, ul
        except ImportError as error:
            raise RuntimeError("the package for boards of Measurement Computing is missing (uv sync --extra analog-in-mcc)") from error
        except Exception as error:
            raise RuntimeError(f"the Universal Library of Measurement Computing (InstaCal) is not installed on this computer: {error}") from error
        self.ul, self.e = ul, enums
        ul.ignore_instacal()
        found = _the_one(ul.get_daq_device_inventory(enums.InterfaceType.ANY), which, lambda d: (d.product_name, d.unique_id))
        self.board = next(n for n in range(100) if n not in {d.board for d in _open.values()})
        ul.create_daq_device(self.board, found)
        self.name, self.serial = str(found.product_name), str(found.unique_id)

    def _pulse(self, timer, hz):
        r = self.ul.pulse_out_start(self.board, timer, hz, 0.5, 1, 0, self.e.TimerIdleState.LOW, self.e.PulseOutOptions.NONE)
        return r.actual_frequency, r.actual_duty_cycle

    def pulse_off(self, timer: int) -> None:
        self.ul.pulse_out_stop(self.board, timer)

    def inputs(self, differential: bool) -> int:
        self.ul.a_input_mode(self.board, self.e.AnalogInputMode.DIFFERENTIAL if differential else self.e.AnalogInputMode.SINGLE_ENDED)
        from mcculw.device_info import DaqDeviceInfo
        return int(DaqDeviceInfo(self.board).get_ai_info().num_chans)

    def scan(self, low: int, high: int, differential: bool, volts: float, size: int, hz: float) -> float:
        """Into a ring of so many values, until scan_off(). Returns the real rate."""
        from ctypes import POINTER, c_double, cast
        self._memory = self.ul.scaled_win_buf_alloc(size)
        if not self._memory:
            raise MemoryError("there is no memory for the samples")
        self.ring = cast(self._memory, POINTER(c_double))
        o = self.e.ScanOptions
        return float(self.ul.a_in_scan(self.board, low, high, size, int(hz), self.e.ULRange[f"BIP{volts:g}VOLTS"], self._memory, o.BACKGROUND | o.CONTINUOUS | o.SCALEDATA))

    def progress(self) -> tuple[bool, int, int]:
        """(does it still run, all values so far, index of the last complete scan in the ring or -1). Raises if the board had to leave some out."""
        s = self.ul.get_status(self.board, self.e.FunctionType.AIFUNCTION)
        return s.status == self.e.Status.RUNNING, int(s.cur_count), int(s.cur_index)

    def scan_off(self) -> None:
        self.ul.stop_background(self.board, self.e.FunctionType.AIFUNCTION)
        memory, self._memory, self.ring = self._memory, None, None
        if memory:
            self.ul.win_buf_free(memory)

    def close(self) -> None:
        self.ul.release_daq_device(self.board)


class Elsewhere(_Common):
    """uldaq"""

    def __init__(self, which: str):
        try:
            import uldaq
        except ImportError as error:
            raise RuntimeError("the package for boards of Measurement Computing is missing (uv sync --extra analog-in-mcc)") from error
        except Exception as error:
            raise RuntimeError(f"the library libuldaq of Measurement Computing is not installed on this computer: {error}") from error
        self.u = uldaq
        found = _the_one(uldaq.get_daq_device_inventory(uldaq.InterfaceType.ANY), which, lambda d: (d.product_name, d.unique_id))
        self.device = uldaq.DaqDevice(found)
        self.device.connect()
        self.board = -1
        self.name, self.serial = str(found.product_name), str(found.unique_id)

    def _pulse(self, timer, hz):
        got = self.device.get_tmr_device().pulse_out_start(timer, hz, 0.5, 1, 0.0, self.u.TmrIdleState.LOW, self.u.PulseOutOption.DEFAULT)
        return got[0], got[1]

    def pulse_off(self, timer: int) -> None:
        self.device.get_tmr_device().pulse_out_stop(timer)

    def _mode(self, differential):
        return self.u.AiInputMode.DIFFERENTIAL if differential else self.u.AiInputMode.SINGLE_ENDED

    def inputs(self, differential: bool) -> int:
        return int(self.device.get_ai_device().get_info().get_num_chans_by_mode(self._mode(differential)))

    def scan(self, low, high, differential, volts, size, hz) -> float:
        u, n = self.u, high - low + 1
        self.ring = u.create_float_buffer(n, size // n)
        return float(self.device.get_ai_device().a_in_scan(low, high, self._mode(differential), u.Range[f"BIP{volts:g}VOLTS"], size // n, hz,
                                                          u.ScanOption.CONTINUOUS, u.AInScanFlag.DEFAULT, self.ring))

    def progress(self):
        status, t = self.device.get_ai_device().get_scan_status()
        return status == self.u.ScanStatus.RUNNING, int(t.current_total_count), int(t.current_index)

    def scan_off(self) -> None:
        self.device.get_ai_device().scan_stop()
        self.ring = None

    def close(self) -> None:
        self.device.disconnect()
        self.device.release()


def _the_one(found: list, which: str, words):
    there = {words(d): d for d in found}
    fits = [d for (_, serial), d in there.items() if not which or serial.strip().lower() == which.lower()]
    said = ", ".join(f"{name} ({serial})" for name, serial in there) or "none"
    if not fits:
        raise RuntimeError(f"No board of Measurement Computing{f' with the serial number {which}' if which else ''} was found. Connected: {said}.")
    if len(fits) > 1:
        raise RuntimeError(f"There are several boards of Measurement Computing: {said}. Enter the serial number of the one to use.")
    return fits[0]


def _make(which: str):
    return (Windows if sys.platform == "win32" else Elsewhere)(which)


def take(cfg: dict):
    which = str(cfg["mcc"]["device"]).strip()
    with _lock:
        if which not in _open:
            made = _make(which)
            made.which = which
            _open[which] = made
        _open[which].users += 1
        return _open[which]


def leave(device) -> None:
    with _lock:
        device.users -= 1
        if device.users <= 0 and _open.get(device.which) is device:
            del _open[device.which]
            device.close()
