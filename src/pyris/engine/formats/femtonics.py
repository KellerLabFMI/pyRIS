"""Femtonics .mesc (MESc; for .mes of the older MES see femtonics_mes.py): an HDF5 file with every measurement of a session, MSession_<i>/MUnit_<k>/Channel_<c>.

All about a measurement is in the attributes of its MUnit. MESc 4.5 and later say in MethodType what it is (METHODS), and have text in JSON; in older files the
third axis is time or depth, as ZAxisGeomRole and its unit say. How the numbers lie in a channel:
  frames, z series, chessboard, ribbons    [image, line, pixel]; the ROIs of a chessboard lie side by side in one image
  points, lines                            [1, time, pixel], a line of pixels for each time
  volumes, several layers, cubes, snakes   [time, depth, line, pixel], or the same with time and depth in one axis, the depth changing first

MESc shows stored x ConversionLinearScale + ConversionLinearOffset, and so does this. It matters: files of MESc 1 and 3 have their values upside down
(65535 - x), others have the dark level of the detector in them, which would make ΔF/F too small. Its y axis goes up, so the first line is the lowest one.

Signals are the Curve_<n> of a MUnit: analog inputs, movement corrections and so on. Their times count from the first measurement of the file.
"""

from __future__ import annotations

import json
import re
from collections import OrderedDict
from dataclasses import dataclass, field

import h5py
import numpy as np

from .. import foreign
from .nwb import IN_MEMORY, Series
from .other import SECONDS, UM, File, Part, names_of
from .signals import AT_FIRST, Table

DEPTH = 3  # ZAxisGeomRole
FRAMES, STACK, VOLUME = 1, 2, 3  # MethodType
METHODS = {3: "volume", 4: "electrophysiology", 5: "points", 6: "lines", 7: "multiple lines", 8: "chessboard", 9: "transverse ribbon", 10: "longitudinal ribbon",
           11: "cubes", 12: "snake"}
LINES = (5, 6, 7)
WITH_DEPTHS = (3, 11, 12)
ROLES = {1: "reference", 2: "for the movement correction"}  # ImageRole, 0 is a measurement
PAUSE = 1.5  # images: a longer time from one to the next is a pause
BLOCK = 1 << 20  # bytes that are read at once if the images are small
WORDS = "The times are those in the file"


def _text(value) -> str:
    """Written as numbers of 8 or 16 bits with a 0 at the end, or as text."""
    if value is None or isinstance(value, h5py.Empty):
        return ""
    if isinstance(value, np.ndarray) and value.dtype.kind in "ui":
        value = value.astype(np.uint8).tobytes() if value.dtype.itemsize == 1 else value.astype("<u2").tobytes().decode("utf-16-le", "replace")
    elif isinstance(value, np.ndarray):
        value = value.ravel()[0] if value.size else ""
    return (value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)).partition("\0")[0].strip()


def _number(attrs, key: str, other: float = 0.0) -> float:
    try:
        value = float(np.ravel(attrs[key])[0])
    except (KeyError, IndexError, TypeError, ValueError):
        return other
    return value if np.isfinite(value) else other


def _json(attrs, key: str) -> dict:
    try:
        found = json.loads(_text(attrs.get(key)) or "{}")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _listed(value) -> list:
    """One of something is written without the list."""
    return value if isinstance(value, list) else [value] if value else []


def _numbered(group, kind: str) -> list[str]:
    """MUnit_2 comes before MUnit_10."""
    return sorted((k for k in group if re.fullmatch(rf"{kind}_\d+", k)), key=lambda k: int(k.rpartition("_")[2]))


def _axis(attrs, axis: str, units: dict) -> float:
    """From one image, line or pixel to the next, in the unit that `units` leads to. 0: it is not said, or in another unit."""
    unit = _text(attrs.get(f"{axis}AxisConversionUnitName")).lower()
    return _number(attrs, f"{axis}AxisConversionConversionLinearScale") * units.get(unit, 0.0)


