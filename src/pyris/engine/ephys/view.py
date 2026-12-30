"""What the live view shows of the samples: electrodes less the reference, filtered if that is wished, and of each stretch only the lowest and the highest
value. All of it is only for the screen: the files, the detectors and the closed loop never see it."""

from __future__ import annotations

import importlib
import threading

import numpy as np

from .settings import electrodes, reference

LEAD_S = 10.0  # at most so long before the first sample a filter begins, so that it has settled there
LIMIT = 32767  # a number at the end of the range: the signal may be larger


class Band:
    """A Butterworth filter of second order, as the plugin Bandpass Filter of Open Ephys has it, for samples that come one part after the other."""

    _loading = None

    @classmethod
    def ready(cls) -> bool:
        """SciPy takes up to some seconds to load. A thread does that, and until then the view is not filtered."""
        if cls._loading is None:
            cls._loading = threading.Thread(target=importlib.import_module, args=("scipy.signal",), name="load SciPy", daemon=True)
            cls._loading.start()
        return not cls._loading.is_alive()

    def __init__(self, low: float, high: float, rate: float):
        """From and to, in Hz. 0: no limit, but not both."""
        from scipy.signal import butter, sosfilt, sosfilt_zi
        ends, kind = ([low, high], "bandpass") if low and high else (low, "highpass") if low else (high, "lowpass")
        self._run, self._sos = sosfilt, butter(2, ends, kind, fs=rate, output="sos")
        self._rest, self._state = sosfilt_zi(self._sos), None

    def __call__(self, x: np.ndarray) -> np.ndarray:
        """[samples x channels]"""
        if self._state is None:  # as if the first value had been there for ever
            self._state = self._rest[:, :, None] * x[0]
        y, self._state = self._run(self._sos, x, axis=0, zi=self._state)
        return y


def usable(band, rate: float) -> tuple[float, float]:
    """(from, to) in Hz, 0: no limit. What makes no sense is no limit."""
    low, high = (f if 0 < f < rate / 2 else 0.0 for f in (float(x or 0) for x in band))
    return (low, high) if not (low and high) or low < high else (0.0, 0.0)


