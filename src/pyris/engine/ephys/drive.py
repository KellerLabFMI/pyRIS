"""Tetrodes that are moved by hand: how far each one was turned, and how deep it is by that. No Qt in here.

The experimenter turns the screws of the drive on the head and enters the turns here; nothing in pyRIS moves a tetrode. The log belongs to the mouse, not
to the setup, and is in its folder (../mousefolder.py), one file for each day and setup:

  <date>_<setup>_tetrodes.json   what was entered on that day. What was entered on an earlier day is never written again.

The present depth is not stored anywhere: it is the sum of all entries of all days (`Log`). A wrong entry stays in its file, and a later one takes
it back. Each entry of a turn has its way in µm, so a screw that is entered anew later changes no depth of before.

Entries: number, at (time), by (who), kind and
  begin       tetrodes (how many), um_per_turn, depth_um: of all of them when the log begins
  turn        tetrode, turns (above 0: deeper), um
  depth       tetrode, depth_um: this is where it really is, whatever the turns say
  taken back  of (number of the other entry)
"""

from __future__ import annotations

import datetime
import json
import math
import re
import threading
import time
from dataclasses import dataclass
from fractions import Fraction

from ... import drivers
from ..config import resolve_path, rig_name
from ..journal import commands
from ..mousefolder import SUB, Found, MouseFolders
from ..savefile import write_text
from .detectors import channels_of
from .settings import MOST_TETRODES, number, tetrodes

ENDING = "_tetrodes.json"
MOST_TURNS = 20  # at once: more is a typing error
DEEPEST_UM = 20000
AGAIN_S = 10  # until a file that could not be written is tried again
BEGIN, TURN, DEPTH, BACK = "begin", "turn", "depth", "taken back"


def tetrode_name(k: int) -> str:
    """k: from 1. As the detectors for spikes are called."""
    return f"Tetrode {k}"


def electrodes_of(cfg: dict, k: int) -> list[str]:
    """Those that a detector with the name of this tetrode has, otherwise the four in the order of the channels. Empty: not connected."""
    for d in cfg["event_detectors"]:
        if d["kind"] == "spikes" and d["name"] == tetrode_name(k):
            return channels_of(d)
    fours = tetrodes(cfg)
    return fours[k - 1] if k <= len(fours) else []


def read_turns(text: str) -> float:
    """1/8, 1 1/4, 0.25 or 0,25. ValueError if it is no number of turns."""
    m = re.fullmatch(r"(?:(\d+)\s+)?(\d+)/(\d+)|(\d*[.,]?\d+)", text.strip())
    if not m or m[3] is not None and int(m[3]) == 0:
        raise ValueError(f"{text.strip() or 'Nothing'} is no number of turns. For example 1/8, 1 1/4 or 0.25.")
    turns = float(m[4].replace(",", ".")) if m[4] else int(m[1] or 0) + int(m[2]) / int(m[3])
    return number(turns, "The number of turns", 0, MOST_TURNS, above=True)


def turns_words(turns: float) -> str:
    """As a screw is turned: 3 3/8. With a point if it is no sixteenth."""
    f = Fraction(abs(turns)).limit_denominator(16)
    if abs(f - Fraction(abs(turns))) > 1e-6:
        return f"{turns:.3f}".rstrip("0").rstrip(".")
    whole, rest = divmod(f.numerator, f.denominator)
    words = " ".join(w for w in (str(whole) if whole or not rest else "", f"{rest}/{f.denominator}" if rest else "") if w)
    return f"-{words}" if turns < 0 and f else words


@dataclass(frozen=True)
class Tetrode:
    """One of them now."""
    name: str
    turns: float = 0.0  # since the log began
    depth_um: float = 0.0
    today: float = 0.0  # turns
    last: datetime.datetime | None = None  # when it was turned


def _when(entry: dict) -> datetime.datetime:
    return datetime.datetime.fromisoformat(entry["at"])


