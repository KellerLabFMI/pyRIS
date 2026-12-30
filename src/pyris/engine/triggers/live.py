"""The newest values of everything else that is recorded, beside the traces of the auxiliary recorder: for triggers, and for the scripts of users. No Qt.

    engine of this program -> sources.py -> Series -> Beside -> trigger
    program of another computer ==network (link.py)==> Series

Each engine that a window shows is offered here. It is only asked while somebody wants the values: a trigger that is armed, a window that shows them, or another
computer. A thread of its own then takes from it what is new, every few ms; no engine waits for that, and what is written to the disk does not come from here.

A value counts from the moment on when it was known here. How long it took until then is measured where the source says when its value was true, see Series.late.
"""

from __future__ import annotations

import math
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass

import numpy as np

EVERY_S = 0.005
LOOK_S = 0.3  # so often it is asked which signals there are
WANTED_S = 3.0  # nobody has asked for so long: the engines are left alone again
AGAIN_S = 1.0  # after an error of a source
KEPT_S, MOST_ROWS, MOST_BYTES = 60.0, 60_000, 32_000_000  # of the values of a source: for the display, and to try a script
SPREAD_S = 0.2  # values that come together are at most so far apart


@dataclass(frozen=True)
class Signal:
    name: str  # as in the list of traces: Imaging: ROI 1 GCaMP
    what: str
    unit: str = ""


