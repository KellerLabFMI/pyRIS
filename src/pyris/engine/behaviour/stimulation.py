"""The pulses of the stimulation, as they arrive at digital inputs of this computer: copies of the lines that the Main computer drives.

The camera process looks at the inputs (camera.py). Here the changes become pulses: for the window, and for the file of each recording
(eyefile.PulseWriter). Their times are those of this computer, to about 2 ms, like the times of the images. The exact ones are in the files of the
computer that gives the pulses.
"""

from __future__ import annotations

import collections

import numpy as np

from ..stim.rows import Row, source_nm


class Pulses:
    """Since listening began. Times: time.perf_counter()"""
    KEPT = 20_000

    def __init__(self, names):
        self.names = list(names)
        self.restart()

    def restart(self) -> None:
        self.over: collections.deque = collections.deque(maxlen=self.KEPT)  # (input, on, off), in the order in which they ended
        self.high: dict[int, float] = {}  # input -> since when

    def changed(self, t: float, states) -> list[tuple]:
        """The states of all inputs after each change, oldest first, all of them seen at this time. Returns the pulses that are over now."""
        over = []
        for state in states:
            for k, high in enumerate(state):
                if high:
                    self.high.setdefault(k, t)
                elif k in self.high:
                    over.append((k, self.high.pop(k), t))
        self.over.extend(over)
        return over

    def rows(self, newest: float, seconds: float) -> list[Row]:
        """The last seconds for gui/stim_trace.py; the time 0 is `newest`."""
        found = []
        for pulse in reversed(self.over):
            if pulse[2] < newest - seconds:
                break
            found.append(pulse)
        found = [*reversed(found), *((k, on, max(on, newest)) for k, on in self.high.items())]
        return [Row(name, *(np.array([p[i] for p in found if p[0] == k], float) - newest for i in (1, 2)), nm=source_nm({}, name, name))
                for k, name in enumerate(self.names)]
