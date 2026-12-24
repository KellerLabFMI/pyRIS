"""MultiClamp 700B (Molecular Devices), as its program MultiClamp Commander tells it.

The Commander sends the settings of the amplifier to any program that asks: messages of Windows between the two, "Telegraph Interface" in the
maker's documents. Nothing can be changed this way. Each packet has mode, signals, gains and scale factors of both outputs, filters, and what the
input for the command gives.

    BROADCAST  to all windows: which amplifiers are there?       ID         answer: number and channel of one amplifier
    OPEN       tell me the settings of this one from now on      WM_COPYDATA  a packet: once at first, then after each change
    CLOSE      no more                                           RECONNECT  the Commander was started (again)

The layout of the packet and the names of the signals are those of the maker's header, taken from ACQ4 (drivers/MultiClamp,
github.com/acq4/acq4; Copyright (c) 2013 Luke Campagnola, MIT licence: LICENSE-ACQ4.txt beside this file).

Not yet run with an amplifier. CHECK there:
  - the Commander and pyRIS see each other: both started by the same user, neither "as administrator"
  - the scale of the secondary output holds its gain, too, as assumed here: Vm and Im of a model cell with a secondary gain of 1 and of 5
  - it is known that some signals of the secondary output have a number beyond the list; they are called "Auxiliary" here
"""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import c_char, c_double, c_size_t, c_ssize_t, c_uint32, c_void_p

from ...engine.device import Wire
from ...engine.ephys.amplifier import AmplifierDevice, Output, Told

MESSAGES = {k: f"MultiClampTelegraph{k.capitalize()}Msg" for k in ("OPEN", "CLOSE", "REQUEST", "BROADCAST", "RECONNECT", "ID")}
AUX = ("Auxiliary 1", "Auxiliary 2", "Not Used", "Not Used", "Not Used")
SIGNALS = (  # by number: voltage clamp, primary and secondary output, then current clamp
    "Membrane Current", "Membrane Potential", "Pipette Potential", "100x AC Membrane Potential", "External Command Potential", *AUX,
    "Membrane Current", "Membrane Potential", "Pipette Potential", "100x AC Membrane Potential", "External Command Potential", *AUX,
    "Membrane Potential", "Membrane Current", "Command Current", "100x AC Membrane Potential", "External Command Current", *AUX,
    "Membrane Potential", "Membrane Current", "Pipette Potential", "100x AC Membrane Potential", "External Command Current", *AUX)
MODES = (("voltage", False), ("current", False), ("current", True))  # the last one is I = 0
UNITS = (("mV", 1e3), ("mV", 1.0), ("mV", 1e-3), ("pA", 1e12), ("pA", 1e9), ("pA", 1e6), ("pA", 1e3), ("pA", 1.0))  # what 1 V is given for
MODEL_700B = 1


class Packet(ctypes.Structure):
    _pack_ = 4
    _fields_ = [("version", c_uint32), ("size", c_uint32), ("com_port", c_uint32), ("axobus", c_uint32), ("channel", c_uint32), ("mode", c_uint32),
                ("primary_signal", c_uint32), ("primary_gain", c_double), ("primary_scale", c_double), ("primary_units", c_uint32),
                ("primary_filter_hz", c_double), ("membrane_f", c_double), ("command", c_double),
                ("secondary_signal", c_uint32), ("secondary_scale", c_double), ("secondary_units", c_uint32), ("model", c_uint32),
                ("secondary_gain", c_double), ("secondary_filter_hz", c_double),
                ("app_version", c_char * 16), ("firmware_version", c_char * 16), ("dsp_version", c_char * 16), ("serial", c_char * 16),
                ("series_ohm", c_double), ("rest", c_char * 76)]


def address(serial: int, channel: int) -> int:
    """How a message names one channel of a 700B."""
    return serial & 0x0FFFFFFF | channel << 28


