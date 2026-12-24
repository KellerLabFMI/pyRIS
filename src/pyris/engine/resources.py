"""How busy the computer is, and how much of that is this program: CPU, RAM, swap (page file) and the drives of the recordings.

A thread of its own reads the values every 2 s, with a few calls to the system that take milliseconds in all, and only while somebody
asks for them: neither a window nor a recording waits for it. The program is this process with all processes that it started.
"""

from __future__ import annotations

import os
import shutil
import struct
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

EVERY_S = 2.0
UNASKED_S = 15.0  # the thread ends when nobody wants the values any more


@dataclass
class Process:
    parent: int
    began: float
    cpu_s: float
    private: int  # bytes in RAM that no other process has
    shared: int  # bytes in RAM that others may have too: program files, images handed from process to process
    committed: int  # bytes that Windows has promised, in RAM or in the page file
    written: int = 0  # bytes, to files and to other processes


@dataclass
class Sample:
    """What the system says at one moment."""
    at: float
    busy_s: float  # of all cores together, since the start of the computer
    cores: int
    ram: tuple[int, int]  # used, all
    swap: tuple[int, int]
    committed: tuple[int, int]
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
    swap: tuple[int, int]
    committed: tuple[int, int]
    committed_own: int
    processes: int  # of this program
    written_own: float  # bytes/s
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
    written_own = sum(p.written - (before[pid].written if pid in before else 0) for pid, p in own.items())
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
               new.swap, new.committed, sum(p.committed for p in own.values()), len(own),
               max(0.0, written_own / max(new.at - old.at, 1e-6)), drives, new.free)


def drive_of(folder) -> str | None:
    """"D:" for a folder on a drive of this computer. None for a network folder: its server does not say how busy it is."""
    drive = Path(folder).drive
    return drive.upper() if len(drive) == 2 and drive[1] == ":" else None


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

    class PageFile(ctypes.Structure):  # ENUM_PAGE_FILE_INFORMATION, in pages
        _fields_ = [("cb", wintypes.DWORD), ("reserved", wintypes.DWORD), ("size", ctypes.c_size_t), ("used", ctypes.c_size_t),
                    ("peak", ctypes.c_size_t)]
    files = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, ctypes.c_void_p, ctypes.POINTER(PageFile), wintypes.LPCWSTR)
    def one(_context, info, _name):
        files.append((info.contents.used * p.page, info.contents.size * p.page))
        return True
    kernel.K32EnumPageFilesW(one, None)
    return Sample(at, (system.value + user.value - idle.value) / 1e7, os.cpu_count() or 1,
                  ((p.ram - p.available) * p.page, p.ram * p.page), (sum(f[0] for f in files), sum(f[1] for f in files)),
                  (p.committed * p.page, p.limit * p.page), _windows_processes(),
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


def parse_processes(data) -> dict[int, Process]:
    """The list of SYSTEM_PROCESS_INFORMATION, each followed by its threads."""
    out, at = {}, 0
    while True:
        following, = struct.unpack_from("<I", data, at)
        private, = struct.unpack_from("<q", data, at + 8)
        began, user, system = struct.unpack_from("<qqq", data, at + 32)
        pid, parent = struct.unpack_from("<QQ", data, at + 80)
        in_ram, = struct.unpack_from("<Q", data, at + 144)
        committed, = struct.unpack_from("<Q", data, at + 184)
        written, = struct.unpack_from("<q", data, at + 240)
        if pid:  # 0 stands for the time in which there is nothing to do
            out[pid] = Process(parent, began / 1e7, (user + system) / 1e7, private, max(0, in_ram - private), committed, written)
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
                                                  (in_ram - shared) * page, shared * page, (in_ram - shared) * page, _written(folder))
    return Sample(at, sum(cpu) - cpu[3] - cpu[4], os.cpu_count() or 1, (mem["MemTotal"] - mem["MemAvailable"], mem["MemTotal"]),
                  (mem["SwapTotal"] - mem["SwapFree"], mem["SwapTotal"]), (mem["Committed_AS"], mem["CommitLimit"]), processes)


def _written(process: Path) -> int:
    try:
        return int((process / "io").read_text().split("wchar:", 1)[1].split()[0])
    except (OSError, IndexError):
        return 0  # of another user
