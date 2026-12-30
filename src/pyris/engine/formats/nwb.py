"""NWB (Neurodata Without Borders, .nwb): an HDF5 file with images, traces of ROIs, signals, trials, whatever a session had. Read with h5py alone.

  images    every series of images in it is a layer (TwoPhotonSeries, OnePhotonSeries, ImageSeries), but not those that were shown to the animal
  signals   every other series with a time: ROI traces, running, lick port, electrodes, patch clamp (Series, a Source as those in ephys/trace.py)
  units     the spikes of sorted units, each a row of events
  ROIs      outlines of the masks (PlaneSegmentation), for the images of the same plane
  trials    tables with a beginning and an end (intervals): events, around which the mean response can be shown

The standard has the images as [time, x, y], so they are turned. A file that was written as [time, line, pixel] is seen mirrored at its diagonal: it cannot
be told from the other, unless its dimensions are labelled (nwbmovie.py). All times in it count from the start of the session. In the data viewer they count from the first image, as in every recording; without images they stay.
"""

from __future__ import annotations

from pathlib import Path

import h5py
import hdf5plugin  # noqa: F401  registers its filters
import numpy as np

from .. import foreign
from ..ephys.trace import Source
from ..stim.rows import Row
from .other import UM, File, Part, names_of
from .pieces import counts_of
from .signals import AT_FIRST, Table

SHOWN = "stimulus/"  # what the animal has seen is no recording
WORDS = "The times are those in the NWB file"
QUALITY = ("quality", "group", "cluster_group", "KSLabel", "ks_label", "unit_quality")  # columns that say how good a unit is, by different programs
MOST_ROWS = 20_000  # of a table of trials
IN_MEMORY = 200e6  # bytes: series whose samples have no fixed rate are read as a whole, up to here


def _text(value) -> str:
    value = value[()] if isinstance(value, h5py.Dataset) else value
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


def _type(group) -> str:
    return _text(group.attrs.get("neurodata_type", ""))


def _series(f) -> list:
    """All groups with samples and their time."""
    out = []

    def look(_, x):
        if isinstance(x, h5py.Group) and isinstance(x.get("data"), h5py.Dataset) and x["data"].ndim and ("timestamps" in x or "starting_time" in x):
            out.append(x)
    f.visititems(look)
    return out


def _clock(group) -> tuple[float, float, bool]:
    """(time of the first sample, samples per second, they are evenly spaced). 0 per second: it is not known."""
    n = len(group["data"])
    if "timestamps" not in group:
        at = group["starting_time"]
        return float(at[()]), float(at.attrs.get("rate", 0.0)), True
    t = group["timestamps"]
    n = min(n, len(t))
    if n < 2:
        return float(t[0]) if n else 0.0, 0.0, True
    first, last = float(t[0]), float(t[n - 1])
    if not last > first:
        return first, 0.0, True
    hz = (n - 1) / (last - first)
    some = np.unique(np.linspace(0, n - 1, min(n, 2000)).astype(int))
    at = t[:n] if n <= 1_000_000 else np.array([t[int(i)] for i in some[::20]])
    where = np.arange(n) if n <= 1_000_000 else some[::20]
    return first, hz, bool(np.all(np.abs(at - (first + where / hz)) <= 0.5 / hz))


def _is_images(group) -> bool:
    data = group["data"]
    return data.ndim in (3, 4) and data.dtype.kind in "buif" and min(data.shape[1:3]) > 1 and len(data) > 0 and _type(group) not in ("DecompositionSeries",)


def _by_line(data) -> bool:
    """[time, line, pixel]: only if the file says so."""
    return data.ndim == 3 and data.dims[1].label == "line"


