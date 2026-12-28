"""The mean response around the triggers of a finished recording: of the ROI traces, and of the signals of the other devices. Read only, no Qt.

    at, inside = triggers(row.on, row.off, w)              # the first pulse of each train
    r = of_trace(values, fps, at, w)                       # Response of one ROI in one channel, from its mean in each frame
    s = SignalResponses(busy); s.want(sources, channels, filters, at, w); s.take()      # of samples, read in a thread

Each trigger is compared with its own baseline, the time before it that the user has chosen. Light becomes ΔF/F = (F - F0) / F0, where F0 is the mean in the
baseline, as in the live window of the fibers (fiber/aligned.py). From everything else, a potential for example, the mean in the baseline is subtracted: it is
near zero there, or of any sign, and nothing can be divided by it.
"""

from __future__ import annotations

import threading
import time
from typing import NamedTuple

import numpy as np

POINTS = 1000  # of a mean, at most about so many: each is the mean of some samples
AT_ONCE = 8_000_000  # samples of all channels together that are read for one trigger
TELL_S = 0.3  # so often what is there already is told
SETTINGS = {"on": False, "around": "", "before_s": 2.0, "after_s": 5.0, "from_s": 1.0, "to_s": 0.0, "interval_s": 2.0}  # in display.responses


class Window(NamedTuple):
    """In s. Shown from `before` to `after` the trigger; the baseline is from from_s to to_s before it. A pulse that begins less than
    interval_s after the end of the one before it belongs to the same train, and is no trigger."""
    before_s: float
    after_s: float
    from_s: float
    to_s: float
    interval_s: float

    @classmethod
    def of(cls, chosen: dict) -> Window:
        """chosen: as SETTINGS. ValueError if there is no baseline."""
        w = cls(*(float(chosen[k]) for k in cls._fields))
        if w.to_s >= w.from_s:
            raise ValueError("the baseline has to begin before it ends")
        return w

    @property
    def lead_s(self) -> float:
        """So much is needed before a trigger."""
        return max(self.before_s, self.from_s)


class Response(NamedTuple):
    t: np.ndarray  # s from the trigger
    mean: np.ndarray
    error: np.ndarray  # standard error of the mean, NaN with one trigger only
    count: int  # triggers in it
    light: bool  # ΔF/F, else the difference


def triggers(on, off, w: Window) -> tuple[np.ndarray, int]:
    """When each train of pulses begins, and in the baseline of how many of them there is still a pulse of the train before."""
    on, off = np.asarray(on, float), np.asarray(off, float)
    order = np.argsort(on, kind="stable")
    on, off = on[order], np.maximum.accumulate(off[order]) if len(on) else off
    first = np.r_[True, on[1:] - off[:-1] >= w.interval_s] if len(on) else np.zeros(0, bool)
    at = np.flatnonzero(first)
    return on[at], int(np.count_nonzero(off[at[1:] - 1] > on[at[1:]] - w.from_s))


class Sum:
    """Trigger after trigger is added. A value that is not there (a blank frame) is left out of the mean of its time only."""

    def __init__(self, t: np.ndarray, light: bool):
        self.t, self.light, self.count = t, light, 0
        self._n, self._sum, self._squares = np.zeros(len(t), int), np.zeros(len(t)), np.zeros(len(t))

    def add(self, trials: np.ndarray, base: np.ndarray) -> None:
        """trials: [triggers x times], base: the mean of each in its baseline. One without a baseline does not count, and light needs one above 0."""
        good = np.isfinite(base) & ((base > 0) | (not self.light))
        y = trials[good] - base[good, None]
        if self.light:
            y /= base[good, None]
        there = np.isfinite(y)
        y = np.where(there, y, 0.0)
        self.count += int(good.sum())
        self._n += there.sum(axis=0)
        self._sum += y.sum(axis=0)
        self._squares += (y ** 2).sum(axis=0)

    def response(self) -> Response:
        n = self._n
        with np.errstate(divide="ignore", invalid="ignore"):
            mean = self._sum / n
            spread = np.sqrt(np.maximum(self._squares / n - mean ** 2, 0) * n / (n - 1))
            error = np.where(n > 1, spread / np.sqrt(n), np.nan)
        return Response(self.t, mean, error, self.count, self.light)