def line_height(width: int) -> int:
    """A line scan has one line for each time. It is shown so many pixels high, so that it can be seen and ROIs drawn on it. Traces do not change by it."""
    return max(16, width // 16)


def line_note(width: int) -> str:
    return f"line scan: the line of each time is shown {line_height(width)} pixels high"


@dataclass
class _Scan:
    """Part.where: how the images of a measurement are found."""

    data: list  # a dataset for each channel
    conversion: list  # (scale, offset) of each
    lines: bool = False  # [1, time, pixel]
    up: bool = False  # the first line is the lowest one
    left: bool = False  # the first pixel is the one at the right
    blocks: OrderedDict = field(default_factory=OrderedDict)


class Mesc(File):
    by_lines = True

    def __init__(self, path):
        super().__init__(path)
        self._h5 = f = foreign.open_h5(path)
        units = _units(f)
        if not units:
            raise ValueError(f"{self.path.name} is not a file of MESc.")
        zero = _first_start(f, units)
        damaged, odd, behind, signals = [], [], [], False
        for name, where in units:
            try:
                unit = f[where]
                part = self._part(unit, name, odd)
                signals = signals or bool(_numbered(unit, "Curve"))
                if part:
                    part.first_s = _start(unit.attrs, zero) + _number(unit.attrs, "T0InMs") / 1000
                    (behind if _number(unit.attrs, "ImageRole") else self.parts).append(part)
            except (OSError, RuntimeError, KeyError):  # the last one, if the file was copied while MESc still wrote it
                damaged.append(name)
        self.parts += behind
        notes = [f"cannot be read: {', '.join(damaged)}"] * bool(damaged) + [f"not shown, because its images are stored in another way: {', '.join(odd)}"] * bool(odd)
        if not self.parts and (notes or not signals):
            raise ValueError(f"{self.path.name} has no images that can be shown" + "".join(f"; {n}" for n in notes) + ".")
        for p in self.parts:
            p.notes += notes
        self.ready()
        for k, (p, _) in enumerate(self.layers):
            for c, data in enumerate(p.where.data):
                if p.dtype.kind == "f":
                    self.factors[k, c] = _kept(data.dtype, *p.where.conversion[c])

    def _part(self, group, name: str, odd: list) -> Part | None:
        about, method = group.attrs, int(_number(group.attrs, "MethodType"))
        data = [d for c in _numbered(group, "Channel") if isinstance(d := group[c], h5py.Dataset) and d.size]
        if not data:
            return None  # signals only, or broken off before the first image
        shape = data[0].shape
        data = [d for d in data if d.shape == shape]
        if data[0].dtype.kind not in "ui" or not 2 <= len(shape) <= 4 or len(shape) == 2 and method not in LINES:
            odd.append(name)
            return None
        notes, times, depths, step = [], 1, 1, 0.0
        lines = method in LINES and (len(shape) == 2 or len(shape) == 3 and shape[0] == 1)
        if lines:
            times, w = shape[-2:]
            h = line_height(w)
            notes.append(line_note(w))
        else:
            n, h, w = int(np.prod(shape[:-2])), *shape[-2:]
            if len(shape) == 4 or method in WITH_DEPTHS:
                depths = shape[1] if len(shape) == 4 else _depths(about, n)
                if not depths:
                    depths = 1
                    notes.append("the file does not say how many depths it has: their images are shown one after the other")
                times = n // depths
                step = self._between(about, depths) if method == VOLUME else 0.0
            elif method == STACK or method != FRAMES and self._is_stack(about):
                depths, step = n, -_axis(about, "Z", UM) or self._between(about, n)  # z of MESc goes up
            else:
                times = n
        frame_s = _axis(about, "Z", SECONDS) if depths == 1 else 0.0
        frame_s = frame_s or _number(about, "TStepInMs") / 1000
        conversion = [_conversion(about, d) for d in data]
        whole = method not in METHODS or method == VOLUME
        words = " ".join(filter(None, (name, METHODS.get(method), ROLES.get(int(_number(about, "ImageRole"))), _text(about.get("Comment")).partition("\n")[0].strip())))
        plain = all(c == (1.0, 0.0) for c in conversion)
        if any(_number(about, f"{_last(d)}_Conversion_Type", 1) not in (0, 1) for d in data):
            notes.append("values as stored: MESc shows them in another way, which is not known here")
        notes += _pauses(group, times, frame_s) if depths == 1 else []
        return Part(h, w, data[0].dtype if plain else np.dtype(np.float32), names_of([_text(about.get(f"{_last(d)}_Name")) for d in data], len(data)), words, times, depths,
                    self._pixel(about, whole, lines, w, h), step, 1 / frame_s if frame_s > 0 and times > 1 else 0.0, notes=notes,
                    where=_Scan(data, conversion, lines, whole and not _number(about, "YAxisInvertedDisplay"), whole and bool(_number(about, "XAxisInvertedDisplay"))))

    @staticmethod
    def _is_stack(about) -> bool:
        if "ZAxisGeomRole" in about:
            return _number(about, "ZAxisGeomRole") == DEPTH
        return _text(about.get("ZAxisConversionUnitName")).lower() in UM

    @staticmethod
    def _between(about, depths: int) -> float:
        """From one depth to the next, below 0: up."""
        if depths < 2 or "MinZ" not in about or "MaxZ" not in about:
            return 0.0
        step = abs(_number(about, "MaxZ") - _number(about, "MinZ")) / (depths - 1)
        return step if _text(about.get("ScanningDirection")).lower() == "toptobottom" else -step

    @staticmethod
    def _pixel(about, whole: bool, lines: bool, w: int, h: int) -> tuple[float, float]:
        """Its size in x and y, in µm."""
        if whole:
            um = _axis(about, "X", UM), _axis(about, "Y", UM)
            if min(um) > 0:
                return um
            view = next(iter(_listed(_json(about, "ReferenceViewportJSON").get("viewports"))), {})
            return float(view.get("width") or 0) / w, float(view.get("height") or 0) / h
        sizes = set()
        for pattern in _listed((_json(about, "MultiROIProtocolJSON").get("scanPatterns") or {}).get("patterns")):
            x, y = (pattern.get(f"pixelSize{a}") or pattern.get(f"pixelSize{b}") or pattern.get("pixelSize") for a, b in ("XL", "YT"))
            if x and (y or lines):
                sizes.add((float(x), float(x if lines else y)))
        return sizes.pop() if len(sizes) == 1 else (0.0, 0.0)  # patterns of several sizes: it is not the same everywhere

    def plane(self, part, channel, time, depth, y0, y1):
        scan: _Scan = part.where
        image = self._stored(part, scan, channel, time, depth, y0, y1)
        if scan.left:
            image = image[:, ::-1]
        if part.dtype.kind != "f":
            return image
        scale, offset = scan.conversion[channel]
        return image * np.float32(scale) + np.float32(offset)

    def _stored(self, part, scan, channel, time, depth, y0, y1):
        data = scan.data[channel]
        if scan.lines:
            line = self._small(scan, channel, time, part.width * data.dtype.itemsize, lambda a, b: data[..., a:b, :].reshape(-1, part.width))
            return np.repeat(line[None], y1 - y0, 0)
        a, b = (part.height - y1, part.height - y0) if scan.up else (y0, y1)
        bytes_ = part.width * part.height * data.dtype.itemsize
        if data.ndim == 4:
            image = data[time, depth, a:b]
        elif bytes_ < BLOCK // 16:
            image = self._small(scan, channel, time * part.depths + depth, bytes_, lambda first, last: data[first:last])[a:b]
        else:
            image = data[time * part.depths + depth, a:b]
        return image[::-1] if scan.up else image

    @staticmethod
    def _small(scan, channel, i: int, bytes_: int, read):
        """There can be a million of them, and each access to the file takes longer than to read it."""
        size = max(1, BLOCK // bytes_)
        key = channel, i // size
        if key not in scan.blocks:
            scan.blocks[key] = read(key[1] * size, (key[1] + 1) * size)
            while len(scan.blocks) > 8:
                scan.blocks.popitem(last=False)
        return scan.blocks[key][i % size]

    def close(self):
        self._h5.close()


def _last(thing) -> str:
    return thing.name.rpartition("/")[2]


def _units(f) -> list[tuple[str, str]]:
    """(name, where it is) of all measurements."""
    sessions = _numbered(f, "MSession")
    return [(unit if len(sessions) == 1 else f"{session} {unit}", f"{session}/{unit}") for session in sessions for unit in _numbered(f[session], "MUnit")]


def _conversion(about, data) -> tuple[float, float]:
    """(scale, offset) of the values of a channel."""
    name = _last(data)
    if _number(about, f"{name}_Conversion_Type", 1) != 1:
        return 1.0, 0.0
    return _number(about, f"{name}_Conversion_ConversionLinearScale", 1.0) or 1.0, _number(about, f"{name}_Conversion_ConversionLinearOffset")


def _depths(about, images: int) -> int:
    """How many there are, if time and depth are in one axis. 0: it is not said."""
    sizes = about.get("LogicalDimSizes")
    sizes = np.ravel(sizes) if isinstance(sizes, np.ndarray) and sizes.dtype.kind in "iuf" else ()
    for n in (_number(about, "Slices"), sizes[2] if len(sizes) == 4 else 0, _number(about, "ZDim")):
        if 0 < int(n) <= images and images % int(n) == 0 and (int(n) < images or _number(about, "TDim") == 1):
            return int(n)
    return 0


def _kept(stored: np.dtype, scale: float, offset: float) -> tuple[np.dtype, float]:
    """(16 bits with or without a sign, what the values are multiplied with), so that all which the file can have fit: 1 for those that are upside down, a
    half if the offset makes some of them negative."""
    ends = np.iinfo(stored)
    low, high = sorted((ends.min * scale + offset, ends.max * scale + offset))
    dtype = np.dtype(np.uint16 if low >= 0 else np.int16)
    return dtype, float(2.0 ** np.floor(np.log2(np.iinfo(dtype).max / max(-low, high))))


# ---------------------------------------------------------------------- times and signals
def _start(about, zero: int = 0) -> float:
    """When the measurement began, in s after `zero` (s, whole)."""
    return _number(about, "MeasurementDatePosix", zero) - zero + _number(about, "MeasurementDateNanoSecs") * 1e-9


def _first_start(f, units) -> int:
    dates = []
    for _, where in units:
        try:
            dates.append(int(_number(f[where].attrs, "MeasurementDatePosix")))
        except (OSError, RuntimeError, KeyError):
            continue
    return min((d for d in dates if d), default=0)


def _is_stamps(curve) -> bool:
    """When each image was finished, no signal."""
    return "TIMESTAMP" in _text(curve.attrs.get("Comment")).upper()


def _pauses(group, images: int, step: float) -> list[str]:
    """MESc stands still now and then. The data viewer has only the rate, so it is said."""
    for name in _numbered(group, "Curve"):
        curve = group[name]
        times = curve.get("CurveDataYRawData")
        if not _is_stamps(curve) or not isinstance(times, h5py.Dataset) or not times.size or times.size < 3:
            continue
        between = np.diff(np.ravel(times[()]).astype(float)[:images])
        usual = float(np.median(between))
        long = np.flatnonzero(between > PAUSE * usual) if usual > 0 else []
        if len(long) and step > 0:
            lost = step * float(np.sum(between[long] / usual - 1))
            where = f"after image {long[0] + 1}" if len(long) == 1 else f"{len(long)} times, first after image {long[0] + 1}"
            return [f"MESc paused {where}: later images were taken up to {lost:.3g} s later than shown"]
        return []
    return []


class Curve(Series):
    """With a fixed time from one sample to the next, read when it is used."""

    SAID = WORDS

    def __init__(self, path, data, name: str, unit: str, scale: float, offset: float, first_s: float, step_s: float):
        self.path, self.kind, self.label, self._name = path, name, name, data.name
        self.rate, self.samples, self.count, self.channels = 1 / step_s, data.size, 1, [(name, unit)]
        self.per_bit, self._offset = np.array([scale]), offset / scale
        self.dtype = np.dtype(np.int16) if data.dtype == np.int16 and not offset else np.dtype(float)
        self._first, self.start, self.stop = first_s, 0, None
        self._ready()


def _curve(path, curve, name: str, start_s: float):
    """A Source. ValueError: it cannot be shown."""
    about, y = curve.attrs, curve["CurveDataYRawData"]
    factor = SECONDS.get(_text(about.get("CurveDataXConversionUnitName")).lower() or "ms")
    if factor is None:
        raise ValueError("it is not a signal over time")
    scales = []
    for axis in "XY":
        linear = _number(about, f"CurveData{axis}Conversion" + "Type", 1) == 1
        scales += [_number(about, f"CurveData{axis}ConversionConversionLinearScale", 1.0) or 1.0, _number(about, f"CurveData{axis}ConversionConversionLinearOffset")] if linear else [1.0, 0.0]
    x_scale, x_offset, scale, offset = scales
    unit = _text(about.get("CurveDataYConversionUnitName"))
    runs = curve.get("CurveDataYIdxNextSample")  # each value stands for all samples before this number
    held = isinstance(runs, h5py.Dataset) and runs.size == y.size
    first, step = (_number(about, "CurveDataXRawX0") * x_scale + x_offset) * factor, _number(about, "CurveDataXRawDelta") * x_scale * factor
    x = curve.get("CurveDataXRawData")
    given = isinstance(x, h5py.Dataset) and x.size
    if not given and not step > 0:
        raise ValueError("it does not say when its samples were taken")
    if not held and not given:
        return Curve(path, y, name, unit, scale, offset, start_s + first, step)
    if 8 * (y.size + (x.size if given else 0)) > IN_MEMORY:
        raise ValueError("it is too long, with a time for each sample")
    values = np.ravel(y[()]).astype(float) * scale + offset
    if held:  # drawn from the first to the last sample of each value
        ends = np.ravel(runs[()]).astype(np.int64)
        at = np.stack([np.r_[0, ends[:-1]], ends - 1], 1).ravel()
        values = np.repeat(values, 2)
        keep = np.r_[True, np.diff(at) > 0]  # a value of one sample only
        at, values = at[keep], values[keep]
    else:
        at = np.arange(len(values))
    if given:
        times = np.ravel(x[()]).astype(float) * x_scale + x_offset
        if len(times) <= at[-1]:
            raise ValueError("it has fewer times than samples")
        times = times[at] * factor
    else:
        times = first + at * step
    return Held(path, name, [(name, unit)], start_s + times, values[:, None], WORDS)


class Held(Table):
    GAP_S = np.inf  # a value that stayed for long is no gap


def signals_of(path, zero: float = 0.0) -> tuple[list, list[str]]:
    """(sources, what is wrong with some of them). zero: when the images began that are shown. The signals of their measurement come first."""
    found, problems = [], []
    with foreign.open_h5(path) as f:
        units = _units(f)
        begin = _first_start(f, units)
        for name, where in units:
            try:
                unit = f[where]
                start = _start(unit.attrs, begin)
                away = abs(start + _number(unit.attrs, "T0InMs") / 1000 - zero)
                curves = [unit[c] for c in _numbered(unit, "Curve")]
            except (OSError, RuntimeError, KeyError):
                continue  # said with the images
            seen = set()
            for curve in curves:
                y = curve.get("CurveDataYRawData") if isinstance(curve, h5py.Group) else None
                if _is_stamps(curve) or not isinstance(y, h5py.Dataset) or not y.size or y.dtype.kind not in "iufb":
                    continue
                words = _text(curve.attrs.get("Name")) or _last(curve)
                words = f"{name} {words if words not in seen else f'{words} {_last(curve)}'}"
                seen.add(_text(curve.attrs.get("Name")))
                try:
                    found.append((away, _curve(path, curve, words, start - zero)))
                except (OSError, ValueError) as error:
                    problems.append(f"{words} cannot be shown: {error}")
    found.sort(key=lambda x: x[0])
    for k, (_, source) in enumerate(found):
        source.at_first = [0] if k < AT_FIRST else []
    return [s for _, s in found], problems


def open_file(path) -> File:
    return Mesc(path)
