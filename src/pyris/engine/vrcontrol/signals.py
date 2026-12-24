"""What the VR controller computes, without devices, threads or clocks. The same as in VR_controller.vi (revision 687 of
the aux-code repository: USB2vel, glitch_detector, diff_to_pos2, PSX, getPBdata), read from its block diagrams.

Running and visual flow are given as positions in volts that wrap around at +-10 V; the difference is the speed.
"""

from __future__ import annotations

from collections import deque
from pathlib import Path

import numpy as np

LIMIT_V = 10.0
COUNTS_PER_V = 256.0  # counts of the sensor per volt at a gain of 1
HALTS = 1  # the perturbation with this number stops the visual flow; others are only given as a voltage


def signed(byte: int) -> int:
    """One byte of the sensor's report as a number from -128 to 127."""
    return byte if byte < 128 else byte - 256


def advance(position: float, counts: float, gain: float) -> float:
    """The next position in volts. Counts of the sensor go downwards, as in LabVIEW."""
    p = position - counts / COUNTS_PER_V * gain
    while p > LIMIT_V:
        p -= 2 * LIMIT_V
    while p < -LIMIT_V:
        p += 2 * LIMIT_V
    return p


class Deglitch:
    """A sudden large value of the sensor counts half."""

    def __init__(self):
        self.last = 0

    def __call__(self, n: float) -> float:
        glitch = abs(n) > abs(1.4 * self.last) and abs(n) > 3
        self.last = n
        return 0.5 * n if glitch else n


class Motion:
    """The sensor's values over the last WINDOW_S."""

    WINDOW_S = 0.5

    def __init__(self):
        self._values: deque = deque()

    def add(self, now: float, *values: float) -> None:
        self._values.append((now, *values))

    def _forget(self, now: float) -> None:
        while self._values and self._values[0][0] < now - self.WINDOW_S:
            self._values.popleft()

    def mean(self, now: float) -> tuple:
        self._forget(now)
        n = len(self._values)
        return tuple(sum(abs(v[i]) for v in self._values) / n for i in (1, 2)) if n else (0.0, 0.0)

    def per_s(self, now: float) -> tuple:
        """Sums per second, with their signs."""
        self._forget(now)
        return tuple(sum(v[i] for v in self._values) / self.WINDOW_S for i in (1, 2))


class Perturbations:
    """When a perturbation starts and ends (PSX.vi): waits a random time, gives one of the numbers for its duration, and
    draws again. While the gate is closed the one that is due is left out.

    p: section `perturbation` of the settings; looked at every time, so a change counts at once."""

    MARGIN_S = 1.0  # waiting longer than the settings allow by this: they were changed, draw again

    def __init__(self, rng=None):
        self.rng = rng or np.random.default_rng()
        self.number = 0
        self._next = None  # (time, number)
        self._end = 0.0

    @property
    def waiting(self) -> bool:
        return self._next is not None

    def _draw(self, now: float, p: dict) -> None:
        wait = float(p["mean_interval_s"]) + float(p["range_s"]) * self.rng.uniform(-1, 1)
        self._next = (now + wait, self.rng.choice(p["numbers"]).item())

    def __call__(self, now: float, p: dict, gate: bool = True) -> float:
        """The number of the perturbation at this moment, 0 for none."""
        longest = max(p["durations_s"]) if p["random_duration"] else float(p["duration_s"])
        if self.number:
            if now < self._end and self._end - now <= longest + self.MARGIN_S:
                return self.number
            self.number, self._next = 0, None
        if self._next is None:
            self._draw(now, p)
        elif now > self._next[0]:
            if gate:
                duration = self.rng.choice(p["durations_s"]).item() if p["random_duration"] else float(p["duration_s"])
                self.number, self._end = self._next[1], now + duration
            else:
                self._draw(now, p)
        elif self._next[0] - now > float(p["mean_interval_s"]) + float(p["range_s"]) + self.MARGIN_S:
            self._draw(now, p)
        return self.number


def read_playback(file, names: dict, threshold_v: float = 2.5, zeros: int = 1000) -> tuple[np.ndarray, float]:
    """A recording of the auxiliary recorder, to be played again: ({signals} x samples in volts, samples per second).

    names: channels in the .ach file beside it: 'shutter' and the signals to play, which come out in this order.
    It starts where the shutter signal rises (one sample before it, as in LabVIEW) and ends with zeros."""
    file = Path(file)
    channels = _channels(file.with_suffix(".ach"))
    missing = [n for n in names.values() if n not in channels]
    if missing:
        raise ValueError(f"{file.name} has no channel {', '.join(missing)}.")
    with open(file, "rb") as f:
        head = np.fromfile(f, ">f8", 4)
        if len(head) < 4 or not head[0] > 0 or head[1] != len(channels):
            raise ValueError(f"{file.name} does not fit its .ach file, or is not a recording of the auxiliary recorder.")
        data = np.fromfile(f, ">f8")
    data = data[:len(data) // len(channels) * len(channels)].reshape(-1, len(channels))
    high = np.flatnonzero(data[:, channels.index(names["shutter"])] > threshold_v)
    if not len(high):
        raise ValueError(f"The shutter signal never rises in {file.name}.")
    wanted = [channels.index(n) for what, n in names.items() if what != "shutter"]
    played = data[max(0, high[0] - 1):, wanted]
    played = np.clip(np.concatenate([played, np.zeros((zeros, len(wanted)))]), -LIMIT_V, LIMIT_V)
    return played.T.astype(float), float(head[0])


def _channels(file: Path) -> list[str]:
    """Names of the channels in an .ach file, in the order of the .lvd file."""
    try:
        text = file.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        raise ValueError(f"{file.name}, which names the channels, cannot be read: {error.strerror}") from None
    found = {}
    for line in text.splitlines():
        key, _, value = line.partition("=")
        key = key.strip()
        if key.startswith("auxrec.channel") and key[14:].isdecimal():
            found[int(key[14:])] = value.strip().strip('"')
    if sorted(found) != list(range(len(found))) or not found:
        raise ValueError(f"{file.name} does not name the channels.")
    return [found[i] for i in range(len(found))]