def mean_there(x: np.ndarray) -> np.ndarray:
    """Of each line, without what is NaN; NaN where nothing is there."""
    there = np.isfinite(x)
    n = there.sum(axis=-1)
    return np.where(n > 0, np.where(there, x, 0.0).sum(axis=-1) / np.maximum(n, 1), np.nan)


# ------------------------------------------------------------------ images
def frames_around(at, fps: float, n: int, w: Window) -> tuple[np.ndarray, int]:
    """[triggers x frames], the numbers of the frames around those triggers of which all frames are there, and how many come before the one in which the
    trigger is. That one is at 0 s: whatever is before it was taken before the trigger."""
    lead, after = max(1, round(w.lead_s * fps)), max(1, round(w.after_s * fps))
    first = np.floor(np.asarray(at, float) * fps + 0.01).astype(int) - lead  # 0.01: a trigger at the very beginning of a frame, less a rounding error
    first = first[(first >= 0) & (first + lead + after < n)]
    return first[:, None] + np.arange(lead + after + 1), lead


def of_trace(values: np.ndarray, fps: float, at, w: Window) -> Response:
    """values: of every frame of a channel; only those of frames_around() are used."""
    frames, lead = frames_around(at, fps, len(values), w)
    k = np.arange(frames.shape[1]) - lead
    first = min(-1, -round(w.from_s * fps))
    base = (k >= first) & (k < max(first + 1, -round(w.to_s * fps)))  # one frame at least
    out, trials = Sum(k / fps, True), values[frames]
    out.add(trials, mean_there(trials[:, base]))
    return out.response()


