"""Gives the behaviour events: adds, arms and gives them, and writes what was given.

    inputs -> [reader of the recorder] -> triggers/watch.py -> queue -> [valves]

The reader never waits for a valve, and whatever fails here, the recording goes on. An armed event waits in every recording until it is disarmed; between two
recordings nothing is given but by hand. Beside each recording:
  <recording>_events.csv             each event, with times from the start trigger
  <recording>_trigger_<event>.py     the script, if one decided
"""

from __future__ import annotations

import copy
import csv
import io
import queue
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from ... import drivers
from .. import enforced
from ..config import save_overrides
from ..journal import commands
from ..licks.harpboard import bare
from ..licks.settings import OUTPUTS
from ..licks.settings import given as given_by
from ..licks.valves import shares_clock, split_line
from ..triggers.settings import LINK, SCRIPT, SPEED, TRACE, check_values, complete, how_late, with_unit
from ..triggers.watch import Watch
from . import settings as rules
from .settings import EVENT, LAB, LONGEST_MS, PREFIX

HEAD = ("time_s", "event", "line", "open_ms", "trigger_s", "started_by")
TRIGGER, HAND = "trigger", "by hand"


@dataclass
class Given:
    at: float  # samples of the inputs since the start of listening, when the board was told
    key: str
    name: str
    line: str
    ms: float
    trigger: float | None  # its time from the start trigger of the first file of the recording
    by: str
    since: int  # the sample of that start trigger


class Journal:
    """Since the start of listening."""

    def __init__(self):
        self.given: list[Given] = []
        self.rules: list[list] = []  # [first sample, last or None, key, name, rule in words, script]

    def of(self, first: int, last: int) -> tuple[list[Given], list[list]]:
        return [g for g in list(self.given) if first <= g.at < last], [r for r in list(self.rules) if r[0] < last and (r[1] is None or r[1] > first)]


