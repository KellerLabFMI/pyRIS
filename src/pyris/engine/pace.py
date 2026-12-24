"""How quickly the program runs, as lines of the kind TIME in the log file (journal.py): the steps of its start, and how well a window
keeps up while images come. How long a command took is in its DONE line.

Only the window is measured. Frames are saved by other processes, which it cannot hold up; the write queue says whether those keep up.
"""

from __future__ import annotations

import sys
import time

from . import journal

EVERY_S, IDLE_S = 60.0, 600.0  # a line for this long, or until the window does something else
STILL_S = 0.5  # a longer pause gets a line at once


class Steps:
    """Of the start of the program. Each call: the step that has just ended. They are written as soon as there is a log file."""

    def __init__(self, title: str = "Start"):
        self.title, self.began = title, time.perf_counter()
        self.last, self.not_own, self._waiting = self.began, {}, []

    def __call__(self, name: str, own: bool = True) -> None:
        """own=False: time in which the program had nothing to do, such as waiting for the user."""
        now = time.perf_counter()
        took, self.last = now - self.last, now
        if not own:
            self.not_own[name] = self.not_own.get(name, 0.0) + took
        self._waiting.append(f"{self.title}: {name}, {seconds(took)}")
        self._write()

    def end(self) -> None:
        own = self.last - self.began - sum(self.not_own.values())
        self._waiting.append(f"{self.title}: {seconds(own)} in all" + "".join(
            f", and {seconds(s)} for: {name}" for name, s in self.not_own.items()))
        self._write()

    def _write(self) -> None:
        if journal.running():
            for text in self._waiting:
                journal.write("TIME", text)
            self._waiting.clear()


class Pace:
    """Of the timer of a window. Call tick(update) instead of update().

    look() gives (what the window does, frames that wait to be written, more for the line)."""

    def __init__(self, name: str, look):
        self.name, self._look = name, look
        self._doing = self._last = None
        self._more = ""
        self._clear()

    def _clear(self) -> None:
        self._took, self._pause, self._queue, self._since = [], 0.0, 0, time.perf_counter()

    def tick(self, update) -> None:
        if not journal.running():
            update()
            return
        began = time.perf_counter()
        if self._last is not None:
            pause = began - self._last  # from the beginning of one update to that of the next
            self._pause = max(self._pause, pause)
            if pause > STILL_S:
                journal.write("TIME", f"{self.name}: stood still for {seconds(pause)}", (self.name, "still"))
        self._last = began
        try:
            update()
        finally:
            now = time.perf_counter()
            doing, waiting, more = self._look()
            if self._doing is not None and doing != self._doing and self._took:
                self._line(began)
            self._doing, self._more = doing, more
            self._took.append(now - began)
            self._queue = max(self._queue, waiting)
            if now - self._since >= (IDLE_S if doing == "idle" else EVERY_S):
                self._line(now)

    def _line(self, now: float) -> None:
        took, n = sorted(self._took), len(self._took)
        mb = memory_mb()
        text = (f"{self.name}: {self._doing} for {now - self._since:.0f} s, {n} updates of {took[n // 2] * 1000:.0f} ms "
                f"(95 % under {took[int(0.95 * (n - 1))] * 1000:.0f} ms, longest {seconds(took[-1])}), "
                f"longest from one to the next {seconds(self._pause)}")
        if self._doing != "idle":
            text += f", at most {self._queue} frames waited to be written" + (f", {self._more}" if self._more else "")
        journal.write("TIME", text + (f", memory {mb:.0f} MB" if mb else ""))
        self._clear()


def seconds(s: float) -> str:
    return f"{s * 1000:.0f} ms" if s < 1 else f"{s:.1f} s"


def memory_mb() -> float | None:
    """Of this process, without the camera and scan processes. None if the system does not say."""
    try:
        if sys.platform == "win32":
            return _windows_memory() / 1e6
        import resource
        with open("/proc/self/statm", encoding="ascii") as f:
            return int(f.read().split()[1]) * resource.getpagesize() / 1e6
    except (OSError, ImportError, AttributeError, ValueError):
        return None


def _windows_memory() -> int:
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [(name, ctypes.c_size_t) for name in (
            "largest", "now", "paged_largest", "paged", "nonpaged_largest", "nonpaged", "pagefile", "pagefile_largest")]
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    ask = kernel.K32GetProcessMemoryInfo
    ask.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    ask.restype = wintypes.BOOL
    c = Counters(cb=ctypes.sizeof(Counters))
    if not ask(kernel.GetCurrentProcess(), ctypes.byref(c), c.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return c.now
