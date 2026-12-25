"""What the analog input drivers (drivers/analog_in/) have in common."""

from __future__ import annotations

import copy
import re

import numpy as np

from ..device import Driver
from ..sampling import InputLimits


def input_problem(name: str, inputs=(), board: str = "", terminal: str = "") -> str:
    """Why `name` is not an input that can be sampled, or an empty text. inputs: those of the board, if it is known."""
    if not re.fullmatch(r"ai(0|[1-9]\d*)", name):
        return f"{name!r} is not the name of an input. It is ai and a number, for example ai5." if name else "The channel has no input."
    if inputs and name not in inputs:
        wired = " with differential wiring" if terminal == "DIFF" else ""
        return f"{board} has no input {name}{wired}. It has {ranges(inputs)}."
    return ""


def ranges(inputs) -> str:
    """ai0 to ai7, ai16 to ai23"""
    numbers, parts = sorted(int(i.removeprefix("ai")) for i in inputs), []
    for n in numbers:
        if parts and parts[-1][1] == n - 1:
            parts[-1][1] = n
        else:
            parts.append([n, n])
    return ", ".join(f"ai{a}" if a == b else f"ai{a} to ai{b}" for a, b in parts)


class AnalogIn(Driver):
    """The board samples all channels on its own clock into the memory of its driver; read() empties that."""

    inputs: tuple = ()  # of the board, with the wiring that is set (analog_in.terminal); known once it is open

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        a = cfg["analog_in"]
        self.rate = float(a["sample_rate_hz"])  # start() puts the rate here that the board really has
        self.block = max(1, round(self.rate * float(a["block_ms"]) / 1000))
        self.label = self.title
        self.limits: InputLimits | None = None  # open() puts here what the board can do

    def open(self) -> str:
        """Find the board. Returns its name."""
        raise NotImplementedError

    def input_problem(self, name: str) -> str:
        """Why this board has no such input, or an empty text."""
        return input_problem(name, self.inputs, self.label, self.cfg["analog_in"]["terminal"])

    def use(self, sections: dict) -> None:
        """Other channels or another trigger, from the next start() on. A driver has settings of its own (drivers.connect)."""
        self.cfg.update(copy.deepcopy(sections))

    def start(self) -> None:
        raise NotImplementedError

    def read(self) -> np.ndarray:
        """The next samples in volts, [samples x channels]; waits for them. An error if any were lost."""
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        self.stop()
