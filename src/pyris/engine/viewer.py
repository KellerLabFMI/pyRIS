"""The data viewer without a setup (Data viewer in the start window): the recordings in any folder that the user chooses. No Qt.

Viewer takes the place of the engine for the page Data viewer (gui/playback_page.py). It has no devices, and nothing is written into the chosen folder: what
the windows of the page save goes to records_folder, as always. Listing looks through the folder and its subfolders in a thread, because it may be a large
one or on a file server that does not answer. While any program on this computer records, both wait: the raw data need the disk.
"""

from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import yaml

from . import formats, helpers, journal
from .config import DEFAULTS, REPO_ROOT, _merge, read_yaml
from .files import stack_id_of
from .playback import FIBER_H5, Player, find_recordings
from .savefile import write_text
from .stim.modules import MODULES
from .timing import SensorModel
from .twophoton.settings import TWOPHOTON

KEPT = REPO_ROOT / "data" / "viewer"  # one file per user, on this computer only: the folder is one of this computer
SECTIONS = ("folder", "subfolders", "display", "stack3d", "hologram", "cells")  # what is kept
MOST = 1000  # so many recordings are listed, the newest
_HEAD = re.compile(r"(.*?\d)[_.]")  # S1-T350012 of S1-T350012_ch525_frames.csv
_CHANNEL = re.compile(r"_ch\d+$")


class Viewer:
    """user: whose choices are kept, empty: nobody's."""

    state, recordings = "idle", ()

    def __init__(self, user: str = "", kept: Path | None = None):
        self.file = Path(kept or KEPT) / f"{user or 'no user'}.yaml"
        own = {k: TWOPHOTON[k] for k in ("stack3d", "hologram", "cells")}
        self.cfg = _merge(DEFAULTS, {**own, "folder": "", "subfolders": True})
        self.messages: list[tuple[str, str]] = []  # (text, level), taken by the window
        try:
            known = read_yaml(self.file)
            self.cfg = _merge(self.cfg, {k: v for k, v in known.items() if k in SECTIONS and type(v) is type(self.cfg[k])})
        except (OSError, ValueError) as error:
            self._msg(f"The choices of the last time cannot be read: {error}", "WARN")
        self.choose(self.cfg["folder"])
        self.sensor = SensorModel.from_config(self.cfg)
        self.stim = SimpleNamespace(modules=MODULES)
        self.player = Player(busy=helpers.recording, folders=lambda: [self.cfg["folder"]] if self.cfg["folder"] else [])
        self.listing = Listing(helpers.recording)

    def choose(self, folder: str) -> None:
        self.cfg["folder"] = str(folder)
        self.cfg["save_folder"] = str(folder) or DEFAULTS["save_folder"]  # where the page looks

    def finished_files(self) -> list:
        return []

    def _msg(self, text: str, level: str = "INFO") -> None:
        journal.write(level, text)
        self.messages.append((text, level))

    def take_messages(self) -> list[tuple[str, str]]:
        out, self.messages = self.messages, []
        return out

    def save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        write_text(self.file, yaml.safe_dump({k: self.cfg[k] for k in SECTIONS}, sort_keys=False, allow_unicode=True))

    def shutdown(self) -> None:
        self.listing.stop()
        self.player.shutdown()


