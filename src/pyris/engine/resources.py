"""How busy the computer is, and how much of that is this program: CPU, RAM and the drives of the recordings.

A thread of its own reads the values every 2 s, and only while somebody asks for them. That takes 20 ms on a PC with 600 processes,
nearly all of it in Windows: neither a window nor a recording waits for it. The program is this process with all processes that it started.
"""

from __future__ import annotations

import os
import re
import shutil
import struct
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

EVERY_S = 2.0
FULL_SPEED = ("8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c", "e9a42b02-d5df-448d-aa00-03f14749eb61")  # power plans High performance and Ultimate performance
UNASKED_S = 15.0  # the thread ends when nobody wants the values any more


@dataclass
class Process:
    parent: int
    began: float
    cpu_s: float
    private: int  # bytes in RAM that no other process has
    shared: int  # bytes in RAM that others may have too: program files, images handed from process to process


@dataclass
class Sample:
    """What the system says at one moment."""
    at: float
    busy_s: float  # of all cores together, since the start of the computer
    cores: int
    ram: tuple[int, int]  # used, all
    processes: dict[int, Process]
    drives: dict[str, tuple[float, float, int, int]] = field(default_factory=dict)  # clock s, idle s, bytes read, bytes written
    free: dict[str, tuple[int, int]] = field(default_factory=dict)  # folder: free and all bytes of its drive


@dataclass
class Use:
    """For the top bar. Shares are 0 to 1 of the whole computer, sizes in bytes."""
    cpu: float
    cpu_own: float
    cores: int
    ram: tuple[int, int]  # used, all
    ram_own: int
    processes: int  # of this program
    drives: dict[str, tuple[float, float, float]]  # share of the time that it was busy, bytes/s read, bytes/s written
    free: dict[str, tuple[int, int]]  # folder: free and all bytes of its drive, only of those that can be reached


def own_processes(processes: dict[int, Process], root: int) -> dict[int, Process]:
    """root and all that it started, directly or not. A number may be used again after its process ended: a child is never older."""
    children: dict[int, list[int]] = {}
    for pid, p in processes.items():
        children.setdefault(p.parent, []).append(pid)
    out, todo = {}, [root] if root in processes else []
    while todo:
        pid = todo.pop()
        out[pid] = processes[pid]
        todo += [c for c in children.get(pid, ()) if c not in out and processes[c].began >= processes[pid].began]
    return out


def between(old: Sample, new: Sample, root: int) -> Use:
    span = max(new.at - old.at, 1e-6) * new.cores
    own = own_processes(new.processes, root)
    before = own_processes(old.processes, root)
    cpu_own = sum(p.cpu_s - (before[pid].cpu_s if pid in before else 0.0) for pid, p in own.items())
    cpu = min(1.0, max(0.0, (new.busy_s - old.busy_s) / span))
    drives = {}
    for name, (clock, idle, read, written) in new.drives.items():
        if name in old.drives and clock > old.drives[name][0]:
            clock0, idle0, read0, written0 = old.drives[name]
            s = clock - clock0
            drives[name] = (min(1.0, max(0.0, 1 - (idle - idle0) / s)), (read - read0) / s, (written - written0) / s)
    return Use(cpu, min(cpu, max(0.0, cpu_own / span)), new.cores, new.ram,
               # the images are in the memory of several processes at once, but only once in the RAM
               sum(p.private for p in own.values()) + max((p.shared for p in own.values()), default=0),
               len(own), drives, new.free)


def drive_of(folder) -> str | None:
    """"D:" for a folder on a drive of this computer. None for a network folder: its server does not say how busy it is."""
    drive = Path(folder).drive
    return drive.upper() if len(drive) == 2 and drive[1] == ":" else None