class Samples:
    def __init__(self, cfg: dict, rate: float, per_bit: np.ndarray, read):
        """read(first, n, columns): a copy of the numbers as they are in the file, [n x channels]. columns: only these, None: all."""
        self.cfg, self.rate, self.per_bit, self.read = cfg, rate, per_bit, read
        self._kept = None  # what the stretches of the last picture are, number of the first one, their values, the filter after the last one
        self.limit = np.full(len(per_bit), -1, np.int64)  # of each channel: up to which sample it was seen at the end of its range, about

    def values(self, first: int, n: int, columns: list[int] | None = None) -> np.ndarray:
        """Numbers as in the file, electrodes less the reference."""
        raw = self.read(first, n, columns)
        which = np.arange(len(self.per_bit)) if columns is None else np.asarray(columns, int)
        if raw.size and raw.dtype.kind == "i" and (ends := (raw.max(axis=0) >= LIMIT) | (raw.min(axis=0) <= -LIMIT)).any():
            self.limit[which[ends]] = first + n
        if not (away := self._columns(reference(self.cfg))):
            return raw
        out, amplifiers = raw.astype(np.float32), self._columns(electrodes(self.cfg))
        less = [k for k, c in enumerate(which) if c in amplifiers]
        out[:, less] -= (raw[:, away] if columns is None else self.read(first, n, away)).mean(axis=1, dtype=np.float32, keepdims=True)
        return out

    def picture(self, end: int, n: int, points: int, columns: list[int] | None = None, band=(0.0, 0.0), oldest: int = 0) -> tuple[np.ndarray, np.ndarray, int]:
        """The n samples before the sample `end`: (time in s, 0 is the end; [points x channels] in the units of the channels; the end). points: at most about
        so many, 0: every sample. The end is then that of the last whole stretch. band: electrodes from and to this frequency, 0: no limit.
        oldest: the first sample that can be read."""
        band = usable(band, self.rate)
        step = n // (points // 2) if points and n > points else 1
        if step == 1 and not any(band):
            return (np.arange(n) - n) / self.rate, self.values(end - n, n, columns) * (self.per_bit if columns is None else self.per_bit[columns]), end
        last = end // step  # stretches begin at fixed samples, so that the picture does not flicker while it moves
        count = min(n // step, last - -(-oldest // step))
        v = self._stretches(last - count, count, step, columns, band, oldest)
        if step == 1:
            return (np.arange(n) - n) / self.rate, v[:, 0], end
        return np.repeat((np.arange(count) + 0.5 - count) * step / self.rate, 2), v.reshape(-1, v.shape[2]), last * step

    def _stretches(self, first: int, count: int, step: int, columns, band: tuple, oldest: int) -> np.ndarray:
        """[stretches x (lowest, highest) x channels], each stretch of step samples, from the stretch number first on. Those of the last
        picture are not looked at again: only the newest are."""
        per_bit = self.per_bit if columns is None else self.per_bit[columns]
        key = step, str(self.cfg.get("reference")), None if columns is None else tuple(columns), band
        old, begin, kept, passed = self._kept or (None, 0, (), None)
        if old == key and begin <= first <= begin + len(kept):
            passed = passed if begin + len(kept) <= first + count else None  # it stands behind the last one that is kept
            kept = kept[first - begin:][:count]
        else:
            kept, passed = np.zeros((0, 2, len(per_bit)), np.float32), None
        parts, at, end, most = [kept], first + len(kept), first + count, max(1, round(self.rate / step))  # one second at a time
        names = electrodes(self.cfg)
        filtered = [k for k, c in enumerate(range(len(self.per_bit)) if columns is None else columns) if self.cfg["channels"][c]["name"] in names]
        if any(band) and filtered and passed is None and at < end:
            passed = Band(*band, self.rate)
            lead = min(at * step - oldest, round(min(LEAD_S, 2 / min(f for f in band if f)) * self.rate))
            for k in range(at * step - lead, at * step, round(self.rate)):
                passed(self.values(k, min(round(self.rate), at * step - k), columns)[:, filtered])
        while at < end:
            n = min(most, end - at)
            v = self.values(at * step, n * step, columns)
            if passed is not None:
                v = v.astype(np.float32)
                v[:, filtered] = passed(v[:, filtered])
            v = v.reshape(n, step, -1)
            parts.append((np.stack([v.min(axis=1), v.max(axis=1)], axis=1) * per_bit).astype(np.float32))
            at += n
        kept = np.concatenate(parts)
        self._kept = key, first, kept, passed
        return kept

    def _columns(self, names) -> list[int]:
        return [k for k, c in enumerate(self.cfg["channels"]) if c["name"] in names]


class Held(Samples):
    """The samples as they were at one moment, to look back at them and at every detail while the others go on."""

    def __init__(self, live: Samples, end: int, n: int):
        raw = live.read(end - n, n, None)
        super().__init__(live.cfg, live.rate, live.per_bit,
                         lambda first, n, columns=None: raw[first - self.first:][:n, slice(None) if columns is None else columns])
        self.first, self.end, self.seconds = end - n, end, n / live.rate

    def look(self, begin_s: float, end_s: float, points: int, columns=None, band=(0.0, 0.0)) -> tuple[np.ndarray, np.ndarray]:
        """(time in s, 0 is the moment at which it was held; values) between these times, at most from -seconds to 0."""
        first, end = (min(max(self.end + round(s * self.rate), self.first), self.end) for s in (begin_s, end_s))
        if end - first < 2:
            return np.zeros(0), np.zeros((0, len(self.per_bit) if columns is None else len(columns)))
        t, v, last = self.picture(end, end - first, points, columns, band, self.first)
        return t + (last - self.end) / self.rate, v
