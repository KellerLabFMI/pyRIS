"""Doric Neuroscience Studio .doric (HDF5): signals of fiber photometry and other inputs, and images of a miniscope.

  DataAcquisition/<device>/<kind>/Series0001/<group>/   Time, and beside it the signals or images of these times (Studio 6)
  Traces/<device>/<signal>/<signal>                     and their times in Traces/<device>/Time(s)/ (Studio 5)
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from .. import foreign
from .other import File, Part, rate
from .pieces import AT_ONCE, MOST_TO_SEARCH, Piece, Pieces, changes_in, lines_of
from .signals import Table

TIME = re.compile(r"(.*[_\s])?time(\(s\))?", re.I)
MOST_IN_MEMORY = 50_000_000  # numbers of signals whose times are not regular
MOST_THINGS = 20_000  # in a file
WORDS = "Times as in the file"


def _numbers(x) -> bool:
    return getattr(getattr(x, "dtype", None), "kind", "") in "biuf"


def _groups(f) -> list[tuple[str, object, dict]]:
    """(name, times, {name: dataset}) of what has the same times."""
    import h5py
    out, count = [], 0

    def look(group, words):
        nonlocal count
        here, below = {}, {}
        for name in group:
            count += 1
            if count > MOST_THINGS:
                raise ValueError("it has too many parts")
            x = group.get(name)
            if isinstance(x, h5py.Dataset) and _numbers(x):
                here[name] = x
            elif isinstance(x, h5py.Group):
                below[name] = x
        time = next((n for n in here if TIME.fullmatch(n) and here[n].ndim == 1), None)
        if time:
            at = here.pop(time)
            out.append((words, at, here))
        together = next((n for n in below if TIME.fullmatch(n)), None)
        if together:  # each signal in a group of its own, and the times in another
            at = next((x for x in below.pop(together).values() if isinstance(x, h5py.Dataset) and _numbers(x) and x.ndim == 1), None)
            if at is not None:
                out.append((words, at, {n: x for n, g in below.items() for x in g.values() if isinstance(x, h5py.Dataset) and _numbers(x)}))
                return
        for name, g in below.items():
            look(g, [*words, name])
    for name in f:
        if name != "Configurations" and isinstance(f.get(name), h5py.Group):
            look(f[name], [])
    return [(_named(words), at, some) for words, at, some in out if at.shape[0]]


def _named(words: list[str]) -> str:
    """Without the device and the only series."""
    kept = [w for w in words[1:] or words if w not in ("Signals", "Series0001")]
    return " ".join(foreign.words(w) for w in kept) or "Signals"


def _text(x, name: str) -> str:
    word = x.attrs.get(name, "")
    return foreign.words(word.decode("utf-8", "replace") if isinstance(word, bytes) else str(word)).strip()


class DoricFile(File):
    def __init__(self, path):
        super().__init__(path)
        self._h5 = foreign.open_h5(self.path)
        try:
            for name, at, some in _groups(self._h5):
                for word, x in some.items():
                    if x.ndim != 3:
                        continue
                    along = next((k for k in (2, 0) if x.shape[k] == at.shape[0]), None)
                    if along is None:
                        continue
                    h, w = (x.shape[k] for k in range(3) if k != along)
                    self.parts.append(Part(h, w, np.dtype(x.dtype), ["channel 1"], f"{name} {foreign.words(word)}", x.shape[along], hz=rate(at[:10_000]), first_s=float(at[0]), where=(x, along)))
        except BaseException:
            self.close()
            raise
        self.ready()

    def plane(self, part, channel, time, depth, y0, y1):
        x, along = part.where
        return x[time] if along == 0 else x[:, :, time]

    def close(self):
        self._h5.close()


def open_file(path) -> DoricFile:
    return DoricFile(path)


def _regular(at) -> tuple[float, float] | None:
    """(time of the first sample, samples per second), if each is where it has to be, to less than one sample."""
    n = at.shape[0]
    if n < 2:
        return None
    first, last = float(at[0]), float(at[n - 1])
    if not np.isfinite(last - first) or last <= first:
        return None
    hz = (n - 1) / (last - first)
    for a in range(0, n, AT_ONCE):
        here = np.asarray(at[a:a + AT_ONCE], float)
        if not np.all(np.abs((here - first) * hz - np.arange(a, a + len(here))) < 1):
            return None
    return first, hz


def signals_of(path, zero: float = 0.0) -> tuple[list, list[str]]:
    path, out, problems = Path(path), [], []
    f = foreign.open_h5(path)
    for name, at, some in _groups(f):
        signals = [x for x in some.values() if x.ndim == 1 and x.shape == at.shape]
        words = [n for n, x in some.items() if x.ndim == 1 and x.shape == at.shape]
        if not signals:
            continue
        channels, digital = [], []
        for k, (word, x) in enumerate(zip(words, signals)):
            unit = _text(x, "Unit")
            on_off = unit.upper() == "ON/OFF" or "DigitalIO" in name or re.match(r"DI(--|/|O)", word) is not None
            if on_off:
                digital.append(k)
            m = re.fullmatch(r".*\((\S+)\)", unit)
            channels.append((_text(x, "Username") or foreign.words(word), "" if on_off else m[1] if m else unit))
        if len({c for c, _ in channels}) < len(channels):
            channels = [(foreign.words(w), unit) for w, (_, unit) in zip(words, channels)]

        def read(a, b, signals=signals):
            return np.stack([np.asarray(x[a:b], np.float64) for x in signals], 1)
        n, regular = at.shape[0], _regular(at)
        rows = []
        if digital and n * 8 * len(digital) <= MOST_TO_SEARCH:
            def lines(a, b, those=[signals[k] for k in digital]):
                return np.stack([np.asarray(x[a:b]) > 0.5 for x in those], 1)
            for (_, k), (when, high) in changes_in([(n, 0.0, lines)], 1.0, bits=1).items():
                rows.append(lines_of(channels[digital[k]][0], np.interp(when, [0, n - 1], [regular[0] - zero, regular[0] - zero + (n - 1) / regular[1]]) if regular else
                                     np.asarray(at[()], float)[np.round(when).astype(int)] - zero, high))
        if regular:
            source = Pieces(path, name, channels, 1.0, regular[1], [Piece(n, regular[0] - zero, read)], np.float64, words=WORDS, rows=rows)
        elif n * len(signals) <= MOST_IN_MEMORY:
            source = Table(path, name, channels, np.asarray(at[()], float) - zero, read(0, n), WORDS)
            source.events = lambda places, rows=rows: rows
        else:
            problems.append(f"{name}: its times are not regular, and it is too long for that")
            continue
        moving = [k for k in range(len(channels)) if k not in digital]
        source.at_first = moving[:len(source.at_first)] or source.at_first
        out.append(source)
    return out, problems