def full_speed() -> bool | None:
    """Does the power plan of Windows keep the processors at full speed? None: not known."""
    if sys.platform != "win32":
        return None
    import ctypes
    plan = ctypes.POINTER(ctypes.c_ubyte * 16)()
    try:
        if ctypes.windll.powrprof.PowerGetActiveScheme(None, ctypes.byref(plan)):
            return None
        name = str(uuid.UUID(bytes_le=bytes(plan.contents)))
        ctypes.windll.kernel32.LocalFree(plan)
    except (OSError, AttributeError, ValueError):
        return None
    return name in FULL_SPEED


class Watcher:
    """use(folders) gives the newest values at once, None before there are any. One for the whole program (WATCHER)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._asked = 0.0
        self._folders: dict[str, float] = {}  # folder: when somebody last asked for its drive
        self._use: Use | None = None

    def use(self, folders=()) -> Use | None:
        now = time.monotonic()
        with self._lock:
            self._asked = now
            for f in folders:
                self._folders[str(f)] = now
            if self._thread is None:
                self._use = None  # the last ones are old
                self._thread = threading.Thread(target=self._run, name="pyris-resources", daemon=True)
                self._thread.start()
            return self._use

    def _run(self) -> None:
        old = None
        while True:
            now = time.monotonic()
            with self._lock:
                self._folders = {f: at for f, at in self._folders.items() if now - at < UNASKED_S}
                if now - self._asked > UNASKED_S:
                    self._thread = None
                    return
                folders = list(self._folders)
            try:
                new = read({d for d in map(drive_of, folders) if d})
                new.free = {f: free for f in folders if (free := _free(f)) is not None}
                use = between(old, new, os.getpid()) if old else None
            except (OSError, AttributeError, ValueError, struct.error):
                new = use = None  # the top bar then shows that there are none
            with self._lock:
                self._use = use
            time.sleep(EVERY_S if old else 0.5)  # the first values soon
            old = new


WATCHER = Watcher()


def share_of_memory() -> float:
    """Bytes that one camera may take for one of its stores: 15 % of what is free now, so that four cameras with two stores each leave some of it.
    No limit if the system does not say (it is asked on Windows only)."""
    return 0.15 * free_memory() if sys.platform == "win32" else float("inf")


def free_memory() -> float:
    """Bytes of RAM that are free now. No limit if the system does not say."""
    if sys.platform == "win32":
        try:
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (n, ctypes.c_ulonglong) for n in ("total", "free", "p1", "p2", "v1", "v2", "x")]
            s = Status(length=ctypes.sizeof(Status))
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
                return float(s.free)
        except Exception:
            pass
    else:
        try:
            return 1024.0 * int(re.search(r"MemAvailable:\s*(\d+)", Path("/proc/meminfo").read_text())[1])
        except (OSError, TypeError):
            pass
    return float("inf")


def _free(folder: str) -> tuple[int, int] | None:
    there = Path(folder)
    while not there.exists() and there != there.parent:
        there = there.parent  # the folder is made when the recording starts
    try:
        use = shutil.disk_usage(there)
        return use.free, use.total
    except OSError:
        return None


def read(drives=()) -> Sample:
    return _read_windows(drives) if sys.platform == "win32" else _read_linux()


# ------------------------------------------------------------------ Windows (Server 2016 and later, 64 bit)
_buffer = None  # for the list of processes, kept for the next time


def _read_windows(drives) -> Sample:
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    class Performance(ctypes.Structure):  # PERFORMANCE_INFORMATION, in pages
        _fields_ = [("cb", wintypes.DWORD)] + [(n, ctypes.c_size_t) for n in (
            "committed", "limit", "peak", "ram", "available", "cache", "kernel", "paged", "nonpaged", "page")] + [
            (n, wintypes.DWORD) for n in ("handles", "processes", "threads")]
    p = Performance(cb=ctypes.sizeof(Performance))
    if not kernel.K32GetPerformanceInfo(ctypes.byref(p), p.cb):
        raise ctypes.WinError(ctypes.get_last_error())

    idle, system, user = (ctypes.c_uint64() for _ in range(3))  # each in 100 ns; system includes idle
    if not kernel.GetSystemTimes(ctypes.byref(idle), ctypes.byref(system), ctypes.byref(user)):
        raise ctypes.WinError(ctypes.get_last_error())
    at = time.perf_counter()
    return Sample(at, (system.value + user.value - idle.value) / 1e7, os.cpu_count() or 1,
                  ((p.ram - p.available) * p.page, p.ram * p.page), _windows_processes(),
                  {d: got for d in drives if (got := _windows_drive(d)) is not None})


def _windows_processes() -> dict[int, Process]:
    """All of them with one call, as the Task Manager does it. The layout is the same in every 64-bit Windows."""
    global _buffer
    import ctypes
    if _buffer is None:
        _buffer = ctypes.create_string_buffer(1 << 20)
    ask = ctypes.WinDLL("ntdll").NtQuerySystemInformation
    ask.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
    ask.restype = ctypes.c_ulong
    TOO_SMALL, needed = 0xC0000004, ctypes.c_ulong()
    while (status := ask(5, _buffer, len(_buffer), ctypes.byref(needed))) == TOO_SMALL:  # SystemProcessInformation
        _buffer = ctypes.create_string_buffer(max(2 * len(_buffer), needed.value + (1 << 16)))
    if status:
        raise OSError(f"NtQuerySystemInformation: {status:#x}")
    return parse_processes(memoryview(_buffer))


# at 0: way to the next one, 8: bytes in RAM of its own, 32: beginning, user and system time in 100 ns, 80: its number and that of its parent,
# 144: all bytes in RAM
_ENTRY = struct.Struct("<I4xq16xqqq24xQQ48xQ")


def parse_processes(data) -> dict[int, Process]:
    """The list of SYSTEM_PROCESS_INFORMATION, each followed by its threads."""
    out, at = {}, 0
    while True:
        following, private, began, user, system, pid, parent, in_ram = _ENTRY.unpack_from(data, at)
        if pid:  # 0 stands for the time in which there is nothing to do
            out[pid] = Process(parent, began / 1e7, (user + system) / 1e7, private, max(0, in_ram - private))
        if not following:
            return out
        at += following


def _windows_drive(drive: str) -> tuple[float, float, int, int] | None:
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                   wintypes.HANDLE]
    kernel.DeviceIoControl.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                       ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(rf"\\.\{drive}", 0, 3, None, 3, 0, None)  # no right to read or write, only to ask
    if handle in (None, ctypes.c_void_p(-1).value):
        return None
    try:
        out, got = ctypes.create_string_buffer(88), wintypes.DWORD()
        if not kernel.DeviceIoControl(handle, 0x70020, None, 0, out, 88, ctypes.byref(got), None):  # IOCTL_DISK_PERFORMANCE
            return None
    finally:
        kernel.CloseHandle(handle)
    read, written, _, _, idle, _, _, _, _, clock = struct.unpack_from("<qqqqqIIIIq", out)
    return clock / 1e7, idle / 1e7, read, written


# ------------------------------------------------------------------ Linux (only for work on the program; without the drives)
def _read_linux() -> Sample:
    tick, page = os.sysconf("SC_CLK_TCK"), os.sysconf("SC_PAGE_SIZE")
    cpu = [int(v) / tick for v in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:9]]
    at = time.perf_counter()
    mem = {k: int(v.split()[0]) * 1024 for k, v in (line.split(":") for line in Path("/proc/meminfo").read_text().splitlines())}
    processes = {}
    for folder in Path("/proc").iterdir():
        if folder.name.isdigit():
            try:
                stat = (folder / "stat").read_text().rsplit(")", 1)[1].split()
                size, in_ram, shared = map(int, (folder / "statm").read_text().split()[:3])
            except (OSError, IndexError):
                continue  # it has just ended
            processes[int(folder.name)] = Process(int(stat[1]), int(stat[19]) / tick, (int(stat[11]) + int(stat[12])) / tick,
                                                  (in_ram - shared) * page, shared * page)
    return Sample(at, sum(cpu) - cpu[3] - cpu[4], os.cpu_count() or 1, (mem["MemTotal"] - mem["MemAvailable"], mem["MemTotal"]), processes)
