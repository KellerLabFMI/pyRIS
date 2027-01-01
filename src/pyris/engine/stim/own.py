"""Modules that a user makes on the page Stimulation or Sensory stimuli: a name, one output line, and a function generator for what goes out there.

What a module is (cfg["stim_modules"]) belongs to the computer with the line; what it plays (cfg["stim"], a list of steps) to the experiment.
Each step is a set of pulses in bursts and trains (pattern.py), each pulse with a shape. A step begins a pause after the one before.
"""

from __future__ import annotations

import math
from dataclasses import fields

import numpy as np

from .current import BOARD_V, block_of
from .modules import PULSES, Field, Module
from .pattern import MOST_PULSES, Timing

PREFIX = "own_"  # of its key in the settings
OUTPUTS = {"digital": "Digital (TTL)", "analog": "Analog (volts)"}


def _biphasic(i, n):
    half = n // 2  # both phases are equally long, whatever the number of samples
    return np.where(i < half, 1.0, np.where(i >= n - half, -1.0, 0.0))


# name for the page, samples i of a wave of n samples from -1 to 1. 0 V is before and after each pulse
SHAPES = {
    "square": ("Square", lambda i, n: np.ones(len(i))),
    "biphasic": ("Biphasic", _biphasic),
    "sine": ("Sine", lambda i, n: np.sin(2 * np.pi * i / n)),
    "raised_sine": ("Sine, one side", lambda i, n: (1 - np.cos(2 * np.pi * i / n)) / 2),
    "triangle": ("Triangle", lambda i, n: 1 - np.abs(2 * (i + 0.5) / n - 1)),
    "ramp_up": ("Ramp up", lambda i, n: (i + 1) / n),
    "ramp_down": ("Ramp down", lambda i, n: 1 - i / n)}
BOTH_SIDES = ("biphasic", "sine")
SMOOTH = {"sine": 20, "raised_sine": 20, "triangle": 20, "ramp_up": 10, "ramp_down": 10, "biphasic": 2}  # samples that such a pulse needs

STEP = {"start_delay_s": 1.0, "shape": "square", "volts": 5.0, "pulse_ms": 10.0, "pulses_per_burst": 1, "intra_hz": 50.0, "inter_hz": 5.0,
        "train_on_s": 1.0, "train_off_s": 0.0, "trains": 1}
FIELDS = (Field("start_delay_s", "Pause before", " s", tip="From the end of the step before; for the first one from the start of the recording, or from the trigger"),
          *PULSES[1:])


def wave(shape: str, volts: float, n: int, first: int = 0, last: int | None = None) -> np.ndarray:
    """The volts of one pulse of n samples, sample by sample, or of a part of it (without `last`)."""
    i = np.arange(first, n if last is None else last)
    block = block_of(shape)
    return volts * (block.samples(i, n) if block else SHAPES[shape][1](i, n))


