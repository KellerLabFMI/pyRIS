"""Detectors: what looks at the signals while they come in, and says at which sample something happened. No devices, no threads.

  crossing  a signal crosses a threshold: action potentials, running, the perturbation of the VR
  band      the strength of a frequency band rises above what is usual: ripples, bursts of beta
  phase     an oscillation reaches a phase: peak and trough of theta
  spikes    spikes of extracellular electrodes, for the spike sorting (sorting.py)

The ideas are those of the plugins Crossing Detector, Ripple Detector, Phase Detector and Spike Detector of Open Ephys (GPL-3.0); the code
is new. Differences: times are exact to the sample, also for the end of a pause (the Ripple Detector takes the clock of the computer there); the
phase is computed, not guessed from peaks, so it can be any angle, and the delay of the filter is taken out.

Filters look only at the past. What they need is computed for whole blocks, and any division into blocks gives the same events (tested).
"""

from __future__ import annotations

import numpy as np

from .settings import number
from .sorting import Sorter, aligned

KINDS = {"crossing": "Threshold", "band": "Strength of a frequency band", "phase": "Phase of an oscillation", "spikes": "Spikes"}
DEFAULTS = {
    "crossing": {"direction": "rising", "threshold": 0.0, "unit": "signal", "stay_ms": 0.0, "timeout_ms": 1.0},
    "band": {"low_hz": 150.0, "high_hz": 250.0, "threshold": 4.0, "window_ms": 8.0, "stay_ms": 10.0, "timeout_ms": 100.0, "learn_s": 10.0},
    "phase": {"low_hz": 5.0, "high_hz": 11.0, "phase_deg": 0.0, "threshold": 0.5, "ahead_ms": 0.0, "timeout_ms": 60.0, "learn_s": 5.0},
    # timeout_ms: the filter makes a small echo of a large spike 1 to 1.5 ms after it, which would look like another unit
    "spikes": {"low_hz": 300.0, "high_hz": 6000.0, "threshold": 4.5, "timeout_ms": 1.5, "learn_s": 2.0, "before_ms": 0.4,
               "after_ms": 1.0, "max_units": 6, "learn_spikes": 500},
}
DIRECTIONS = {"rising": (True, False), "falling": (False, True), "both": (True, True)}


def check_detector(d: dict, channels: list[str], rate: float) -> None:
    """ValueError with the reason when this detector cannot be used."""
    name = f"Detector {d.get('name', '')}"
    if d.get("kind") not in KINDS:
        raise ValueError(f"{name}: there is no kind {d.get('kind')!r}.")
    if missing := [c for c in channels_of(d) if c not in channels] or ([] if channels_of(d) else ["(none)"]):
        raise ValueError(f"{name}: there is no channel {', '.join(missing)}.")
    if d["kind"] != "spikes" and len(channels_of(d)) > 1:
        raise ValueError(f"{name}: only for spikes several channels can be taken together.")
    v = {**DEFAULTS[d["kind"]], **d}
    if d["kind"] == "crossing":
        if v["direction"] not in DIRECTIONS:
            raise ValueError(f"{name}: the direction is {', '.join(DIRECTIONS)}.")
        if v["unit"] not in ("signal", "noise"):
            raise ValueError(f"{name}: the threshold is in units of the signal or of its noise.")
        number(v["threshold"], f"{name}: the threshold")
    else:
        low = number(v["low_hz"], f"{name}: the lower frequency in Hz", 0, above=True)
        number(v["high_hz"], f"{name}: the upper frequency in Hz", low, 0.45 * rate, above=True)
        number(v["threshold"], f"{name}: the threshold", 0)
        number(v["learn_s"], f"{name}: the time to learn in s", 0.1, 600)
    for key in ("timeout_ms", "stay_ms", "window_ms", "before_ms", "after_ms"):
        if key in v:
            number(v[key], f"{name}: a time in ms", 0, 60000)


def channels_of(d: dict) -> list[str]:
    """One channel, or several with commas between them (a tetrode, for spikes)."""
    return [c for c in (x.strip() for x in str(d.get("channel") or "").split(",")) if c]


def waits_ms(d: dict, unit: int = 0) -> float:
    """So long the detector itself has to wait until it is sure, or until the unit of a spike is known. What its filter takes is not in it."""
    v = {**DEFAULTS[d["kind"]], **d}
    if d["kind"] == "spikes":
        return max(float(v["after_ms"]), float(v["timeout_ms"])) if unit else 0.0
    return float(v.get("stay_ms", 0.0))


def make(d: dict, rate: float):
    return {"crossing": Crossing, "band": Band, "phase": Phase, "spikes": Spikes}[d["kind"]]({**DEFAULTS[d["kind"]], **d}, rate)


