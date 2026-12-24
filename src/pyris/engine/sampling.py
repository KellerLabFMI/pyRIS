"""What to know when signals are recorded in very short steps: said wherever somebody asks for less than 0.1 ms (gui/limit_tip.py)."""

from __future__ import annotations

import math
from dataclasses import dataclass

SHORT_US = 100.0  # below this it is said


@dataclass(frozen=True)
class InputLimits:
    """What a board can do at its analog inputs, in samples per second."""
    name: str
    one_hz: float  # with one input alone
    all_hz: float  # of all inputs together
    at_once: bool = False  # each input has a converter of its own, so that they are read at the same time

    def fastest(self, inputs: int) -> float:
        """For each of so many inputs."""
        return self.one_hz if self.at_once or inputs < 2 else min(self.one_hz, self.all_hz / inputs)

    def problem(self, inputs: int, hz: float) -> str:
        """Why so many inputs cannot be read that fast, or an empty text."""
        top = self.fastest(inputs)
        return "" if hz <= top * 1.0001 else (f"{hz:,.0f} Hz are too fast for {n_channels(inputs)}: {self.name} gives at most {whole(top)} for each. "
                                              "Record fewer channels, or at a lower rate.")


def n_channels(n: int) -> str:
    return f"{n} channel{'s' * (n != 1)}"


def whole(hz: float) -> str:
    """Rounded down, so that this rate can be entered: 142,857 Hz"""
    return f"{math.floor(hz + 1e-6):,} Hz"


def _n(value: float) -> str:
    return f"{value:.3g}" if value < 1000 else f"{value:,.0f}"


def what_to_know(inputs: int, hz: float, limits: InputLimits | None, value_bytes: int = 8) -> tuple[str, ...]:
    """In sentences: so many analog inputs, each with hz samples per second. value_bytes: in the file, 8 in an .lvd file."""
    out, turns = [], inputs > 1 and not (limits and limits.at_once)
    each = f"each of {inputs} inputs" if inputs > 1 else "one input"
    if limits is None:
        out.append("Fastest rate: not known before the board is connected.")
    else:
        top = limits.fastest(inputs)
        out.append(f"Fastest rate: {limits.name} gives {_n(top)} samples per second for {each}. " + (
            f"{_n(hz)} is too much for it: record fewer inputs, or at a lower rate. The numbers below are for {_n(top)}." if hz > top * 1.0001 else
            "This is its limit, with nothing to spare." if hz > 0.9 * top else f"{_n(hz)} is within that."))
        hz = min(hz, top)
    if turns:
        apart = 1e6 / (hz * inputs)
        out += [f"Not truly parallel: the board reads the inputs one after the other, up to {_n(apart)} µs apart. "
                f"The last one is read up to {_n(apart * (inputs - 1))} µs after the first.",
                f"Crosstalk: each input gets at most {_n(apart)} µs to settle. A source with high impedance, or a big step on the input before, can leak "
                "into the next one. Half this rate is safer for analog signals; TTL signals mind this less."]
    out.append(f"File size: {_n(inputs * hz * value_bytes * 3600 / 1e9)} GB per hour.")
    if hz > 10000:
        out.append("Slow signals, such as running, need only 1,000 to 10,000 samples per second.")
    return tuple(out)