class Log:
    """What follows from all entries of a mouse, in the order in which they were made."""

    def __init__(self, entries: list[dict]):
        self.entries = sorted(entries, key=_when)
        self.back = {e["of"] for e in self.entries if e["kind"] == BACK}  # numbers of those that do not count
        self.counted = [e for e in self.entries if e["kind"] != BACK and e["number"] not in self.back]
        self.begin = next((e for e in self.counted if e["kind"] == BEGIN), None)

    def tetrodes(self, day: datetime.date) -> list[Tetrode]:
        if self.begin is None:
            return []
        names = [tetrode_name(k) for k in range(1, self.begin["tetrodes"] + 1)]
        turns, today, depth, last = dict.fromkeys(names, 0.0), dict.fromkeys(names, 0.0), dict.fromkeys(names, float(self.begin["depth_um"])), {}
        for e in self.counted:
            if (name := e.get("tetrode")) not in turns:
                continue
            if e["kind"] == TURN:
                turns[name] += e["turns"]
                depth[name] += e["um"]
                last[name] = _when(e)
                if last[name].date() == day:
                    today[name] += e["turns"]
            else:
                depth[name] = float(e["depth_um"])
        return [Tetrode(n, turns[n], depth[n], today[n], last.get(n)) for n in names]


@commands(name="tetrodes", but=("look", "record", "table", "save_again", "close", "is_of"))
class Drive:
    """The log of the mouse that is open. Files are written in threads: the window and a recording never wait for a disk."""

    def __init__(self, cfg: dict, tell, host=None):
        self.cfg, self.tell, self.host = cfg, tell, host
        self.setup = re.sub(r"[^A-Za-z0-9-]+", "-", rig_name(cfg) or "setup")
        self.test = drivers.is_simulated(cfg, "electrodes")
        self.mouse = self.user = ""
        self.server = True  # False: it did not answer when the mouse was opened, so entries of other computers may be missing
        self.log = Log([])
        self.changes = 0  # counts what the window has to draw anew
        self.error = ""  # why the last entries are not on the disk
        self._files: MouseFolders | None = None
        self._days: dict[str, list[dict]] = {}  # name of the file -> its entries
        self._unsaved: set[tuple] = set()  # (user, mouse, name of the file)
        self._kept: dict[tuple, list[dict]] = {}  # what is to be written there, also of a mouse that is not open any more
        self._lock, self._writing, self._tried = threading.Lock(), threading.Lock(), 0.0

    @property
    def on(self) -> bool:
        return bool(self.cfg["tetrode_drive"]["on"])

    # ------------------------------------------------------------------ the folder of the mouse
    @property
    def folders(self) -> MouseFolders:
        if self._files is None:
            cfg = self.cfg
            if self.test:  # never beside real mice
                folder = resolve_path(cfg, cfg["test_mouse_folder"])
                server, local = folder / "server", folder / "this_computer"
                server.mkdir(parents=True, exist_ok=True)
            else:
                own = str(cfg["mouse_folder"]).strip()
                of = cfg if own or self.host is None else self.host.cfg
                named = str(of.get("mouse_folder") or "").strip()
                server, local = resolve_path(of, named) if named else None, resolve_path(cfg, cfg["mouse_folder_local"])
            self._files = MouseFolders(server, local, cfg["mouse_folder_keep_days"], self.tell)
            self._files.start()
        return self._files

    @property
    def used(self) -> bool:
        return self._files is not None

    @property
    def mouse_of_the_program(self) -> str:
        """The mouse ID that is entered in the program around this page. Empty: none, or there is no such program."""
        return str((getattr(self.host.engine, "session", None) or {}).get("mouse_id") or "") if self.host else ""

    def look(self, text: str) -> Found:
        """May wait for the server, as open() does."""
        return self.folders.look(text)

    def open(self, found: Found, user: str) -> None:
        """All entries of all days. The folder of a new mouse is made."""
        f, mouse, there = self.folders, found.mouse, found.server
        if not found.owners:
            f.make(found, user)
            user = found.owners[0]
        self.save_again(now=True)  # or an entry that waits here would not be seen
        try:
            names = set.union(*f.names(user, mouse))
        except (OSError, RuntimeError):
            folder = f.folder(user, mouse)
            names, there = {p.name for p in folder.glob(f"*{ENDING}")}, False
        days = {}
        for name in sorted(n for n in names if n.endswith(ENDING)):
            path = f.fetch(f"{user}/{mouse}/{SUB}/{name}", newest=True)
            try:
                days[name] = json.loads(path.read_text(encoding="utf-8"))["entries"]
                Log(days[name]).tetrodes(datetime.date.today())
            except (ValueError, KeyError, TypeError) as error:  # a depth without this day would be wrong
                raise RuntimeError(f"{path} cannot be read, so the depths are not known: {error}") from error
        with self._lock:
            days.update({name: entries for (u, m, name), entries in self._kept.items() if (u, m) == (user, mouse)})
            self.mouse, self.user, self.server, self._days = mouse, user, there, days
            self._changed()
        f.open = user, mouse

    def leave(self) -> None:
        """No mouse is open. Its entries are saved."""
        with self._lock:
            self.mouse, self.user, self._days, self.server = "", "", {}, True
            self._changed()
        if self._files is not None:
            self._files.open = None

    def _changed(self) -> None:
        self.log = Log([e for entries in self._days.values() for e in entries])
        self.changes += 1

    # ------------------------------------------------------------------ entries
    def begin(self, count: int, um_per_turn: float, depth_um: float = 0.0) -> None:
        """The first entry of a mouse. depth_um: of all of them now."""
        count = int(number(count, "The number of tetrodes", 1, MOST_TETRODES))
        um = number(um_per_turn, "The way of one turn in µm", 0, 5000, above=True)
        depth = number(depth_um, "The depth in µm", -DEEPEST_UM, DEEPEST_UM)
        if self.log.begin:
            raise ValueError(f"The log of {self.mouse} has begun already.")
        self._add([{"kind": BEGIN, "tetrodes": count, "um_per_turn": um, "depth_um": depth}])

    def turn(self, names: list[str], turns: float) -> None:
        """Each of these was turned so far. Below 0: back up."""
        self._check(names)
        if turns == 0 or not abs(number(turns, "The number of turns")) <= MOST_TURNS:
            raise ValueError(f"The number of turns has to be above 0 and at most {MOST_TURNS}.")
        um = float(self.log.begin["um_per_turn"])
        self._add([{"kind": TURN, "tetrode": n, "turns": float(turns), "um": round(turns * um, 3)} for n in names])

    def set_depth(self, names: list[str], depth_um: float) -> None:
        """They are known to be here, whatever the turns say."""
        self._check(names)
        depth = number(depth_um, "The depth in µm", -DEEPEST_UM, DEEPEST_UM)
        self._add([{"kind": DEPTH, "tetrode": n, "depth_um": depth} for n in names])

    def take_back(self, which: str) -> None:
        """The entry with this number was wrong. It stays in the log, but does not count."""
        entry = next((e for e in self.log.counted if e["number"] == which), None)
        if entry is None:
            raise ValueError("This entry does not count already.")
        if entry["kind"] == BEGIN and len(self.log.counted) > 1:
            raise ValueError("Take back the later entries first: they count from this one.")
        self._add([{"kind": BACK, "of": which}])

    def _check(self, names: list[str]) -> None:
        known = [t.name for t in self.log.tetrodes(datetime.date.today())]
        if not known:
            raise ValueError("No mouse is open." if not self.mouse else f"The log of {self.mouse} has not begun yet.")
        if not names:
            raise ValueError("Choose a tetrode.")
        if unknown := [n for n in names if n not in known]:
            raise ValueError(f"{self.mouse} has no {unknown[0]}.")

    def _add(self, entries: list[dict]) -> None:
        if not self.mouse:
            raise ValueError("No mouse is open.")
        with self._lock:
            now = datetime.datetime.now().astimezone()
            if self.log.entries:  # the order counts, also if the clock of the computer was put back
                now = max(now, _when(self.log.entries[-1]))
            name = f"{now:%Y%m%d}_{self.setup}{ENDING}"
            before = self._days.get(name, [])
            by = str(self.cfg.get("_profile") or "").split("/")[0]
            new = [{"number": f"{now:%Y%m%d}-{self.setup}-{len(before) + k}", "at": now.isoformat(timespec="milliseconds"), "by": by, **e}
                   for k, e in enumerate(entries, 1)]
            self._days = {**self._days, name: [*before, *new]}
            where = self.user, self.mouse, name
            self._kept[where] = self._days[name]
            self._unsaved.add(where)
            self._changed()
        threading.Thread(target=self.save_again, kwargs={"now": True}, name="tetrode log", daemon=True).start()

    def save_again(self, now: bool = False) -> bool:
        """Write what is not on the disk yet. The window calls it all the time, so that a disk that was full gets the entries later. True: all is written."""
        if not self._unsaved:
            return True
        if not now:
            if time.monotonic() - self._tried > AGAIN_S and not self._writing.locked():
                self._tried = time.monotonic()
                threading.Thread(target=self.save_again, kwargs={"now": True}, name="tetrode log", daemon=True).start()
            return False
        with self._writing:
            self._tried = time.monotonic()
            for where in sorted(self._unsaved):
                user, mouse, name = where
                entries = self._kept[where]
                try:
                    folder = self.folders.folder(user, mouse)
                    folder.mkdir(parents=True, exist_ok=True)
                    write_text(folder / name, json.dumps({"mouse": mouse, "setup": self.setup, "entries": entries}, indent=1, ensure_ascii=False))
                except OSError as error:
                    if not self.error:
                        self.tell(f"The turns of the tetrodes of {mouse} are not saved yet: {error}. It is tried again.", "ERROR")
                    self.error = str(error)
                    self.changes += 1
                    return False
                with self._lock:
                    if self._kept[where] is entries:  # nothing was entered meanwhile
                        self._unsaved.discard(where)
                        del self._kept[where]
            if self.error:
                self.tell("The turns of the tetrodes are saved again.")
            self.error = ""
            self.changes += 1
            self.folders.changed()
        return not self._unsaved

    # ------------------------------------------------------------------ now
    def table(self) -> list[Tetrode]:
        return self.log.tetrodes(datetime.date.today())

    def is_of(self, mouse: str) -> bool:
        return self.mouse.lower() == mouse.lower()

    def record(self) -> dict | None:
        """For the details of a recording. None: nothing is known, or it is another mouse."""
        if not self.on:
            return None
        mouse, log = self.mouse, self.log
        if log.begin is None or (now := self.mouse_of_the_program) and not self.is_of(now):
            return None
        return {"mouse": mouse, "um_per_turn": log.begin["um_per_turn"], "complete": self.server,
                "tetrodes": [{"name": t.name, "electrodes": electrodes_of(self.cfg, k), "turns": round(t.turns, 4), "depth_um": round(t.depth_um, 1),
                              "last_turned": t.last and t.last.isoformat(timespec="seconds")}
                             for k, t in enumerate(log.tetrodes(datetime.date.today()), 1)]}

    def close(self) -> str:
        """At the end of the program. RuntimeError if an entry would be lost."""
        if not self.save_again(now=True):
            raise RuntimeError(f"Turns of the tetrodes could not be saved: {self.error}")
        if self._files is None:
            return "Not used"
        left = self._files.close(2)
        return f"{left} files are only on this computer; they are copied at the next start" if left else "All files are in place"