class Series:
    """The values of one source. A row has one value of each of its signals; nan: there was none."""

    def __init__(self, title: str, kind: str = "", place: str = ""):
        """kind: module of the setup (engine/machines.py); place: the computer, empty: this one."""
        self.title, self.kind, self.place = title, kind, place
        self.signals: tuple[Signal, ...] = ()
        self.there = True  # False: its computer does not answer now
        self.version = self.count = 0  # another with other signals; rows until now
        self._lock = threading.Lock()  # held for moments only: the thread that reads the board asks as well
        self._t, self._v, self._first = np.zeros(0), np.zeros((0, 0), np.float32), 0
        self._late: deque = deque(maxlen=300)

    def describe(self, signals) -> bool:
        """What a row has from now on. The rows of other signals are forgotten. True: they are others."""
        signals = tuple(signals)
        if signals == self.signals:
            return False
        with self._lock:
            n = max(1, min(MOST_ROWS, MOST_BYTES // (4 * max(1, len(signals)))))
            self.signals, self.version = signals, self.version + 1
            self._t, self._v, self._first = np.zeros(n), np.zeros((n, len(signals)), np.float32), self.count
        return True

    def add(self, rows, true_at=None, now: float | None = None) -> None:
        """true_at: when each of these was true (perf_counter of this computer), None: the source does not say."""
        now = time.perf_counter() if now is None else now
        rows = np.asarray(rows, np.float32).reshape(-1, len(self.signals))
        n = len(rows)
        if not n or not len(self.signals):
            return
        if true_at is not None:
            late = now - np.asarray(true_at, float)
            self._late.extend(late[np.isfinite(late)][-20:].tolist())
        with self._lock:
            size = len(self._t)
            rows = rows[-size:]
            before = max(self._t[(self.count - 1) % size] if self.count > self._first else -math.inf, now - SPREAD_S) if n > 1 else now
            i = (self.count + n - len(rows) + np.arange(len(rows))) % size
            self._v[i] = rows
            self._t[i] = (before + (np.arange(n) + 1) / n * (now - before))[-len(rows):]
            self.count += n

    def since(self, count: int) -> tuple[int, np.ndarray]:
        """(rows until now, those after the row number `count` that are still kept)"""
        with self._lock:
            n = max(0, min(self.count - max(count, self._first), len(self._t)))
            return self.count, self._v[(self.count - n + np.arange(n)) % max(1, len(self._t))]

    def at(self, times, columns) -> np.ndarray:
        """[times x columns]: what was known at these times (perf_counter), nan where that is not kept."""
        out = np.full((len(times), len(columns)), np.nan)
        with self._lock:
            n = min(self.count - self._first, len(self._t))
            if n > 0:
                i = (self.count - n + np.arange(n)) % len(self._t)
                k = np.searchsorted(self._t[i], times, side="right") - 1
                have = k >= 0
                out[have] = self._v[i[k[have]]][:, columns]
        return out

    def newest(self) -> tuple[int, float, np.ndarray] | None:
        """(rows until now, when the last one came, its values)"""
        with self._lock:
            if self.count <= self._first:
                return None
            i = (self.count - 1) % len(self._t)
            return self.count, float(self._t[i]), self._v[i].copy()

    @property
    def late(self) -> tuple[float, float] | None:
        """(usually, at most) s from the moment when a value was true until it was known here, of the last ones."""
        late = sorted(self._late)
        return (late[len(late) // 2], late[-1]) if late else None


class Hub:
    """All of them, of this program and of other computers."""

    def __init__(self):
        self._own: list = []  # sources.Source
        self._far: list[Series] = []
        self._until, self._far_until, self._thread, self._lock = -math.inf, -math.inf, None, threading.Lock()
        self._looked = -math.inf
        self.givers: list = []  # link.Giver: get what is new of this program
        self.program = uuid.uuid4().hex  # so that a program does not take its own values over the network

    # ------------------------------------------------------------------ who gives something
    def offer(self, engine) -> None:
        """The engine of a window. Nothing happens if it has nothing for others."""
        from . import sources
        source = sources.of(engine)
        if source is not None:
            with self._lock:
                source.series.title = self._free(source.series.title)
                self._own.append(source)

    def withdraw(self, engine) -> None:
        with self._lock:
            self._own = [s for s in self._own if s.engine is not engine]

    def far(self, title: str, kind: str, place: str) -> Series:
        """A new source of another computer."""
        with self._lock:
            known = next((s for s in self._far if (s.kind, s.place) == (kind, place) and not s.there and s.title.startswith(title)), None)
            if known is not None:  # it is back
                known.there = True
                return known
            self._far.append(Series(self._free(title, place), kind, place))
            return self._far[-1]

    def drop(self, series) -> None:
        with self._lock:
            self._far = [s for s in self._far if s not in series]

    def _free(self, title: str, place: str = "") -> str:
        """No two have the same name, or a script would get the values of the wrong one."""
        taken = {s.title for s in self.series()}
        if title in taken and place and f"{title} on {place}" not in taken:
            return f"{title} on {place}"
        return title if title not in taken else next(t for k in range(2, 1000) if (t := f"{title} {k}") not in taken)

    def own(self) -> list[Series]:
        """Of this program."""
        return [s.series for s in list(self._own)]

    def series(self) -> list[Series]:
        return [*(s.series for s in self._own), *self._far]

    # ------------------------------------------------------------------ who wants something
    def want(self, far: bool = False) -> None:
        """Somebody uses the values now; far: another computer those of this program. To be called again and again; returns at once."""
        if far:
            self._far_until = time.monotonic() + WANTED_S
        else:
            self._until = time.monotonic() + WANTED_S
        if self._thread is None:
            with self._lock:
                if self._thread is None:
                    self._thread = threading.Thread(target=self._run, name="live values", daemon=True)
                    self._thread.start()

    @property
    def wanted(self) -> bool:
        """In this program: then those of the other computers are needed too."""
        return time.monotonic() < self._until

    @property
    def _busy(self) -> bool:
        return time.monotonic() < max(self._until, self._far_until)

    def look(self) -> None:
        """Which signals the engines of this program have now. Quick: it is asked for each list on the screen."""
        now = time.monotonic()
        if now - self._looked < LOOK_S:
            return
        self._looked = now
        for s in list(self._own):
            s.look()

    def channels(self) -> list[dict]:
        """All signals, like the channels of the recorder. unit; group: title of the source; place: its computer."""
        self.look()
        return [{"name": x.name, "description": x.what, "unit": x.unit, "group": s.title, "place": s.place} for s in self.series() for x in s.signals]

    def of(self, name: str) -> tuple[Series, int] | None:
        """The source of this signal, and its number there."""
        for s in self.series():
            for k, x in enumerate(s.signals):
                if x.name == name:
                    return s, k
        return None

    def at(self, times, names) -> np.ndarray:
        """[times x names]: what was known at these times (perf_counter)."""
        out, groups = np.full((len(times), len(names)), np.nan), {}
        for k, name in enumerate(names):
            if (found := self.of(name)) is not None:
                groups.setdefault(found[0], []).append((k, found[1]))
        for s, both in groups.items():
            out[:, [k for k, _ in both]] = s.at(times, [c for _, c in both])
        return out

    # ------------------------------------------------------------------ its thread
    def _run(self) -> None:
        try:
            while True:
                if not self._busy:
                    with self._lock:
                        if not self._busy:
                            self._thread = None
                            return
                self.look()
                for s in list(self._own):
                    if (new := s.take()) is not None:
                        for g in list(self.givers):
                            g.give_live(s.series, *new)
                time.sleep(EVERY_S)
        except Exception:
            with self._lock:
                self._thread = None  # so that the next one who asks starts it again
            raise


hub = Hub()  # that of this program


class Beside:
    """Some of these signals beside the samples of the recorder, block by block: the values that came since the last block lie over this one in their order, so that
    none is missed, and after them the last one stays."""

    def __init__(self, names, hub: Hub = hub):
        self.names, self.hub = list(names), hub
        self._last = np.full(len(self.names), np.nan)
        self._where: list = []  # (Series, its version, columns here, columns there)
        self._count: dict[Series, int] = {}

    def _find(self) -> None:
        found = [(k, *w) for k, name in enumerate(self.names) if (w := self.hub.of(name)) is not None]
        self._where = [(s, s.version, [k for k, x, _ in found if x is s], [c for _, x, c in found if x is s]) for s in dict.fromkeys(x for _, x, _ in found)]
        self._missing = len(self.names) - len(found)

    def rows(self, n: int) -> np.ndarray:
        """[n x names] for the next block of n samples."""
        self.hub.want()
        if not self._where or self._missing or any(s.version != v for s, v, _, _ in self._where):
            self._find()
        out = np.empty((n, len(self.names)))
        out[:] = self._last
        for s, _, here, there in self._where:
            count, new = s.since(self._count.get(s, s.count - 1))  # to begin with, what is known already
            self._count[s] = count
            if len(new):
                i = np.ceil((np.arange(n) + 1) * len(new) / n).astype(int) - 1
                out[:, here] = new[i][:, there]
        if n:
            self._last = out[-1].copy()
        return out
