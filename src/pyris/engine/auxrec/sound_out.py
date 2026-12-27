"""What the drivers of the sound card (drivers/sound_out/) have in common.

Sound needs many more samples than the pulses of the other modules, too many to compute before a recording. So they are computed while it plays, a
piece at a time (chunk), and the driver keeps its board supplied. The times are those of the pulses, in samples of pulse_out; the card has a
whole number of samples for each of them.
"""

from __future__ import annotations

import re
from functools import lru_cache

import numpy as np

from ..device import Driver
from ..stim.sound import waveform

_LINE = re.compile(r"^/?([A-Za-z]\w*)/(ao\d+)$")
_kept = lru_cache(maxsize=4)(waveform)  # a sound is asked for several times, piece by piece


def split_output(line: str) -> tuple[str, str]:
    """("Dev4", "ao14"). ValueError for anything else."""
    m = _LINE.match(str(line).strip())
    if not m:
        raise ValueError(f"{line} is not an analog output such as Dev4/ao14.")
    return m[1], m[2]


class SoundOut(Driver):
    """Sounds on outputs of one card, on its own clock. They wait for the start trigger and come once, or come whenever they are called."""

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.base = float(cfg["pulse_out"]["sample_rate_hz"])
        self.rate = float(cfg["sound_out"]["sample_rate_hz"])
        self.factor = round(self.rate / self.base)
        self.start_in = str(cfg["sound_out"]["start_in"]).strip()
        self.label = self.title

    def open(self) -> str:
        """Find the card. Returns its name. Its outputs are not touched before load()."""
        raise NotImplementedError

    def load(self, plays, on_call: dict | None = None) -> None:
        """plays: stim.control.Play. All outputs go to 0 V; the sounds begin with the next start trigger.
        on_call: name -> its plays, in their place: they come with every fire(name)."""
        raise NotImplementedError

    def fire(self, name: str) -> bool:
        """Play these sounds once, now. False: those of the last call are not over, and nothing was given."""
        raise NotImplementedError

    def saw_start(self) -> None:
        """The start trigger was seen at an input. Only the simulated card needs to be told."""

    def problem(self) -> str:
        """Why the sound has ended too early, or an empty text."""
        return ""

    def played(self) -> int:
        """How far it is, in samples of pulse_out since the start trigger."""
        raise NotImplementedError

    def end(self) -> None:
        """Silence at once; all outputs are at 0 V."""
        raise NotImplementedError

    def close(self) -> None:
        self.end()

    def length(self, plays) -> int:
        """Samples of the card; the last one is 0 V, and the card holds it."""
        return 1 + self.factor * max(int(p.off[-1]) for p in plays)

    def chunk(self, plays, first: int, n: int) -> np.ndarray:
        """n samples of the card from `first` on, in volts: one row per output."""
        out = np.zeros((len(plays), n))
        f = self.factor
        for row, p in zip(out, plays):
            form = np.cumsum([count for count, *_ in p.forms])
            a, b = np.searchsorted(p.off * f, first, side="right"), np.searchsorted(p.on * f, first + n)
            for k in range(a, b):
                on, off = int(p.on[k]) * f, int(p.off[k]) * f
                _, shape, volts = p.forms[int(np.searchsorted(form, k, side="right"))]
                i, j = max(on, first), min(off, first + n)
                row[i - first:j - first] = _kept(shape, volts, off - on, self.rate, k)[i - on:j - on]
        return out
