"""Stack IDs, file names and the disk space check."""

from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

from .config import resolve_path


def next_stack_id(path) -> int:
    """Read the number in the file, add one, write it back (locked), return it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("0\n")
    with open(path, "r+") as f:
        _lock(f)
        try:
            text = f.read().strip() or "0"
            new = int(text) + 1
            f.seek(0)
            f.write(f"{new}\n")
            f.truncate()
            f.flush()
            os.fsync(f.fileno())
        finally:
            _unlock(f)
    return new


def _lock(f):
    if sys.platform == "win32":
        import msvcrt
        for _ in range(50):
            try:
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError(f"The stackID file {f.name} is locked by another program.")
    import fcntl
    fcntl.flock(f.fileno(), fcntl.LOCK_EX)


def _unlock(f):
    if sys.platform == "win32":
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def camera_folder(cfg: dict, camera: int) -> Path:
    """Where the movies of this camera go: its own folder, or the common save folder."""
    own = list(cfg.get("camera_folders") or [])
    value = str(own[camera] or "").strip() if camera < len(own) else ""
    return resolve_path(cfg, value or cfg["save_folder"])


def recording_folders(cfg: dict) -> list[Path]:
    """The save folder and the cameras' own folders, each once."""
    out = [resolve_path(cfg, cfg["save_folder"])]
    for c in range(len(cfg["cameras"])):
        f = camera_folder(cfg, c)
        if f not in out:
            out.append(f)
    return out


def recording_names(cfg: dict, stack_id: int, suffixes: list[str] | None = None,
                    cameras: list[int] | None = None) -> dict:
    """File names of one recording. suffixes and cameras: one per channel (default: one per camera).
    Movie, .wii and _frames.csv go to the folder of the channel's camera, everything that belongs to
    the whole recording (_acq.json, stimulation, calibration) to the save folder."""
    folder = resolve_path(cfg, cfg["save_folder"])
    base = f"{cfg['file_prefix']}{stack_id}"
    out = {"folder": folder, "base": base}
    if suffixes is None:
        suffixes = [cam["suffix"] for cam in cfg["cameras"]]
    if cameras is None:
        cameras = [min(i, len(cfg["cameras"]) - 1) for i in range(len(suffixes))]
    for i, suffix in enumerate(suffixes):
        own = camera_folder(cfg, cameras[i])
        stem = own / f"{base}_{suffix}"
        out[f"wid{i}"] = stem.with_suffix(".wid")
        out[f"wii{i}"] = stem.with_suffix(".wii")
        out[f"frames{i}"] = own / f"{base}_{suffix}_frames.csv"
    out["json"] = folder / f"{base}_acq.json"
    out["stim"] = folder / f"{base}_stim.csv"
    out["opto"] = folder / f"{base}_opto.yaml"
    out["calibration"] = folder / f"{base}_galvo_calibration.yaml"
    return out


def recordings_today(cfg: dict) -> list[dict]:
    """Recordings saved today in the save folder (from their _acq.json), oldest first."""
    import datetime
    import json

    folder = resolve_path(cfg, cfg["save_folder"])
    today = datetime.date.today()
    out = []
    try:
        files = sorted(folder.glob("*_acq.json"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return out
    for p in files:
        try:
            if datetime.date.fromtimestamp(p.stat().st_mtime) != today:
                continue
            m = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        res = m.get("result") or {}
        chans = res.get("channels") or {}
        probs = res.get("problems") or []
        out.append({"base": m.get("base", p.stem), "folder": str(folder), "started": m.get("started", ""),
                    "duration_s": m.get("duration_s", 0), "channels": list(chans),
                    "frames": min((c.get("written", 0) for c in chans.values()), default=0),
                    "frames_planned": m.get("frames_per_channel", 0),
                    "mouse": (m.get("session") or {}).get("mouse_id", ""),
                    "status": "Incomplete" if probs else "Done", "problems": probs})
    return out


def check_disks(needs: list[tuple], min_free_gb: float) -> str | None:
    """needs: (folder, bytes) per channel. Folders on the same drive share its free space."""
    drives: dict = {}
    for folder, need in needs:
        folder = Path(folder)
        try:
            folder.mkdir(parents=True, exist_ok=True)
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
        there = folder
        while not there.exists() and there != there.parent:
            there = there.parent  # the folder is made when the recording starts
        try:
            free, dev = shutil.disk_usage(there).free, os.stat(there).st_dev
        except OSError:
            free, dev = None, str(there)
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
