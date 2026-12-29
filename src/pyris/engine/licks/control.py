"""The training of one mouse: starts and stops it, opens the valves, counts, and writes what happened.

    inputs -> [reader of the recorder] -> task.py -> queue -> [valves]
                                                  -> queue -> [file]

The reader never waits for a valve or a disk, and whatever fails here, the recording goes on. The training is not tied to recordings: it runs from Start to Stop
while the recorder listens, also between two of them. It writes
  training_<date>_<time>.csv      everything, from Start to Stop
  <recording>_training.csv        the part that falls into a recording, with times from its start trigger
"""

from __future__ import annotations

import copy
import csv
import datetime
import io
import json
import queue
import threading
import time
from pathlib import Path

from ... import drivers
from .. import enforced
from ..config import save_overrides
from .harpboard import bare
from .settings import OUTPUTS, SPOUTS, given, joined, output_problem, problems, words
from .task import Event, Task
from .valves import is_counter, split_line

HEAD = ("time_s", "event", "trial", "kind", "which", "why")
FLUSH_S = 30.0  # at most


class Journal:
    """What happened since the start of listening."""

    def __init__(self):
        self.events: list[Event] = []
        self.runs: list[list] = []  # [first sample, last or None, the rule in words]

    def of(self, first: int, last: int) -> tuple[list[Event], str]:
        """(events of these samples, the rules that held then)"""
        rules = [rule for a, b, rule in self.runs if a < last and (b is None or b > first)]
        return [e for e in list(self.events) if first <= e.at < last], " | ".join(rules)


class Run:
    """One training, from Start to Stop."""

    def __init__(self, s: dict, task: Task, path: Path | None):
        self.s, self.task, self.path = s, task, path
        self.first, self.rate = task.pos, task.rate
        self.began = datetime.datetime.now()
        self.licks = dict.fromkeys(SPOUTS, 0)
        self.given = dict.fromkeys(OUTPUTS, 0)
        self.left_out = 0
        self.kinds: dict[str, dict] = {k["name"]: {"trials": 0} for k in s["kinds"]} if s["starts"] != "none" else {}
        self.last_end = ""
        self.stopped = ""  # why

    def count(self, e: Event) -> None:
        if e.what == "lick":
            self.licks[e.which] += 1
        elif e.what == "give":
            self.given[e.which] += 1
        elif e.what == "left out":
            self.left_out += 1
        elif e.what == "trial":
            self.kinds[e.kind]["trials"] += 1
        elif e.what == "end":
            self.kinds[e.kind][e.which] = self.kinds[e.kind].get(e.which, 0) + 1
            self.last_end = e.which

    @property
    def trials(self) -> int:
        return self.task.trials

    @property
    def water(self) -> int:
        return self.given["water_a"] + self.given["water_b"]


def rows(events, zero: int, rate: float) -> list[tuple]:
    return [(f"{(e.at - zero) / rate:.4f}", e.what, e.trial or "", e.kind, OUTPUTS.get(e.which) or SPOUTS.get(e.which) or e.which, e.why) for e in events]


def as_csv(lines) -> str:
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(lines)
    return out.getvalue()