class Nwb(File):
    by_lines = True

    def __init__(self, path):
        super().__init__(path)
        self._h5 = f = foreign.open_h5(path)
        if "nwb_version" not in f.attrs and "nwb_version" not in f:
            raise ValueError(f"{self.path.name} is not an NWB file.")
        if isinstance(who := f.get("general/subject/subject_id"), h5py.Dataset):
            self.mouse = _text(who)
        images = [g for g in _series(f) if _is_images(g) and not g.name.strip("/").startswith(SHOWN)]
        for g in images:
            data = g["data"]
            by_line = _by_line(data)
            n, w, h = (data.shape[0], data.shape[2], data.shape[1]) if by_line else data.shape[:3]
            colours = data.ndim == 4 and _type(g) == "ImageSeries" and data.shape[3] in (3, 4)
            depths = data.shape[3] if data.ndim == 4 and not colours else 1
            first, hz, even = _clock(g)
            plane = g.get("imaging_plane")
            hz = hz or (float(plane["imaging_rate"][()]) if plane is not None and "imaging_rate" in plane else 0.0)
            um = self._um(plane, g, (w, h))
            channel, nm = self._channel(plane)
            notes = [] if even else ["the images are not evenly spaced in time: each is shown up to a few images too early or too late"]
            self.parts.append(Part(h, w, data.dtype, names_of([channel], 1, data.shape[3] if colours else 1, [nm]), g.name.rpartition("/")[2] if len(images) > 1 else "",
                                   n, depths, um[:2], um[2] if depths > 1 else 0.0, hz, data.shape[3] if colours else 1, first_s=first, notes=notes,
                                   where=g))
        self.ready()

    @staticmethod
    def _um(plane, series, size) -> tuple:
        """Of a pixel in x and y, and of a step in z."""
        try:
            if plane is not None and "grid_spacing" in plane:
                at = plane["grid_spacing"]
                k = UM.get(_text(at.attrs.get("unit", "meters")).lower().rstrip("s"), 0.0)
                values = [float(v) * k for v in np.ravel(at[()])]
            elif "field_of_view" in series:
                at = series["field_of_view"]
                k = UM.get(_text(at.attrs.get("unit", "meters")).lower().rstrip("s"), 0.0)
                values = [float(v) * k / n for v, n in zip(np.ravel(at[()]), size)]
            else:
                values = []
        except (TypeError, ValueError):
            values = []
        values = [v if 0 < v < 1000 else 0.0 for v in values]  # some files have a 1 there, in metres
        return tuple([*values, 0.0, 0.0, 0.0][:3])

    @staticmethod
    def _channel(plane) -> tuple[str, float | None]:
        for name, x in (plane.items() if plane is not None else ()):
            if isinstance(x, h5py.Group) and _type(x) == "OpticalChannel":
                nm = float(x["emission_lambda"][()]) if "emission_lambda" in x else 0.0
                return name, nm if nm > 1 else nm * 1e9 or None  # in nm, or by mistake in m
        return "images", None

    def plane(self, part, channel, time, depth, y0, y1):
        data = part.where["data"]
        if _by_line(data):
            return data[time, y0:y1]
        image = data[time, :, y0:y1] if data.ndim == 3 else data[time, :, y0:y1, :] if part.samples > 1 else data[time, :, y0:y1, depth]
        return np.swapaxes(image, 0, 1)

    def close(self):
        self._h5.close()


def open_file(path) -> File:
    return Nwb(path)


# ---------------------------------------------------------------------- signals
class _Samples:
    """[samples x channels] of a series, read when they are used."""

    def __init__(self, path, name: str, dtype, count: int, offset: float):
        self._h5 = foreign.open_h5(path)
        self._data, self._dtype, self._count, self._offset = self._h5[name], dtype, count, offset

    def __getitem__(self, some):
        out = np.asarray(self._data[some]).reshape(-1, self._count).astype(self._dtype, copy=False)
        return out + self._offset if self._offset else out


class Series(Source):
    """Of a fixed rate."""

    SAID = WORDS

    def __init__(self, path, group, name: str, clock: tuple, zero: float):
        data = group["data"]
        first, self.rate, _ = clock
        self.path, self.kind, self.label, self._name = Path(path), name, name, data.name
        self.samples, self.count = len(data), int(np.prod(data.shape[1:]))
        self.channels, scale, self._offset = _described(group, self.count)
        own = group.get("channel_conversion")
        self.per_bit = np.full(self.count, scale) if own is None else scale * np.asarray(own[()], float)
        self.dtype = np.dtype(np.int16) if data.dtype == np.int16 and not self._offset else np.dtype(float)
        self._first = first - zero
        self.start, self.stop = 0, None
        self._ready()

    def line_up(self, seconds, of="") -> None:
        self.words = self.SAID

    def time(self, sample, channel: int = 0):
        return self._first + sample / self.rate

    def from_start(self, seconds):
        return seconds

    def sample(self, t: float) -> int:
        return int(np.clip(round((t - self._first) * self.rate), 0, self.samples))

    def data(self):
        return _Samples(self.path, self._name, self.dtype, self.count, self._offset)


