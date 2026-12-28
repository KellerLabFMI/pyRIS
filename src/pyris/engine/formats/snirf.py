"""fNIRS in the shared format .snirf (HDF5): the light, or the hemoglobin, between each source and detector, other inputs, and stimuli.

  nirs/data1/      dataTimeSeries [time x channel], time (all, or the first and the step), measurementList1.. or measurementLists: what each channel is
  nirs/aux1/       dataTimeSeries, time, name
  nirs/stim1/      name, data: begin, duration, amplitude for each
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from .. import foreign
from ..stim.rows import Row
from .other import File
from .pieces import Piece, Pieces, regular_times
from .signals import Table

WORDS = "Times as in the file"
MOST = 1 << 27  # values that are read at once: a small file can say that it has any number of them
SECONDS = {"ms": 1e-3, "us": 1e-6, "µs": 1e-6}
AMPLITUDES = {1: "", 101: "phase", 201: "gated", 301: "time domain"}  # and up to 50 more of each: fluorescence and others


def _of(group, name, otherwise=None):
    """One value, also if it is written as a list with one in it."""
    x = group.get(name) if group is not None else None
    if x is None or not hasattr(x, "shape") or 0 in x.shape:
        return otherwise
    x = x[()]
    x = x.ravel()[0] if isinstance(x, np.ndarray) else x
    return foreign.words(x.decode("utf-8", "replace")) if isinstance(x, bytes) else x


def _all(group, name: str) -> list:
    """data1, data2, ... in their order; also data alone."""
    found = [(int(m[1] or 0), n) for n in group if (m := re.fullmatch(rf"{name}(\d*)", n)) and hasattr(group.get(n), "keys")]
    return [group[n] for _, n in sorted(found)]


def _labels(probe, name: str) -> list[str]:
    x = probe.get(name) if probe is not None else None
    return [foreign.words(v.decode("utf-8", "replace") if isinstance(v, bytes) else v) for v in np.ravel(x[()])] if x is not None and x.shape else []


def _channels(data, probe, count: int) -> list[tuple[str, str]]:
    """(name, unit). The name has the wavelength in nm, without the unit: the panel has little room for names."""
    fields = ("sourceIndex", "detectorIndex", "wavelengthIndex", "dataType", "dataTypeLabel", "dataUnit")
    if (every := data.get("measurementLists")) is not None:
        table = {f: np.ravel(every[f][()]) for f in fields if f in every}
        lists = [{f: v[k] for f, v in table.items() if k < len(v)} for k in range(count)]
        lists = [{f: foreign.words(v.decode("utf-8", "replace")) if isinstance(v, bytes) else v for f, v in one.items()} for one in lists]
    else:
        lists = [{f: _of(g, f) for f in fields} for g in _all(data, "measurementList")]
    nm = np.ravel(probe["wavelengths"][()]) if probe is not None and "wavelengths" in probe else ()
    sources, detectors = _labels(probe, "sourceLabels"), _labels(probe, "detectorLabels")
    out = []
    for k in range(count):
        one = lists[k] if k < len(lists) else {}
        s, d, w = (int(one.get(f) or 0) for f in fields[:3])
        name = f"{sources[s - 1] if 0 < s <= len(sources) else f'S{s}'}-{detectors[d - 1] if 0 < d <= len(detectors) else f'D{d}'}" if s and d else f"channel {k + 1}"
        kind = one.get("dataTypeLabel") or AMPLITUDES.get(int(one.get("dataType") or 0), "")
        light = f"{float(nm[w - 1]):g}" if 0 < w <= len(nm) and str(kind) not in ("HbO", "HbR", "HbT") else ""
        out.append((" ".join(str(x) for x in (name, light, kind) if x), str(one.get("dataUnit") or "")))
    return out


def _source(path, name, channels, group, scale: float, zero: float, rows=()):
    values, at = group["dataTimeSeries"], group["time"]
    n = values.shape[0]
    count = values.shape[1] if values.ndim == 2 else 1
    if at.shape[0] == 2 and n != 2:  # the first one, and the step
        first, step = (float(x) for x in at[()])
        if not (np.isfinite(first) and np.isfinite(step) and step > 0):
            raise ValueError(f"{name} does not say when its values are from")
        regular = first, 1 / step
    elif at.shape[0] != n:
        raise ValueError(f"{name} has {n:,} values and {at.shape[0]:,} times")
    else:
        regular = regular_times(at)
    channels = (channels or [])[:count] + [(f"{name} {k + 1}", "") for k in range(len(channels or []), count)]
    if regular:
        read = (lambda a, b: values[a:b]) if values.ndim == 2 else lambda a, b: values[a:b][:, None]
        return Pieces(path, name, channels, 1.0, regular[1] / scale, [Piece(n, regular[0] * scale - zero, read)], np.float64, words=WORDS, rows=rows)
    if values.size > MOST:
        raise ValueError(f"{name} has too many values without a regular time")
    out = Table(path, name, channels, np.asarray(at[()], float) * scale - zero, np.asarray(values[()], float).reshape(n, count), WORDS)
    out.events = lambda places: list(rows)
    return out


def open_file(path) -> File:
    return File(path).ready()


def signals_of(path, zero: float = 0.0) -> tuple[list, list[str]]:
    path, out, problems = Path(path), [], []
    f = foreign.open_h5(path)
    for nirs in _all(f, "nirs"):
        probe = nirs.get("probe")
        scale = SECONDS.get(str(_of(nirs.get("metaDataTags"), "TimeUnit", "s")).strip().lower(), 1.0)
        rows = []
        for one in _all(nirs, "stim"):
            data = one.get("data")
            if data is None or data.ndim != 2 or not data.shape[0] or data.size > MOST:
                continue
            data = np.asarray(data[()], float)
            data = data[np.argsort(data[:, 0])]
            on = data[:, 0] * scale - zero
            rows.append(Row(f"Stimulus {_of(one, 'name', '')}".strip(), on, on + (data[:, 1] * scale if data.shape[1] > 1 else 0)))
        several = len(_all(nirs, "data")) > 1
        for k, data in enumerate(_all(nirs, "data")):
            try:
                if "dataTimeSeries" not in data or not data["dataTimeSeries"].shape[0]:
                    continue
                out.append(_source(path, f"fNIRS {k + 1}" if several else "fNIRS", _channels(data, probe, data["dataTimeSeries"].shape[1]), data, scale, zero, rows))
                rows = []  # they belong to the first one
            except (ValueError, KeyError, IndexError, TypeError) as error:
                problems.append(f"fNIRS {k + 1} cannot be shown: {foreign.words(error)[:200]}")
        for k, one in enumerate(_all(nirs, "aux")):
            try:
                if "dataTimeSeries" in one and one["dataTimeSeries"].shape[0]:
                    name = str(_of(one, "name", "") or f"input {k + 1}")
                    unit = str(_of(one, "dataUnit", "") or "")
                    many = one["dataTimeSeries"].shape[1] if one["dataTimeSeries"].ndim == 2 else 1
                    out.append(_source(path, f"Input {name}", [(name if many == 1 else f"{name} {c + 1}", unit) for c in range(many)], one, scale, zero))
            except (ValueError, KeyError, IndexError, TypeError) as error:
                problems.append(f"input {k + 1} cannot be shown: {foreign.words(error)[:200]}")
    return out, problems