# ------------------------------------------------------------------ signals
class _Cut:
    """How the samples of one source are cut around a trigger."""

    def __init__(self, source, w: Window):
        self.source, self.w, rate = source, w, source.rate
        self.step = max(1, round((w.lead_s + w.after_s) * rate) // POINTS)
        self.lead = -(-max(1, round(w.lead_s * rate)) // self.step) * self.step  # whole steps: none has samples from before and after the trigger
        self.bins = (self.lead + max(1, round(w.after_s * rate))) // self.step
        self.n = self.bins * self.step
        first = self.lead - max(1, round(w.from_s * rate))
        self.base = slice(max(0, first), max(first + 1, self.lead - round(w.to_s * rate)))
        self.t = (np.arange(self.bins) * self.step + (self.step - 1) / 2 - self.lead) / rate

    def around(self, data, at: float, channels, f) -> tuple[np.ndarray, np.ndarray] | None:
        """[channels x samples] and the mean of each channel in the baseline, or None if the recording does not have all of them. f: Filter or None."""
        s = self.source
        if hasattr(s, "_at"):  # every value has a time of its own
            when = at + (np.arange(self.n) - self.lead) / s.rate
            if when[0] < s.time(0) or when[-1] > s.time(s.samples - 1):
                return None
            a, b = s.between(when[0], when[-1])
            x, base = [], []
            for c in channels:
                t, y = s.time(np.arange(a, b), c), data[a:b, c]
                x.append(np.interp(when, t, y))
                base.append(mean_there(y[(t >= at - self.w.from_s) & (t < at - self.w.to_s)]))  # of real values: one in between has a part of the next
            return np.stack(x), np.array(base)
        first = int(np.ceil(at / s.stretch * s.rate + s.start - 0.01)) - self.lead  # the first sample that is not before the trigger is at 0 s
        if first < 0 or first + self.n > s.samples:
            return None
        lead = int(np.ceil(f.lead_s * s.rate)) if f else 0
        a, b = max(0, first - lead), min(s.samples, first + self.n + lead)
        x = f.taken(s, data, a, b, channels) if f else np.take(data[a:b], channels, axis=1).T.astype(float)
        if f:  # beyond the ends of the file it goes on as if mirrored there, as in trace.Reader
            x = np.pad(x, ((0, 0), (a - first + lead, first + self.n + lead - b)), "reflect", reflect_type="odd")
            x = f(x, s.rate)[:, lead:lead + self.n].astype(float)
        x = x * s.per_bit[channels][:, None]
        return x, mean_there(x[:, self.base])

    def reduced(self, x: np.ndarray) -> np.ndarray:
        return x if self.step == 1 else mean_there(x.reshape(len(x), self.bins, self.step))


class SignalResponses:
    """Reads the samples around the triggers in a thread of its own, which ends when all of it is done."""

    def __init__(self, busy=lambda: False):
        """busy: nothing is read meanwhile."""
        self.busy, self.error, self.share = busy, "", 1.0
        self._lock = threading.Lock()
        self._want = self._asked = self._got = self._thread = None

    def want(self, sources, chosen, filters: dict, at, w: Window) -> None:
        """chosen: (number of the source, channel) of each signal. filters: of those that are filtered. The same wish again is no new one."""
        asked = [id(s) for s in sources], [s.stretch for s in sources], list(chosen), dict(filters), list(at), w
        if asked == self._asked:
            return
        with self._lock:
            self._asked, self._want, self._got, self.error, self.share = asked, (list(sources), list(chosen), dict(filters), at, w), None, "", 0.0
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="responses", daemon=True)
                self._thread.start()

    def forget(self) -> None:
        """Nothing is wanted any more."""
        with self._lock:
            self._asked = self._got = None
            self._want, self.share, self.error = (), 1.0, ""

    def take(self) -> dict | None:
        """{(number of the source, channel): Response}, once for each time that there is more, else None."""
        with self._lock:
            got, self._got = self._got, None
        return got

    # ------------------------------------------------------------------ thread
    def _run(self) -> None:
        while True:
            with self._lock:
                want, self._want = self._want, None
                if want is None:
                    self._thread = None
                    return
            if want:
                try:
                    self._read(*want)
                except Exception as error:  # else this thread would end, and no other one would begin
                    with self._lock:
                        if self._want is None:
                            self.error, self.share = f"the responses cannot be read: {error}", 1.0

    def _tell(self, sums: dict, share: float) -> None:
        with self._lock:
            if self._want is None:
                self._got, self.share = {what: s.response() for what, s in sums.items()}, share

    def _read(self, sources, chosen, filters, at, w) -> None:
        alike: dict = {}
        for k, c in chosen:
            alike.setdefault((k, filters.get((k, c))), []).append(c)
        jobs = []  # what is read at once
        for (k, f), channels in alike.items():
            cut = _Cut(sources[k], w)
            some = max(1, AT_ONCE // cut.n)
            jobs += [(k, f, cut, channels[a:a + some]) for a in range(0, len(channels), some)]
        sums, told, done, total = {}, time.monotonic(), 0, max(1, len(jobs) * len(at))
        for k, f, cut, channels in jobs:
            s = sources[k]
            data = s.data() if s.samples else None
            of = [sums.setdefault((k, c), Sum(cut.t, s.light(c))) for c in channels]
            for t in at:
                while self.busy() and self._want is None:
                    time.sleep(0.2)
                if self._want is not None:
                    return
                got = None if data is None else cut.around(data, float(t), channels, f)
                if got is not None:
                    for one, y, base in zip(of, cut.reduced(got[0]), got[1]):
                        one.add(y[None], np.array([base]))
                done += 1
                if time.monotonic() - told > TELL_S:
                    self._tell(sums, done / total)
                    told = time.monotonic()
        self._tell(sums, 1.0)