def _table(path, group, name: str, zero: float) -> Table:
    """Every sample has a time of its own."""
    data = group["data"]
    n = min(len(data), len(group["timestamps"]))
    channels, scale, offset = _described(group, int(np.prod(data.shape[1:])))
    return Table(path, name, channels, np.asarray(group["timestamps"][:n], float) - zero, np.asarray(data[:n], float).reshape(n, -1) * scale + offset * scale, WORDS)


def _labels(group) -> list[str]:
    """Names of the electrodes, if the table of electrodes has them."""
    region = group.get("electrodes")
    if not isinstance(region, h5py.Dataset) or "table" not in region.attrs:
        return []
    label = group.file[region.attrs["table"]].get("label")
    return [_text(label[int(k)]) for k in region[()]] if isinstance(label, h5py.Dataset) else []


def _described(group, count: int) -> tuple[list, float, float]:
    """(name and unit of each channel, what one step of the numbers is, what is to be added to them before)"""
    about = group["data"].attrs
    unit, scale = _text(about.get("unit", "")), float(about.get("conversion", 1.0)) or 1.0
    unit = {"volts": "V", "volt": "V", "amperes": "A", "amps": "A", "arbitrary": "", "n.a.": "", "n/a": "", "na": "", "unknown": ""}.get(unit.lower(), unit)
    name = group.name.rpartition("/")[2]
    labels = _labels(group)
    if len(labels) == count:
        names = labels
    elif count == 1:
        names = [name]
    elif _type(group) == "RoiResponseSeries":
        names = [f"{name} ROI {k + 1}" for k in range(count)]
    elif _type(group) == "SpatialSeries" and count <= 3:
        names = [f"{name} {a}" for a in "xyz"[:count]]
    else:
        names = [f"{name} {k + 1}" for k in range(count)]
    return [(n, unit) for n in names], scale, float(about.get("offset", 0.0)) / scale


def _trials(f, zero: float) -> list[Row]:
    out = []

    def look(_, x):
        if isinstance(x, h5py.Group) and all(isinstance(x.get(k), h5py.Dataset) and x[k].ndim == 1 for k in ("start_time", "stop_time")):
            on, off = np.asarray(x["start_time"][:MOST_ROWS], float), np.asarray(x["stop_time"][:MOST_ROWS], float)
            on, off = on - zero, off - zero
            there = np.isfinite(on) & np.isfinite(off)
            if there.any():
                order = np.argsort(on[there], kind="stable")
                out.append(Row(x.name.rpartition("/")[2], on[there][order], off[there][order]))
    f.visititems(look)
    return out


def signals_of(path, zero: float = 0.0) -> tuple[list[Source], list[str]]:
    """(sources, what is wrong with some of them). zero: time of the first image. The trials are the events of the first source."""
    out, problems, names, left = [], [], set(), AT_FIRST
    with foreign.open_h5(path) as f:
        found = [g for g in _series(f) if not _is_images(g) and g["data"].dtype.kind in "buif" and len(g["data"]) > 1 and "stimulus/templates" not in g.name]
        found.sort(key=lambda g: _type(g) != "RoiResponseSeries")  # what the images were made for comes first
        for g in found:
            parts = g.name.strip("/").split("/")
            name = next((n for k in range(1, len(parts) + 1) if (n := " ".join(parts[-k:])) not in names), g.name)
            try:
                clock = _clock(g)
                if clock[2] and clock[1] > 0:
                    source = Series(path, g, name, clock, zero)
                elif "timestamps" in g and 8 * g["data"].size <= IN_MEMORY:
                    source = _table(path, g, name, zero)
                else:
                    raise ValueError("it does not say when its samples were taken" if "timestamps" not in g else "it is too long, with a time for each sample")
            except (OSError, ValueError, TypeError) as error:
                problems.append(f"{name} cannot be shown: {error}")
                continue
            names.add(name)
            source.at_first = list(range(min(left, source.count)))
            left -= len(source.at_first)
            out.append(source)
        rows = _trials(f, zero)
        units = _units(f, zero)
    if out and rows:
        out[0].events = lambda places: rows
    if units:
        counts = counts_of(path, units, WORDS, "Units, spikes per second")
        if out:
            counts.at_first = []
        elif rows:
            counts._rows = [*rows, *units]
        out.append(counts)
    return out, problems


