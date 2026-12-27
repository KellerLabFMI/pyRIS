"""Which computer a new setup should have: processor, memory and disk, from the devices chosen for it, and what this computer has.

A recommendation only: nothing is refused because of it. Data rates and the images that wait in memory follow from the devices and the settings
of pyRIS. CORES, LEAST_GB, ROOM and SPARE are estimates; docs/setups-and-devices.md says what they rest on.
"""

from __future__ import annotations

import copy
import ctypes
import os
import shutil
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

from .. import drivers
from . import resources
from .config import installed_cameras
from .timing import SensorModel, full_roi

CORES, FEW_CORES = 8, 4  # few: programs that read some channels, a thousand times per second
SMALL = ("auxrec", "photometry", "vrcontrol")
GHZ = 3
LEAST_GB = 32
SYSTEM_GB = 16  # Windows, the program and its window
ROOM = 2  # times the images that can wait, so that half of the memory stays free when all of them do
MEMORY_GB = (32, 64, 128, 192, 256, 384, 512)
WRITE_QUEUE = 4e9  # bytes per camera, the most of workers._queue_bytes
SPARE = 1.2  # the disk is to be faster than the data by this factor
SATA = 150e6  # bytes per s that an SSD at a SATA cable surely keeps up once its own fast memory is full
DISK_TB = (1, 2, 4, 8, 16, 32)


@dataclass(frozen=True)
class Wanted:
    cores: int
    memory_gb: int
    rate: float  # bytes per s, all files together, at the highest speed of the devices
    waiting: float  # bytes of images that can wait in memory for the program and the disk
    disk_rate: float  # bytes per s that the disk should write for as long as a recording takes
    disk_tb: int

    @property
    def hour(self) -> float:
        """Bytes of one hour of recording."""
        return 3600 * self.rate

    @property
    def fast_disk(self) -> bool:
        return self.disk_rate > SATA

    @property
    def rows(self) -> list[tuple[str, str, str]]:
        """(what, recommended, why)."""
        memory = f"{amount(self.waiting)} of images can wait in memory, for the program and the disk, and as much again stays free." if self.waiting else \
            "Little has to wait in memory. The rest is for Windows, the data viewer and other programs."
        disk = f"NVMe SSD, {self.disk_tb} TB, writes {self.disk_rate / 1e9:.1f} GB/s without a pause" if self.fast_disk else f"SSD, {self.disk_tb} TB"
        return [
            ("Processor", f"{self.cores} cores, {GHZ} GHz or faster", "Images, control signals, files and the window work at the same time. An estimate; only the number of cores is compared."),
            ("Memory", f"{self.memory_gb} GB", memory),
            ("Disk for recordings", disk, f"At full speed and full size, the devices give {amount(self.rate)}/s, {amount(self.hour)} per hour. "
             "Best a disk of its own, not that of Windows." + (" Many SSDs get much slower after a minute: look for the sustained write speed." if self.fast_disk else "")),
        ]


@dataclass(frozen=True)
class Here:
    """This computer. 0 and empty: not known."""
    cores: int = 0
    memory_gb: float = 0.0
    drive: str = ""  # the one with the most room
    free: float = 0.0

    def rows(self, wanted: Wanted) -> list[tuple[str, str]]:
        """(kind of status, words) for each row of Wanted."""
        def row(known, enough, words, fine="ok"):
            return ("idle", "not known") if not known else (fine if enough else "warning", words)
        return [row(self.cores, self.cores >= wanted.cores, f"{self.cores} cores"),
                row(self.memory_gb, self.memory_gb >= 0.9 * wanted.memory_gb, f"{self.memory_gb:.0f} GB"),  # Windows shows a little less than is built in
                row(self.drive, self.free >= wanted.hour, f"{amount(self.free)} free on {self.drive}, speed not measured", "idle")]


def amount(size: float) -> str:
    for unit, name in ((1e12, "TB"), (1e9, "GB"), (1e6, "MB")):
        if size >= 0.9995 * unit:
            return f"{size / unit:.{1 if size < 9.95 * unit else 0}f} {name}"
    return "less than 1 MB"


def _next(sizes, value) -> int:
    return next((s for s in sizes if s >= value), sizes[-1])


def _cameras(cfg: dict) -> tuple[float, float] | None:
    """(bytes per s, bytes that can wait) of all cameras. None: no camera is chosen yet."""
    known = drivers.devices().get(cfg["hardware"]["camera"])
    if known is None:
        return None
    cfg = copy.deepcopy(cfg)
    drivers.apply(cfg, known.id)
    sensor, n = SensorModel.from_config(cfg), len(installed_cameras(cfg))
    whole = full_roi(sensor)
    width, height = (whole.width, whole.height) if cfg["rig"]["engine"] != "fiber" else cfg["acquisition"]["roi"][2:]  # only the ends of the fibres
    in_driver = min(2.0 * whole.width * whole.height * int(cfg["sensor"]["fifo_frames"]), drivers.load("camera", known.driver).most_memory)
    fps = 1 / (sensor.readout_s(height) + sensor.frame_overhead_s)
    if rates := (cfg["cameras"][0].get("scope") or {}).get("rates"):  # a miniscope has only these
        fps = max(map(float, rates))
    return n * 2.0 * width * height * fps, n * (in_driver + WRITE_QUEUE)


