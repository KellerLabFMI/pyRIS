"""Current through electrodes: what is set for each site, what the stimulator makes of it, and the way through a recording. No devices here.

A site is an electrode of a headstage for stimulation, against the ground (unipolar) or against a second electrode, which gives the same
current the other way round (bipolar). Each site has its own current and its own times. A pulse has two phases of the same length and
current, so that no charge stays behind.

The stimulator in the FPGA of the XDAQ (Intan's, see drivers/stim_sequencer.py) plays *runs*: up to 256 pulses with a fixed period,
then a pause. While the trigger of a site is on, one run follows the other without a gap. When it is off, the run that has begun is completed
and none follows. The program switches only this trigger. What it starts comes a fraction of a millisecond after the time that was set, and everything
within a run is exact to the sample. When the pulses really came is read back from the stimulator, and compared with what was planned.

The stimulator cannot count runs. So what the program starts is a single run wherever that is possible: it begins with the edge of its trigger, and no second
one can follow, even if the computer stands still for ever. That holds for trains of up to 256 equal pulses, and for bursts, each of which is started by the
program, if there is time for it between them (WINDOW_S). Only longer trains and quicker bursts are runs one after the other: exact to the sample, but
if the computer stands still for all of the last run, another one follows, until the program can switch the trigger off.

The times of a site count from the start trigger of the recording, or from an event: then a rule of the closed loop starts them, again and again.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from ..stim.modules import MODULES, PULSES, Field, Module
from ..stim.pattern import Timing
from .settings import input_of, number

FIELDS = (Field("current_ua", "Current of a phase", " µA", hi=2550.0, tip="The same height in both phases"),
          Field("phase_us", "Length of a phase", " µs", lo=10.0, hi=5000.0, decimals=1, tip="A pulse has two phases of the same length and opposite current"),
          Field("gap_us", "Gap between the phases", " µs", hi=5000.0, decimals=1, tip="No current flows between the first and the second phase for so long"),
          *(f for f in PULSES if f.key != "pulse_ms"))
SITE = {"electrode": "", "back": "", "start": "recording", "current_ua": 0.0, "phase_us": 100.0, "gap_us": 0.0, "first": "negative"}  # back: empty is the ground
FIRST = ("negative", "positive")  # phase
STARTS = ("recording", "event")  # what the times of a site count from: the start trigger, or an event that a rule of the closed loop answers
KEYS = ("dbs", "transcranial")  # the modules with sites
SITES = 8  # triggers of the stimulator
MOST_PULSES = 256  # of a run
LONGEST = 65535  # samples: between two pulses of a run, and from its last pulse to its end
WINDOW_S = 0.1  # so long the program has at least for switching the trigger off, or for starting the next burst
PAUSE_S = 0.005  # no pause gets shorter than planned by more than this: a computer that stood still must not give the bursts that it has missed in a hurry
LOW_S = 0.001  # so long the trigger is off at least before it is switched on again, otherwise the stimulator may not see the edge
CHIP = 16  # electrodes that share one step of the current
STEPS_UA = (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10)
MOST_STEPS = 255
MOST_V = 7.0  # either way: the supply of the stimulators in the headstage (Intan RHS2116)


class Failed(RuntimeError):
    """The stimulator does not do what was planned."""


@dataclass(frozen=True)
class Program:
    """One site in whole samples. A run is `pulses` pulses, one each `period`; it lasts `length`."""
    module: str
    electrode: str
    back: str
    current_ua: float
    first: str
    phase: int
    gap: int
    recovery: int
    pulses: int
    period: int
    length: int
    runs: int  # in each train
    starts: tuple  # of the trains, after the start trigger or the event
    rate: float
    step_ua: float = 0.0  # of the headstage, for all its electrodes: with_steps()
    at_events: bool = False
    bursts: int = 1  # so many of the starts are one train, whose bursts the program starts one by one

    @property
    def width(self) -> int:
        return 2 * self.phase + self.gap

    @property
    def name(self) -> str:
        return name_of(self.module, self.electrode)

    @property
    def line(self) -> str:
        return f"{self.electrode} against {self.back or 'ground'}"

    @property
    def edges(self) -> int:
        """How often the current goes on in a train."""
        return self.runs * self.pulses * (2 if self.gap else 1)

    def edge(self, i: int) -> int:
        """When it goes on for the i-th time, after the first."""
        i, second = divmod(i, 2) if self.gap else (i, 0)
        run, pulse = divmod(i, self.pulses)
        return run * self.length + pulse * self.period + second * (self.phase + self.gap)

    @property
    def ua(self) -> float:
        """Current of the first phase."""
        return -self.current_ua if self.first == "negative" else self.current_ua

    @property
    def busy(self) -> int:
        """From the first pulse of a train until the electrode is no longer used. The stimulator may go on counting after that."""
        return (self.runs - 1) * self.length + (self.pulses - 1) * self.period + self.width + (self.recovery + 2 if self.recovery else 0)

    def onsets(self) -> np.ndarray:
        """All pulses as planned, after the start trigger or an event."""
        train = (np.arange(self.runs)[:, None] * self.length + np.arange(self.pulses) * self.period).ravel()
        return (np.array(self.starts)[:, None] + train).ravel()

    @property
    def count(self) -> int:
        return len(self.starts) * self.runs * self.pulses


def name_of(key: str, electrode: str) -> str:
    """Of a site, also as the output of a rule."""
    return f"{MODULES[key].name} {electrode}"


def at_events(cfg: dict) -> list[str]:
    """The sites that a rule of the closed loop can start."""
    return [name_of(key, s["electrode"]) for key in KEYS for s in (cfg["stim"].get(key) or {}).get("sites", ())
            if s.get("start") == "event" and s.get("electrode")]


def site_defaults(key: str) -> dict:
    """Of a new site of this module."""
    return {**SITE, **{k: v for k, v in MODULES[key].defaults().items() if k != "pulse_ms"}}


class Electrical(Module):
    """DBS or transcranial stimulation by the headstage itself. What is set is a list of sites."""
    about = "Current through electrodes of the headstage. The other electrodes go on recording."
    signals, fields = {}, ()  # no line, and a view of its own on the page

    def __init__(self, key: str, cfg: dict):
        self.key, self.name, self.cfg = key, MODULES[key].name, cfg

    def defaults(self):
        return {"sites": []}

    def problem(self, site: dict, rate: float) -> str:
        """Why this site cannot be used, or an empty text."""
        try:
            program(self.key, site, rate, self.cfg["stimulator"])
        except (KeyError, TypeError, ValueError) as error:
            return str(error)
        return ""

    def problems(self, s, lines, rate):
        if not s["sites"]:
            return ["Add an electrode or a pair."]
        out = [(site.get("electrode") or "New electrode", why) for site in s["sites"] if (why := self.problem(site, rate))]
        if out:
            return [f"{name}: {why}" if len(s["sites"]) > 1 else why for name, why in out]
        try:
            with_steps(self.programs(s, rate))
        except ValueError as error:
            return [str(error)]
        return []

    def programs(self, s: dict, rate: float) -> list[Program]:
        return [program(self.key, site, rate, self.cfg["stimulator"]) for site in s["sites"]]

    def edges(self, s, rate):
        """signal is here the electrode."""
        return {p.electrode: (on, on + p.width) for p in self.programs(s, rate) for on in (p.onsets(),)}


def _samples(us: float, what: str, rate: float) -> int:
    n = us * rate / 1e6
    if abs(n - round(n)) > 0.02:
        step = 1e6 / rate
        raise ValueError(f"{what}: {us:g} µs is not possible at this sampling rate, only {math.floor(n) * step:.1f} or {math.ceil(n) * step:.1f} µs.")
    return round(n)


def program(key: str, site: dict, rate: float, stimulator: dict) -> Program:
    """ValueError with the reason if this cannot be given. Nothing is made to fit, except that frequencies go in whole samples and that
    a train has only the bursts that end within it."""
    s = {**site_defaults(key), **site}
    for k in ("electrode", "back"):
        if s[k] and input_of({"name": s[k], "input": s[k]})[0] != "amp":
            raise ValueError(f"{s[k]} is not an electrode.")
    if not s["electrode"]:
        raise ValueError("Choose the electrode.")
    if s["electrode"] == s["back"]:
        raise ValueError("The current cannot come back at the same electrode.")
    for k, known, what in (("first", FIRST, "The first phase is"), ("start", STARTS, "A site starts with the")):
        if s[k] not in known:
            raise ValueError(f"{what} {' or '.join(known)}.")
    current = number(s["current_ua"], "The current in µA", 0)
    if current == 0:
        raise ValueError("Enter the current.")
    phase_us = number(s["phase_us"], "The length of a phase in µs", 0, above=True)
    phase, gap = _samples(phase_us, "Length of a phase", rate), _samples(number(s["gap_us"], "The gap in µs", 0), "Gap between the phases", rate)
    if phase < 1:
        raise ValueError(f"A phase lasts at least one sample, {1e6 / rate:.1f} µs.")
    for limit, value, what, units in ((stimulator["limit_ua"], current, "The current is", "µA"),
                                      (stimulator["limit_nc"], current * phase_us / 1000, "The charge of a phase is", "nC")):
        if limit is not None and value > float(limit) * (1 + 1e-9):
            raise ValueError(f"{what} {value:g} {units}, the limit is {float(limit):g} {units}.")
    width, recovery = 2 * phase + gap, round(number(stimulator["recovery_ms"], "The time for the charge that is left in ms", 0) * rate / 1000)
    events = s["start"] == "event"
    t = MODULES[key].timing({**{k: v for k, v in s.items() if k not in SITE}, "pulse_ms": 1000 * width / rate,
                             **({"start_delay_s": 0.0} if events else {})})  # then the delay is the one of the rule
    if problems := t.problems(rate):
        raise ValueError(" ".join(problems))
    pulses, period, length, runs, starts, together = _runs(t, width, recovery, rate, events)
    return Program(key, s["electrode"], s["back"], current, s["first"], phase, gap, recovery, pulses, period, length, runs, starts, rate, at_events=events, bursts=together)


def _runs(t: Timing, width: int, recovery: int, rate: float, events: bool) -> tuple:
    def samples(seconds):
        return round(seconds * rate)
    window, n = samples(WINDOW_S), t.pulses_per_burst
    on, off, trains = samples(t.train_on_s), samples(t.train_off_s), t.trains
    if off == 0:  # without a pause it is one long train
        on, trains = on * trains, 1
    between, period = samples(1 / t.inter_hz), samples(1 / t.intra_hz) if n > 1 else 0
    bursts = (on - (n - 1) * period - width) // between + 1  # that end within the train
    if n > MOST_PULSES:
        raise ValueError(f"A burst can have at most {MOST_PULSES} pulses.")
    if period > LONGEST:
        raise ValueError(f"Within a burst the stimulator can give no less than {rate / LONGEST:.2f} pulses per second.")
    single, together = [0], 1

    def needed(pulses, period):  # from the first pulse of a run until the electrode is no longer used
        return (pulses - 1) * period + width + (recovery + 1 if recovery else 0) + 1
    if bursts == 1:
        pulses, runs = n, 1
    elif between - (n - 1) * period > LONGEST:  # the pause is longer than the stimulator can count: each burst is started by the program
        pulses, runs, single = n, 1, [k * between for k in range(bursts)]
    elif n > 1 and between - window >= needed(n, period):  # the same, so that none can be given too many
        pulses, runs, single, together = n, 1, [k * between for k in range(bursts)], bursts
    elif n > 1:
        if between < window:
            raise ValueError(f"No more than {1 / WINDOW_S:g} bursts per second are possible.")
        pulses, runs = n, bursts
    else:
        period = between
        if bursts <= MOST_PULSES:
            pulses, runs = bursts, 1
        else:  # runs of the same size: the longest ones that leave out no more than a pulse in a thousand, or as few as possible
            sizes = range(math.ceil(window / between), MOST_PULSES + 1)
            most = max(min(bursts % k for k in sizes), bursts // 1000)
            pulses = max(k for k in sizes if bursts % k <= most)
            runs = bursts // pulses
    starts = tuple(samples(t.start_delay_s) + k * (on + off) + s for k in range(trains) for s in single)
    last = (pulses - 1) * period  # its last pulse in a run
    end = needed(pulses, period)
    following = min(np.diff(starts)) if len(starts) > 1 else math.inf
    if runs > 1:
        length = between if n > 1 else pulses * between
        if following - runs * length < window:
            raise ValueError(f"From the last pulse of a train to the next train there have to be at least "
                             f"{1000 * (window + length - last - width) / rate:.0f} ms.")
    else:  # the longest one, or, where the next event may come soon, the shortest
        short = events or together > 1
        shortest = end if short else max(end, window)
        length = end if short else int(min(last + LONGEST, following - window))
        if min(length, following - window) < shortest:
            raise ValueError(f"From the last pulse of a train to the next one there have to be at least "
                             f"{1000 * (window + shortest - last - width) / rate:.0f} ms.")
    if length < end:
        raise ValueError(f"After the pulses there is no time for the charge that is left. {1000 * recovery / rate:g} ms are set (Settings, Stimulator).")
    if pulses > 1 and period <= width:
        raise ValueError("The pulses do not fit into the frequency.")
    return pulses, period, length, runs, starts, together


def volts(p: Program, impedance: tuple, hz: float) -> float:
    """What an electrode needs at the end of a phase. impedance: (ohm, degrees) at hz, taken as a resistance and a capacitance in series."""
    ohm, angle = impedance[0], math.radians(min(max(-impedance[1], 0.0), 90.0))
    return p.current_ua * 1e-6 * ohm * (math.cos(angle) + math.sin(angle) * 2 * math.pi * hz * p.phase / p.rate)


def in_words(p: Program, burst: int) -> str:
    """What this site really gets. burst: pulses of each burst."""
    at = p.onsets()
    rates = []
    if burst > 1:
        rates.append(f"{p.rate / (at[1] - at[0]):.4g} Hz in a burst")
    if len(at) > burst and at[burst] - at[0] < (min(np.diff(p.starts)) if p.runs > 1 and len(p.starts) > 1 else math.inf):
        rates.append(f"{p.rate / (at[burst] - at[0]):.4g} " + ("bursts per second" if burst > 1 else "Hz"))
    return f"{p.count:,} pulse{'s' * (p.count > 1)}" + "".join(f", {r}" for r in rates) + \
        f". {p.current_ua:g} µA, {p.current_ua * p.phase / p.rate * 1000:.3g} nC in each phase. The last one ends {(at[-1] + p.width) / p.rate:.4g} s " \
        f"after the {'first one begins' if p.at_events else 'start trigger'}."


def chip_of(electrode: str) -> tuple[str, int]:
    """(headstage, which of its chips)"""
    _, headstage, n = input_of({"name": electrode, "input": electrode})
    return headstage, (n - 1) // CHIP


def with_steps(programs: list[Program]) -> list[Program]:
    """All sites that are used together: their currents as the headstage gives them, never more than what is set. ValueError if they cannot be
    used together."""
    if len(programs) > SITES:
        raise ValueError(f"At most {SITES} electrodes or pairs can be used at the same time.")
    seen, most = set(), {}
    for p in programs:
        for e in filter(None, (p.electrode, p.back)):
            if e.upper() in seen:
                raise ValueError(f"The electrode {e} is used twice.")
            seen.add(e.upper())
        if p.back and chip_of(p.back) != chip_of(p.electrode):
            raise ValueError(f"{p.name}: both electrodes of a pair have to be at the same chip of the headstage ({CHIP} electrodes each).")
        most[chip_of(p.electrode)] = max(p.current_ua, most.get(chip_of(p.electrode), 0))
    highest = STEPS_UA[-1] * MOST_STEPS
    if most and max(most.values()) > highest:
        raise ValueError(f"The headstage gives at most {highest:g} µA.")
    steps = {c: next(s for s in STEPS_UA if s * MOST_STEPS >= v * (1 - 1e-9)) for c, v in most.items()}
    out = []
    for p in programs:
        step = steps[chip_of(p.electrode)]
        count = math.floor(p.current_ua / step + 1e-6)
        if count * step < 0.99 * p.current_ua:
            why = "" if step == STEPS_UA[0] else ", because another electrode of the same headstage gives much more"
            raise ValueError(f"{p.name}: {p.current_ua:g} µA is not possible, only steps of {step:g} µA{why}.")
        out.append(replace(p, current_ua=round(count * step, 6), step_ua=step))
    return out


class _Way:
    """One site on its way through a recording."""

    def __init__(self, p: Program, rise: int):
        self.p = p
        self.origin: int | None = None if p.at_events else rise  # its times count from this sample. None: it waits for an event
        self.planned = 0 if p.at_events else p.count  # pulses
        self.trains = len(p.starts)  # to be given from this origin
        self.train = 0  # the next one, or the one that runs. A burst that the program starts counts as one here
        self.behind = 0  # samples by which the next one is put off, because the one before came late
        self.asked: int | None = None  # the trigger was switched on at this sample
        self.since: int | None = None  # its first pulse
        self.edge = 0  # the next one of the train
        self.high = self.current = False  # the trigger; the current at the last sample
        self.low = 0  # from this sample on the stimulator has seen that the trigger is off
        self.given = self.weak = self.unseen = 0  # pulses
        self.late: list[int] = []  # of each train that began: samples after its time
        self.last = -1  # the last pulse
        self._told = -1  # and the last one that was counted as weak

    @property
    def done(self) -> bool:
        """One that follows events never is: the recording ends it."""
        return not self.p.at_events and self.train >= self.trains

    @property
    def due(self) -> float:
        """The sample at which its next train is to begin. inf: none is left, the one that runs has to end first, or no event has come."""
        return math.inf if self.done or self.origin is None or self.asked is not None else \
            self.origin + self.behind + self.p.starts[self.train]

    @property
    def between(self) -> bool:
        """Between two bursts of a train."""
        return self.origin is not None and self.asked is None and self.train % self.p.bursts > 0


class Runner:
    """All sites in one recording. begin() starts the trains that are due, feed() gets what the stimulator says about each sample, and ends them.

    switch(site, on) is called with the number of the site, and returns the sample at which the board is then. Failed is raised when the stimulator does
    something else than planned; the caller then has to end all current."""

    START_S = 0.5  # so late the first pulse may come after its trigger

    def __init__(self, programs: list[Program], rise: int, switch):
        """rise: sample of the start trigger."""
        self.programs = programs
        self.ways, self.switch = [_Way(p, rise) for p in programs], switch
        self.over = ""  # why it ended early
        self.late: list[tuple[bool, int]] = []  # of each train that began: (after an event, samples after its time)

    @property
    def done(self) -> bool:
        return bool(self.over) or all(w.done for w in self.ways)

    @property
    def high(self) -> bool:
        """Is one of the triggers on?"""
        return any(w.high for w in self.ways)

    @property
    def due(self) -> float:
        """The sample at which the next train is to begin."""
        return math.inf if self.over else min((w.due for w in self.ways), default=math.inf)

    def answer(self, name: str, at: float) -> None:
        """An event: the trains of this site count from this sample, the first one starts with begin(). RuntimeError if it cannot be answered."""
        w = next((w for w in self.ways if w.p.at_events and w.p.name == name), None)
        if w is None:
            raise RuntimeError(f"{name} is not armed")
        if self.over:
            raise RuntimeError(f"{name} gives no current any more, because {self.over}")
        if w.origin is not None:
            raise RuntimeError(f"{name} has not ended yet from the event before")
        w.origin, w.behind, w.trains, w.planned = round(at), 0, len(w.p.starts), w.planned + w.p.count

    def forget(self) -> None:
        """The rules have changed: a train that waits for its time after an event is not given any more. One that runs goes on to its end."""
        for w in self.ways:
            if w.p.at_events and w.origin is not None:
                before, w.trains = w.trains, math.ceil((w.train + (w.asked is not None)) / w.p.bursts) * w.p.bursts
                w.planned -= (before - w.trains) * w.p.runs * w.p.pulses
                if w.asked is None and not w.between:
                    w.train, w.origin = 0, None

    def begin(self, now: int) -> None:
        """Start the trains that are due. now: sample at which the board is."""
        for k, w in enumerate([] if self.over else self.ways):
            if now >= w.due:
                w.behind = max(0, now - w.origin - w.p.starts[w.train] - round(PAUSE_S * w.p.rate))
                w.high, w.asked = True, self.switch(k, True)  # the sample at which it was given: the computer may stand still before that, too

    def feed(self, on: np.ndarray, weak: np.ndarray, first: int, lost: bool = False) -> list[tuple[int, int, int]]:
        """on, weak: [samples x sites], whether the current was on, and whether the voltage did not suffice for it. first: number of the first
        sample. lost: some of the samples are missing. Returns (site, first sample, first sample without it) of each pulse that began."""
        rows = []
        if self.over:
            return rows
        for k, w in enumerate(self.ways):
            pulses = [w.last]
            new = self._follow(k, w, on[:, k], first, lost)
            rows += [(k, at, at + w.p.width) for at in new]
            if weak[:, k].any():
                self._weak(w, np.array([*pulses, *new]), first + np.flatnonzero(weak[:, k]))
        return rows

    def _follow(self, k, w, on, first, lost) -> list[int]:
        """First samples of the pulses that began."""
        p, end, new = w.p, first + len(on), []
        before = np.concatenate([[w.current], on[:-1]])
        w.current = bool(on[-1])
        for at in (first + np.flatnonzero(on & ~before)).tolist():
            if w.since is None:
                if w.asked is None:
                    raise Failed(f"{p.name}: current without a trigger.")
                w.since, w.edge = at, 0
                w.late.append(at - w.origin - p.starts[w.train])
                self.late.append((p.at_events, w.late[-1]))
            if lost:
                break
            if w.edge >= p.edges:
                raise Failed(f"{p.name}: more pulses than planned.")
            if at != w.since + p.edge(w.edge):
                raise Failed(f"{p.name}: a pulse came at another time than planned.")
            self._count(w, new)
        if w.since is None:
            if w.asked is not None and end > w.asked + self.START_S * p.rate:
                raise Failed(f"{p.name}: the stimulator did not start.")
            return new
        while w.edge < p.edges and w.since + p.edge(w.edge) < end:
            if not lost:
                raise Failed(f"{p.name}: a pulse is missing.")
            w.unseen += self._count(w, new)  # the stimulator goes on also while samples are lost on their way
        if w.high and end > w.since + (p.runs - 1) * p.length:
            w.low = self.switch(k, False) + math.ceil(LOW_S * p.rate)
            w.high = False
        last = w.train == w.trains - 1
        if not w.high and end >= max(w.low, w.since + (p.busy if last and not p.at_events else p.runs * p.length)):
            w.train, w.asked, w.since = w.train + 1, None, None
            if p.at_events and last:
                w.train, w.origin = 0, None
        return new

    @staticmethod
    def _count(w, new) -> int:
        """The next time that the current goes on, at the planned time. 1 if it is a pulse, 0 if it is the second phase of one."""
        w.edge += 1
        if w.p.gap and w.edge % 2 == 0:
            return 0
        w.last = w.since + w.p.edge(w.edge - 1)
        w.given += 1
        new.append(w.last)
        return 1

    @staticmethod
    def _weak(w, pulses, at):
        """at: samples that say that the voltage did not suffice, of one of these pulses."""
        which = {int(pulses[i]) for i in np.searchsorted(pulses, at, "right") - 1}
        w.weak += sum(p > w._told for p in which)
        w._told = max(w._told, *which)

    def stop(self, why: str) -> None:
        """No more triggers. The caller ends the current. why: goes after "because"."""
        self.over = self.over or why

    def state(self) -> list[tuple[int, int, bool]]:
        """(pulses given, planned, does a train run now) of each site."""
        return [(w.given, w.planned, (w.since is not None and w.edge < w.p.edges or w.between) and not self.over) for w in self.ways]

    def problems(self, late_ms: float = math.inf) -> list[str]:
        """After the recording. late_ms: so late the current may begin without a word."""
        out = [f"{w.p.name}: only {w.given} of {w.planned} pulses, because {self.over}" for w in self.ways if self.over and w.given < w.planned]
        for w in self.ways:
            if late := [n for n in w.late if 1000 * n > late_ms * w.p.rate]:
                out.append(f"{w.p.name}: the current began late {len(late)} of {len(w.late)} times, by up to {1000 * max(late) / w.p.rate:.1f} ms "
                           "(true times in _estim.csv)")
            if w.weak:
                out.append(f"{w.p.name}: in {w.weak} of {w.given} pulses the current was lower than set, because the electrode needs more voltage than "
                           "the headstage has")
            if w.unseen:
                out.append(f"{w.p.name}: {w.unseen} of {w.given} pulses are listed with their planned times, because their samples were lost")
        return out