def read(packet: Packet) -> Told:
    """RuntimeError if there is something in it that is not known."""
    if packet.model != MODEL_700B:
        raise RuntimeError("only the MultiClamp 700B is known here, this is another model")
    if packet.mode >= len(MODES):
        raise RuntimeError(f"the Commander tells an unknown mode ({packet.mode})")
    mode, zero = MODES[packet.mode]

    def output(which: str) -> Output:
        signal, units, scale, gain, hz = (getattr(packet, f"{which}_{k}") for k in ("signal", "units", "scale", "gain", "filter_hz"))
        name = SIGNALS[signal] if signal < len(SIGNALS) else "Auxiliary"
        if units >= len(UNITS) or not scale > 0 or not gain > 0:  # an auxiliary signal has no scale
            return Output(name, "", 1.0, 1.0, hz)
        unit, factor = UNITS[units]
        return Output(name, unit, factor / scale, gain, hz)
    per_v = float(packet.command) * (1e3 if mode == "voltage" else 1e12)  # it says V/V or A/V
    return Told(mode, zero, output("primary"), output("secondary"), 0.0 if zero else float(f"{per_v:.9g}"))


class MultiClamp(AmplifierDevice):
    driver, title = "multiclamp", "MultiClamp 700B"
    wiring = (Wire("amplifier.primary", "Input that gets its primary output", "ai"),
              Wire("amplifier.secondary", "Input that gets its secondary output", "ai", needed=False))
    ANSWER_S = 3.0
    ASK_S = 2.0  # is the Commander still there?
    LOST_S = 7.0

    def __init__(self, cfg, **_):
        super().__init__(cfg)
        self.window = None
        self._seen: dict = {}  # address: when it answered last
        self._opened = self._told = None
        self._asked = 0.0

    def open(self):
        if sys.platform != "win32":
            raise RuntimeError("MultiClamp Commander only runs on Windows")
        self.window = Window(MESSAGES.values(), self._message, self._data)
        end = time.monotonic() + self.ANSWER_S
        while self._told is None:
            self._look()
            if time.monotonic() > end:
                raise RuntimeError(self._why())
            time.sleep(0.02)
        serial = self._opened & 0x0FFFFFFF
        return f"{self.title} {serial}, channel {self.a['channel']}"

    def told(self):
        self._look()
        if self._told is None:
            raise RuntimeError(self._why())
        if isinstance(self._told, Exception):
            raise self._told
        return self._told

    def _why(self) -> str:
        serials = sorted({a & 0x0FFFFFFF for a in self._seen})
        if not serials:
            return "MultiClamp Commander does not answer. Is it running, and started by the same user?"
        if not str(self.a["serial"]).strip() and len(serials) > 1:
            return f"there are several amplifiers: {', '.join(map(str, serials))}. Enter the serial number of one in the settings"
        if self._opened is None:
            return f"the wanted channel is not there, only {', '.join(f'{a & 0x0FFFFFFF} channel {a >> 28}' for a in sorted(self._seen))}"
        return "MultiClamp Commander is there, but does not tell its settings"

    # ------------------------------------------------------------------ messages
    def _look(self) -> None:
        """Take in what has come, and ask from time to time whether the Commander is still there."""
        now = time.monotonic()
        if now - self._asked >= self.ASK_S:
            self._asked = now
            self.window.post(MESSAGES["BROADCAST"], 0)
        self.window.pump()
        self._seen = {a: t for a, t in self._seen.items() if now - t < self.LOST_S}
        if self._opened is not None and self._opened not in self._seen:
            self._opened = self._told = None
        if self._opened is None and (wanted := self._wanted()) is not None:
            self._opened = wanted
            self.window.post(MESSAGES["OPEN"], wanted)

    def _wanted(self) -> int | None:
        """The one that the settings mean, if it has answered."""
        own = [a for a in self._seen if a >> 28 == int(self.a["channel"])]
        if serial := str(self.a["serial"]).strip():
            own = [a for a in own if a & 0x0FFFFFFF == int(serial) & 0x0FFFFFFF]
        return own[0] if len(own) == 1 else None

    def _message(self, name: str, value: int) -> None:
        if name == MESSAGES["ID"]:
            self._seen[value] = time.monotonic()
        elif name == MESSAGES["RECONNECT"]:
            self._seen[value] = time.monotonic()
            if value == self._opened:
                self.window.post(MESSAGES["OPEN"], value)

    def _data(self, name: str, data: bytes) -> None:
        if name != MESSAGES["REQUEST"]:
            return
        packet = Packet.from_buffer_copy(data[:ctypes.sizeof(Packet)].ljust(ctypes.sizeof(Packet), b"\0"))
        digits = packet.serial.decode("ascii", "ignore").strip()
        if self._opened is None or packet.channel != self._opened >> 28 or digits.isdigit() and int(digits) & 0x0FFFFFFF != self._opened & 0x0FFFFFFF:
            return  # of another channel
        self._seen[self._opened] = time.monotonic()
        try:
            self._told = read(packet)
        except RuntimeError as error:
            self._told = error

    def close(self):
        window, self.window = self.window, None
        if window is not None:
            if self._opened is not None:
                window.post(MESSAGES["CLOSE"], self._opened)
            window.close()
        self._opened = self._told = None


