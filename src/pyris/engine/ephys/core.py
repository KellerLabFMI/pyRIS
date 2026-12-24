"""The part that must not wait: reads the board, looks for events, answers them, and writes the files. No Qt in here.

It runs in a process of its own (engine.py), at high priority, so that drawing in the window never holds up the closed loop. Each round takes
one block of a few milliseconds:

    read -> detectors -> rules -> output        first, as quickly as possible
         -> triggers of the stimulator
         -> copy for the display, seal test
         -> cut into recordings -> [writer thread] -> disk

All decisions about names, stack IDs and what is told to the user are made in the engine; the core only gets commands, and answers with
messages (kind, content):

    about           of a board for electrodes: what it has found and set
    ready, failed   the board is open, or why not
    log             (words, level)
    listening       {rate}
    stopped         why, or an empty text
    started, fell, ended   of a recording, with its number
    event           (kind, name, sample, value, unit)
    unarmed         why the stimulation through electrodes was ended
    now             what the window shows, ten times per second
    done            answer to a command that waits for one: (number, value, error)
"""

from __future__ import annotations

import csv
import dataclasses
import datetime
import queue
import threading
import time
from pathlib import Path

import numpy as np

from ... import drivers
from ..auxrec.splitter import Splitter
from ..stim.control import HEAD
from . import detectors
from .electrical import Failed, Runner
from .loop import Loop, command_volts, used_channels
from .oefile import StreamWriter
from .protocol import seal_result, to_volts
from .settings import COMMAND, TTL, electrodes, kind, reference, uses_lines
from .sync import RandomPulses

FOLLOWS_S = 1.0  # the signal low for less: next file of the same recording, as in the auxiliary recorder
TELL_S = 0.1
QUEUE_S = 30.0  # what may wait for the disk
EVENTS_HEAD = "sample,time_s,kind,name,value,unit\n"
GIVEN_HEAD = (*HEAD, "current_ua")  # of _estim.csv
ENDED = "the recording ended"
MAY_GO_ON = "The stimulator may still give current: switch the XDAQ off."


class Writer:
    """Writes in a thread of its own, so that a slow disk does not stop the reading."""

    def __init__(self, tell):
        self.tell, self.bytes = tell, 0
        self.queue: queue.Queue = queue.Queue()
        self._files: dict = {}
        self._thread = threading.Thread(target=self._run, name="write", daemon=True)
        self._thread.start()

    def put(self, what, number, *data, size=0) -> None:
        self.bytes += size
        self.queue.put((what, number, data, size))

    def _run(self):
        while (item := self.queue.get()) is not None:
            what, number, data, size = item
            try:
                getattr(self, f"_{what}")(number, *data)
            except Exception as error:
                f = self._files.get(number)
                if f is None or not f["failed"]:
                    self.tell("log", (f"A recording cannot be written, data are being lost: {error}", "ERROR"))
                if f is not None:
                    f["failed"] = f["failed"] or f"writing failed: {error}"
            self.bytes -= size

    def _open(self, number, base, events, rate, channels, first, about):
        f = self._files[number] = {"stream": None, "events": None, "given": None, "failed": "", "first": first, "rate": rate, "missing": 0}
        f["given_path"] = Path(events).with_name(f"{Path(base).name}_estim.csv")
        f["stream"] = StreamWriter(base, about["ending"], rate, channels, first, about["source"], about["stream"], about["digital"])
        Path(events).parent.mkdir(parents=True, exist_ok=True)
        f["events"] = open(events, "x", encoding="utf-8", newline="\n")
        f["events"].write(EVENTS_HEAD)

    def _data(self, number, block):
        f = self._files[number]
        if f["failed"]:
            f["missing"] += len(block)
            return
        try:
            if f["stream"].lines:  # the last column
                f["stream"].write(block[:, :-1], block[:, -1].view(np.uint16))
            else:
                f["stream"].write(block)
        except Exception:
            f["missing"] += len(block)
            raise

    def _rows(self, number, rows):
        f = self._files[number]
        if f["events"] is not None:
            for kind, name, sample, value, unit in rows:
                name = '"' + str(name).replace('"', '""') + '"'
                value = f"{int(value) - f['first']}" if kind == "rule" else f"{value:.6g}"  # of a rule: the sample of its event
                f["events"].write(f"{sample - f['first']},{sample / f['rate']:.6f},{kind},{name},{value},{unit}\n")
            f["events"].flush()

    def _given(self, number, rows):
        """Pulses through electrodes, as in the files of the other modules of the Stim page: engine/stim/control.py."""
        f = self._files[number]
        if f["given"] is None:
            f["given"] = open(f["given_path"], "x", encoding="utf-8", newline="")
            csv.writer(f["given"]).writerow(GIVEN_HEAD)
        rate = f["rate"]
        csv.writer(f["given"]).writerows([module, signal, line, pulse, f"{on / rate:.6f}", f"{off / rate:.6f}", on, off, "biphasic", "", ua]
                                         for module, signal, line, pulse, on, off, ua in rows)

    def _end(self, number, about):
        f = self._files.pop(number)
        about["samples"], about["missing"] = f["stream"].samples if f["stream"] else 0, f["missing"]
        for part in ("stream", "events", "given"):
            if f[part] is not None:
                try:
                    f[part].close()
                except OSError as error:
                    f["failed"] = f["failed"] or f"the file could not be completed: {error}"
        if f["failed"]:
            about["problems"].append(f["failed"])
        self.tell("ended", (number, about))

    def close(self):
        self.queue.put(None)
        self._thread.join(timeout=60)


