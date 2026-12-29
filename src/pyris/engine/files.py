"""File names and the disk space check. Stack IDs: stackid.py.

The save folder gets only the movies with their settings (.wid and .wii, .bin and .ini), and if they are chosen in Settings, Storage,
the _acq.json with all details (storage.save_details) and the compressed copy (.h5).
Everything else about a recording is in records_folder, in subfolders of 1000 stack IDs like the stack IDs themselves, so that it is
found from the name of the movie."""

from __future__ import annotations

import datetime
import os
import re
import shutil
import socket
import threading
import time
from pathlib import Path

from .config import check_save_folder, resolve_path
from .endings import raw_ending
from .framelog import ENDING
from .server import help_for
from .stackid import PER_FOLDER, in_time


# Sources that can have a folder of their own in the section save_folders, and their names in a window. What the program itself
# records (images, fibres, the signals of the auxiliary recorder) goes to its save_folder.
SOURCES = {"patch": "Patch clamp", "eeg": "EEG", "lfp": "LFP", "tetrode": "Tetrodes"}


def raw_folder(cfg: dict, source: str = "") -> Path:
    """Where the raw data of this source go: its own folder, or if there is none the save folder of the program."""
    if source and source not in SOURCES:
        raise KeyError(f"unknown source of data: {source}")
    own = str((cfg.get("save_folders") or {}).get(source) or "").strip()
    if not own:
        check_save_folder(cfg)
    return resolve_path(cfg, own or str(cfg["save_folder"]).strip())


def file_minutes(cfg: dict) -> float:
    """After how many minutes a recording goes on in a new file. 0: never, it is one file (Settings, Storage)."""
    storage = cfg["storage"]
    return max(0.0, float(storage.get("max_file_min", 5.0))) if storage.get("limit_file", True) else 0.0


def camera_folder(cfg: dict, camera: int) -> Path:
    """Where the movies of this camera go: its own folder, or the common save folder."""
    own = list(cfg.get("camera_folders") or [])
    value = str(own[camera] or "").strip() if camera < len(own) else ""
    return resolve_path(cfg, value or cfg["save_folder"])


def recording_folders(cfg: dict) -> list[Path]:
    """The save folder and the cameras' own folders, each once."""
    out = [resolve_path(cfg, cfg["save_folder"])]
    for c in range(len(cfg.get("cameras", []))):
        f = camera_folder(cfg, c)
        if f not in out:
            out.append(f)
    return out


def records_folder(cfg: dict) -> Path:
    return resolve_path(cfg, str(cfg["records_folder"] or "").strip() or "data/records")  # never the folder of the program itself


def stack_id_of(base: str) -> int | None:
    """The stack ID in the name of a recording (S1-T350012). None: it has none, as one that was started by hand (aux_20261225_043100)."""
    if re.search(r"_\d{8}_\d{6}(_\d+)?$", base):
        return None
    number = base[len(base.rstrip("0123456789")):]
    return int(number) if number else None


