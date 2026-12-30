"""Slow currents through electrodes on the head: temporal interference (tTIS) and direct current (tDCS).

An analog output of an NI board gives the volts, a current stimulator of its own turns them into mA. How many mA it gives for one volt, and how much current it
may give, is entered with the line (stim_lines) and has no preset. The current itself has none either.

One block of current is one wave as long as the block, with a ramp at both ends. It is described by a text, which is also what the files of a recording say, so
that a block of an hour is computed a piece at a time (engine/auxrec/pulse_out.py).

tTIS: Grossman et al., Cell 2017, https://doi.org/10.1016/j.cell.2017.05.024. Two currents of kHz frequencies, too fast for neurons to follow, add up in the
tissue to one that grows and shrinks with their difference. The presets are those with which hippocampus was stimulated there: 2 kHz, 10 Hz difference, ramps of
0.5 s, 10 s on and 10 s off.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import TYPE_CHECKING

from .base import START, Field, Module
from .pattern import Timing
from .precision import Need

if TYPE_CHECKING:  # see pattern.py
    import numpy as np

BOARD_V = 10.0  # no analog output of the boards gives more
PER_PERIOD = 20  # samples that a sine needs, as in own.py
_TEXT = re.compile(r"(?:steady|sine ([\d.e+-]+) Hz) ([\d.e+-]+) s with ramps of ([\d.e+-]+) s")


# ---------------------------------------------------------------------- the wave
@dataclass(frozen=True)
class Block:
    seconds: float  # with both ramps
    ramp_s: float
    hz: float | None = None  # None: steady

    def __str__(self) -> str:
        return f"{'steady' if self.hz is None else f'sine {self.hz:.12g} Hz'} {self.seconds:.12g} s with ramps of {self.ramp_s:.12g} s"

    def samples(self, i: np.ndarray, n: int) -> np.ndarray:
        """Samples i of the block, which has n of them, from -1 to 1."""
        import numpy as np
        ramp = self.ramp_s / self.seconds * n
        out = np.clip(np.minimum(i, n - i) / ramp, 0.0, 1.0) if ramp > 0 else np.ones(len(i))
        return out if self.hz is None else out * np.sin(2 * np.pi * (self.hz * self.seconds) * (i / n))


@lru_cache(maxsize=256)
def block_of(shape: str) -> Block | None:
    """The block that a text describes; None: it is another shape."""
    m = _TEXT.fullmatch(shape)
    return Block(float(m[2]), float(m[3]), float(m[1]) if m[1] else None) if m else None


# ---------------------------------------------------------------------- modules
HIGHEST = Field("highest_ma", "Highest current", " mA", hi=100, decimals=4, empty="Not entered",
                tip="More than this is refused. Choose it for the animal and the electrodes, not for what the stimulator can do")
SAFE_TO_LEAVE = Need("Someone beside the animal who can switch the stimulator off", None,
                     "if the computer itself fails while the current is on, an output of the board can keep its last voltage.")


def _gain(key: str, name: str) -> Field:
    return Field(key, name, " mA/V", hi=1000, decimals=4, empty="Not entered", tip="What this stimulator gives for one volt at its input, in the range that is set at it")


class Current(Module):
    """Blocks of current with ramps."""
    example = "Dev1/ao0"
    pairs: tuple = ()  # (output line, setting with its mA, value of the line with its mA for 1 V)

    def defaults(self):
        return {f.key: f.start for f in self.fields}

    def line_problem(self, line):
        return "" if line.lower().rsplit("/", 1)[-1].startswith("ao") else f"{line} is not an analog output, such as {self.example}."

    def short(self, s):
        return f"{' and '.join(f'{float(s[ma]):g}' for _, ma, _ in self.pairs)} mA, {float(s['on_s']):g} s"

    def block(self, s: dict) -> Block:
        ramp = float(s["ramp_s"])
        return Block(float(s["on_s"]) + 2 * ramp, ramp)

    def timing(self, s) -> Timing:
        """All blocks as one train."""
        seconds, blocks = self.block(s).seconds, int(s.get("blocks", 1))
        period = seconds + float(s.get("off_s", 0.0))
        return Timing(start_delay_s=float(s["start_delay_s"]), pulse_ms=1000 * seconds, inter_hz=1 / period, train_on_s=blocks * period)

    def problems(self, s, lines, rate):
        s = {**self.defaults(), **s}
        if not all(math.isfinite(float(s[f.key])) for f in self.fields if not f.choices):
            return ["A value is not a number."]
        if not float(s["on_s"]) > 0:
            return ["Enter how long the full current is on."]
        if float(s["ramp_s"]) < 0 or float(s.get("off_s", 0)) < 0 or int(s.get("blocks", 1)) < 1:
            return ["Times cannot be below 0, and there is at least one block."]
        return [p.replace("A pulse of", "A block of") for p in self.timing(s).problems(rate, touching=True)]

    def volts(self, s: dict) -> dict:
        """signal -> volts at the board for the full current. 0: not known, as the stimulator is not."""
        return {signal: float(s[ma]) / gain if (gain := float(s.get(per_v) or 0)) > 0 else 0.0 for signal, ma, per_v in self.pairs}

    def refused(self, s, lines):
        out, highest = [], float(s.get("highest_ma") or 0)
        many = len(self.pairs) > 1
        if many and not all(signal in lines for signal in self.signals):
            out.append("Each pair needs an output.")
        if not all(float(s[ma]) > 0 for _, ma, _ in self.pairs):
            out.append(f"Enter the current{' of both pairs' if many else ''}.")
        if not all(float(s.get(per_v) or 0) > 0 for *_, per_v in self.pairs):
            out.append("Enter how much current the stimulator gives for 1 V (Lines).")
        if not highest > 0:
            out.append("Enter the highest current that is allowed (Lines).")
        elif (most := max(float(s[ma]) for _, ma, _ in self.pairs)) > highest:
            out.append(f"{most:g} mA is more than the highest current that is allowed, {highest:g} mA.")
        if (most := max(map(abs, self.volts(s).values()))) > BOARD_V:
            out.append(f"This needs {most:.3g} V, the board gives {BOARD_V:g} V at most. Choose a range of the stimulator with more current for 1 V.")
        return out

    def edges(self, s, rate):
        ticks = self.timing({**self.defaults(), **s}).ticks(rate)
        return dict.fromkeys(self.signals, ticks)

    def waves(self, s: dict) -> dict:
        """signal -> its Block."""
        return dict.fromkeys(self.signals, self.block(s))

    def forms(self, s, rate=None):
        waves, volts = self.waves(s), self.volts(s)
        return {signal: ((int(s.get("blocks", 1)), str(waves[signal]), volts[signal]),) for signal in self.signals}

    def _at_board(self, s: dict, signal: str) -> str:
        v = self.volts(s)[signal]
        return f", {abs(v):.3g} V at the board" if v else ""


class TemporalInterference(Current):
    key, name = "ttis", "tTIS"
    about = "Temporal interference: two currents with slightly different frequencies, each through its own pair of electrodes and from its own current stimulator."
    signals = {"trigger": "Pair 1 line", "pair2": "Pair 2 line"}
    row = "Pair 1"
    fields = (
        Field("ma_1", "Current, pair 1", " mA", hi=100, decimals=4, start=0.0, empty="Not entered", tip="Height of the sine, from 0 to its peak"),
        Field("ma_2", "Current, pair 2", " mA", hi=100, decimals=4, start=0.0, empty="Not entered", tip="Height of the sine, from 0 to its peak"),
        Field("carrier_hz", "Frequency, pair 1", " Hz", hi=20000, start=2000.0, tip="Frequency of the sine of pair 1"),
        Field("difference_hz", "Difference, pair 2", " Hz", hi=1000, start=10.0,
              tip="Pair 2 gets the frequency of pair 1 and this. The sum of both fields grows and shrinks at this rate. 0: no beat, as a control"),
        replace(START, name="First block after", start=10.0),
        Field("on_s", "Full current for", " s", start=10.0, tip="In each block, between its two ramps"),
        Field("ramp_s", "Ramp up and down", " s", start=0.5, tip="Added before and after the full current"),
        Field("off_s", "Pause between blocks", " s", start=10.0, tip="Without current, from the end of one ramp to the start of the next"),
        Field("blocks", "Number of blocks", lo=1, hi=10000, decimals=0, start=1, tip="How often the current is switched on in one recording"))
    device = (_gain("ma_per_v_1", "Current for 1 V, pair 1"), _gain("ma_per_v_2", "Current for 1 V, pair 2"), HIGHEST)
    pairs = (("trigger", "ma_1", "ma_per_v_1"), ("pair2", "ma_2", "ma_per_v_2"))

    def hz(self, s) -> dict:
        return {"trigger": float(s["carrier_hz"]), "pair2": float(s["carrier_hz"]) + float(s["difference_hz"])}

    def waves(self, s):
        b = self.block(s)
        return {signal: Block(b.seconds, b.ramp_s, hz) for signal, hz in self.hz(s).items()}

    def problems(self, s, lines, rate):
        s = {**self.defaults(), **s}
        out = super().problems(s, lines, rate)
        if not out:
            fastest = max(self.hz(s).values())
            if not float(s["carrier_hz"]) > 0 or float(s["difference_hz"]) < 0:
                out.append("The frequency has to be above 0, and the difference not below it.")
            elif fastest * PER_PERIOD > rate:
                out.append(f"With steps of {1e6 / rate:g} µs the board gives sines of up to {rate / PER_PERIOD:g} Hz, not of {fastest:g} Hz.")
        return out

    def note(self, s):
        hz = self.hz(s)
        return "\n".join([*(f"Pair {k}: {hz[signal]:g} Hz, {float(s[ma]):g} mA{self._at_board(s, signal)}."
                            for k, (signal, ma, _) in enumerate(self.pairs, 1) if float(s[ma]) > 0),
                          f"The beat: {float(s['difference_hz']):g} Hz." if float(s["difference_hz"]) > 0 else "No beat: both pairs have the same frequency."])

    def stimulator(self, s):
        return (Need("Two current stimulators that are isolated from each other and from the board", None, "otherwise a part of the current flows from one pair to the other."),
                Need(f"Stimulators that follow {max(self.hz(s).values()):,.0f} Hz with the electrodes connected", None,
                     "look at both currents and their beat with an oscilloscope, in saline, before an animal is connected."),
                SAFE_TO_LEAVE)


class DirectCurrent(Current):
    key, name = "tdcs", "tDCS"
    about = "Direct current through an electrode on the head and a large one on the body, from a current stimulator. Armed for one recording."
    signals = {"trigger": "Output line"}
    once = True  # not again with the next recording because it was forgotten
    fields = (
        Field("ma", "Current", " mA", hi=100, decimals=4, start=0.0, empty="Not entered", tip="Current between the two ramps"),
        replace(START, name="Ramp up after", start=10.0),
        Field("on_s", "Full current for", " s", start=0.0, empty="Not entered", tip="Between the two ramps"),
        Field("ramp_s", "Ramp up and down", " s", start=10.0, tip="Added before and after the full current"),
        Field("polarity", "Electrode on the head", choices={"anode": "Anode (+)", "cathode": "Cathode (-)"}, start="anode",
              tip="Connect it to the + output of the stimulator. For the cathode pyRIS gives negative volts"),
        Field("area_mm2", "Area of this electrode", " mm²", hi=10000, start=0.0, empty="Not entered", tip="Where it touches. Only for the current density below, which is written into the file"))
    device = (_gain("ma_per_v", "Current for 1 V"), HIGHEST)
    pairs = (("trigger", "ma", "ma_per_v"),)

    def volts(self, s):
        sign = -1 if s["polarity"] == "cathode" else 1
        return {signal: sign * v for signal, v in super().volts(s).items()}

    def problems(self, s, lines, rate):
        if {**self.defaults(), **s}["polarity"] not in ("anode", "cathode"):
            return [f"There is no {s['polarity']}."]
        return super().problems(s, lines, rate)

    @staticmethod
    def density(s) -> float:
        """A/m² below the electrode on the head; 0: its area is not entered."""
        return 1000 * float(s["ma"]) / float(s["area_mm2"]) if float(s["area_mm2"]) > 0 else 0.0

    def note(self, s):
        if not float(s["ma"]) > 0:
            return ""
        density = self.density(s)
        return f"{float(s['ma']):g} mA{self._at_board(s, 'trigger')}" + (f", {density:.3g} A/m² below the electrode." if density else ".")

    def words(self, s):
        return super().words({**s, "density_a_m2": round(self.density(s), 3)} if self.density(s) else s)

    def stimulator(self, s):
        return (Need("A current stimulator that follows a steady voltage, isolated from the board", None,
                     "one that is made for pulses may not. Check it with a resistor, over the whole time."),
                Need("An electrode with gel or saline, and its resistance looked at before and after", None, "pyRIS does not measure it."),
                SAFE_TO_LEAVE)