# ---------------------------------------------------------------------- Windows
WM_COPYDATA, HWND_BROADCAST, PM_REMOVE = 0x004A, 0xFFFF, 1


class CopyData(ctypes.Structure):
    _fields_ = [("kind", c_size_t), ("size", c_uint32), ("data", c_void_p)]


class Window:
    """A window that is never shown, to get messages. It has to be a real one: windows that are only for messages do not get what is sent to all.
    Everything in one thread. message(name, value) for a posted message, data(name, bytes) for a packet."""

    CLASS = "pyRIS amplifier"

    def __init__(self, names, message, data):
        from ctypes import wintypes as w
        self._message, self._data = message, data
        u = self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        procedure = ctypes.WINFUNCTYPE(c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

        class Class(ctypes.Structure):
            _fields_ = [("style", w.UINT), ("procedure", procedure), ("more", ctypes.c_int), ("extra", ctypes.c_int), ("instance", w.HINSTANCE),
                        ("icon", w.HICON), ("cursor", w.HANDLE), ("brush", w.HBRUSH), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]
        for name, result, arguments in (
                ("RegisterWindowMessageW", w.UINT, [w.LPCWSTR]), ("RegisterClassW", w.ATOM, [c_void_p]),
                ("UnregisterClassW", w.BOOL, [w.LPCWSTR, w.HINSTANCE]), ("DestroyWindow", w.BOOL, [w.HWND]),
                ("DefWindowProcW", c_ssize_t, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]), ("PostMessageW", w.BOOL, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]),
                ("PeekMessageW", w.BOOL, [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT]), ("DispatchMessageW", c_ssize_t, [ctypes.POINTER(w.MSG)]),
                ("CreateWindowExW", w.HWND, [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID])):
            f = getattr(u, name)
            f.restype, f.argtypes = result, arguments
        self._MSG = w.MSG
        self.ids = {n: u.RegisterWindowMessageW(n) for n in names}
        self._names = {i: n for n, i in self.ids.items()}
        self._procedure = procedure(self._called)  # Windows only has its address: it must not be thrown away
        self._class = f"{self.CLASS} {id(self)}"
        if not u.RegisterClassW(ctypes.byref(Class(procedure=self._procedure, name=self._class))):
            raise ctypes.WinError(ctypes.get_last_error())
        self.handle = u.CreateWindowExW(0, self._class, self.CLASS, 0, 0, 0, 0, 0, None, None, None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())

    def _called(self, handle, number, first, second):
        try:
            if number == WM_COPYDATA:
                c = CopyData.from_address(second)
                if (name := self._names.get(c.kind)) is not None:
                    self._data(name, ctypes.string_at(c.data, c.size))
                    return 1
            elif (name := self._names.get(number)) is not None:
                self._message(name, second & 0xFFFFFFFF)
                return 0
        except Exception:  # nothing may go up into Windows
            return 0
        return self._user32.DefWindowProcW(handle, number, first, second)

    def post(self, name: str, value: int, to: int = HWND_BROADCAST) -> None:
        self._user32.PostMessageW(to, self.ids[name], self.handle, value)

    def pump(self) -> None:
        message = self._MSG()
        while self._user32.PeekMessageW(ctypes.byref(message), self.handle, 0, 0, PM_REMOVE):
            self._user32.DispatchMessageW(ctypes.byref(message))

    def close(self) -> None:
        self._user32.DestroyWindow(self.handle)
        self._user32.UnregisterClassW(self._class, None)