def record_folder(records, base: str) -> Path:
    """Where in records_folder the files about the recording `base` (S1-T350012) are."""
    number = stack_id_of(base)
    return Path(records) if number is None else Path(records) / str(number // PER_FOLDER)


def records_of_day(records, day: datetime.date, pattern: str) -> list[Path]:
    """Files in records_folder that were written on this day, oldest first. Subfolders without a new file since then are not searched."""
    out = []
    try:
        records = Path(records)
        for folder in (records, *(p for p in records.iterdir() if p.is_dir() and p.name.isdecimal())):
            if datetime.date.fromtimestamp(folder.stat().st_mtime) >= day:
                out += [(t, p) for p in folder.glob(pattern) if datetime.date.fromtimestamp(t := p.stat().st_mtime) == day]
    except OSError:
        pass
    return [p for _, p in sorted(out)]


def recording_names(cfg: dict, stack_id: int, suffixes: list[str] | None = None,
                    cameras: list[int] | None = None) -> dict:
    """File names of one recording. suffixes and cameras: one per channel (default: one per camera).
    Movie and .wii go to the folder of the channel's camera, _acq.json (if it is chosen) to the save folder, everything else to
    records_folder."""
    folder = resolve_path(cfg, cfg["save_folder"])
    base = f"{cfg['file_prefix']}{stack_id}"
    about = record_folder(records_folder(cfg), base)
    out = {"folder": folder, "records": about, "base": base}
    if suffixes is None:
        suffixes = [cam["suffix"] for cam in cfg["cameras"]]
    if cameras is None:
        cameras = [min(i, len(cfg["cameras"]) - 1) for i in range(len(suffixes))]
    for i, suffix in enumerate(suffixes):
        own = camera_folder(cfg, cameras[i])
        stem = own / f"{base}_{suffix}"
        nwb = cfg.get("storage", {}).get("record_nwb")  # with the settings in the file of the images
        out[f"wid{i}"] = stem.with_suffix(".nwb" if nwb else raw_ending(cfg, ".wid"))
        out[f"wii{i}"] = stem.with_suffix(".nwb" if nwb else ".wii")
        out[f"frames{i}"] = about / f"{base}_{suffix}_frames.csv"
        out[f"details{i}"] = about / f"{base}_{suffix}{ENDING}"
    out["json"] = folder / f"{base}_acq.json"
    out["stim"] = about / f"{base}_stim.csv"
    out["estim"] = about / f"{base}_estim.csv"
    out["opto"] = about / f"{base}_opto.yaml"
    out["brain"] = about / f"{base}_brain.json"
    out["calibration"] = about / f"{base}_galvo_calibration.yaml"
    return out


def recordings_today(cfg: dict, stop=lambda: False) -> list[dict] | None:
    """Recordings saved today in the save folder, oldest first: from their _acq.json, or if there is none from the movies.
    Reads files: not in the thread of a window, and not during a recording. None: stop() said so in between."""
    from .playback import find_recordings, json_dict
    folder = resolve_path(cfg, cfg["save_folder"])
    today = datetime.date.today()
    out = {}
    for r in reversed(find_recordings(recording_folders(cfg))):
        if stop():
            return None
        if datetime.date.fromtimestamp(r["modified"]) == today:
            try:
                out[r["base"]] = _from_details(json_dict(Path(r["meta"])), folder) if r["meta"] else \
                    _from_movies(r, cfg)
            except (OSError, ValueError):
                continue
    return list(out.values())


def subject_of(session: dict | None) -> str:
    """The subject ID of a recording, from the session in its details. Files from before 2027 call it mouse_id."""
    session = session or {}
    return str(session.get("subject_id") or session.get("mouse_id") or "")


def _from_details(m: dict, folder: Path) -> dict:
    res = m.get("result") or {}
    chans = res.get("channels") or {}
    probs = res.get("problems") or []
    return {"base": m.get("base", ""), "folder": str(folder), "started": m.get("started", ""),
            "duration_s": m.get("duration_s", 0), "channels": list(chans),
            "frames": min((c.get("written", 0) for c in chans.values()), default=0),
            "frames_planned": m.get("frames_per_channel", 0),
            "mouse": subject_of(m.get("session")),
            "status": "Problem" if probs else "Saved" if chans else "No images", "problems": probs}


def _from_movies(entry: dict, cfg: dict) -> dict:
    """What the movies and their .wii or .ini say."""
    from .playback import Recording
    rec = Recording(entry, records_folder(cfg))
    info, frames = rec.movies[0].info, min(m.n for m in rec.movies)
    try:
        planned = int(info.get("Frames_planned") or info.get("pyris.frames_planned") or frames)
    except ValueError:
        planned = frames
    problems = list(rec.problems)
    if frames < planned:
        problems.append(f"{frames} of {planned} frames saved")
    blank = sum(int(m.blank.sum()) for m in rec.movies)
    if blank:
        problems.append(f"{blank} blank frames in the place of lost ones")
    if any(int(m.info.get("Frames_missing_camera_counter") or 0) for m in rec.movies):
        problems.append("frames missing in the camera counter")
    started = info.get("time", "")[:19] or datetime.datetime.fromtimestamp(entry["modified"] - frames / rec.fps).strftime("%Y-%m-%d %H:%M:%S")
    return {"base": rec.base, "folder": str(rec.folder), "started": started, "duration_s": planned / rec.fps,
            "channels": list(entry["channels"]), "frames": frames, "frames_planned": planned, "mouse": rec.mouse,
            "status": "Problem" if problems else "Saved", "problems": problems}


def _try_writing(folder: Path) -> None:
    """OSError if no file can be made in it."""
    # not tempfile: on Windows it tries other names for ever in a folder without the right to write
    probe = folder / f"pyris_test_{socket.gethostname()}_{os.getpid()}_{threading.get_ident()}.tmp"
    probe.write_bytes(b"0")
    probe.unlink()


def check_folders(folders, seconds: float | None = None, meanwhile=None) -> str | None:
    """What is wrong with the first of these folders that a recording cannot use: it is made if it is not there, and a file is written
    and deleted. A file server that does not answer in time counts as wrong too. meanwhile: see in_time."""
    for folder in dict.fromkeys(map(Path, folders)):
        def use(folder=folder):
            folder.mkdir(parents=True, exist_ok=True)
            _try_writing(folder)
        try:
            in_time(use, *(() if seconds is None else (seconds,)), what=f"The folder {folder}", meanwhile=meanwhile)
        except OSError as error:
            return f"The folder {folder} cannot be written: {error}"
        except RuntimeError as error:
            return str(error)
    return None


class SavedLater:
    """The details of the finished files of a recording that goes on. They are saved by look(), which poll() calls, once their folders have answered: a
    file server that hangs or is gone for a while must neither hold the program nor end the recording. What is left is saved after the recording."""
    AGAIN_S = 10.0

    def __init__(self, save, say):
        """save(part); say(text): once for each time that it does not work."""
        self.save, self.say = save, say
        self._waiting: list[tuple] = []  # (part, folders)
        self._answer: list = []  # of the thread that asks: what is wrong, or ""
        self._asked = self._told = False
        self._not_before = 0.0

    def add(self, part: dict, folders) -> None:
        self._waiting.append((part, tuple(folders)))

    def look(self) -> None:
        if self._asked and not self._answer or not self._waiting:
            return
        part, folders = self._waiting[0]
        if not self._asked:
            if time.monotonic() >= self._not_before:
                self._asked = True
                threading.Thread(target=self._ask, args=(folders,), name="folder of the details", daemon=True).start()
            return
        self._asked, problem = False, self._answer.pop()
        if not problem:
            try:
                self.save(part)
            except Exception as error:
                problem = str(error) or type(error).__name__
        self._waiting.pop(0)
        if not problem:
            self._told = False
            return
        self._waiting.append((part, folders))  # it must not keep the others from being saved
        self._not_before = time.monotonic() + self.AGAIN_S
        if not self._told:
            self._told = True
            self.say(f"The details of {part['names']['base']} cannot be saved now: {problem} The images are not affected, and the recording goes on. It is tried again.")

    def _ask(self, folders) -> None:
        try:
            self._answer.append(check_folders(folders) or "")
        except Exception as error:
            self._answer.append(str(error) or type(error).__name__)


class DriveSpace:
    """Free space for the windows, asked in threads. The thread of a window also looks after the recording (engine.poll), so a file server
    that hangs must not hold it: what was known last is given at once."""
    FRESH_S = 1.0
    FIRST_S = 0.2  # only for a folder that nobody has asked for yet: a drive of this computer has answered by then
    LATE_S = 5.0  # without an answer for that long it counts as not reachable

    def __init__(self):
        self._known: dict = {}  # folder: (there, free bytes or None, device), when
        self._asked: dict = {}  # folder: since when
        self._lock = threading.Lock()

    def of(self, folder) -> tuple[Path, int | None, object]:
        """(the folder, or the nearest one above it that is there; free bytes, None: cannot be reached; its device)"""
        folder, now, new = Path(folder), time.monotonic(), None
        with self._lock:
            known, asked = self._known.get(folder), self._asked.get(folder)
            if asked is None and (known is None or now - known[1] > self.FRESH_S):
                asked = self._asked[folder] = now
                new = threading.Thread(target=self._ask, args=(folder,), name="free space", daemon=True)
        if new:
            new.start()
            if known is None:
                new.join(self.FIRST_S)
                known = self._known.get(folder)
        if known is None or asked is not None and now - asked > self.LATE_S:
            return folder, None, str(folder)
        return known[0]

    def _ask(self, folder):
        there = folder
        try:
            while not there.exists() and there != there.parent:
                there = there.parent  # the folder is made when the recording starts
            found = there, shutil.disk_usage(there).free, os.stat(there).st_dev
        except OSError:
            found = there, None, str(there)
        with self._lock:
            self._known[folder] = found, time.monotonic()
            self._asked.pop(folder, None)


SPACE = DriveSpace()


class FolderWatch:
    """For a window: whether files can be written to a folder. Asked in a thread, so that a slow file server does not hold the window.
    A folder that is not there yet is not made: the nearest one above it that is there has to let it be made."""
    AGAIN_S = 10.0  # one that could not be used is tried again

    def __init__(self):
        self._known: dict = {}  # folder: (what is wrong or "", when)
        self._asked: set = set()

    def problem(self, folder) -> str:
        """What is known so far; empty while it is being tried."""
        folder = Path(folder)
        text, when = self._known.get(folder, ("", None))
        if folder not in self._asked and (when is None or text and time.monotonic() - when > self.AGAIN_S):
            self._asked.add(folder)
            threading.Thread(target=self._try, args=(folder,), name="save folder", daemon=True).start()
        return text

    def state(self, folder, reserve_gb: float) -> tuple[str, str]:
        """(status kind, words) for the line under the save folder of a program that does not know how long it will record."""
        if problem := self.problem(folder):
            return "error", problem
        free = SPACE.of(folder)[1]
        if free is None:
            return "error", f"{folder} cannot be reached{help_for(folder)}."
        free /= 1e9
        if free < reserve_gb:
            return "error", f"{free:,.1f} GB free, less than the reserve of {reserve_gb:g} GB."
        return "ok", f"{free:,.0f} GB free"

    def _try(self, folder):
        def use():
            there = folder
            while not there.exists() and there != there.parent:
                there = there.parent
            _try_writing(there)
        text = ""
        try:
            in_time(use, what=str(folder))
        except OSError as error:
            text = f"{folder} cannot be written: {error.strerror or error}"
        except RuntimeError as error:
            text = str(error)
        self._known[folder] = text, time.monotonic()
        self._asked.discard(folder)


def check_disks(needs: list[tuple], min_free_gb: float, also=(), meanwhile=None) -> str | None:
    """needs: (folder, bytes) per channel. Folders on the same drive share its free space.
    also: folders that only have to be writable, for the small files. meanwhile: see in_time."""
    problem = check_folders([*(f for f, _ in needs), *also], meanwhile=meanwhile)
    if problem:
        return problem
    try:
        return in_time(lambda: _full(needs, min_free_gb), what="The save folder", meanwhile=meanwhile)
    except RuntimeError as error:
        return str(error)


def _full(needs, min_free_gb) -> str | None:
    drives: dict = {}
    for folder, need in needs:
        folder = Path(folder)
        try:
            drive = os.stat(folder).st_dev
        except OSError as error:
            return f"The folder {folder} cannot be used: {error}"
        first, total = drives.get(drive, (folder, 0))
        drives[drive] = (first, total + need)
    for folder, need in drives.values():
        problem = check_disk(folder, need, min_free_gb)
        if problem:
            return problem
    return None


def drive_use(cfg: dict, loads: dict) -> dict:
    """What each camera's drive has and gets. loads: {camera: (bytes of the recording, bytes per second)}.
    Out: {camera: {folder, drive, free (None: cannot be reached), need, rate, shared (other cameras)}};
    need and rate are the sum of all cameras on that drive; waits: bytes that come faster than the drive
    writes (storage.disk_mb_per_s) and have to wait in memory by the end. Makes no folders."""
    return shared_drives({c: (camera_folder(cfg, c), *load) for c, load in loads.items()},
                         float((cfg.get("storage") or {}).get("disk_mb_per_s", 1000)))


def shared_drives(writers: dict, disk_mb_per_s: float) -> dict:
    """drive_use for any writers: {key: (folder, bytes, bytes per second)}."""
    disk = float(disk_mb_per_s) * 1e6
    loads = {c: w[1:] for c, w in writers.items()}
    out = {}
    for c, (folder, *_) in writers.items():
        there, free, dev = SPACE.of(folder)
        out[c] = {"folder": folder, "drive": there.drive or str(there), "free": free, "dev": dev}
    for c, d in out.items():
        same = [k for k, o in out.items() if o["dev"] == d["dev"]]
        d["need"] = sum(loads[k][0] for k in same)
        d["rate"] = sum(loads[k][1] for k in same)
        d["waits"] = d["need"] * (1 - disk / d["rate"]) if d["rate"] > disk else 0.0
        d["shared"] = [k for k in same if k != c]
    return out


def check_disk(folder, need_bytes: float, min_free_gb: float) -> str | None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(folder).free
    if free - need_bytes < min_free_gb * 1e9:
        return (f"Not enough disk space in {folder}: {free / 1e9:.0f} GB free, the recording needs "
                f"{need_bytes / 1e9:.0f} GB plus {min_free_gb:.0f} GB reserve.")
    return None


def write_png16(path, frame) -> None:
    """Write a 2-D uint16 array as a 16-bit greyscale PNG (snapshots of the display, not recordings)."""
    import struct
    import zlib

    import numpy as np

    a = np.ascontiguousarray(frame, dtype=">u2")
    if a.ndim != 2:
        raise ValueError("a snapshot must be one 2-D frame")
    rows = np.zeros((a.shape[0], 1 + 2 * a.shape[1]), dtype=np.uint8)  # filter byte 0 before every row
    rows[:, 1:] = a.view(np.uint8).reshape(a.shape[0], -1)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", a.shape[1], a.shape[0], 16, 0, 0, 0, 0)
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows.tobytes(), 1))
                 + chunk(b"IEND", b""))
