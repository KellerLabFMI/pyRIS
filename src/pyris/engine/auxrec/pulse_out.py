"""What the drivers of the stimulation lines (drivers/pulse_out/) have in common.

At 10 µs per sample an hour of pulses is too much to compute before a recording. So the samples are made a piece at a time, and the driver keeps its
board supplied. Short patterns are in the board's buffer before the start trigger comes.
"""

from __future__ import annotations

import re

import numpy as np

from ..device import Driver
from ..stim.own import wave
from ..stim.precision import BoardLimits

HIGH_V = 5.0  # of a trigger that is given by an analog output; low is 0 V
LONGEST_ON_CALL_S = 60.0  # the pulses of a module that waits for a trigger are in the memory of the board as a whole
_LINE = re.compile(r"^/?([A-Za-z]\w*)/(port0/line(?:[0-9]|[12][0-9]|3[01])|ao[0-9])$")


def split_line(line: str) -> tuple[str, str]:
    """("Dev1", "port0/line8" or "ao3"). ValueError for anything else: only port0 and the analog outputs have a clock."""
    m = _LINE.match(str(line).strip())
    if not m:
        raise ValueError(f"{line} is not a line such as Dev1/port0/line8 or Dev1/ao3.")
    return m[1], m[2]


def is_digital(line: str) -> bool:
    return split_line(line)[1].startswith("port")


def parts_of(plays) -> set[bool]:
    """The parts of the board that these pulses need, True for the digital lines, False for the analog outputs. Each part has one clock, so it either follows
    the start trigger or waits to be called, and plays the pulses of one module at a time when it is called."""
    return {is_digital(p.line) for p in plays}


class PulseOut(Driver):
    """Pulses on lines of one board, on its own clock. They wait for the start trigger and come once, or come whenever they are called."""

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.rate = float(cfg["pulse_out"]["sample_rate_hz"])
        self.start_in = str(cfg["pulse_out"]["start_in"]).strip()
        self.label = self.title

    def open(self) -> str:
        """Find the board. Returns its name. Its lines are not touched before load()."""
        raise NotImplementedError

    def limits(self) -> BoardLimits:
        """What this board can do. Called after open()."""
        raise NotImplementedError

    def load(self, plays, on_call: dict | None = None) -> None:
        """plays: stim.control.Play, each on a line of its own. All lines go low; the pulses begin with the next start trigger.
        on_call: name -> its plays, which do not wait for it, but come with every fire(name). They are on other parts of the board (parts_of) than plays."""
        raise NotImplementedError

    def fire(self, name: str) -> bool:
        """Play these pulses once, now. False: a part of the board that they need still plays, and nothing was given."""
        raise NotImplementedError

    def saw_start(self) -> None:
        """The start trigger was seen at an input. Only the simulated board needs to be told."""

    def problem(self) -> str:
        """Why the pulses have ended too early, or an empty text."""
        return ""

    def played(self) -> int:
        """Samples given since the start trigger."""
        raise NotImplementedError

    def end(self) -> None:
        """Stop at once; all lines that were loaded are low."""
        raise NotImplementedError

    def close(self) -> None:
        self.end()

    @staticmethod
    def length(plays) -> int:
        """Samples of the whole pattern. The last one is low, and the board holds it."""
        return 1 + max(int(p.off[-1]) for p in plays)

    @staticmethod
    def samples(plays, first: int = 0, n: int | None = None) -> np.ndarray:
        """High or not, n samples from `first` on: one row per line."""
        n = PulseOut.length(plays) - first if n is None else n
        out = np.zeros((len(plays), n), dtype=bool)
        for row, p in zip(out, plays):
            a, b = np.searchsorted(p.off, first, side="right"), np.searchsorted(p.on, first + n)
            edge = np.zeros(n + 1, np.int8)  # pulses of a line do not overlap, but one may begin where the last one ends
            edge[np.maximum(p.on[a:b] - first, 0)] += 1
            edge[np.minimum(p.off[a:b] - first, n)] -= 1
            np.cumsum(edge[:-1], out=edge[:-1])
            row[:] = edge[:-1] > 0
        return out

    @staticmethod
    def volts(play, n: int, first: int = 0) -> np.ndarray:
        """n samples of an analog output from `first` on, 0 V between the pulses and at the end."""
        out = np.zeros(n)
        a, b = int(np.searchsorted(play.off, first, side="right")), int(np.searchsorted(play.on, first + n))
        if a >= b:
            return out
        forms = play.forms or ((len(play.on), "square", HIGH_V),)
        ends = np.cumsum([count for count, *_ in forms])
        for g in range(int(np.searchsorted(ends, a, side="right")), int(np.searchsorted(ends, b - 1, side="right")) + 1):
            count, shape, volts = forms[g]
            k = slice(max(a, int(ends[g]) - count), min(b, int(ends[g])))
            on, off = play.on[k] - first, play.off[k] - first
            size = int(off[0] - on[0])  # the pulses of one step are equally long
            if len(on) == 1 or size > n:  # only the part that is asked for: a block of current may last an hour
                for begin, end in zip(on.tolist(), off.tolist()):
                    i, j = max(begin, 0), min(end, n)
                    out[i:j] = wave(shape, volts, size, i - begin, j - begin)
                continue
            at = (on[:, None] + np.arange(size)).ravel()
            inside = (at >= 0) & (at < n)
            out[at[inside]] = np.tile(wave(shape, volts, size), len(on))[inside]
        return out

    @staticmethod
    def whole(high: np.ndarray) -> int:
        """How many of these samples to give to the board at once: up to the last one at which all lines are low. A board that runs dry holds its last
        sample, so it then stops between two pulses. Within a pulse that is longer than all of them: all."""
        low = np.flatnonzero(~high.any(axis=0))
        return int(low[-1]) + 1 if len(low) else high.shape[1]