class _Filter:
    """A filter that goes on from block to block. sos: its sections, as SciPy's butter() gives them. The first sample counts as if it had been there for
    ever; with from_zero there was nothing before it.

    SciPy's functions take longer to begin than to filter the few samples of a block, and the closed loop waits for that. So the output and the state of a
    short block come from one matrix, which the filter itself has given once for this number of samples."""

    SHORT = 40  # samples

    def __init__(self, sos, from_zero: bool = False):
        from scipy.signal import lfilter, sosfilt_zi
        self._run, self.sos, self._short = lfilter, np.asarray(sos), {}
        self._zi, self._state = sosfilt_zi(self.sos).reshape(-1), np.zeros(2 * len(self.sos)) if from_zero else None  # two values for each section

    @classmethod
    def butter(cls, order: int, hz, kind: str, rate: float) -> _Filter:
        from scipy.signal import butter
        return cls(butter(order, hz, kind, fs=rate, output="sos"))

    def __call__(self, x: np.ndarray) -> np.ndarray:
        if self._state is None:
            self._state = self._zi[:, None] * x[:1] if x.ndim > 1 else self._zi * x[0]
        n = len(x)
        if n > self.SHORT:
            x, self._state = self._through(x, self._state)
            return x
        if n not in self._short:
            each = np.eye(n + len(self._state))
            self._short[n] = np.concatenate(self._through(each[:n], each[n:]))
        out = self._short[n] @ np.concatenate([x, self._state])
        self._state = out[n:]
        return out[:n]

    def _through(self, x: np.ndarray, state: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        after = []
        for k, s in enumerate(self.sos):  # as sosfilt, which takes much longer to begin
            x, z = self._run(s[:3], s[3:], x, axis=0, zi=state[2 * k:2 * k + 2])
            after.append(z)
        return x, np.concatenate(after)


class _Edges:
    """Where a yes/no signal becomes yes and stays so for `stay` samples; then nothing for `timeout` samples."""

    def __init__(self, stay: int, timeout: int):
        self.stay, self.timeout = stay, timeout
        self._on, self._since, self._told, self._free = True, 0, True, 0  # what is high at the start is no edge

    def __call__(self, high: np.ndarray, start: int) -> list[int]:
        """Samples at which it was sure: the edge itself, plus `stay`."""
        out = []
        changes = np.flatnonzero(np.diff(high.astype(np.int8), prepend=np.int8(self._on)))
        for a, b in zip([None, *changes], [*changes, len(high)]):
            if a is not None:
                self._on = bool(high[a])
                self._since, self._told = start + int(a), not self._on
            if self._told:
                continue
            sure = self._since + self.stay
            if sure < start + b:
                self._told = True
                if self._since >= self._free:
                    out.append(sure)
                    self._free = self._since + self.timeout
        return out


class Crossing:
    def __init__(self, d: dict, rate: float):
        self.d, self.signs = d, [s for s, on in zip((1, -1), DIRECTIONS[d["direction"]]) if on]
        stay, timeout = (round(float(d[k]) * rate / 1000) for k in ("stay_ms", "timeout_ms"))
        self.edges = {s: _Edges(stay, timeout) for s in self.signs}
        self.noise = _Noise(rate, 1.0) if d["unit"] == "noise" else None
        self.level = float(d["threshold"])

    @property
    def ready(self) -> bool:
        return self.noise is None or self.noise.sigma is not None

    def feed(self, x: np.ndarray, start: int) -> list[tuple[int, float]]:
        if self.noise is None:
            return self._find(x[:, 0], start)
        out = []
        for a, b in self.noise.parts(len(x)):
            if self.ready:
                self.level = float(self.noise.center[0] + float(self.d["threshold"]) * self.noise.sigma[0])
                out += self._find(x[a:b, 0], start + a)
            self.noise.add(x[a:b])
        return out

    def _find(self, x: np.ndarray, start: int) -> list[tuple[int, float]]:
        found = {s for sign in self.signs for s in self.edges[sign](sign * x > sign * self.level, start)}
        return [(s, float(x[s - start])) for s in sorted(found)]


class _Noise:
    """Middle and noise of each channel, from the median, so that spikes count little. Follows slow changes: new values come at fixed samples,
    after each piece. parts() cuts a block there, so that nothing depends on the size of the blocks."""

    KEEP = 5  # pieces of learn_s / KEEP

    def __init__(self, rate: float, learn_s: float):
        self.size, self.every = max(20, round(rate * learn_s / self.KEEP)), max(1, round(rate / 5000))
        self._parts, self._now, self._n = [], [], 0
        self.center = self.sigma = None

    def parts(self, n: int):
        a = 0
        while a < n:
            b = min(n, a + self.size - self._n)  # _n grows with add(), between two parts
            yield a, b
            a = b

    def add(self, x: np.ndarray) -> None:
        self._now.append(x[-self._n % self.every::self.every])
        self._n += len(x)
        if self._n < self.size:
            return
        self._parts = [*self._parts, np.concatenate(self._now)][-self.KEEP:]
        self._now, self._n = [], 0
        if len(self._parts) == self.KEEP:
            v = np.concatenate(self._parts)
            self.center = np.median(v, axis=0)
            self.sigma = np.maximum(np.median(np.abs(v - self.center), axis=0) / 0.6745, 1e-12)


class _Learned:
    """Mean and standard deviation over the first learn_s; then they stay."""

    def __init__(self, rate: float, learn_s: float, skip_s: float):
        self.skip, self.need = round(rate * skip_s), round(rate * learn_s)
        self._n = self._sum = self._sum2 = 0
        self.mean = self.sd = None

    def add(self, x: np.ndarray) -> int:
        """How many of these samples were needed for learning."""
        if self.mean is not None:
            return 0
        used = min(len(x), self.skip + self.need)
        skipped = min(used, self.skip)
        self.skip -= skipped
        v = x[skipped:used]
        self.need -= len(v)
        self._n, self._sum, self._sum2 = self._n + len(v), self._sum + float(v.sum()), self._sum2 + float((v ** 2).sum())
        if self.need <= 0:
            self.mean = self._sum / self._n
            self.sd = max(self._sum2 / self._n - self.mean ** 2, 0.0) ** 0.5
        return used


class Band:
    """The strength (root mean square over window_ms) is above its mean by `threshold` standard deviations, for stay_ms."""

    def __init__(self, d: dict, rate: float):
        self.d, self.rate = d, rate
        self.filter = _Filter.butter(2, (float(d["low_hz"]), float(d["high_hz"])), "bandpass", rate)
        self.window = max(1, round(float(d["window_ms"]) * rate / 1000))
        self.edges = _Edges(*(round(float(d[k]) * rate / 1000) for k in ("stay_ms", "timeout_ms")))
        self.learned = _Learned(rate, float(d["learn_s"]), 5 / float(d["low_hz"]))
        self._past = np.zeros(self.window)

    @property
    def ready(self) -> bool:
        return self.learned.mean is not None

    @property
    def level(self) -> float:
        return self.learned.mean + float(self.d["threshold"]) * self.learned.sd if self.ready else np.nan

    def strength(self, x: np.ndarray) -> np.ndarray:
        have = np.concatenate([self._past, self.filter(x) ** 2])
        self._past = have[-self.window:]
        total = np.cumsum(have)
        return np.sqrt(np.maximum(total[self.window:] - total[:-self.window], 0) / self.window)

    def feed(self, x: np.ndarray, start: int) -> list[tuple[int, float]]:
        s = self.strength(x[:, 0])
        used = self.learned.add(s)
        if not self.ready or used >= len(s):
            return []
        return [(at, float(s[at - start])) for at in self.edges(s[used:] > self.level, start + used)]


class Phase:
    """0 degrees is the peak, 90 the falling flank, 180 the trough, 270 the rising flank.

    The signal is turned back by the middle frequency of the band and smoothed; the angle that is left is the phase. Smoothing makes it late by an amount
    that depends on the frequency only, which is measured and taken out. ahead_ms: say it earlier by the time that the output needs."""

    def __init__(self, d: dict, rate: float):
        self.d, self.rate = d, rate
        low, high = float(d["low_hz"]), float(d["high_hz"])
        self.middle, self.half = (low + high) / 2, (high - low) / 2
        self.pole = np.exp(-2 * np.pi * self.half / rate)
        # The frequency is measured over half a cycle: what is left of twice the middle frequency has turned once then, and cancels.
        self.back = max(1, round(rate / self.middle / 2))
        self.timeout = round(float(d["timeout_ms"]) * rate / 1000)
        self.learned = _Learned(rate, float(d["learn_s"]), 3 / self.half)
        self.slow = low / 4
        self.rest = _Filter.butter(1, self.slow, "highpass", rate)
        self.smooth = _Filter([[1 - self.pole, 0, 0, 1, -self.pole, 0]] * 2, from_zero=True)
        self._past = np.zeros(self.back, complex)
        self._before, self._free = None, 0

    @property
    def ready(self) -> bool:
        return self.learned.mean is not None

    def angle(self, x: np.ndarray, start: int) -> tuple[np.ndarray, np.ndarray]:
        """(phase in rad, amplitude) at each sample."""
        turned = 2 * np.pi * ((start + np.arange(len(x))) * self.middle / self.rate % 1)
        z = self.smooth(2 * self.rest(x) * np.exp(-1j * turned))
        have = np.concatenate([self._past, z])
        self._past = have[-self.back:]
        off = np.angle(z * np.conj(have[:-self.back])) / self.back  # rad per sample away from the middle frequency
        most = 2 * np.pi * self.half / self.rate
        off = np.minimum(np.maximum(off, -most), most)
        hz = self.middle + off * self.rate / (2 * np.pi)
        passed = (1 - self.pole) / (1 - self.pole * np.exp(-1j * off))  # what each of the two poles does to this frequency
        late = -2 * np.angle(passed) - np.arctan(self.slow / hz)
        ahead = float(self.d["ahead_ms"]) / 1000 * 2 * np.pi * hz
        return np.angle(z) + turned + late + ahead, np.abs(z) / np.abs(passed) ** 2

    def feed(self, x: np.ndarray, start: int) -> list[tuple[int, float]]:
        angle, amplitude = self.angle(x[:, 0], start)
        used = self.learned.add(amplitude)
        to_go = (angle - np.deg2rad(float(self.d["phase_deg"])) + np.pi) % (2 * np.pi) - np.pi  # 0 at the wanted phase
        before = np.concatenate([[to_go[0] if self._before is None else self._before], to_go[:-1]])
        self._before = to_go[-1]
        if not self.ready:
            return []
        out = []
        for i in np.flatnonzero((before < 0) & (to_go >= 0) & (to_go - before < np.pi)):
            if i >= used and start + i >= self._free and amplitude[i] > float(self.d["threshold"]) * self.learned.mean:
                out.append((start + int(i), float(amplitude[i])))
                self._free = start + int(i) + self.timeout
        return out


class Spikes:
    """Negative peaks below `threshold` times the noise, on any channel of the group. An event is a finished spike: its time is that of the
    peak, and the waveform of all channels of the group comes with it (self.found). That is known after_ms or timeout_ms later. For an answer that
    must not wait so long, self.begun has the samples at which the signal went below the threshold."""

    def __init__(self, d: dict, rate: float):
        self.d, self.rate = d, rate
        self.filter = _Filter.butter(2, (float(d["low_hz"]), float(d["high_hz"])), "bandpass", rate)
        self.before, self.after = (max(1, round(float(d[k]) * rate / 1000)) for k in ("before_ms", "after_ms"))
        self.dead = max(1, round(float(d["timeout_ms"]) * rate / 1000))
        self.noise = _Noise(rate, float(d["learn_s"]))
        self.sorter = Sorter(int(d["learn_spikes"]), int(d["max_units"]))
        self._have = None
        self._free = 0
        # The peak comes up to before_ms after the threshold, and the echo of the filter until timeout_ms after the peak
        self._edges, self.begun = _Edges(0, self.before + self.dead), []  # of the last block
        self.found: list[tuple] = []  # of the last block: (sample, channel in the group, unit, waveform [samples x channels])

    @property
    def ready(self) -> bool:
        return self.noise.sigma is not None

    @property
    def level(self) -> np.ndarray | float:
        return -float(self.d["threshold"]) * self.noise.sigma if self.ready else np.nan

    def feed(self, x: np.ndarray, start: int) -> list[tuple[int, float]]:
        y, self.found, self.begun = self.filter(x), [], []
        for a, b in self.noise.parts(len(y)):
            if self.ready:
                self.begun += self._edges((y[a:b] < self.level).any(axis=1), start + a)
            self._find(y[a:b], start + a)
            self.noise.add(y[a:b])
        return [(at, float(w[self.before, c])) for at, c, _, w in self.found]

    def _find(self, y: np.ndarray, start: int) -> None:
        have = y if self._have is None else np.concatenate([self._have, y])
        first = start + len(y) - len(have)
        if self.ready:
            relative = (have / self.noise.sigma).min(axis=1)
            low = relative < -float(self.d["threshold"])
            # a peak is the lowest point of the `dead` samples from it on; it is taken once all of them are there
            last = len(have) - max(self.after, self.dead)
            for i in np.flatnonzero(low[:max(0, last)]):
                at = first + int(i)
                if at < self._free or i < self.before or relative[i] > relative[i:i + self.dead].min():
                    continue
                self._free = at + self.dead
                wave = have[i - self.before:i + self.after].copy()
                channel = int(np.argmin(have[i] / self.noise.sigma))
                self.found.append((at, channel, self.sorter.add(aligned(wave, self.before, channel), at), wave))
        self._have = have[-(self.before + 2 * max(self.after, self.dead)):].copy()
        if self.ready:
            done = start + len(y) - max(self.after, self.dead)  # peaks before it are decided, whatever the blocks were
            self._free = max(self._free, done)