def _rate(cfg: dict) -> float:
    """Bytes per s of a setup without imaging cameras."""
    engine = cfg["rig"]["engine"]
    if engine == "twophoton":
        from .twophoton import mems
        from .twophoton.scan import by_laser, make_plan
        cfg = copy.deepcopy(cfg)
        for kind in ("scanner", "digitizer"):
            drivers.apply(cfg, cfg["hardware"][kind])
        if by_laser(cfg):  # what is not entered yet
            cfg["imaging_laser"]["pulse_mhz"], cfg["power"]["max_pulse_nj"] = cfg["imaging_laser"]["pulse_mhz"] or 1.0, cfg["power"]["max_pulse_nj"] or 1.0
        try:
            plan = make_plan(cfg)
        except ValueError:  # the values of a MEMS mirror are not entered yet, or do not fit: as for a simulated one
            if cfg["scan"]["mirrors"] != "mems":
                raise
            cfg["mems"].update(dict.fromkeys(mems.ASSUMED))
            cfg["_simulate"], cfg["digitizer"]["input_rate_mhz"] = True, 10.0
            plan = make_plan(cfg)
        return plan.frame_bytes * plan.frame_rate_hz * plan.channels
    if engine in ("ephys", "electrodes"):
        from .ephys.host import needs
        return needs(cfg, 1.0)
    if engine in ("auxrec", "photometry"):
        return 8.0 * len(cfg["channels"]) * float(cfg["analog_in"]["sample_rate_hz"])
    if engine == "behaviour":
        return 24e9 / 3600  # measured: .eye files, 565 x 393 pixels at 30 images/s; .avi is a tenth of it
    return 0.0  # VR and its controller write next to nothing


def wanted(cfg: dict) -> Wanted | None:
    """For the devices of these settings. None: its camera is not chosen yet, and nearly everything depends on it."""
    engine = cfg["rig"]["engine"]
    load = _cameras(cfg) if "camera" in cfg["hardware"] else (_rate(cfg), 0.0)
    if load is None:
        return None
    rate, waiting = load
    return Wanted(FEW_CORES if engine in SMALL else CORES, max(LEAST_GB, _next(MEMORY_GB, SYSTEM_GB + ROOM * waiting / 1e9)),
                  rate, waiting, SPARE * rate, _next(DISK_TB, 3600 * rate / 1e12))


def together(cfgs: list, sharing: list) -> Wanted | None:
    """For everything that one computer does at the same time. sharing: those of cfgs on one optical path; only one of them runs, so the largest counts.
    None: a camera is not chosen yet."""
    each = [(wanted(cfg), any(cfg is s for s in sharing)) for cfg in cfgs]
    if not each or any(w is None for w, _ in each):
        return None
    if len(each) == 1:
        return each[0][0]
    shared = [w for w, on in each if on]

    def total(what) -> float:
        return sum(what(w) for w, on in each if not on) + max(map(what, shared), default=0.0)
    rate, waiting = total(lambda w: w.rate), total(lambda w: w.waiting)
    at_once = len(each) - max(0, len(shared) - 1)
    return Wanted(max(w.cores for w, _ in each) + FEW_CORES * (at_once - 1), max(LEAST_GB, _next(MEMORY_GB, SYSTEM_GB + ROOM * waiting / 1e9)),
                  rate, waiting, SPARE * rate, _next(DISK_TB, 3600 * rate / 1e12))


# ------------------------------------------------------------------ this computer
def here() -> Here:
    """Can take some seconds if a disk sleeps: not in the thread of a window."""
    out = {}
    for name, ask in (("cores", _cores), ("memory_gb", lambda: resources.read().ram[1] / 2**30)):
        try:
            out[name] = ask()
        except (OSError, AttributeError, ValueError, KeyError, struct.error):
            pass
    free = {}
    for drive in _drives():
        try:
            free[drive] = shutil.disk_usage(drive).free
        except OSError:  # an empty card reader
            pass
    if free:
        most = max(free, key=free.get)
        out.update(drive=most.rstrip("\\"), free=float(free[most]))
    return Here(**out)


def _drives() -> list[str]:
    """Built in, not of a server and not a USB stick."""
    if sys.platform != "win32":
        return ["/"]
    kind = ctypes.windll.kernel32.GetDriveTypeW
    return [d for d in os.listdrives() if kind(ctypes.c_wchar_p(d)) == 3]  # DRIVE_FIXED


def _cores() -> int:
    """Real ones. Windows shows twice as many processors if each core does two things at a time."""
    if sys.platform != "win32":
        pairs, one = set(), {}
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            key, _, value = line.partition(":")
            one[key.strip()] = value.strip()
            if key.strip() == "core id":
                pairs.add((one.get("physical id"), value.strip()))
        return len(pairs) or os.cpu_count() or 0
    ask = ctypes.WinDLL("kernel32", use_last_error=True).GetLogicalProcessorInformationEx
    ask.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    size = ctypes.c_ulong()
    ask(0, None, ctypes.byref(size))  # 0: RelationProcessorCore, one entry for each core
    data = ctypes.create_string_buffer(size.value)
    if not ask(0, data, ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    n = at = 0
    while at < size.value:
        n, at = n + 1, at + struct.unpack_from("<I", data, at + 4)[0]
    return n