class Listing:
    """The recordings in a folder: entries as those of find_recordings, and in each
      where    its folder as seen from the chosen one
      places   all folders with files of it, for its signals and stimulation
      records  the folder with its list of blank images or its ROIs, if that is another one"""

    def __init__(self, busy=lambda: False):
        self.busy = busy
        self.folders = self.recordings = 0  # looked through, found
        self.problem = ""
        self._number = 0  # of the search: an older one ends
        self._thread, self._new = None, None

    def look(self, folder, below: bool = True) -> None:
        """Begins anew. below: also in all subfolders."""
        self.stop()
        self.folders = self.recordings = 0
        self.problem, self._new = "", None
        self._thread = threading.Thread(target=self._run, args=(self._number, Path(folder), below), name="list recordings", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._number += 1

    def looking(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def take(self) -> list[dict] | None:
        """The newest ones that are found so far, once for each time that there are more."""
        new, self._new = self._new, None
        return new

    def _run(self, number: int, root: Path, below: bool) -> None:
        found, heads, records, problems = {}, {}, {}, []
        tell_at, pause = time.monotonic() + 1, 1.0

        def wrong(error):
            if Path(error.filename or root) == root:  # one that may not be read further down is left out
                problems.append(f"{root} cannot be read: {error.strerror or error}")
        for at, below_it, names in os.walk(root, onerror=wrong):
            while self.busy() and number == self._number:
                time.sleep(0.2)
            if number != self._number:
                return
            below_it[:] = sorted(d for d in below_it if not d.startswith((".", "$"))) if below else []
            folder = Path(at)
            for head in {m[1] for name in names if (m := _HEAD.match(name))}:
                heads.setdefault(head, []).append(folder)
            for name in names:
                if name.endswith(("_frames.csv", "_rois.json", "_brain.json")) and (m := _HEAD.match(name)):
                    records.setdefault(m[1], folder)
            if names:
                there = set(names)
                for entry in find_recordings(folder, limit=len(names), signals=True):
                    if is_recording(entry, there):
                        add(found, entry, folder)
                for entry in formats.found_in(folder, names, lambda: self.busy() or number != self._number):
                    add(found, entry, folder)
            if number == self._number:
                self.folders += 1
            if time.monotonic() > tell_at:  # less and less often: each time the whole list is made anew
                pause *= 2
                tell_at = time.monotonic() + pause
                self._tell(number, found, heads, records, root)
        if number == self._number:
            self.problem = "; ".join(problems)
            self._tell(number, found, heads, records, root)

    def _tell(self, number, found, heads, records, root) -> None:
        out = []
        newest = sorted((e for same in found.values() for e in same), key=lambda e: e["modified"], reverse=True)[:MOST]
        for e in newest:
            base = e["base"]
            others = {f for o in found[base] if o is not e for f in o["places"]}  # a copy of the recording has its own files
            places = [*e["places"], *(f for f in heads.get(base, ()) if f not in others and f not in e["places"])]
            where = os.path.relpath(e["folder"], root) if Path(e["folder"]).is_relative_to(root) else e["folder"]
            out.append({**e, "channels": dict(e["channels"]), "signals": dict(e["signals"]), "places": places, "where": "" if where == "." else where})
            if (own := records.get(base)) in places:
                out[-1]["records"] = str(own)
        if number == self._number:
            self._new, self.recordings = out, sum(map(len, found.values()))


def is_recording(entry: dict, names) -> bool:
    """Without the files of an entry that only have the ending of a recording, as those of an analysis: masks of cells (.tif), results and networks of
    DeepLabCut (.h5), videos of any kind (.avi). names: all files in its folder. False if nothing else is there. Open file opens them all the same."""
    def beside(path, *ends):
        stem = Path(path).stem.removesuffix("_repaired")
        return any(f"{stem}{end}" in names for end in ends)
    known = {".tif": lambda path: beside(path, *FIBER_H5),
             ".h5": lambda path: entry["meta"] or beside(path, ".wii", ".ini") or _CHANNEL.search(Path(path).stem),  # compressed images
             ".avi": lambda path: beside(path, ".json", "_times.csv", "_points.csv")}
    for k in ("channels", "signals"):
        entry[k] = {name: path for name, path in entry[k].items() if known.get(Path(path).suffix.lower(), bool)(path)}
    return bool(entry["channels"] or entry["signals"] or entry["meta"])


def add(found: dict[str, list], entry: dict, folder: Path) -> None:
    """Put together what has the same stack ID in different folders, for example images and auxiliary recorder. Two that both have a file of the same kind
    are two recordings, or one and its copy: both are listed, and so are files that only happen to have the same name."""
    entry["places"] = [folder]
    same = found.setdefault(entry["base"], [])
    for e in same if stack_id_of(entry["base"]) is not None else ():
        if all(Path(e[k][name]) == Path(path) for k in ("channels", "signals") for name, path in entry[k].items() if name in e[k]):
            if entry["channels"] and not e["channels"] or entry["meta"] and not e["meta"]:
                e["folder"] = entry["folder"]
            e["meta"] = e["meta"] or entry["meta"]
            for k in ("channels", "signals"):
                e[k] = dict(sorted({**e[k], **entry[k]}.items()))
            e["modified"] = max(e["modified"], entry["modified"])
            e["places"].append(folder)
            return
    same.append(entry)
