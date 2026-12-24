"""What the drivers of the stimulation lines (drivers/pulse_out/) have in common."""

from __future__ import annotations

import re

import numpy as np

from ..device import Driver
from ..stim.own import wave

HIGH_V = 5.0  # of a trigger that is given by an analog output; low is 0 V
_LINE = re.compile(r"^/?([A-Za-z]\w*)/(port0/line(?:[0-9]|[12][0-9]|3[01])|ao[0-9])$")


def split_line(line: str) -> tuple[str, str]:
    """("Dev1", "port0/line8" or "ao3"). ValueError for anything else: only port0 and the analog outputs have a clock."""
    m = _LINE.match(str(line).strip())
    if not m:
        raise ValueError(f"{line} is not a line such as Dev1/port0/line8 or Dev1/ao3.")
    return m[1], m[2]


class PulseOut(Driver):
    """Pulses on lines of one board, on its own clock. They wait for the start trigger and come once."""

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.rate = float(cfg["pulse_out"]["sample_rate_hz"])
        self.start_in = str(cfg["pulse_out"]["start_in"]).strip()
        self.label = self.title

    def open(self) -> str:
        """Find the board. Returns its name. Its lines are not touched before load()."""
        raise NotImplementedError

    def load(self, plays, at_once: bool = False) -> None:
        """plays: stim.control.Play, each on a line of its own. All lines go low; the pulses begin with the next start trigger.
        at_once: they do not wait for it, but come with every fire()."""
        raise NotImplementedError

    def fire(self) -> None:
        """Play the pulses once, now. Those of the last call have to be over."""
        raise NotImplementedError

    def saw_start(self) -> None:
        """The start trigger was seen at an input. Only the simulated board needs to be told."""

    def played(self) -> int:
        """Samples given since the start trigger."""
        raise NotImplementedError

    def end(self) -> None:
        """Stop at once; all lines that were loaded are low."""
        raise NotImplementedError

    def close(self) -> None:
        self.end()

    @staticmethod
    def samples(plays) -> np.ndarray:
        """High or not: one row per line. The last sample is low, and the board holds it."""
        out = np.zeros((len(plays), 1 + max(int(p.off.max()) for p in plays)), dtype=bool)
        for row, p in zip(out, plays):
            for on, off in zip(p.on.tolist(), p.off.tolist()):
                row[on:off] = True
        return out

    @staticmethod
    def volts(play, n: int) -> np.ndarray:
        """n samples of an analog output, 0 V between the pulses and at the end."""
        out = np.zeros(n)
        forms = play.forms or ((len(play.on), "square", HIGH_V),)
        k = 0
        for count, shape, volts in forms:
            if count:
                pulse = wave(shape, volts, int(play.off[k] - play.on[k]))  # the pulses of one step are equally long
                for on in play.on[k:k + count].tolist():
                    out[on:on + len(pulse)] = pulse
            k += count
        return out
