"""Bruker two-photon (Prairie View, Ultima): a folder with the images as .ome.tif, one or many in each file, an .xml with the same name as the folder that says
which image is where and when it was taken, and the voltage recording as .csv.

A cycle ("Sequence" in the .xml) is a time series, or one z series. The images of all cycles follow each other. If the depths go up in one cycle and down in the
next, they are put in the same order.
"""

from __future__ import annotations

import os
import time
import xml.etree.ElementTree as ET
from collections import OrderedDict

import numpy as np
import tifffile

from .. import foreign, helpers
from .other import File, Part, names_of, rate
from .signals import Table

OPEN = 8  # files at the same time
LINES = 200_000  # of a .csv that are read in one go


def _float(value, other: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return other


def _state(shard) -> dict:
    """{key: value, or {index: value} or {index: {subindex: value}}} of a PVStateShard."""
    out = {}
    for v in shard if shard is not None else ():
        if v.get("value") is not None:
            out[v.get("key")] = v.get("value")
        else:
            out[v.get("key")] = {i.get("index"): i.get("value") if i.get("value") is not None else {s.get("subindex"): s.get("value") for s in i} for i in v}
    return out


def _depth(state: dict) -> dict:
    """{device that moves in z: µm}: a motor, often also a piezo or a lens."""
    z = (state.get("positionCurrent") or {}).get("ZAxis") or {}
    return {k: _float(v) for k, v in z.items()} if isinstance(z, dict) else {"0": _float(z)}


class _Cycle:
    def __init__(self, element, whole: dict):
        self.kind = element.get("type") or ""
        self.state = {**whole, **_state(element.find("PVStateShard"))}
        self.images = []  # of each frame: {number of the channel: (file, page)}
        self.at, self.z_um = [], []
        for f in element.iterfind("Frame"):
            own = _state(f.find("PVStateShard"))
            self.images.append({int(i.get("channel", 1)): (i.get("filename"), int(i.get("page", 1))) for i in f.iterfind("File")})
            self.at.append(_float(f.get("absoluteTime"), _float(f.get("relativeTime"))))
            self.z_um.append(sum({**_depth(whole), **_depth(self.state), **_depth(own)}.values()))
            self.period = _float({**self.state, **own}.get("framePeriod"))
        self.names = {int(i.get("channel", 1)): i.get("channelName") or f"Ch{i.get('channel', 1)}" for i in element.iterfind("Frame/File")}
        self.volts = [(v.get("dataFile"), v.get("configurationFile"), self._began(v)) for v in element.iterfind("VoltageRecording")]

    def _began(self, volts) -> tuple[float, bool]:
        """(when this voltage recording did, it is exact). If the scan has started it, that is the first image of its cycle: its own time in the .xml is when
        Prairie View made it ready, which can be seconds before."""
        if self.at and "scan" in (volts.get("triggerMode") or "").lower():
            return self.at[0], True
        return _float(volts.get("absoluteTime"), _float(volts.get("relativeTime"))), False


def _read(path) -> tuple[list[_Cycle], dict]:
    cycles, whole, inside = [], {}, 0
    for event, x in ET.iterparse(path, events=("start", "end")):
        if x.tag == "Sequence":
            inside += 1 if event == "start" else -1
        if event == "start":
            continue
        if x.tag == "PVStateShard" and not inside:
            whole = _state(x)
        elif x.tag == "Sequence":
            cycles.append(_Cycle(x, whole))
            x.clear()
    return [c for c in cycles if c.images], whole


class Bruker(File):
    def __init__(self, path):
        super().__init__(path)
        self._open: OrderedDict = OrderedDict()
        cycles, _ = _read(self.path)
        there = {e.name for e in os.scandir(self.path.parent)}
        cycles = [c for c in cycles if any(name in there for images in c.images for name, _ in images.values())]
        if not cycles:
            raw = any("RAWDATA" in name for name in there)
            raise ValueError(f"no images of {self.path.name} are beside it" + (": they are still raw data, which Prairie View has to convert to TIFF first." if raw else "."))
        first = cycles[0]
        volumes = "ZSeries" in first.kind and max(len(c.images) for c in cycles) > 1
        cycles = [c for c in cycles if ("ZSeries" in c.kind) == ("ZSeries" in first.kind)]
        names = {k: name for c in cycles for k, name in c.names.items()}
        self._channels = sorted(names)
        if volumes:
            depths = max(len(c.images) for c in cycles)
            up = first.z_um[-1] > first.z_um[0]
            order = [range(len(c.images)) if (c.z_um[-1] > c.z_um[0]) == up or c.z_um[-1] == c.z_um[0] else range(len(c.images))[::-1] for c in cycles]
            self._where = {(t, z): c.images[k] for t, c in enumerate(cycles) for z, k in enumerate(order[t])}
            times, z_um = len(cycles), [first.z_um[k] for k in order[0]]
            at = np.array([c.at[0] for c in cycles])
            step = (z_um[-1] - z_um[0]) / (len(z_um) - 1) or _float((first.state.get("micronsPerPixel") or {}).get("ZAxis"))
        else:
            every = [(image, t) for c in cycles for image, t in zip(c.images, c.at)]
            self._where = {(k, 0): image for k, (image, _) in enumerate(every)}
            times, depths, step, at = len(every), 1, 0.0, np.array([t for _, t in every])
        hz = rate(at) or (1 / first.period if first.period > 0 and not volumes else 0.0)
        missing = {(t, z) for t in range(times) for z in range(depths) if not any(name in there for name, _ in self._where.get((t, z), {}).values())}
        notes = ["1 image is missing" if len(missing) == 1 else f"{len(missing):,} images are missing"] if missing else []
        steps = np.diff(at)
        if len(steps) > 1 and steps.max() > 1.5 * np.median(steps):
            notes.append(f"there are breaks between the images, the longest of {steps.max():.3g} s, which the time axis does not show")
        um = tuple(_float((first.state.get("micronsPerPixel") or {}).get(f"{a}Axis")) for a in "XY")
        if "Linescan" in first.kind:
            um, hz = (0.0, 0.0), 0.0
            notes.append("a scan along a line: in each image the time goes from top to bottom")
        some = next(image for key, image in self._where.items() if key not in missing)
        page = self._page(next(i for i in some.values() if i[0] in there))
        self.parts = [Part(*page.shape[:2], page.dtype, names_of([names[k] for k in self._channels], len(names)), "", times, depths, um, step, hz, first_s=float(first.at[0]),
                           missing=missing, notes=notes)]
        self.ready()

    def _page(self, where: tuple):
        name, number = where
        tif = self._open.pop(name, None) or tifffile.TiffFile(foreign.beside(self.path, name))
        self._open[name] = tif  # the last one that was used is at the end
        if len(self._open) > OPEN:
            self._open.popitem(last=False)[1].close()
        return tif.pages[number - 1]

    def plane(self, part, channel, time, depth, y0, y1):
        where = self._where[time, depth].get(self._channels[channel])
        if not where:
            return np.zeros((part.height, part.width), part.dtype)
        page = self._page(where)
        if page.shape != (part.height, part.width):  # before anything is read: a damaged one can ask for all of the memory
            raise ValueError(f"{where[0]} has another size than the images before")
        return page.asarray()

    def close(self):
        for tif in self._open.values():
            tif.close()


def open_file(path) -> File:
    return Bruker(path)


# ---------------------------------------------------------------------- voltage recording
def _units(path) -> dict[str, str]:
    """{name of the input: unit}. The values in the table are volts, unless somebody has entered something else for an input: then only they know."""
    try:
        return {s.findtext("Name", "").strip(): "V" if s.findtext("Unit/UnitName", "Volt") == "Volt" else "" for s in ET.parse(path).iter("VRecSignal")}
    except (OSError, ET.ParseError):
        return {}


def _table(path) -> tuple[list[str], np.ndarray]:
    """(names of the columns, all lines). It can be long, so it stops while something is recorded on this computer."""
    with open(path, encoding="utf-8-sig") as f:
        names, parts = [n.strip() for n in f.readline().split(",")], []
        while True:
            while helpers.recording():
                time.sleep(0.2)
            lines = [line for _, line in zip(range(LINES), f) if line.strip()]
            if not lines:
                break
            parts.append(np.loadtxt(lines, delimiter=",", ndmin=2, dtype=float))
    return names, np.concatenate(parts) if parts else np.zeros((0, len(names)))


def signals_of(path, zero: float = 0.0) -> tuple[list, list[str]]:
    """(sources, what is wrong with others). The inputs of all cycles, one after the other. zero: time of the first image."""
    found: dict = {}
    problems = []
    for cycle in _read(path)[0]:
        for data, about, (at, exact) in cycle.volts:
            try:
                names, lines = _table(foreign.beside(path, data))
            except (OSError, ValueError, TypeError) as error:
                problems.append(f"the voltage recording {data} cannot be read: {error}")
                continue
            if len(lines):
                found.setdefault(tuple(names[1:]), []).append((exact, about, lines[:, 0] / 1000 + at - zero, lines[:, 1:]))
    out = []
    for names, parts in found.items():
        units = _units(foreign.beside(path, parts[0][1])) if foreign.is_inside(parts[0][1]) else {}
        out.append(Table(path, f"Voltage {len(out) + 1}" if len(found) > 1 else "Voltage", [(n, units.get(n, "V")) for n in names], np.concatenate([p[2] for p in parts]),
                         np.concatenate([p[3] for p in parts]), "Lined up by the start of the scan" if all(p[0] for p in parts) else
                         "Lined up only roughly: by the times that Prairie View has noted, because the scan did not start it", all(p[0] for p in parts)))
    return out, problems
