"""The one place that says where recorded data are: for Calliopy, and for whoever else looks for recordings. No Qt.

  data/recorded_data.json in the folder of pyRIS

    {"computer": "...", "programs": [
      {"setup": "rig4-2p", "computer": "...", "here": true, "role": "Main", "records": "two-photon images", "file_prefix": "S1-T",
       "folders": [{"path": "...", "holds": "recordings"}, {"path": "...", "holds": "patch"}, {"path": "...", "holds": "details"}],
       "stack_id_folders": ["..."], "written": "2026-12-26T18:30:00"}, ...]}

- Every program of a setup is in it, Main and Listeners, with all folders that it saves into. It is written whenever a window opens or a folder is changed.
- All files of a recording begin with file_prefix and its stack ID, then . or _, whatever their format. Older ones may have another prefix. Folders of details have a folder for each 1000 stack IDs too.
- "here": false is a program on another computer, as that one has told it (linked.py). Its path is the shared folder, empty if it is not shared. Such a
  computer may be recording: each computer backs up its own files, so a backup reads only what is here.
- Programs with simulated devices are not in it.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from pathlib import Path

from .. import rigs
from . import helpers, streams
from .config import REPO_ROOT, resolve_path, rig_name
from .files import SOURCES, raw_folder, records_folder, recording_folders
from .savefile import read_bytes, write_bytes

FILE = REPO_ROOT / "data" / "recorded_data.json"
AGAIN_S = 60.0  # another pyRIS of this folder may have written it at the same moment: looked at again
RECORDS = {"widefield": "widefield images", "twophoton": "two-photon images", "fiber": "fibre photometry with a camera", "photometry": "fibre photometry",
           "auxrec": "auxiliary channels", "ephys": "patch clamp", "electrodes": "EEG, LFP, tetrodes", "behaviour": "behaviour camera"}
_lock = threading.Lock()


def own_folders(cfg: dict) -> list[tuple[Path, str]]:
    """(folder, what it holds) of one program: recordings, a source with its own folder (SOURCES), or details."""
    out: dict[Path, str] = {}
    if str(cfg.get("save_folder") or "").strip():
        out.update({f: "recordings" for f in recording_folders(cfg)})
    for source in SOURCES:
        if str((cfg.get("save_folders") or {}).get(source) or "").strip():
            out.setdefault(raw_folder(cfg, source), source)
    if "records_folder" in cfg:  # the auxiliary recorder and the behaviour camera have all of it in their save folder
        return [*out.items(), (records_folder(cfg), "details")]  # also if it is the same folder: details are in subfolders too
    return list(out.items())


def _main_of(cfgs) -> str:
    """The setup that starts the recordings."""
    main = streams.main_of(cfgs[0])
    return cfgs[0].get("started_by") or (main.id if main is not None else rig_name(cfgs[0]))


def entries(cfgs, places=()) -> list[dict]:
    """cfgs: of the programs in this window. places: Linked.places() of the others."""
    cfgs = [c for c in cfgs if rig_name(c)]
    if not cfgs:
        return []
    main, here, out = _main_of(cfgs), socket.gethostname(), []
    for cfg in cfgs:
        name, engine = rig_name(cfg), (cfg.get("rig") or {}).get("engine", "widefield")
        folders = own_folders(cfg)
        if engine in streams.SAVE_NOTHING or not folders:
            continue
        ids = [resolve_path(cfg, cfg["stack_id_folder"])] if str(cfg.get("stack_id_folder") or "").strip() else \
            [f for f, real in streams.id_folders(cfg) if real]
        out.append({"setup": name, "computer": here, "here": True, "role": "Main" if main in (name, streams.setup_of(cfg)) else "Listener",
                    "records": RECORDS.get(engine, engine), "file_prefix": cfg.get("file_prefix", "S1-T"),
                    "folders": [{"path": str(f), "holds": holds} for f, holds in folders], "stack_id_folders": [str(f) for f in ids]})
    others: dict[tuple, dict] = {}
    for p in places:
        if p.computer == here and any(e["setup"] == p.setup for e in out):
            continue
        e = others.setdefault((p.computer, p.setup), {
            "setup": p.setup, "computer": p.computer, "here": p.computer == here, "role": "Main" if p.setup == main else "Listener", "records": "",
            "file_prefix": out[0]["file_prefix"] if out else "S1-T", "folders": []})
        e["folders"].append({"path": p.path, "holds": "details" if p.records else "recordings", "path_there": p.local})
    known = rigs.rigs()
    for e in others.values():
        if e["setup"] in known:
            e["records"] = RECORDS.get(known[e["setup"]].engine, "")
    return out + list(others.values())


def read() -> list[dict]:
    """The programs in the file, those on this computer first. Empty if there is none yet."""
    try:
        data = json.loads(read_bytes(FILE).decode("utf-8"))
        return sorted((e for e in data["programs"] if isinstance(e, dict)), key=lambda e: not e.get("here"))
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _key(e: dict) -> tuple:
    return e.get("computer"), e.get("setup")


def _same(a: dict, b: dict) -> bool:
    return {**a, "written": ""} == {**b, "written": ""}


def write(new: list[dict]) -> bool:
    """These programs take the place of what the file says about them, all others stay. False: nothing was to be changed."""
    with _lock:
        old = {_key(e): e for e in read()}
        new = [e for e in new if not (_key(e) in old and (_same(e, old[_key(e)]) or e["here"] and "stack_id_folders" not in e))]  # what it has said itself is more
        if not new:
            return False
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        old.update({_key(e): {**e, "written": now} for e in new})
        write_bytes(FILE, json.dumps({"about": "Written by pyRIS: where the recordings of each program are. See src/pyris/engine/data_paths.py",
                                     "computer": socket.gethostname(), "programs": list(old.values())}, indent=1).encode())
        return True


class Teller:
    """Keeps the file up to date for one window. look() is called again and again and returns at once."""

    def __init__(self):
        self._said, self._at, self._thread = None, float("-inf"), None

    def look(self, cfgs, places=()) -> None:
        if helpers.recording() or self._thread is not None and self._thread.is_alive():
            return
        now = [c for c in cfgs if not c.get("_simulate")]
        says = [(own_folders(c), c.get("file_prefix"), c.get("stack_id_folder"), c.get("started_by")) for c in now], tuple(places)
        if not now or says == self._said and time.monotonic() - self._at < AGAIN_S:
            return
        self._said, self._at = says, time.monotonic()
        self._thread = threading.Thread(target=self._write, args=(now, tuple(places)), name="recorded data", daemon=True)
        self._thread.start()

    def _write(self, cfgs, places) -> None:
        try:
            write(entries(cfgs, places))
        except (OSError, ValueError, KeyError):  # a disk that is full: tried again
            self._said = None
