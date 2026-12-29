"""Where the other computers of a setup save, for the data viewer: Main and Listeners find each other's recordings without anything being entered. No Qt.

All programs that record together share the file with the running stack ID (current_stack_id_file, in the shared folder of the Main: shared.py). Beside it each of them says where it saves:

  <folder of that file>/<its name>_computers/<computer>_<setup>.json    {"computer", "setup", "folders": [{"local", "network", "records"}], "recording", "count"}

    linked = Linked(cfg)          the window of each program has one
    linked.saves_to(folders, records)
    linked.folders()              those of the others that can be read from here
    linked.recording()            one of the others records: nothing is read from its disk meanwhile
    linked.close()

- While one of them records, nothing at all is read from any of them: they record together, and their disks are for the raw data. Record tells it
  when it is pressed, before the first image is taken.
- Files are only read, through the shared folders of Windows. pyRIS shares no folder itself: one that is not shared is told, see words().
- What was entered on this computer about the save folder of another one (shared.enter_saves) counts in place of what that one tells, at once.
- Everything that asks a disk or a server is done in threads of its own. All calls return at once.
- Programs with simulated devices neither tell nor look: they must not be mixed up with the recordings of the lab.
"""

from __future__ import annotations

import json
import os
import re
import socket
import sys
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path, PureWindowsPath

from . import helpers, shared
from .config import resolve_path, rig_name
from .files import recording_folders
from .savefile import read_bytes, write_bytes

LOOK_S = 0.2
TELL_S = 2.0  # so often a program that records says so again
SILENT_S = 15.0  # one that says nothing new for so long does not record any more: it was ended by force
UNSURE_S = 10.0  # without news from the common folder for so long nobody knows whether the others record
WANTED_S = 5.0  # the common folder is only read while somebody asks
AGAIN_S = 30.0  # a folder is tried again
KEEP_DAYS = 180


# ------------------------------------------------------------------ how a folder is called on the other computers
def network_path(folder: str, shares: dict, drives: dict, computer: str) -> str:
    """shares: name -> folder on this computer; drives: letter with colon -> network folder. Empty: it cannot be reached from outside."""
    path = PureWindowsPath(folder)
    if path.drive.startswith("\\\\"):
        return str(path)
    if far := drives.get(path.drive.upper()):
        return str(PureWindowsPath(far + "\\", *path.parts[1:]))
    found = [(len(top.parts), name, top) for name, top in ((n, PureWindowsPath(p)) for n, p in shares.items()) if path.is_relative_to(top)]
    if not found:
        return ""
    _, name, top = max(found)
    return str(PureWindowsPath(f"\\\\{computer}\\{name}\\", path.relative_to(top)))


def windows_shares() -> dict:
    """name -> folder, of the folders that somebody has shared on this computer. Those that Windows makes for administrators (C$) are not among them."""
    import winreg
    out = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\LanmanServer\Shares") as key:
            for i in range(winreg.QueryInfoKey(key)[1]):
                name, lines, kind = winreg.EnumValue(key, i)
                if kind == winreg.REG_MULTI_SZ:
                    about = dict(line.split("=", 1) for line in lines if "=" in line)
                    if re.match(r"[A-Za-z]:\\", about.get("Path", "")):  # not a printer
                        out[name] = about["Path"]
    except OSError:
        pass  # nothing was ever shared
    return out


def windows_drive(letter: str) -> str:
    """The network folder behind a drive letter (Z:), or an empty text."""
    import ctypes
    text, length = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
    return text.value if ctypes.WinDLL("mpr").WNetGetConnectionW(letter, text, ctypes.byref(length)) == 0 else ""


def from_outside(folder) -> str:
    """How the other computers reach this folder. Empty: they cannot."""
    if sys.platform != "win32":
        return ""
    folder = os.path.abspath(folder)
    letter = PureWindowsPath(folder).drive.upper()
    return network_path(folder, windows_shares(), {letter: windows_drive(letter)} if len(letter) == 2 else {}, socket.gethostname())


# ------------------------------------------------------------------ the others
@dataclass(frozen=True)
class Place:
    """A folder of another program."""
    computer: str
    setup: str
    local: str  # as it is called there
    path: str  # as it is called here, empty: it is not shared
    records: bool  # the details of the recordings, and not their raw data