class OwnModule(Module):
    about = "Pulses made with the function generator: one step after the other."
    fields = ()  # it has a view of its own on the page

    def __init__(self, key: str, what: dict):
        self.key, self.name = key, str(what.get("name") or key)
        self.output = what.get("output", "digital")
        self.sensory = bool(what.get("sensory"))
        self.lowest, self.highest = float(what.get("lowest_v", 0.0)), float(what.get("highest_v", 5.0))
        self.signals = {"trigger": "Output line"}

    @property
    def analog(self) -> bool:
        return self.output == "analog"

    def defaults(self):
        return {"steps": [dict(STEP)]}

    def without_pause(self, s):
        first, *rest = self.steps(s) or [STEP]
        return {"steps": [{**first, "start_delay_s": 0.0}, *rest]} if first["start_delay_s"] == STEP["start_delay_s"] else {}

    def one_train(self, s):
        first, *rest = self.steps(s) or [STEP]
        return {**s, "steps": [{**first, "start_delay_s": 0.0}, *rest]}

    def short(self, s):
        steps = self.steps(s)
        if len(steps) != 1:
            return f"{len(steps)} steps"
        t = self.step_timing(steps[0])
        return f"{t.inter_hz:g} Hz, {t.pulse_ms:g} ms, {t.train_on_s:g} s"

    def steps(self, s: dict) -> list[dict]:
        return [{**STEP, **step} for step in s["steps"]]

    def step_timing(self, step: dict) -> Timing:
        whole = {f.name for f in fields(Timing) if isinstance(f.default, int)}
        return Timing(**{f.key: int(step[f.key]) if f.key in whole else float(step[f.key]) for f in FIELDS})

    def line_problem(self, line):
        analog = line.lower().rsplit("/", 1)[-1].startswith("ao")
        if self.analog != analog:
            return f"{line} is {'an analog' if analog else 'a digital'} line, the output is set to {self.output}."
        return ""

    def step_problems(self, step: dict, rate: float) -> list[str]:
        """Why this step cannot be played. Nothing is made to fit."""
        t, shape = self.step_timing(step), step["shape"]
        if shape not in SHAPES:
            return [f"There is no shape {shape}."]
        if not self.analog:
            return t.problems(rate) if shape == "square" else ["A digital line gives only square pulses."]
        # a wave may go on without a pause, but not a square: it would be one long pulse
        out = t.problems(rate, touching=shape != "square")
        volts = float(step["volts"])
        if not math.isfinite(volts) or volts == 0:
            return [*out, "Enter the volts of the pulse."]
        ends = (-abs(volts), abs(volts)) if shape in BOTH_SIDES else (min(0.0, volts), max(0.0, volts))
        if ends[0] < self.lowest or ends[1] > self.highest:
            out.append(f"{ends[0]:g} to {ends[1]:g} V is outside the limits of this module ({self.lowest:g} to {self.highest:g} V).")
        need = SMOOTH.get(shape, 1)
        if not out and round(t.pulse_ms / 1000 * rate) < need:
            out.append(f"A pulse of this shape needs at least {1000 * need / rate:g} ms on this board.")
        return out

    def problems(self, s, lines, rate):
        steps = self.steps(s)
        if not steps:
            return ["There is no step."]
        out = [f"Step {k}: {p}" if len(steps) > 1 else p for k, step in enumerate(steps, 1) for p in self.step_problems(step, rate)]
        if not out and sum(self._count(self.step_timing(step)) for step in steps) > MOST_PULSES:
            out.append(f"More than {MOST_PULSES:,} pulses.")
        return out

    @staticmethod
    def _count(t: Timing) -> int:
        return t.trains * t.bursts_per_train * t.pulses_per_burst

    def begins(self, s) -> list[tuple[float, float]]:
        """(first pulse, end) of each step in s after the start of the recording. The end is that of its last train."""
        out, at = [], 0.0
        for step in self.steps(s):
            t = self.step_timing(step)
            first = at + t.start_delay_s
            at = first + t.trains * (t.train_on_s + t.train_off_s) - t.train_off_s
            out.append((first, at))
        return out

    def edges(self, s, rate):
        on, off = [], []
        for step, (first, _) in zip(self.steps(s), self.begins(s)):
            a, b = self.step_timing({**step, "start_delay_s": first}).ticks(rate)
            on.append(a)
            off.append(b)
        return {"trigger": (np.concatenate(on), np.concatenate(off))}

    def forms(self, s, rate=None):
        return {"trigger": tuple((self._count(self.step_timing(step)), step["shape"], float(step["volts"])) for step in self.steps(s))} \
            if self.analog else {}

    def words(self, s):
        return "; ".join(f"step {k}: " + ", ".join(f"{x} {v}" for x, v in step.items() if self.analog or x not in ("shape", "volts"))
                         for k, step in enumerate(self.steps(s), 1))


def own_modules(cfg: dict) -> dict:
    """key -> module, of those that were made on this computer. A removed one is None in the settings."""
    return {k: OwnModule(k, what) for k, what in (cfg.get("stim_modules") or {}).items() if what}


def check_module(name: str, output: str, lowest_v: float, highest_v: float) -> str:
    """What is wrong with it, or an empty text."""
    if not name or len(name) > 30 or not name.isprintable():
        return "Enter a name of at most 30 letters."
    if output not in OUTPUTS:
        return f"{output!r} is not one of {', '.join(OUTPUTS)}."
    if not (math.isfinite(lowest_v) and math.isfinite(highest_v) and -BOARD_V <= lowest_v <= 0 <= highest_v <= BOARD_V and lowest_v < highest_v):
        return f"The limits have to be from {-BOARD_V:g} to 0 V and from 0 to {BOARD_V:g} V: the line is at 0 V between the pulses."
    return ""
