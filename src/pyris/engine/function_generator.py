"""The function generator of the panel "Test outputs": outputs that go up and down by themselves, to check a wire, a light or a mirror while nothing runs.

A wave is {"shape", "hz"} with "width_ms" for pulses, and "amplitude_v" and "offset_v" for the galvos. It changes an output that is switched on
by hand; one without a wave stays on. The board plays all waves of a moment from its own clock (HandWaves). Only a board that has none for its
digital lines, and the lines that the ephys sets by software, get theirs from the computer: slowly, and not to the ms.

Every kind of output has a highest frequency and a shortest time that it is high or low. What is beyond them is refused, never clipped.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, replace

import numpy as np

from .laser import shortest_pulse_us, shutter_ms
from .timing import Schedule

NAMES = {"square": "Square wave", "pulses": "Pulses", "sine": "Sine", "triangle": "Triangle", "ramp_up": "Ramp up", "ramp_down": "Ramp down"}
DIGITAL = ("square", "pulses")
ANALOG = {"sine": lambda p: np.sin(2 * np.pi * p),
          "triangle": lambda p: 1 - 4 * np.abs(np.mod(p + 0.25, 1.0) - 0.5),
          "square": lambda p: np.where(p < 0.5, 1.0, -1.0),
          "ramp_up": lambda p: 2 * p - 1,
          "ramp_down": lambda p: 1 - 2 * p}
JUMPS = ("square", "ramp_up", "ramp_down")  # the mirror goes from one side to the other at once

LINE_HZ, LINE_MS = 1000.0, 0.1  # lights and triggers
SHUTTER_HZ, SHUTTER_MS = 5.0, 20.0  # it moves: a blade that never rests gets hot and wears out
START_HZ, START_MS = 1.0, 50.0  # whatever listens to the start trigger begins a recording each time
SOFTWARE_HZ, SOFTWARE_MS = 5.0, 50.0  # set by the computer
GALVO_HZ, JUMP_HZ = 100.0, 20.0
PIEZO_HZ = 5.0  # it carries the objective
LEAST_HZ = 0.1
OWN_RISK = "pyRIS does not know what is connected to this output. It gets 5 V."  # of one that the user has added
TRAIN_S = 60.0  # the counters of the ephys play a train of this length. What needs the warnings (Risk) is switched off after it


@dataclass(frozen=True)
class Limits:
    shapes: tuple = DIGITAL
    max_hz: float = LINE_HZ
    shortest_ms: float = LINE_MS
    jump_hz: float = 0.0  # galvos: highest frequency of the shapes in JUMPS
    limit_v: float = 0.0
    centre_v: float = 0.0
    step_v: float = 0.0  # galvos: the largest step
    low_v: float | None = None  # None: -limit_v
    rate_hz: float = 0.0  # galvos: samples of the board, for the step from one to the next of a smooth wave

    @property
    def lowest_v(self) -> float:
        return -self.limit_v if self.low_v is None else self.low_v

    @property
    def room_v(self) -> float:
        """The largest amplitude around the centre."""
        return min(self.limit_v - self.centre_v, self.centre_v - self.lowest_v)

    def highest_hz(self, shape: str) -> float:
        return self.jump_hz if self.limit_v and shape in JUMPS else self.max_hz

    def by_software(self) -> Limits:
        return replace(self, max_hz=min(self.max_hz, SOFTWARE_HZ), shortest_ms=max(self.shortest_ms, SOFTWARE_MS))


def limits(cfg: dict, key: str, shutters: dict, clock: bool = True) -> Limits:
    """Of an output of the imaging board. shutters: those of OutputLines. clock: the board has one for its digital lines."""
    kind, _, name = key.partition(":")
    if kind == "galvo":
        g = cfg["galvo"]
        return Limits(tuple(ANALOG), GALVO_HZ, 0.0, JUMP_HZ, float(g["limit_v"]), float(cfg["calibration"]["center_v"]["xy".index(name)]),
                      float(g["max_step_v"]), rate_hz=float(cfg["board"]["sample_rate_hz"]))
    if kind == "shutter":
        out = Limits(max_hz=SHUTTER_HZ, shortest_ms=max(SHUTTER_MS, float(shutters[name]["open_ms"])))
    elif kind == "recording":
        out = Limits(max_hz=START_HZ, shortest_ms=START_MS)
    elif kind == "laser":
        moves = sum(shutter_ms(cfg["laser"]))  # 0 for a laser that is switched directly
        out = Limits(max_hz=SHUTTER_HZ, shortest_ms=max(SHUTTER_MS, moves)) if moves else \
            Limits(shortest_ms=max(LINE_MS, shortest_pulse_us(cfg["laser"]) / 1000))
    else:
        out = Limits()
    return out if clock else out.by_software()


def problem(wave: dict, most: Limits) -> str:
    """Why this wave is refused, or an empty text."""
    shape, hz = wave.get("shape"), float(wave.get("hz") or 0)
    if shape not in most.shapes:
        return f"This output has no wave called {shape}."
    highest = most.highest_hz(shape)
    if not LEAST_HZ <= hz <= highest:  # nor what is not a number
        return f"{NAMES[shape]}: {LEAST_HZ:g} to {highest:g} Hz here, not {hz:g} Hz."
    if most.limit_v:
        amplitude, offset = float(wave["amplitude_v"]), float(offset_of(wave, most))
        if not amplitude > 0 or not (most.lowest_v <= offset - amplitude and offset + amplitude <= most.limit_v):
            limits_ = f"the galvo limits (±{most.limit_v:g} V)" if most.low_v is None else f"the limits of this output ({most.low_v:g} to {most.limit_v:g} V)"
            return f"±{amplitude:g} V around {offset:g} V is outside {limits_}."
        if shape in JUMPS and 2 * amplitude > most.step_v:
            return f"{NAMES[shape]}: its jump of {2 * amplitude:g} V is more than the largest step of the galvos ({most.step_v:g} V)."
        steepest = {"sine": 2 * np.pi, "triangle": 4.0}.get(shape, 0.0) * amplitude * hz  # V/s
        if most.rate_hz and steepest / most.rate_hz > most.step_v:
            return f"{NAMES[shape]}: it moves further from sample to sample than the largest step of the galvos ({most.step_v:g} V)."
        return ""
    high = high_ms(wave)
    if not min(high, 1000 / hz - high) >= most.shortest_ms * (1 - 1e-9):
        return f"This output has to stay high and low for at least {most.shortest_ms:g} ms each time."
    return ""


def offset_of(wave: dict, most: Limits) -> float:
    return most.centre_v if wave.get("offset_v") is None else wave["offset_v"]


def high_ms(wave: dict) -> float:
    return float(wave.get("width_ms") or 0) if wave["shape"] == "pulses" else 500 / float(wave["hz"])


def one_period(wave: dict, rate: float) -> np.ndarray:
    """The volts of one period, for a board that repeats them. It begins at the offset, or at one end with the shapes in JUMPS."""
    n = max(2, round(rate / float(wave["hz"])))
    return float(wave["offset_v"]) + float(wave["amplitude_v"]) * ANALOG[wave["shape"]](np.arange(n) / n)


def pulses(wave: dict | None, rate: float, seconds: float = TRAIN_S) -> tuple[np.ndarray, np.ndarray]:
    """(first high sample, first low sample) of all pulses in this time. None: high from its beginning to its end."""
    n = round(seconds * rate)
    if wave is None:
        return np.zeros(1, np.int64), np.full(1, n, np.int64)
    period = max(2, round(rate / float(wave["hz"])))
    on = np.arange(0, n - period + 1, period, dtype=np.int64)
    return on, on + min(period - 1, max(1, round(high_ms(wave) * rate / 1000)))


def check_sure(out: dict, on: bool, sure: bool) -> None:
    """An output with a `risk` is only switched on by somebody who has read the warnings (gui/risk_dialog.py). RuntimeError otherwise."""
    if on and out.get("risk") and not sure:
        raise RuntimeError(f"{out['name']}: {out['risk']} It is only switched on by hand after both warnings were confirmed.")


def words(wave: dict) -> str:
    """For the log."""
    volts = f", ±{wave['amplitude_v']:g} V" if "amplitude_v" in wave else ""
    return f"{NAMES[wave['shape']].lower()}, {wave['hz']:g} Hz{volts}" + (f", {wave['width_ms']:g} ms" if wave["shape"] == "pulses" else "")


class HandWaves:
    """What the board plays, forever: `word` with the lines that stay as they are, and the waves of the others. An axis without a wave stays at its
    volts. Each period is a whole number of samples, so all are equally long."""

    total_ticks = None
    follows, camera_waits, focus = None, False, None
    preroll = 0
    manual_shutter_word = 0  # part of word
    of_tests = True

    def __init__(self, rate: float, word: int, volts, lines: dict, axes: dict, power_v: float | None = None):
        """lines: {bit: wave}, axes: {"x" | "y": wave with its offset}, volts: of (x, y) where there is no wave."""
        self.s = Schedule("test", rate, 1, 1, 0, 1)
        self.rate, self.word, self.volts, self.axes, self.power_v = rate, int(word), volts, axes, power_v
        self.lines = {bit: (n := self._period(w), min(n - 1, max(1, round(high_ms(w) * rate / 1000)))) for bit, w in lines.items()}

    def _period(self, wave: dict) -> int:
        return max(2, round(self.rate / float(wave["hz"])))

    def chunk(self, start: int, n: int) -> tuple[np.ndarray, np.ndarray]:
        t = np.arange(start, start + n, dtype=np.int64)
        do = np.full(n, self.word, dtype=np.uint32)
        for bit, (period, high) in self.lines.items():
            do |= np.where(t % period < high, np.uint32(1 << bit), np.uint32(0))
        ao = []
        for axis, volts in zip("xy", self.volts):
            w = self.axes.get(axis)
            if w is None:
                ao.append(np.full(n, float(volts)))
            else:
                period = self._period(w)
                ao.append(float(w["offset_v"]) + float(w["amplitude_v"]) * ANALOG[w["shape"]](t % period / period))
        if self.power_v is not None:
            ao.append(np.full(n, float(self.power_v)))
        return do, np.array(ao, dtype=np.float64)


class Blinker:
    """A line that only software can set, up and down until end(). Its times are those of the computer: for a look at a wire, not for a measurement."""

    def __init__(self, put, wave: dict, failed):
        """put(high) sets the line. failed(text): it could not be set, and the wave has ended."""
        self._put, self._failed, self._over = put, failed, threading.Event()
        self._period, self._high = 1 / float(wave["hz"]), high_ms(wave) / 1000
        self._thread = threading.Thread(target=self._run, name="function generator", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            while not self._over.is_set():
                begin = time.perf_counter()
                self._put(True)
                self._over.wait(self._high)
                self._put(False)
                self._over.wait(max(0.0, begin + self._period - time.perf_counter()))
        except Exception as error:
            self._failed(str(error) or type(error).__name__)

    def end(self) -> None:
        """The line is low afterwards."""
        self._over.set()
        self._thread.join()
        self._put(False)
