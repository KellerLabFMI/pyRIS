"""Recordings of the Lab Streaming Layer, .xdf (LabRecorder), with the package pyxdf (BSD-2-Clause). It has several streams, each with a clock of its own; pyxdf lines them up.

A stream of numbers is a signal, a stream of words is events. All of it is in memory. Times are from the first sample of all streams.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from .. import foreign
from .extra import library
from .other import File
from .pieces import Piece, Pieces, counts_of, rows_of_words
from .signals import Table

LARGEST = 4 << 30  # bytes
WORDS = "By the clock of the Lab Streaming Layer"


class _Told(logging.Handler):
    """pyxdf reads what it can of a damaged file, and only its log says so."""

    def __init__(self, level):
        super().__init__(level)
        self.words = []

    def emit(self, record):
        self.words.append(record.getMessage())


def open_file(path) -> File:
    with open(path, "rb") as f:
        if f.read(4) != b"XDF:":
            raise ValueError(f"{Path(path).name} is no recording of the Lab Streaming Layer.")
    library("pyxdf")
    return File(path).ready()


def _text(x) -> str:
    return foreign.words(x[0] if isinstance(x, list) and x else x or "").strip()


def _channels(info, count: int) -> list[tuple[str, str]]:
    """(name, unit), from the description that a stream can have"""
    try:
        some = info["desc"][0]["channels"][0]["channel"]
        out = [(_text(c.get("label")), _text(c.get("unit"))) for c in some]
    except (KeyError, IndexError, TypeError, AttributeError):
        out = []
    out = out if len(out) == count else [("", "")] * count
    return [(name or f"channel {k + 1}", unit) for k, (name, unit) in enumerate(out)]


def signals_of(path, zero: float = 0.0) -> tuple[list, list[str]]:
    path = Path(path)
    if path.stat().st_size > LARGEST:
        raise ValueError(f"{path.name} is too large to be shown.")
    told = _Told(logging.ERROR)
    log = logging.getLogger("pyxdf")
    log.addHandler(told)
    try:
        streams, _ = library("pyxdf").load_xdf(str(path), verbose=False)
    except (OSError, ValueError):
        raise
    except Exception as error:
        raise ValueError(f"{path.name} is damaged: {type(error).__name__} {foreign.words(error)[:200]}") from error
    finally:
        log.removeHandler(told)
    streams = [s for s in streams if len(s["time_stamps"])]
    if not streams:
        return [], ["all streams in it are empty"]
    first = min(float(np.min(s["time_stamps"])) for s in streams)
    several = sum(isinstance(s["time_series"], list) for s in streams) > 1
    out, rows, problems = [], [], [f"{path.name} is damaged, a part of it is missing: {foreign.words(w)[:200]}" for w in told.words[:1]]
    for s in streams:
        info, at, values = s["info"], np.asarray(s["time_stamps"], float) - first - zero, s["time_series"]
        name = _text(info.get("name")) or "Stream"
        if isinstance(values, list):
            words = [", ".join(str(w) for w in v if w not in ("", None)) if isinstance(v, (list, tuple)) else str(v) for v in values]
            new = rows_of_words(at, words, name)
            rows += [r if r.name == name or not several else r._replace(name=f"{name} {r.name}") for r in new]
            continue
        values = np.asarray(values)
        if values.ndim != 2 or values.dtype.kind not in "iuf" or len(values) != len(at):
            problems.append(f"{name} cannot be shown")
            continue
        channels, rate = _channels(info, values.shape[1]), float(_text(info.get("nominal_srate")) or 0)
        parts = [(a, b + 1) for a, b in info.get("segments") or [(0, len(at) - 1)]]
        long = [(b - a - 1) / (at[b - 1] - at[a]) for a, b in parts if b - a > 1 and at[b - 1] > at[a]]
        if rate > 0 and long:
            hz = float(np.median(long))
            out.append(Pieces(path, name, channels, 1.0, hz, [Piece(b - a, float(at[a]), lambda i, j, a=a: values_of[a + i:a + j]) for values_of in [values] for a, b in parts], values.dtype, words=WORDS))
        else:
            out.append(Table(path, name, channels, at, values.astype(float), WORDS))
    if rows:
        if out:
            old = out[0].events
            out[0].events = lambda places: [*old(places), *rows]
        else:
            out.append(counts_of(path, rows, WORDS, "Markers per second"))
    return out, problems