class Core:
    def __init__(self, cfg: dict, tell, ring=None):
        """tell(kind, content). ring: int16 [samples x channels] and an int64 array whose first number counts the samples, both shared with the engine."""
        self.cfg, self.tell, self.ring = cfg, tell, ring
        self.device, self.listening = None, False
        self.cell = kind(cfg) == "patch"
        self.out = None  # what gives pulses and the start trigger: the board itself, or an NI board beside the one for electrodes
        self.writer = Writer(tell)
        self._number = 0  # of recordings
        self._parts: dict = {}  # Part -> number
        self._wanted = False  # started_by: here
        self._detectors: list = []
        self._loop = None
        self._seal = self._protocol = self._starts = self._leader = None
        self._loaded: list = []  # Programs that the stimulator is ready for
        self._sites: list[int] = []  # which of them are armed
        self._runner: Runner | None = None  # of the recording that runs, or the last one
        self._pulses: list[tuple] = []  # that began in the block that is looked at
        self._fell: int | None = None  # the start trigger is low since this sample
        self._told = 0.0

    # ------------------------------------------------------------------ commands
    def open(self) -> str:
        self.device, label, _ = drivers.connect(self.cfg, kind(self.cfg))
        if self.cell:
            self.out = self.device
        elif uses_lines(self.cfg):
            try:
                self.out, lines, _ = drivers.connect(self.cfg, "lines")
            except Exception:
                device, self.device = self.device, None
                device.close()
                raise
            self.out.device, self.device.lines = self.device, self.out
            label = f"{label}, {lines}"
        return label

    def about(self) -> dict:
        """What a board for electrodes has found and set."""
        return {} if self.cell else {**self.device.about(), "sample_rate_hz": self.device.rate, "can_measure": self.device.can_measure}

    def impedances(self) -> dict:
        """{name of the channel: (ohm, degrees)}"""
        if self.listening:
            raise RuntimeError("Not while listening: the board measures with a signal of its own.")
        self._loaded, self._sites = [], []  # it changes the settings of the headstage
        found = self.device.impedances(float(self.cfg["electrodes"]["impedance_hz"]))
        return {c["name"]: found[c["input"]] for c in self.cfg["channels"] if c["input"] in found}

    def arm(self, programs: list) -> bool:
        """These sites get current in the next recordings, and only these. False: load() is needed first."""
        if self._runner is not None and not self._runner.done:
            raise RuntimeError("Not while the stimulation runs.")
        if not all(p in self._loaded for p in programs):
            return False
        self._sites = [self._loaded.index(p) for p in programs]
        return True

    def load(self, programs: list) -> None:
        """Get the stimulator ready for these sites, and arm them. Not while listening."""
        if self.listening:
            raise RuntimeError("Not while listening.")
        self._loaded, self._sites = [], []
        if any(abs(p.rate - self.device.rate) > 1e-6 * p.rate for p in programs):
            raise RuntimeError(f"The board runs at {self.device.rate:g} samples per second, not as set.")
        self.device.load(programs)
        self._loaded, self._sites = list(programs), list(range(len(programs)))

    def abort(self, why: str = "Stop was pressed") -> None:
        """No current any more, at once, and nothing armed. The recording goes on. why: goes after "because"."""
        self._sites = []
        if self._runner is not None and not self._runner.done:
            self._runner.stop(why)
        self._halt()

    def _end_current(self, why: str) -> None:
        """Of the recording that ended. What is armed stays so for the next one."""
        if self._runner is not None and not self._runner.done:
            self._runner.stop(why)
            self._halt()

    def _halt(self) -> None:
        if self._loaded:
            try:
                self.device.halt()
            except Exception as error:
                self.tell("log", (f"{error}. {MAY_GO_ON}", "ERROR"))

    def listen(self) -> dict:
        """Start. Returns what the engine needs to read the ring."""
        cfg = self.cfg
        self.names = [c["name"] for c in cfg["channels"]]
        self.device.start()
        self.rate, self._lost = self.device.rate, 0
        self.gains(cfg["channels"])
        trigger = cfg["trigger"]["channel"]
        self.here = cfg["started_by"] == "here"
        self._trigger = self.names.index(trigger) if trigger in self.names else None
        self._ttl = int(m[1]) if (m := TTL.fullmatch(trigger)) else 0
        self._sync = RandomPulses(cfg["sync"]) if not self.cell and cfg["lines"]["sync"] else None
        self._cut = Splitter(0, 0.0, 0, 0, round(FOLLOWS_S * self.rate))
        self.pos, self._parts, self._wanted, self._starts, self._high = 0, {}, False, None, False
        self._seal = self._protocol = self._runner = None
        self._pulses, self._fell = [], 0
        if self.ring is not None:
            self.ring[1][0] = 0
        self._build()
        self.hold()
        self.listening = True
        return {"rate": self.rate, "per_bit": self.per_bit.tolist(), "digital": self.device.digital}

    def settings(self, sections: dict) -> None:
        """New detectors, rules, command and so on. Channels, board and rate need stop and listen."""
        self.cfg.update(sections)
        if self.device is not None:
            self.device.cfg.update({k: v for k, v in sections.items() if not k.startswith("_")})
        if self.listening:
            if {"event_detectors", "closed_loop", "pulse_outputs", "command", "reference"} & set(sections):
                self._build()
            if "command" in sections and self._seal is None and self._protocol is None:
                self.hold()

    def gains(self, channels: list) -> list:
        """The gain of the amplifier was changed. Returns the units for 1 in the file."""
        if self._parts:
            raise RuntimeError("Not during a recording: one file has one gain.")
        self.cfg["channels"] = self.device.cfg["channels"] = channels
        self.per_bit = np.array([self.device.per_bit(c) for c in channels])
        return self.per_bit.tolist()

    def hold(self) -> None:
        if not self.cell:
            return
        try:
            volts = float(to_volts(self.cfg, np.zeros(1))[0])
        except ValueError as error:
            self.tell("log", (f"No command is given: {error}", "WARN"))
            volts = 0.0
        self.device.hold(volts)

    def _build(self) -> None:
        before = {id_: d for id_, _, d in self._detectors}
        self._detectors = []
        for d in self.cfg["event_detectors"]:
            if d["on"]:
                key = repr(sorted(d.items()))  # one that was not changed keeps what it has learned
                columns = [self.names.index(c) for c in detectors.channels_of(d)]
                self._detectors.append((key, (d["name"], d["kind"], columns), before.get(key) or detectors.make(d, self.rate)))
        self.counts = {about[0]: 0 for _, about, _ in self._detectors}
        self._used = [self.names.index(c) for c in used_channels([d for d in self.cfg["event_detectors"] if d["on"]])]
        self._reference = [self.names.index(c) for c in reference(self.cfg)]
        self._referred = {self.names.index(c) for c in electrodes(self.cfg)}
        if self.out is not None:
            self.out.disarm()
        rules = [r for r in self.cfg["closed_loop"]["rules"] if r["on"]]
        self._rules = {r["name"]: r for r in rules}
        self._volts = {r["name"]: command_volts(self.cfg, r, self.rate) for r in rules if r["output"] == COMMAND}
        for r in rules:
            if r["output"] != COMMAND:
                self.out.arm(r["output"], float(r["delay_ms"]) / 1000, float(r["width_ms"]) / 1000, int(r["pulses"]),
                                float(r["frequency_hz"]))
        old = self._loop
        self._loop = Loop(rules, self.rate, self.fire)
        if old is not None:
            self._loop.done, self._loop.sham, self._loop.failed = old.done, old.sham, old.failed

    def fire(self, rule: str) -> int:
        """Does what a rule does, at once."""
        r = self._rules.get(rule)
        if r is None:
            raise RuntimeError("the rule is switched off")
        if r["output"] != COMMAND:
            at = self.out.fire(r["output"])
            return at if self.out is self.device else self.device.now()
        if self._seal is not None or self._protocol is not None:
            raise RuntimeError("the command output is in use")
        return self.device.play(self._volts[rule])

    def give(self, rule: str) -> int:
        """By hand."""
        at = self.fire(rule)
        self._note([("by hand", rule, at, 0.0, "")])
        return at

    def learn(self, detector: str) -> None:
        for _, (name, _, _), d in self._detectors:
            if name == detector and hasattr(d, "sorter"):
                d.sorter.learn()

    def seal(self, volts, mode: str) -> None:
        """Start the seal test with this waveform, or None: end it."""
        if self._protocol is not None:
            raise RuntimeError("A protocol is running.")
        if volts is None:
            if self._seal is not None:
                self._seal = None
                self.hold()
                self._note([("seal test", "end", self.pos, 0.0, "")])
            return
        at = self.device.play(volts, again=True)
        self._seal = {"n": len(volts), "from": at + len(volts), "mode": mode, "blocks": [], "have": 0, "result": None}
        self._note([("seal test", "start", at, 0.0, "")])

    def protocol(self, volts, name: str, wait_s: float | None) -> None:
        """Start a protocol now, or wait_s after the next start trigger. None: end it."""
        if volts is None:
            self._starts = None
            if self._protocol is not None:
                self._protocol = None
                self.hold()
                self._note([("protocol", "stopped", self.pos, 0.0, "")])
            return
        if self._protocol is not None:
            raise RuntimeError("A protocol is running already.")
        self._starts = (volts, name, wait_s)
        if wait_s is None:
            self._begin_protocol()

    def _begin_protocol(self) -> None:
        (volts, name, _), self._starts = self._starts, None
        self._seal = None
        at = self.device.play(volts)
        self._protocol = {"at": at, "end": at + len(volts)}
        self._note([("protocol", name, at, float(len(volts)), "samples")])
        self.tell("protocol", (at, len(volts)))

    def record(self, on: bool) -> None:
        """started_by: here."""
        self._wanted = on

    def quiet(self) -> None:
        """Seal test, protocol, stimulation and closed loop end; the command goes to its holding value."""
        self._seal = self._protocol = self._starts = None
        self.abort("all outputs were switched off")
        self.cfg["closed_loop"] = {**self.cfg["closed_loop"], "on": False}
        if self.listening:
            self._build()
            self.hold()

    # ------------------------------------------------------------------ one round
    def step(self) -> None:
        everything = self.device.read()
        block = everything[:, :len(self.names)]
        start, n = self.pos, len(block)
        self.pos += n
        rows = self._look(block, start) if self._detectors else []
        if self._runner is not None and not self._runner.done:
            self._stimulate(start)
        if self.ring is not None:
            data, count = self.ring
            data[(start + np.arange(n)) % len(data)] = block
            count[0] = self.pos
        if (told := self.device.leader()) != self._leader:
            self._leader = told
            self.tell("leader", told)
        if self._sync is not None and (high := self._sync.due(time.monotonic())) is not None:
            self.out.sync(high)
        level = self._level(everything, n)
        self._high = bool(level[-1])
        self._fell = None if self._high else start if self._fell is None else self._fell
        if self._seal is not None:
            self._feed_seal(block, start)
        if self._protocol is not None and self.pos >= self._protocol["end"]:
            self._protocol = None
        self._record(everything, level)
        if self.device.lost > self._lost:
            lost, self._lost = self.device.lost - self._lost, self.device.lost
            for part in self._parts:
                part.problems.append(f"the board has left out {lost} samples, they are filled with the last ones before them")
            self.tell("log", (f"The board has left out {lost} samples.", "ERROR"))
        if rows:
            self._note(rows)
        now = time.monotonic()
        if now - self._told >= TELL_S:
            self._told = now
            self.tell("now", self._now())

    def _stimulate(self, start: int) -> None:
        """Compare what the stimulator did with what was planned, and switch its triggers."""
        d, r, sites = self.device, self._runner, self._running
        try:
            on, weak = ((bits[:, None] >> sites & 1).astype(bool) for bits in (d.current, d.weak))
            self._pulses = r.feed(on, weak, start, d.now(), d.lost > self._lost)
        except Exception as error:
            why = str(error).rstrip(".") or type(error).__name__
            self.abort(why)
            self.tell("unarmed", why)
            return
        if r.done:
            self._halt()  # the stimulator may still count, and would not see the next trigger
        elif self._fell is not None and self.pos > self._fell + (0 if self.here else FOLLOWS_S * self.rate):
            self._end_current(ENDED)

    def _list_pulses(self) -> None:
        """Into the file of the recording in which they began."""
        pulses, self._pulses = self._pulses, []
        rows = {}
        for site, on, off in pulses:
            part = next((p for p in reversed(self._parts) if p.rise <= on), None)
            if part is not None:
                p = self._runner.programs[site]
                self._given[site] += 1
                rows.setdefault(part, []).append((p.module, p.electrode, p.line, self._given[site], on - part.rise, off - part.rise,
                                                  p.ua))
        for part, found in rows.items():
            self.writer.put("given", self._parts[part], found)

    def _level(self, block, n) -> np.ndarray:
        if self.here:
            return np.full(n, self._wanted and self.pos > n)  # not from the first sample on: a recording needs a start that can be seen
        if self._ttl:
            return (block[:, -1].view(np.uint16) >> (self._ttl - 1) & 1).astype(bool)
        if self._trigger is None:
            return np.full(n, self.out.start_in())
        return block[:, self._trigger] * self.per_bit[self._trigger] > float(self.cfg["trigger"]["threshold"])

    def _look(self, block, start) -> list[tuple]:
        """Detectors and rules. Returns what happened."""
        x = {c: block[:, c] * self.per_bit[c] for c in self._used}
        if self._reference and self._referred & x.keys():
            mean = (block[:, self._reference] @ self.per_bit[self._reference]) / len(self._reference)
            x = {c: v - mean if c in self._referred else v for c, v in x.items()}
        rows, levels = [], None
        for _, (name, kind, columns), d in self._detectors:
            found = d.feed(np.stack([x[c] for c in columns], axis=1), start)
            for k, (sample, value) in enumerate(found):
                unit = d.found[k][2] if kind == "spikes" else 0
                self.counts[name] += 1
                rows.append(("spike" if kind == "spikes" else "event", name, sample, value, unit if kind == "spikes" else ""))
                if self.cfg["closed_loop"]["on"]:
                    if levels is None:
                        levels = {g: block[-1, self.names.index(g)] * self.per_bit[self.names.index(g)] for g in self._loop.gates}
                    rows += [("rule", rule, at, float(sample), what) for rule, what, at in
                             self._loop.event(name, sample, unit, levels, bool(self._parts))]
        return rows

    def _note(self, rows) -> None:
        for number in self._parts.values():
            self.writer.put("rows", number, rows)
        for r in rows:
            if r[0] != "spike":
                self.tell("event", r)

    def _feed_seal(self, block, start) -> None:
        s = self._seal
        skip = max(0, s["from"] - start)
        if skip >= len(block):
            return
        s["blocks"].append(block[skip:])
        s["have"] += len(block) - skip
        periods = max(1, int(self.cfg["seal"]["average"]))
        if s["have"] < periods * s["n"]:
            return
        data = np.concatenate(s["blocks"])
        whole, rest = data[:periods * s["n"]], data[periods * s["n"]:]
        s["blocks"], s["have"] = [rest], len(rest)
        mean = whole.reshape(periods, s["n"], -1).astype(float).mean(axis=0) * self.per_bit
        p = self.cfg["patch"]
        command, vm, im = (mean[:, self.names.index(p[k])] for k in ("readback", "vm", "im"))
        high = np.abs(command - np.median(command)) > np.ptp(command) / 2  # turned so that the pulse is in the middle
        if high.any() and np.ptp(command) > 1e-4:
            middle = np.angle(np.exp(2j * np.pi * np.flatnonzero(high) / s["n"]).mean()) / (2 * np.pi) * s["n"]
            turn = s["n"] // 2 - round(middle)
            command, vm, im = (np.roll(v, turn) for v in (command, vm, im))
        try:
            s["result"] = {**seal_result(s["mode"], command, vm, im, self.rate), "problem": ""}
        except ValueError as error:
            s["result"] = {"problem": str(error), "resistance": None, "series": None}
        s["result"].update(mode=s["mode"], vm_trace=vm.astype(np.float32), im_trace=im.astype(np.float32))

    def _record(self, block, level) -> None:
        r = self.cfg["recorder"]
        self._cut.pre, self._cut.post = (round(float(r[k]) * self.rate) for k in ("pre_s", "post_s"))
        waiting = self.writer.bytes
        if waiting > QUEUE_S * self.rate * block.shape[1] * 2:
            raise RuntimeError("the disk does not keep up with writing")
        for what, part, *data in self._cut.feed(block, level):
            if what == "start":
                self._begin(part)
            elif what == "data":
                self.writer.put("data", self._parts[part], data[0].copy(), size=data[0].nbytes)
            elif what == "fall":
                if self.here and self.out is not None:
                    self.out.start_line(False)
                self.tell("fell", self._parts[part])
            else:
                self._list_pulses()  # those of this block may belong to it
                self._end(part, [])
        self._list_pulses()
        if self._starts is not None and self._starts[2] is not None:
            open_ = [p for p in self._parts if p.fall is None]
            if open_ and self.pos >= open_[-1].rise + self._starts[2] * self.rate:
                try:
                    self._begin_protocol()
                except Exception as error:
                    self._starts = None
                    self.tell("log", (f"The protocol could not be started: {error}", "ERROR"))
        longest = float(r["longest_s"])
        if self.here and self._wanted and longest:
            open_ = [p for p in self._parts if p.fall is None]
            if open_ and self.pos >= open_[-1].rise + longest * self.rate:
                self._wanted = False

    def _begin(self, part) -> None:
        self._number += 1
        number = self._parts[part] = self._number
        started = datetime.datetime.now()
        problems = []
        if not part.whole:
            problems.append("the start trigger was high already when listening started")
        elif (short := round(float(self.cfg["recorder"]["pre_s"]) * self.rate) - (part.rise - part.first)) > 0:
            problems.append(f"{short} samples fewer before the start than set: listening had only just started")
        base = f"ephys_{started:%Y%m%d_%H%M%S}_{number}"
        channels = [{**c, "per_bit": k} for c, k in zip(self.cfg["channels"], self.per_bit)]
        d = self.device
        self.writer.put("open", number, Path(self.cfg["_folder"]) / base, Path(self.cfg["_records"]) / f"{base}_events.csv",
                        self.rate, channels, part.first, {"ending": self.cfg["file_ending"], "source": d.source or d.label,
                                                          "stream": d.stream or self.cfg["file_ending"], "digital": d.digital})
        part.problems = problems
        if self._loop is not None:
            self._loop.new_recording()
        if part.follows and not self.here:  # the next file of the same recording: the stimulation goes on
            part.runner = self._runner
        else:
            self._end_current(ENDED)
            part.runner = self._runner = None
            if self._sites and part.whole:
                sites = list(self._sites)
                part.runner = self._runner = Runner([self._loaded[k] for k in sites], part.rise, lambda k, on: self.device.switch(sites[k], on))
                self._running, self._given = np.array(sites), [0] * len(sites)
            elif self._sites:
                problems.append("no stimulation: it can only start with the start trigger")
        if self.here and self.out is not None:
            self.out.start_line(True)
        self.tell("started", (number, {"base": base, "started": started, "rise": part.rise, "first": part.first, "follows": part.follows,
                                       "whole": part.whole}))

    def _end(self, part, problems) -> None:
        number, r = self._parts.pop(part), part.runner
        if r is not None and r is self._runner and not r.done and not any(p.runner is r for p in self._parts):
            self._end_current(ENDED)
        about = {"fall": part.fall, "rise": part.rise, "first": part.first, "problems": part.problems + problems, "stimulation": []}
        if r is not None:
            about["stimulation"] = [{**dataclasses.asdict(p), "pulses_given": given, "pulses_planned": planned}
                                    for p, (given, planned, _) in zip(r.programs, r.state())]
            if r.done:
                about["problems"] += r.problems()
        self.writer.put("end", number, about)

    def _now(self) -> dict:
        views = []
        for _, (name, kind, _), d in self._detectors:
            v = {"name": name, "kind": kind, "ready": d.ready, "count": self.counts[name], "level": np.asarray(getattr(d, "level", np.nan))}
            if kind == "spikes":
                v["sorting"] = d.sorter.view()
            views.append(v)
        running = [p for p in self._parts if p.fall is None]
        delays = self._loop.delays_ms
        return {"trigger": self._high, "recording": len(self._parts), "seconds": (self.pos - running[-1].rise) / self.rate if running else 0.0,
                "detectors": views, "seal": self._seal["result"] if self._seal else None, "sealing": self._seal is not None,
                "stimulation": self._runner.state() if self._runner else [],
                "protocol": self._protocol is not None, "armed": self._starts is not None, "waiting_mb": self.writer.bytes / 1e6,
                "behind_ms": 1000 * (self.device.now() - self.pos) / self.rate,
                "loop": {"done": self._loop.done, "sham": self._loop.sham, "failed": self._loop.failed,
                         "delay_ms": float(np.median(delays)) if delays else None, "slowest_ms": max(delays, default=None)}}

    # ------------------------------------------------------------------ end
    def stop(self, why: str = "") -> None:
        """The outputs first, then the files."""
        problem = why
        if self.listening:
            self.listening = False
            stimulates = self._runner is not None and not self._runner.done
            self.abort(why or "listening was stopped")
            for board in self._boards():
                try:
                    board.stop()
                except Exception as error:
                    problem = problem or f"the board could not be stopped: {error}"
                    if stimulates and board is self.device:
                        problem += f". {MAY_GO_ON}"
            self._seal = self._protocol = self._starts = None
            for part in list(self._parts):
                self._end(part, [("ended before the start trigger went low: " if part.fall is None else "less than the set time at the end: ")
                                 + (why or "listening was stopped")])
            self.tell("stopped", problem)

    def close(self) -> None:
        try:
            self.stop()
        finally:
            self.writer.close()
            errors = []
            for board in self._boards():
                try:
                    board.close()
                except Exception as error:
                    errors.append(error)
            if errors:
                raise errors[0]

    def _boards(self) -> list:
        """The one with the outputs first."""
        return list(dict.fromkeys(b for b in (self.out, self.device) if b is not None))