def as_entered(places, entered: dict, computer: str) -> list[Place]:
    """entered: setup -> its save folder as this computer reaches it. The folders in it are found there too, such as that of the details. A setup that has
    not told anything has this one folder."""
    out, first = [], {}
    for p in places:
        base = first.setdefault((p.computer, p.setup), PureWindowsPath(p.local))
        there = PureWindowsPath(p.local)
        if p.setup in entered and p.computer != computer and there.is_relative_to(base):
            p = replace(p, path=str(Path(entered[p.setup], *there.relative_to(base).parts)))
        out.append(p)
    told = {p.setup for p in places}
    return out + [Place(setup, setup, "", folder, False) for setup, folder in entered.items() if setup not in told]


def common_folder(cfg: dict) -> Path | None:
    """Where the programs of a setup say it."""
    name = str(cfg.get("current_stack_id_file") or "").strip()
    file = resolve_path(cfg, name) if name else None
    return file.with_name(f"{file.stem}_computers") if file else None


def team(cfg: dict) -> dict:
    """setup -> what it is called, of the other machines that record together with this one, as the rig files say it."""
    from .. import rigs
    try:
        where, setups = shared.of(cfg), rigs.setups()
    except (OSError, ValueError):  # a wrong rig file: the start window says so
        return {}
    setup, own = setups.get(where.main) if where else None, {rig_name(cfg), rig_name(cfg).split(" ")[0]}
    return {m.opens: m.words for m in (setup.machines if setup else ()) if m.opens not in own}


# ------------------------------------------------------------------ for the window in which their folders are entered
@dataclass(frozen=True)
class Other:
    """Another program of the setup, for the user."""
    setup: str
    words: str  # Aux, or its name
    computer: str = ""  # empty: not known
    local: str = ""  # its save folder as it is called there. Empty: it has not told it yet
    network: str = ""  # the same from outside, as that computer says. Empty: it is not shared
    records: bool = False  # it records now

    @property
    def example(self) -> str:
        """How its folder is most likely called here."""
        return self.network or f"\\\\{self.computer or 'computer'}\\{PureWindowsPath(self.local).name or 'shared folder'}"


def others(cfg: dict) -> list[Other]:
    """Asks a server: in a thread."""
    from .. import rigs
    here, own, told = socket.gethostname().lower(), rig_name(cfg), {}
    folder = common_folder(cfg)
    try:
        files = sorted(((e.stat().st_mtime, e.path) for e in os.scandir(folder) if e.name.endswith(".json")) if folder else ())
    except OSError:  # nobody has said anything yet, or the server is away
        files = []
    for when, file in files:  # the newest last: it counts
        if time.time() - when > KEEP_DAYS * 86400:
            continue
        try:
            said = json.loads(read_bytes(file).decode("utf-8"))
            raw = next((f for f in said["folders"] if not f["records"]), {"local": "", "network": ""})
            told[str(said["setup"])] = str(said["computer"]), str(raw["local"]), str(raw["network"]), bool(said["recording"]) and abs(time.time() - when) < 60
        except (OSError, ValueError, KeyError, TypeError):  # being written
            continue
    names, out = team(cfg), []
    for setup in dict.fromkeys((*names, *told)):
        computers = [told[setup][0]] if setup in told else list(rigs.computers_of(setup))
        if setup != own and here not in [c.lower() for c in computers]:
            out.append(Other(setup, names.get(setup, setup), computers[0].upper() if computers else "", *told.get(setup, ("", "", "", False))[1:]))
    return out


def wrong(cfg: dict, other: Other, folder: str) -> str:
    """Why this cannot be its save folder. Empty: it can."""
    path = PureWindowsPath(folder)
    if not (path.is_absolute() or Path(folder).is_absolute()):
        return f"Enter the whole path, for example {other.example}"
    own = [PureWindowsPath(f) for f in recording_folders(cfg)] if str(cfg.get("save_folder") or "").strip() else []
    if path in own or other.local and path == PureWindowsPath(other.local) and not path.drive.startswith("\\\\"):
        return f"{folder} is a folder on this computer. Enter it as this computer reaches the other one, for example {other.example}"
    return ""


def state(other: Other, entered: str = "") -> tuple[str, str]:
    """(status kind, words) of its save folder. Asks that computer, unless it records: in a thread."""
    path = entered or other.network
    if not path:
        return ("warning", f"{other.local} is not shared there. Share it in Windows on that computer, to read only is enough. If it is shared already, "
                "enter its path here.") if other.local else ("idle", "Has not said yet where it saves. Start pyRIS there once, or enter its save folder here.")
    if other.records:
        return "idle", "It records now, so its folder is not looked at"
    try:
        with os.scandir(path) as entries:
            next(entries, None)
    except OSError:
        return "error", f"{path} cannot be reached. Is the computer on, is the folder shared, and may your Windows user read it?"
    if not other.local:
        return "ok", f"{path} can be read. That computer has not said anything itself yet, so its files are read also while it records."
    return "ok", f"{path} can be read" if entered else f"Found by itself: {path}"