@commands(but=("added", "keys", "name", "wired", "settings", "problems", "state", "busy", "listen", "feed", "feed_link", "link_begins", "ended", "save_part", "clash", "trigger", "traces", "latest", "how_late"), name="events")
class BehaviourEvents:
    def __init__(self, engine):
        self.e, self.cfg = engine, engine.cfg
        self.there = self.cfg["hardware"].get("valves", drivers.NONE) != drivers.NONE
        self.valves = None
        self.armed: set[str] = set()
        self.journal = Journal()
        self.counts: dict[str, int] = {}  # in this recording or the last one
        self.delays_ms: dict[str, deque] = {}  # from the trigger to the call of the board
        self._watches: dict[str, Watch | None] = {}
        self._pos = self._seen = 0
        self._seen_at, self._rate = 0.0, 1.0
        self._since: int | None = None
        self._lock = threading.RLock()  # the reader takes it with every block: only for moments
        self._commands = threading.RLock()  # these may take longer
        self._gives: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ what there is
    def keys(self) -> list[str]:
        return [*LAB, *(k for k, o in self.cfg["own_events"].items() if o)]

    def name(self, key: str) -> str:
        return LAB.get(key) or self.cfg["own_events"][key]["name"]

    def wired(self, key: str) -> dict:
        """line, longest_ms"""
        return self.cfg["valves"][key] if key in LAB else self.cfg["own_events"][key]

    def added(self) -> list[str]:
        keys = self.keys()
        return [k for k in dict.fromkeys(self.cfg["behaviour_events"]["added"]) if k in keys]

    def settings(self, key: str) -> dict:
        s = self.cfg["behaviour_events"]["set"].get(key) or {}
        return {**EVENT, **s, "trigger": self._ball({**complete(EVENT["trigger"]), **(s.get("trigger") or {})})}

    def _ball(self, t: dict) -> dict:
        """The way of the ball for one volt: without a number of the user, that of the VR controller."""
        return self.e.stim._ball(t)

    def trigger(self, key: str) -> dict:
        return self.settings(key)["trigger"]

    def traces(self, source: str = "here") -> list[dict]:
        return self.e.stim.traces(source)

    def latest(self, names, seconds: float, source: str = "here"):
        return self.e.stim.latest(names, seconds, source)

    def _traces_of(self, t: dict) -> list[str]:
        return [c["name"] for c in self.traces("here" if t["starts"] in SPEED else t["source"])]

    def how_late(self, key: str) -> str:
        """What was measured from its trigger to the call of the board, in words."""
        t = self.trigger(key)
        return how_late(self.delays_ms.get(key, ()), t, self.e.stim.late_values(t))

    def busy(self) -> bool:
        """Settings that the running recording uses must not change."""
        return self.e.stim.busy()

    def _free(self, key: str = "") -> None:
        if key and key not in self.keys():
            raise ValueError(f"There is no event {key}.")
        if self.busy():
            raise RuntimeError("Not while a recording runs.")

    # ------------------------------------------------------------------ choice and settings
    def add(self, key: str) -> None:
        self._free(key)
        if key not in self.added():
            self.cfg["behaviour_events"]["added"] = [*self.added(), key]

    def take_off(self, key: str) -> None:
        """Off the page. Its settings and its line stay."""
        self._free(key)
        self.disarm(key)
        self.cfg["behaviour_events"]["added"] = [k for k in self.added() if k != key]

    def change(self, key: str, **values) -> None:
        """New settings. It has to be armed again."""
        self._free(key)
        if unknown := [k for k in values if k not in EVENT or k == "trigger"]:
            raise ValueError(f"There is no setting {', '.join(unknown)}.")
        self.disarm(key)
        self._keep(key, **values)

    def set_trigger(self, key: str, **values) -> None:
        self._free(key)
        check_values(values)
        self.disarm(key)
        s = self.cfg["behaviour_events"]["set"].get(key) or {}
        values = with_unit(values, self.traces(values.get("source") or self.trigger(key)["source"]))
        self._keep(key, trigger={**EVENT["trigger"], **(s.get("trigger") or {}), **values})

    def _keep(self, key, **values) -> None:
        kept = self.cfg["behaviour_events"]["set"]
        kept[key] = {**copy.deepcopy(EVENT), **(kept.get(key) or {}), **values}

    def set_line(self, key: str, line: str) -> None:
        """Of the setup, kept for the next start. ValueError if the board could not time it."""
        self._free(key)
        line = line.strip()
        self.disarm(key)
        if key in LAB:
            self.e.training.set_line(key, line)
            return
        if line:
            split_line(line)
            if other := self._same_line(key, line):
                raise ValueError(f"{line} is the line of {other}.")
        self._keep_own(key, {**self.wired(key), "line": line})

    def _same_line(self, key: str, line: str) -> str:
        """Which other event or output of the training has it."""
        wired = [(k, OUTPUTS[k], o["line"]) for k, o in self.cfg["valves"].items()] + [(k, o["name"], o["line"]) for k, o in self.cfg["own_events"].items() if o]
        return next((name for k, name, used in wired if k != key and bare(used) == bare(line)), "")

    # ------------------------------------------------------------------ events of the user
    def _keep_own(self, key: str, what: dict | None) -> None:
        enforced.allow(self.cfg, {"own_events": {**self.cfg["own_events"], key: what}})
        self.cfg["own_events"][key] = what
        save_overrides(self.cfg, {"own_events": copy.deepcopy(self.cfg["own_events"])})

    def _check_name(self, key: str, name: str) -> str:
        name = str(name).strip()
        if not name or len(name) > 30 or any(ch in name for ch in ',;"\r\n/\\'):
            raise ValueError("Enter a name of 30 letters at most, without commas, quotation marks or slashes.")
        if name.lower() in (self.name(k).lower() for k in self.keys() if k != key):
            raise ValueError(f"There is an event {name} already.")
        return name

    def create(self, name: str = "") -> str:
        """A new event with a line of its own. Returns its key."""
        self._free()
        taken = {self.name(k).lower() for k in self.keys()}
        name = self._check_name("", name or next(n for n in (f"Event {i}" for i in range(1, 10000)) if n.lower() not in taken))
        key = next(k for k in (f"{PREFIX}{i}" for i in range(1, 10000)) if not self.cfg["own_events"].get(k))
        self.cfg["behaviour_events"]["set"].pop(key, None)
        self._keep_own(key, {"name": name, "line": "", "longest_ms": LONGEST_MS})
        self.add(key)
        return key

    def edit(self, key: str, name: str, longest_ms: float) -> None:
        self._free(key)
        self._only_own(key)
        if not 0 < float(longest_ms) <= 60000:
            raise ValueError("The longest opening has to be above 0 and at most 60,000 ms.")
        name = self._check_name(key, name)
        self.disarm(key)
        self._keep_own(key, {**self.wired(key), "name": name, "longest_ms": float(longest_ms)})

    def remove(self, key: str) -> None:
        """Delete an event that was made here, with its line."""
        self._free(key)
        self._only_own(key)
        self.take_off(key)
        self.cfg["behaviour_events"]["set"].pop(key, None)
        self._keep_own(key, None)

    def _only_own(self, key: str) -> None:
        if key in LAB:
            raise ValueError(f"{self.name(key)} belongs to pyRIS and cannot be changed.")

    # ------------------------------------------------------------------ may it be given?
    def problems(self, key: str) -> list[str]:
        s, wired = self.settings(key), self.wired(key)
        out = rules.problems(self.name(key), wired, s, self.cfg, self._traces_of(s["trigger"]))
        if not self.there:
            out.append("This setup has no board with timed outputs (Settings, Training).")
        elif drivers.is_simulated(self.cfg, "valves") and not self.e.simulated:
            out.append("The board with the timed outputs is only simulated, the recorder's is not (Settings, Training).")
        if wired["line"].strip() and not out:
            out += self._clashes(key, wired["line"])
        return out

    def _clashes(self, key: str, line: str) -> list[str]:
        """A line belongs to one part of the program, and port0 of a board has one clock."""
        out = [f"{line} is the line of {other}."] if (other := self._same_line(key, line)) else []
        stim, training = self.e.stim, self.e.training
        for k in stim.keys():
            for used in stim.lines(k).values():
                if bare(used) == bare(line):
                    out.append(f"{line} is the line of {stim.modules[k].name} (page {stim.modules[k].page}).")
                elif k in stim.armed and _same_clock(used, line):
                    out.append(f"{stim.modules[k].name} is armed on port0 of the same board, which has one clock for all its lines. Use a counter output, such as Dev1/ctr0.")
        run = training.run
        if run is not None:
            for used in (run.s["outputs"][o]["line"] for o in given_by(run.s)):
                if bare(used) == bare(line) or _same_clock(used, line):
                    out.append(f"The training that runs uses {used}.")
        return out

    def clash(self, line: str) -> str:
        """For the other users of lines: which armed event has this line or its clock, or an empty text."""
        for k in self.armed:
            used = self.wired(k)["line"]
            if bare(used) == bare(line) or _same_clock(used, line):
                return self.name(k)
        return ""

    def state(self, key: str) -> tuple[str, str]:
        """(status kind, words) for the page."""
        if key not in self.armed:
            problems = self.problems(key)
            return ("warning", problems[0]) if problems else ("warning", "Not armed")
        w, n = self._watches.get(key), self.counts.get(key, 0)
        if self.busy():
            return "active", f"Given {n} time{'s' * (n != 1)}" + (f", {w.left_out} left out" if w is not None and w.left_out else "")
        return ("ok", "Armed, waits for a recording") if w is not None and w.ready else ("busy", "Its trigger is made ready") if self.e.listening else ("ok", "Armed")

    @property
    def looks(self) -> bool:
        """It looks for triggers, so the samples should come quickly."""
        return bool(self._watches)

    # ------------------------------------------------------------------ arming
    def arm(self, key: str) -> None:
        self._free(key)
        if problems := self.problems(key):
            raise ValueError(f"{self.name(key)} cannot be armed. " + " ".join(problems))
        with self._commands:
            self._use({*self.armed, key})
        self.e._msg(f"{self.name(key)} is armed: {rules.words(self.settings(key))}.")

    def disarm(self, key: str) -> None:
        if key in self.armed:
            self._free()
            with self._commands:
                self._use(self.armed - {key})
            self.e._msg(f"{self.name(key)} is no longer armed.")

    def _use(self, keys: set) -> None:
        """The lines of these events from now on, all low."""
        lines = [self.wired(k)["line"].strip() for k in sorted(keys)]
        try:
            if lines:
                self._connect(lines)
            elif self.valves is not None:
                self.valves.stop()
        except Exception:
            self._forget()
            raise
        with self._lock:
            old = self._watches
            self.armed = set(keys)
            self._watches = {k: old.get(k) for k in keys}
            for k, w in old.items():
                if k not in keys and w is not None:
                    w.end()
            self._note_rules()

    def _connect(self, lines) -> None:
        if self.valves is None:
            self.valves, label, _ = drivers.connect(self.cfg, "valves")
            self.valves.tell = self.e._msg
            self.e._msg(f"Behaviour events: {label} is connected.")
        self.valves.use(lines)
        if self._thread is None:
            self._thread = threading.Thread(target=self._valve_loop, name="behaviour events", daemon=True)
            self._thread.start()

    def _forget(self) -> None:
        """Nothing is armed any more."""
        with self._lock:
            for w in self._watches.values():
                if w is not None:
                    w.end()
            self.armed, self._watches = set(), {}
            self._note_rules()

    def _note_rules(self) -> None:
        """With the lock: from this sample on these rules hold."""
        going = {r[2]: r for r in self.journal.rules if r[1] is None}
        for key, r in going.items():
            if key not in self.armed:
                r[1] = self._pos
        for key in self.armed - set(going):
            s = self.settings(key)
            self.journal.rules.append([self._pos, None, key, self.name(key), rules.words(s), s["trigger"]["script"] if s["trigger"]["starts"] == SCRIPT else ""])

    def stop(self) -> None:
        """No more events, and all their lines low at once. A recording goes on."""
        were = bool(self.armed)
        self._forget()
        with self._commands:
            if self.valves is None:
                return
            try:
                self.valves.stop()
            except Exception as error:
                self.e._msg(f"A valve may be open: {error}. Close the water and the air by hand.", "ERROR")
                raise
        if were:
            self.e._msg("Behaviour events are stopped. None is armed any more.")

    def give(self, key: str) -> None:
        """Once, by hand. In a recording only what is armed."""
        if key in self.armed:
            s = self.settings(key)
            self._gives.put((key, self.wired(key)["line"].strip(), float(s["ms"]), None, HAND))
            return
        self._free(key)
        s = self.settings(key)
        s["trigger"] = {**s["trigger"], "starts": "recording", "most": 1}  # what is wrong with its trigger does not matter now
        wired = self.wired(key)
        if problems := [*rules.problems(self.name(key), wired, s, self.cfg), *(self._clashes(key, wired["line"]) if wired["line"].strip() else [])]:
            raise ValueError(" ".join(problems))
        with self._commands:
            self._connect([self.wired(k)["line"].strip() for k in sorted({*self.armed, key})])
            self._gives.put((key, wired["line"].strip(), float(s["ms"]), None, HAND))

    def close(self) -> None:
        """Raises if a line may be high."""
        try:
            self.stop()
        finally:
            self._gives.put(None)
            if self._thread is not None:
                self._thread.join(timeout=10)
            valves, self.valves, self._thread = self.valves, None, None
            if valves is not None:
                valves.close()

    # ------------------------------------------------------------------ in the thread that reads the inputs
    def listen(self) -> None:
        """The samples are counted from 0 again, and the channels may be others."""
        with self._lock:
            self._pos, self._since, self.journal = 0, None, Journal()
            for key, w in self._watches.items():
                if w is not None:
                    w.end()
                self._watches[key] = None
            self._note_rules()
        for key in sorted(self.armed):
            if why := self.problems(key):
                self.stop()
                self.e._msg(f"{self.name(key)}: {why[0]}", "WARN")
                break

    def feed(self, block, rate: float, since: int | None) -> None:
        """All inputs, in turn. since: the sample at which the recording began, None: none runs. Never raises."""
        try:
            with self._lock:
                first, self._pos = self._pos, self._pos + len(block)  # at once: whatever fails here, the samples are counted
                self._rate, self._seen, self._seen_at = rate, self._pos, time.perf_counter()
                if since is not None and since != self._since:
                    self.counts = dict.fromkeys(self.armed, 0)
                self._since = since
                for key, w in list(self._watches.items()):
                    if not self._far(key):
                        if w is None:
                            w = self._watches[key] = self._waiting(key, rate)
                        w.feed(block, first, since)
        except Exception as error:
            threading.Thread(target=self._failed, args=(error,), name="behaviour events failed", daemon=True).start()

    def _far(self, key: str) -> bool:
        """The recorder of another computer has its trace."""
        t = self.trigger(key)
        return t["source"] == LINK and t["starts"] in (TRACE, SCRIPT)

    def link_begins(self) -> None:
        """The other computer counts its samples from 0 again."""
        with self._lock:
            for key, w in self._watches.items():
                if w is not None and self._far(key):
                    w.end()
                    self._watches[key] = None

    def feed_link(self, block, first: int, since: int | None) -> None:
        """Samples of the recorder of another computer. In its recording it is the same start trigger."""
        with self._lock:
            for key, w in list(self._watches.items()):
                if self._far(key):
                    if w is None:
                        w = self._watches[key] = self._waiting(key, self.e.link.rate)
                    w.feed(block, first, since if self._since is not None else None)

    def _waiting(self, key: str, rate: float) -> Watch:
        t, name = self.trigger(key), self.name(key)
        names, live = self.e.stim.names(t)
        return Watch(t, self.cfg, names, rate, self._lock, lambda sample, seconds: self._found(key, sample, seconds),
                     lambda why: self._script_ended(key, why), lambda words: self.e._msg(f"The trigger script of {name} says: {words}"), live=live)

    def _found(self, key: str, sample: float, seconds: float) -> None:
        """With the lock. Also in the thread of a script."""
        self._gives.put((key, self.wired(key)["line"].strip(), float(self.settings(key)["ms"]), (sample, seconds, self._since), TRIGGER))

    def _script_ended(self, key: str, why: str) -> None:
        """The other events go on."""
        with self._lock:
            self.armed.discard(key)
            self._watches.pop(key, None)
            self._note_rules()
        self.e._msg(f"The trigger script of {self.name(key)}: {why} {self.name(key)} is no longer armed.", "ERROR")

    def ended(self) -> None:
        """Listening has stopped: nothing is seen any more."""
        with self._lock:
            self._since = None

    # ------------------------------------------------------------------ valves
    def _now(self) -> float:
        """In samples of the inputs."""
        return self._seen + (time.perf_counter() - self._seen_at) * self._rate if self._seen_at else 0.0

    def _valve_loop(self) -> None:
        while (item := self._gives.get()) is not None:
            key, line, ms, trigger, by = item
            if by == TRIGGER and key not in self.armed:
                continue
            try:
                if not self.valves.give(line, ms):
                    continue
            except Exception as error:
                self._failed(error)
                continue
            with self._lock:
                now = self._now()
                self.journal.given.append(Given(now, key, self.name(key), line, ms, trigger and trigger[1], by, trigger[2] if trigger else 0))
                self.counts[key] = self.counts.get(key, 0) + 1
                if self._since is not None:
                    self.e.outside.given(self.name(key), (now - self._since) / self._rate)
                if trigger is not None:
                    late = self.e.link.since(trigger[0]) if self._far(key) else (now - trigger[0]) / self._rate
                    self.delays_ms.setdefault(key, deque(maxlen=200)).append(1000 * late)

    def _failed(self, error) -> None:
        were = bool(self.armed)
        self._forget()
        if were:
            self.e._msg(f"The behaviour events were stopped: {error or type(error).__name__}", "ERROR")
        try:
            if self.valves is not None:
                self.valves.stop()
        except Exception as again:
            self.e._msg(f"A valve may be open: {again}. Close the water and the air by hand.", "ERROR")

    # ------------------------------------------------------------------ files
    @staticmethod
    def save_part(journal: Journal, path: Path, first: int, last: int, rise: int, rate: float) -> str:
        """What was given during a recording, beside its file. Returns the rules, or an empty text if no event was armed or given."""
        given, held = journal.of(first, last)
        if not given and not held:
            return ""
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\n")
        w.writerow(HEAD)
        for g in given:
            w.writerow((f"{(g.at - rise) / rate:.4f}", g.name, g.line, f"{g.ms:g}", "" if g.trigger is None else f"{g.trigger - (rise - g.since) / rate:.4f}", g.by))
        path.with_name(f"{path.name}_events.csv").write_text(out.getvalue(), encoding="utf-8", newline="")
        for _, _, key, _, _, script in held:
            if script:
                path.with_name(f"{path.name}_trigger_{key}.py").write_text(script, encoding="utf-8", newline="")
        return " | ".join(dict.fromkeys(f"{name}: {rule}" for _, _, _, name, rule, _ in held)) or "by hand"


def _same_clock(a: str, b: str) -> bool:
    """Both on port0 of the same board, or on another board that opens one line at a time."""
    if shares_clock(a, b):
        return True
    a, b = bare(a), bare(b)
    return "/port0/" in a and "/port0/" in b and a.split("/")[0] == b.split("/")[0]