def run(cfg: dict, pipe, ring=None, gone=lambda: False) -> None:
    """The loop of the process. Commands: (number, name of a method of Core, arguments); 0: nobody waits for the answer."""
    out: queue.SimpleQueue = queue.SimpleQueue()

    def send():  # the window may be slow to fetch the messages
        while (message := out.get()) is not None:
            try:
                pipe.send(message)
            except (OSError, ValueError, BrokenPipeError):
                return
    sender = threading.Thread(target=send, name="tell", daemon=True)
    sender.start()
    core = Core(cfg, lambda kind, content=None: out.put((kind, content)), ring)
    try:
        try:
            label = core.open()
            core.tell("about", core.about())
            core.tell("ready", label)
        except Exception as error:
            core.tell("failed", str(error) or type(error).__name__)
        while True:
            while pipe.poll(0 if core.listening else 0.2):
                number, name, args = pipe.recv()
                if name == "end":
                    return
                try:
                    if core.device is None:
                        raise RuntimeError("The board is not connected.")
                    value, error = getattr(core, name)(*args), ""
                except Exception as problem:
                    value, error = None, str(problem) or type(problem).__name__
                if number:
                    core.tell("done", (number, value, error))
                elif error:
                    core.tell("log", (error, "ERROR"))
            if core.listening:
                try:
                    core.step()
                except Exception as error:
                    core.stop(str(error) or type(error).__name__)
            if gone():
                return
    except (EOFError, OSError):  # the program is gone: outputs off, files closed
        pass
    finally:
        try:
            core.close()
            core.tell("closed", "")
        except Exception as error:
            core.tell("closed", str(error) or type(error).__name__)
        out.put(None)
        sender.join(timeout=5)