class Linked:
    def __init__(self, cfg: dict, simulated: bool = False):
        self.folder = None if simulated else common_folder(cfg)
        self.computer = socket.gethostname()
        self._file = re.sub(r"[^\w-]+", "-", self.computer) + "_" + re.sub(r"[^\w-]+", "-", rig_name(cfg)) + ".json"
        self._setup = rig_name(cfg)
        self._own: tuple = ()
        self._told, self._told_at, self._count = None, 0.0, 0
        self.cfg, self._team = cfg, None  # the other machines of the setup, once they are asked for
        self._said: list[Place] = []  # as the others tell it
        self._places: list[Place] = []  # with what was entered here
        self._away = False  # the common folder could not be read
        self._counts: dict[str, tuple] = {}  # file: (count, when it was new, says that it records, computer)
        self._news, self._wanted = float("-inf"), time.monotonic()  # the first look is at the start
        self._answers: dict[str, tuple[bool, float]] = {}  # folder: it can be read, when it was tried
        self._trying: set[str] = set()
        self._end, self._wake, self._thread = threading.Event(), threading.Event(), None

    # -------------------------------------------------------------- return at once
    def saves_to(self, folders, records=()) -> None:
        """Where this program saves now. To be called again and again: a change is told to the others."""
        self._own = tuple((str(f), False) for f in dict.fromkeys(map(str, folders))) + tuple((str(f), True) for f in records)
        if self.folder is not None and self._thread is None:
            self._thread = threading.Thread(target=self._run, name="linked computers", daemon=True)
            self._thread.start()
            helpers.when_one_begins(self._wake.set)

    def folders(self) -> list[Path]:
        """Of the other programs, those that answer."""
        self._wanted = time.monotonic()
        return [Path(p) for p in dict.fromkeys(p.path for p in self._places if self._answers.get(p.path, (False,))[0])]

    def places(self) -> tuple:
        """All that the others have said last, also what cannot be reached from here."""
        return tuple(self._places)

    def known(self) -> bool:
        """There are other computers."""
        return any(p.computer != self.computer for p in self._places)

    def far(self, folder) -> bool:
        """It is one of these folders, or in one, on another computer."""
        return any(Path(folder).is_relative_to(p.path) for p in self._places if p.path and p.computer != self.computer)

    def records_of(self, folder) -> Path | None:
        """Where the program that saves its movies into this folder has the details of them."""
        setup = next(((p.computer, p.setup) for p in self._places if p.path and not p.records and Path(p.path) == Path(folder)), None)
        return next((Path(p.path) for p in self._places if p.path and p.records and (p.computer, p.setup) == setup
                     and self._answers.get(p.path, (False,))[0]), None)

    def recording(self) -> bool:
        """One of the other computers records, or nobody can say whether they do: none of them is read."""
        now, self._wanted = time.monotonic(), time.monotonic()
        there = {p.computer for p in self._places if p.computer != self.computer and self._answers.get(p.path, (False,))[0]}
        return bool(there) and (now - self._news > UNSURE_S or bool(self._recording_ones() - {self.computer}))

    def words(self) -> tuple[str, str, str]:
        """(status kind, words, more of them) about the other computers. Empty: there are none."""
        far = [p for p in self._places if p.computer != self.computer]
        if not far:
            return "", "", ""
        if self._away and time.monotonic() - self._news > UNSURE_S:
            return "warning", "Nothing is read", f"{self.folder.parent} cannot be reached, so nobody knows whether the other computers record."
        lines, computers, recording = [], list(dict.fromkeys(p.computer for p in far)), self._recording_ones()
        good = [c for c in computers if any(p.computer == c and self._answers.get(p.path, (False,))[0] for p in far)]
        bad = False
        for p in far:
            if not p.path:
                lines.append(f"{p.computer}: {p.local} is not shared. Share this folder in Windows there, to read only is enough.")
            elif p.path not in self._answers:
                lines.append(f"{p.computer}: {p.path} is being looked for.")
            elif not self._answers[p.path][0]:
                lines.append(f"{p.computer}: {p.path} cannot be reached. Is the computer on, and may your Windows user read this folder?")
            else:
                lines.append(f"{p.computer}: {p.path}")
                continue
            bad = bad or not p.records and (not p.path or p.path in self._answers)
        now = [c for c in computers if c in recording]
        text = f"{', '.join(now)} records: nothing is read" if now else "Some files cannot be read" if bad else \
            f"Also from {', '.join(good)}" if good else ""
        return ("busy" if now else "warning" if bad else "idle") if text else "", text, "\n".join(dict.fromkeys(lines))

    def close(self) -> None:
        helpers.no_longer(self._wake.set)
        self._end.set()
        self._wake.set()

    # -------------------------------------------------------------- in its thread
    def _recording_ones(self) -> set[str]:
        now = time.monotonic()
        return {computer for _, since, says, computer in list(self._counts.values()) if says and now - since < SILENT_S}

    def _run(self) -> None:
        while True:
            self._wake.wait(LOOK_S)
            self._wake.clear()
            last = self._end.is_set()
            here = helpers.recording() and not last
            try:
                self._tell(here)
                if last:
                    return
                if not here and time.monotonic() - self._wanted < WANTED_S:
                    self._look()
            except (OSError, ValueError):  # the server is away: the recordings do not depend on it
                self._away = True
                if last:
                    return

    def _tell(self, recording: bool) -> None:
        now, says = time.monotonic(), (self._own, recording)
        if says == self._told and not (recording and now - self._told_at > TELL_S):
            return
        if not self.folder.parent.is_dir():
            return  # never made here: the server is away, or it is another folder
        self._count += 1
        folders = [{"local": f, "network": from_outside(f), "records": records} for f, records in self._own]
        write_bytes(self.folder / self._file, json.dumps({"computer": self.computer, "setup": self._setup, "folders": folders, "recording": recording,
                                                          "count": f"{os.getpid()}-{self._count}"}, indent=1).encode())
        self._told, self._told_at = says, now

    def _entered(self, said) -> dict:
        """Only of this setup: the same pyRIS folder can have others."""
        if self._team is None:
            self._team = set(team(self.cfg))
        return {s: f for s, f in shared.saves().items() if s in self._team or any(p.setup == s for p in said)}

    def _look(self) -> None:
        places, counts, now = [], {}, time.monotonic()
        if not self.folder.is_dir():
            self._places = as_entered(self._said, self._entered(self._said), self.computer)
            raise FileNotFoundError(self.folder)
        for e in sorted(os.scandir(self.folder), key=lambda e: e.name):
            if not e.name.endswith(".json") or e.name == self._file or time.time() - e.stat().st_mtime > KEEP_DAYS * 86400:
                continue
            try:
                told = json.loads(read_bytes(e.path).decode("utf-8"))
                computer, here = str(told["computer"]), str(told["computer"]).lower() == self.computer.lower()
                computer = self.computer if here else computer
                places += [Place(computer, str(told["setup"]), str(f["local"]), str(f["local" if here else "network"]), bool(f["records"]))
                           for f in told["folders"]]
                before = self._counts.get(e.name)
                counts[e.name] = (told["count"], before[1] if before and before[0] == told["count"] else now, bool(told["recording"]), computer)
            except (OSError, ValueError, KeyError, TypeError):
                if e.name in self._counts:  # being written, or gone: what it said last
                    counts[e.name] = self._counts[e.name]
                    places += [p for p in self._said if f"{re.sub(r'[^\w-]+', '-', p.computer)}_{re.sub(r'[^\w-]+', '-', p.setup)}.json" == e.name]
        self._said, places = places, as_entered(places, self._entered(places), self.computer)
        self._counts, self._places, self._news, self._away = counts, places, time.monotonic(), False
        busy = self._recording_ones()
        for p in places:
            if p.path and not busy - {self.computer} and p.path not in self._trying and now - self._answers.get(p.path, (False, float("-inf")))[1] > AGAIN_S:
                self._trying.add(p.path)
                threading.Thread(target=self._try, args=(p.path,), name="folder of a linked computer", daemon=True).start()

    def _try(self, path: str) -> None:
        """A computer that is off can hold this for a while: only its own thread."""
        try:
            with os.scandir(path) as entries:
                next(entries, None)
            there = True
        except OSError:
            there = False
        self._answers[path] = there, time.monotonic()
        self._trying.discard(path)
