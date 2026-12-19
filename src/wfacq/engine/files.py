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


def recording_names(cfg: dict, stack_id: int, suffixes: list[str] | None = None) -> dict:
    """File names of one recording. suffixes: one per channel (default: one per camera)."""
    folder = resolve_path(cfg, cfg["save_folder"])
    base = f"{cfg['file_prefix']}{stack_id}"
    out = {"folder": folder, "base": base}
    if suffixes is None:
        suffixes = [cam["suffix"] for cam in cfg["cameras"]]
    for i, suffix in enumerate(suffixes):
        stem = folder / f"{base}_{suffix}"
        out[f"wid{i}"] = stem.with_suffix(".wid")
        out[f"wii{i}"] = stem.with_suffix(".wii")
        out[f"frames{i}"] = folder / f"{base}_{suffix}_frames.csv"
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


def check_disk(folder, need_bytes: float, min_free_gb: float) -> str | None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(folder).free
    if free - need_bytes < min_free_gb * 1e9:
        return (f"Not enough disk space in {folder}: {free / 1e9:.0f} GB free, the recording needs "
                f"{need_bytes / 1e9:.0f} GB plus {min_free_gb:.0f} GB reserve.")
    return None