def _units(f, zero: float) -> list[Row]:
    """The spikes of each sorted unit."""
    table = f.get("units")
    if not isinstance(table, h5py.Group) or not all(isinstance(table.get(k), h5py.Dataset) for k in ("spike_times", "spike_times_index")):
        return []
    at, ends = np.asarray(table["spike_times"][()], float) - zero, np.asarray(table["spike_times_index"][()], np.int64)
    if (np.diff(np.r_[0, ends]) < 0).any() or len(ends) and ends[-1] > len(at):
        return []
    said = next((table[k] for k in QUALITY if isinstance(table.get(k), h5py.Dataset) and len(table[k]) == len(ends)), None)
    words = [_text(w) for w in said[()]] if said is not None else [""] * len(ends)
    number = table["id"][()] if isinstance(table.get("id"), h5py.Dataset) and len(table["id"]) == len(ends) else np.arange(len(ends))
    out = []
    for k, (a, b) in enumerate(zip(np.r_[0, ends[:-1]] if len(ends) else (), ends)):
        times = np.sort(at[a:b][np.isfinite(at[a:b])])
        if len(times):
            out.append(Row(f"unit {number[k]} {words[k]}".strip(), times, times))
    return out


def results_of(path, images) -> list:
    """The ROIs in the file, for the images that are shown."""
    from ..results import MOST_CELLS, Result
    from . import open_file as opened
    file, out = opened(path), []
    part = file.layers[min(images.layer, len(file.layers) - 1)][0]
    with foreign.open_h5(path) as f:
        plane = f[part.where.name].get("imaging_plane")
        found = []

        def look(_, x):
            if isinstance(x, h5py.Group) and _type(x) == "PlaneSegmentation" and ("image_mask" in x or "pixel_mask" in x and "pixel_mask_index" in x):
                found.append(x)
        f.visititems(look)
        by_line = _by_line(part.where["data"])
        for group in found:
            own = group.get("imaging_plane")
            if plane is not None and own is not None and own != plane:
                continue
            cells = _masks(group, by_line, images, MOST_CELLS)
            if cells:
                out.append(Result(Path(path), "NWB" if len(found) == 1 else f"NWB {group.name.rpartition('/')[2]}", cells=lambda cells=cells: cells, layer=images.layer))
    return out


def _masks(group, by_line: bool, images, most: int) -> list[tuple]:
    """[(name, lines, pixels)]"""
    out, size = [], (images.height, images.width)
    if "image_mask" in group:
        masks = group["image_mask"]
        if masks.ndim != 3 or tuple(masks.shape[1:]) != (size if by_line else size[::-1]):
            return []
        for k in range(min(len(masks), most)):
            y, x = np.nonzero(masks[k]) if by_line else np.nonzero(masks[k])[::-1]
            out.append((f"ROI {k + 1}", y, x))
        return out
    values, ends = group["pixel_mask"], group["pixel_mask_index"][()].astype(np.int64)
    for k, (a, b) in enumerate(zip(np.r_[0, ends[:-1]], ends[:most])):
        some = values[a:b]
        y, x = some["y"].astype(np.int64), some["x"].astype(np.int64)
        there = (y < size[0]) & (x < size[1]) & (y >= 0) & (x >= 0)
        out.append((f"ROI {k + 1}", y[there], x[there]))
    return out