class LickTraining:
    def __init__(self, engine):
        self.e, self.cfg = engine, engine.cfg
        self.there = self.cfg["hardware"].get("valves", drivers.NONE) != drivers.NONE
        self.valves = None
        self.run: Run | None = None
        self.last: Run | None = None  # for its counts, after Stop
        self.journal = Journal()
        self._pos = 0
        self._lock = threading.Lock()  # only for moments: the reader takes it with every block
        self._commands = threading.RLock()  # start, stop, by hand: these may take longer
        self._hand = threading.Event()  # set: stop what is given by hand
        self._hand.set()
        self._hand_thread: threading.Thread | None = None
        self._gives: queue.Queue = queue.Queue()
        self._writes: queue.Queue = queue.Queue()
        self._threads: list[threading.Thread] = []

    @property
    def settings(self) -> dict:
        return self.cfg["lick_training"]

    @property
    def running(self) -> bool:
        return self.run is not None

    @property
    def by_hand(self) -> bool:
        """Valves are tested or flushed."""
        return not self._hand.is_set()

    # ------------------------------------------------------------------ may it start?
    def problems(self) -> list[str]:
        s = joined(self.cfg)
        out = problems(s, [c["name"] for c in self.cfg["channels"]])
        for o in sorted(given(s)):
            if s["outputs"][o]["line"].strip() and not output_problem(o, s["outputs"][o]):
                out += self._line_problems(o)
        return out + self._board_problems()

    def _board_problems(self) -> list[str]:
        if not self.there:
            return ["This setup has no board with timed outputs (Settings, Training)."]
        if drivers.is_simulated(self.cfg, "valves") and not self.e.simulated:
            return ["The board with the timed outputs is only simulated, the recorder's is not (Settings, Training)."]
        return []

    def _line_problems(self, o: str) -> list[str]:
        """A line belongs to one part of the program."""
        line, stim = self.cfg["valves"][o]["line"].strip().strip("/"), self.e.stim
        out = [f"{OUTPUTS[o]}: {line} is used by {event}, a behaviour event that is armed. Disarm it."] if (event := self.e.events.clash(line)) else []
        for key in stim.keys():
            for used in stim.lines(key).values():
                if bare(used) == bare(line):
                    out.append(f"{OUTPUTS[o]}: {line} is the line of {stim.modules[key].name} on the page {stim.modules[key].page}.")
                elif key in stim.armed and not is_counter(line) and used.strip("/").lower().startswith(f"{split_line(line)[0].lower()}/port0/"):
                    out.append(f"{OUTPUTS[o]}: {stim.modules[key].name} is armed on port0 of the same board, which has one clock for all its lines. "
                               "Use a counter output for the valve, or disarm.")
        return out

    # ------------------------------------------------------------------ commands
    def change(self, **values) -> None:
        """Settings at the top level. Not while it runs."""
        if self.running:
            raise RuntimeError("Stop the training first.")
        unknown = set(values) - set(self.settings)
        if unknown:
            raise ValueError(f"There is no setting {', '.join(sorted(unknown))}.")
        self.settings.update(copy.deepcopy(values))

    def set_line(self, output: str, line: str) -> None:
        """Of the setup, kept for the next start. ValueError if the board could not time it."""
        if self.running or self.by_hand:
            raise RuntimeError("Stop the training first.")
        line = line.strip()
        if line:
            split_line(line)
        for other, o in self.cfg["valves"].items():
            if line and other != output and bare(o["line"]) == bare(line):
                raise ValueError(f"{line} is the line of {OUTPUTS[other]}.")
        for own in self.cfg["own_events"].values():
            if line and own and bare(own["line"]) == bare(line):
                raise ValueError(f"{line} is the line of {own['name']}.")
        enforced.allow(self.cfg, {"valves": {output: {"line": line}}})
        self.cfg["valves"][output]["line"] = line
        save_overrides(self.cfg, {"valves": copy.deepcopy(self.cfg["valves"])})
        self.e._msg(f"{OUTPUTS[output]}: {f'its line is {line}' if line else 'no line'}.")

    def start(self) -> None:
        with self._commands:
            if self.running:
                return
            if self.by_hand:
                raise RuntimeError("A valve is being tested. Stop that first.")
            if not self.e.listening:
                raise RuntimeError("Listen first: the licks are seen at the inputs of the recorder.")
            if why := self.problems():
                raise ValueError(" ".join(why))
            s = joined(self.cfg)
            self._ready([s["outputs"][o]["line"].strip() for o in OUTPUTS if o in given(s)])
            path = self._new_file()
            with self._lock:
                if not self.e.listening:
                    raise RuntimeError("Listening has ended.")
                task = Task(s, [c["name"] for c in self.cfg["channels"]], self.e.rate, self._pos)
                self.run = self.last = run = Run(s, task, path)
                self.journal.runs.append([task.pos, None, words(s)])
            self._write(run, [HEAD, ("0", "start", "", "", "", words(s)), ("0", "settings", "", "", "", json.dumps(s))])
            self.e._msg(f"The training has started. {words(s)}.")

    def stop(self, why: str = "stopped") -> None:
        """No more trials, and all valves closed at once."""
        self._close_all(self._over(why))

    def _close_all(self, run: Run | None) -> None:
        """After _over. run: that has ended."""
        self._hand.set()
        with self._commands:
            if self.valves is None:
                return
            try:
                self.valves.stop()
            except Exception as error:
                self.e._msg(f"The valves may be open: {error}. Close the water and the air by hand.", "ERROR")
                raise
        if run is not None:
            self.e._msg(self._result(run))

    def give(self, output: str, times: int = 1, every_s: float = 1.0) -> None:
        """By hand. While the training runs once, and it is counted; otherwise as a test of the valve."""
        o = joined(self.cfg)["outputs"][output]
        if self.running:
            with self._lock:
                run = self.run
                if run is None:
                    return
                if output not in given(run.s):
                    raise ValueError(f"{OUTPUTS[output]} is not used in this training.")
                self._take(run, run.task.by_hand(output))
            return
        if times < 1 or not every_s * 1000 > float(o["ms"]):
            raise ValueError("The time between two openings has to be longer than an opening.")
        self._by_hand(output, float(o["ms"]), times, every_s)

    def flush(self, output: str, seconds: float) -> None:
        """Open for longer, to fill or clean the tube."""
        if self.running:
            raise RuntimeError("Not while the training runs.")
        if not 0 < seconds <= FLUSH_S:
            raise ValueError(f"At most {FLUSH_S:g} s.")
        self._by_hand(output, 1000 * seconds, 1, seconds)

    def test(self, output: str, ms: float, times: int, every_s: float) -> None:
        """From the panel Test outputs: openings of this length, whatever is entered for the training."""
        if self.running:
            raise RuntimeError("Not while the training runs.")
        if not every_s * 1000 >= ms:
            raise ValueError("The time between two openings has to be longer than an opening.")
        self._by_hand(output, ms, times, every_s, ms)

    def _by_hand(self, output, ms, times, every_s, checked=None):
        """checked: the length that has to be allowed, if it is not the one of the training."""
        with self._commands:
            if self.by_hand:
                raise RuntimeError("A valve is being tested already.")
            o = joined(self.cfg)["outputs"][output]
            if checked is not None:
                o["ms"] = checked
            if why := output_problem(output, o) or " ".join(self._board_problems() + self._line_problems(output)):
                raise ValueError(why)
            line = o["line"].strip()
            self._ready([line])
            self._hand.clear()

            def work():
                done, valves = 0, self.valves
                try:
                    due = time.monotonic()
                    while done < times and not self._hand.is_set() and valves.give(line, ms):
                        done += 1
                        due += every_s  # the pause only spaces the openings; how long each one is, the board times
                        self._hand.wait(max(0.0, due - time.monotonic()))
                    self.e._msg(f"{OUTPUTS[output]}: opened {done} times for {ms:g} ms." if times > 1 else f"{OUTPUTS[output]}: opened for {ms:g} ms.")
                except Exception as error:
                    self._failed(error)
                finally:
                    self._hand.set()
            self._hand_thread = threading.Thread(target=work, name="valve test", daemon=True)
            self._hand_thread.start()

    def _ready(self, lines) -> None:
        """Connect the board if that was not done yet; the lines are low."""
        if self.valves is None:
            self.valves, label, _ = drivers.connect(self.cfg, "valves")
            self.valves.tell = self.e._msg
            self.e._msg(f"Training: {label} is connected.")
        self.valves.use(lines)
        if not self._threads:
            self._threads = [threading.Thread(target=target, name=name, daemon=True) for target, name in ((self._valve_loop, "valves"), (self._file_loop, "training file"))]
            for t in self._threads:
                t.start()

    def close(self) -> None:
        """Raises if the valves may be open."""
        try:
            self.stop("closed")
        finally:
            if self._hand_thread is not None:
                self._hand_thread.join(timeout=5)
            self._gives.put(None)
            self._writes.put(None)
            for t in self._threads:
                t.join(timeout=10)
            valves, self.valves, self._threads = self.valves, None, []
            if valves is not None:
                valves.close()

    # ------------------------------------------------------------------ in the thread that reads the inputs
    def listen(self) -> None:
        with self._lock:
            self._pos, self.journal = 0, Journal()

    def feed(self, block) -> None:
        """All inputs, in turn. Never raises: the recording goes on whatever happens here."""
        with self._lock:
            run = self.run
            try:
                if run is not None:
                    self._take(run, run.task.feed(block))
            except Exception as error:
                threading.Thread(target=self._failed, args=(error,), name="training failed", daemon=True).start()
            self._pos += len(block)
        if run is not None and run.task.done:
            if self._over("the highest number of rewards was given") is run:  # the last water still flows
                self.e._msg(self._result(run))

    def _take(self, run, events) -> None:
        """With the lock."""
        for e in events:
            run.count(e)
            if e.what == "give":
                o = run.s["outputs"][e.which]
                self._gives.put((run, o["line"].strip(), float(o["ms"])))
        if events:
            self.journal.events += events
            self._write(run, rows(events, run.first, run.rate))

    def _over(self, why) -> Run | None:
        with self._lock:
            run, self.run = self.run, None
            if run is None:
                return None
            run.stopped = why
            self.journal.runs[-1][1] = self._pos
            self._write(run, [(f"{(self._pos - run.first) / run.rate:.4f}", "stop", "", "", "", why)])
        return run

    def _result(self, run) -> str:
        n = run.trials
        return f"The training is over ({run.stopped}): {n} trial{'' if n == 1 else 's'}, {run.water} times water, {run.given['puff']} air puffs."

    def ended(self) -> None:
        """Listening has stopped: nothing is seen any more. The valves close in a thread of its own, because that can take a moment."""
        run = self._over("the recorder does not listen any more")
        if run is not None or self.by_hand:
            def work():
                try:
                    self._close_all(run)
                except Exception:
                    pass  # it was told
            threading.Thread(target=work, name="training ends", daemon=True).start()

    # ------------------------------------------------------------------ valves
    def _valve_loop(self):
        while (item := self._gives.get()) is not None:
            run, line, ms = item
            if run.stopped and run.stopped != "the highest number of rewards was given":
                continue
            try:
                self.valves.give(line, ms)
            except Exception as error:
                self._failed(error)

    def _failed(self, error):
        if self._over("a fault") is None and not self.by_hand:
            return  # it is told once
        self._hand.set()
        self.e._msg(f"The training was stopped: {error or type(error).__name__}", "ERROR")
        try:
            if self.valves is not None:
                self.valves.stop()
        except Exception as again:
            self.e._msg(f"The valves may be open: {again}. Close the water and the air by hand.", "ERROR")

    # ------------------------------------------------------------------ files
    def _new_file(self) -> Path:
        name, n = f"training_{datetime.datetime.now():%Y%m%d_%H%M%S}", 1
        while True:
            path = self.e._saves_to / f"{name}{'' if n == 1 else f'_{n}'}.csv"
            try:
                path.open("x").close()
                return path
            except FileExistsError:
                n += 1

    def _write(self, run, lines) -> None:
        self._writes.put((run.path, as_csv(lines)))

    def _file_loop(self):
        """A disk that does not answer loses nothing: what it did not take is tried again."""
        waiting, good, told, over = {}, {}, set(), False
        while not over or waiting:
            try:
                item = self._writes.get(timeout=2.0 if waiting else None)
                if item is None:
                    over = True
                else:
                    waiting[item[0]] = waiting.get(item[0], b"") + item[1].encode("utf-8")
                    if not self._writes.empty():
                        continue
            except queue.Empty:
                pass
            for path in list(waiting):
                try:
                    with path.open("r+b") as f:
                        f.seek(good.get(path, 0))
                        f.write(waiting[path])
                        f.truncate()
                    good[path] = good.get(path, 0) + len(waiting.pop(path))
                    if path in told:
                        told.discard(path)
                        self.e._msg(f"{path.name} is written again, nothing is missing.")
                except OSError as error:
                    if path not in told or over:
                        told.add(path)
                        self.e._msg(f"{path.name} cannot be written{': its last lines are lost' if over else ', it is tried again'}: {error}", "ERROR")
            if over:
                return

    @staticmethod
    def save_part(journal: Journal, path: Path, first: int, last: int, rise: int, rate: float) -> str:
        """What happened during a recording, beside its file. Returns the rule, or an empty text if there was no training."""
        events, rule = journal.of(first, last)
        if rule:
            path.with_name(f"{path.name}_training.csv").write_text(as_csv([HEAD, *rows(events, rise, rate)]), encoding="utf-8", newline="")
        return rule
