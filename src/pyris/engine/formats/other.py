"""What the files of all other microscopes have in common: File, with what is in it as Part, and OtherMovie, one channel of it as the data viewer wants it.

The frames of a movie are the images of one Part in the order in which they were taken:
  time series                a frame for each time
  z series                   a frame for each depth, and one z series after the other if there are several (zlayout.Layout)
  more times than depths     a time series at each depth, as with the piezo of a two-photon: every depth is a layer that can be chosen
Positions, scenes, and whatever else a file has several of, are layers too.

The values stay as they are in the file if they are whole numbers of 8 or 16 bits. Others (32 bits, decimals) are kept in 16 bits, multiplied by a power of
ten if they need it; `notes` says so.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from itertools import product
from pathlib import Path

import numpy as np

from .. import foreign
from ..playback import Movie
from ..twophoton.zlayout import Layout

LARGEST = 1 << 26  # pixels of an image: a larger one, as of a whole slide, is shown smaller if the file has it so, or not at all
_last: list = []  # in a helper process: the file of the last piece of work, for the next one
MOST_CHANNELS = 1000  # of a file: more are a damaged one
KEPT = (np.uint8, np.uint16, np.int16)
ROOM = 30_000  # up to here values are multiplied, so that brighter images than those that were looked at have room up to 32,767
RGB = ("red", "green", "blue", "alpha")
UM = {"m": 1e6, "meter": 1e6, "metre": 1e6, "mm": 1e3, "millimeter": 1e3, "cm": 1e4, "centimeter": 1e4, "um": 1.0, "µm": 1.0, "μm": 1.0, "\\u00b5m": 1.0,
      "micron": 1.0, "microns": 1.0, "micrometer": 1.0, "micrometre": 1.0, "nm": 1e-3, "nanometer": 1e-3, "angstrom": 1e-4, "å": 1e-4}
SECONDS = {"s": 1.0, "sec": 1.0, "second": 1.0, "seconds": 1.0, "ms": 1e-3, "msec": 1e-3, "millisecond": 1e-3, "µs": 1e-6, "us": 1e-6, "microsecond": 1e-6,
           "min": 60.0, "minute": 60.0, "h": 3600.0, "hour": 3600.0}


@dataclass
class Part:
    """Images of the same size in a file: one position, scene or series."""

    height: int
    width: int
    dtype: np.dtype
    channels: list[str]
    name: str = ""  # empty: there is only this one
    times: int = 1
    depths: int = 1
    um: tuple = (0.0, 0.0)  # size of a pixel, x and y. 0: the file does not say it
    step_um: float = 0.0  # from one depth to the next, below 0: up. 0: as above
    hz: float = 0.0  # times per second. 0: as above
    samples: int = 1  # colours in one image
    first_all_times: bool = False  # all images of a depth were taken before the next one, to be averaged (ScanImage)
    first_s: float = 0.0  # time of the first image, by the clock of the signals in the same file (NWB)
    missing: set = field(default_factory=set)  # (time, depth) that is not in the file
    notes: list = field(default_factory=list)  # for the user
    where: object = None  # for the File


class File:
    """One file. A class for each format sets path and parts, and reads."""

    by_lines = False  # some lines of an image can be read without the others

    def __init__(self, path):
        self.path, self.lock, self.parts, self.mouse = Path(path), threading.RLock(), [], ""
        self.factors: dict = {}  # (part, channel): what the values are multiplied with

    def plane(self, part: Part, channel: int, time: int, depth: int, y0: int, y1: int) -> np.ndarray:
        """Lines y0 to y1 of an image [line, pixel], or all lines unless by_lines. With samples: of the colour channel // samples, [line, pixel, colour]."""
        raise NotImplementedError

    def close(self) -> None:
        pass

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass  # it could not even be opened, or the program ends

    def ready(self) -> "File":
        """After the parts were found."""
        for p in self.parts:
            p.name, p.channels, p.notes = foreign.words(p.name), [foreign.words(c) for c in p.channels], [foreign.words(n) for n in p.notes]
            if p.height * p.width > LARGEST:
                raise ValueError(f"{self.path.name}: its images are too large to be shown, {p.width:,} x {p.height:,} pixels.")
        self.layers = [(p, z) for p in self.parts for z in (range(p.depths) if self._by_depth(p) else (None,))]
        return self

    @staticmethod
    def _by_depth(p: Part) -> bool:
        return p.depths > 1 and p.times > p.depths and not p.first_all_times

    def layer_names(self) -> list[str]:
        out = []
        for p, z in self.layers:
            depth = "" if z is None else f"depth {z + 1} of {p.depths}"
            out.append(", ".join(filter(None, (p.name, depth))) or "1")
        return out

    def image(self, part: Part, channel: int, time: int, depth: int, y0: int, y1: int) -> np.ndarray:
        if (time, depth) in part.missing:
            return np.zeros((y1 - y0, part.width), part.dtype)
        with self.lock:
            out = np.asarray(self.plane(part, channel, time, depth, y0, y1))
        if part.samples > 1:
            out = out[..., channel % part.samples]
        return out if self.by_lines else out[y0:y1]


def layers_of(sizes: dict, known: str) -> list[tuple[str, dict]]:
    """The dimensions that are not among the known ones: (words, {dimension: number}) for each combination."""
    more = {d: n for d, n in sizes.items() if d not in known}
    long = [d for d, n in more.items() if n > 1]
    return [(", ".join(f"{d} {k + 1}" for d, k in zip(more, at) if d in long), dict(zip(more, at))) for at in product(*map(range, more.values()))]


def names_of(channels, count: int, samples: int = 1, nm=()) -> list[str]:
    """One name for each channel, none of them twice. nm: wavelength of the emission, or None: with it in the name, the image gets that colour."""
    if count * samples > MOST_CHANNELS:
        raise ValueError(f"it says that it has {count * samples:,} channels, more than can be shown.")
    out = []
    for k in range(count):
        name = str(channels[k] if k < len(channels) and channels[k] else "").strip()
        light = nm[k] if k < len(nm) else None
        if light and samples == 1 and 380 <= float(light) < 1000 and not any(a.isdigit() for a in name):
            name = f"{name} {float(light):.0f} nm".strip()
        if samples > 1:
            out += [f"{name} {colour}".strip() for colour in RGB[:samples]] if samples <= len(RGB) else [f"{name} {s + 1}".strip() for s in range(samples)]
        else:
            out.append(name or f"channel {k + 1}")
    return [n if n not in out[:k] else f"{n} ({out[:k].count(n) + 1})" for k, n in enumerate(out)]


def rate(times) -> float:
    """Images per second, from the time of each in s. 0: they do not say it."""
    times = np.asarray(times, float)
    step = float(np.median(np.diff(times))) if len(times) > 1 else 0.0
    return 1 / step if np.isfinite(step) and step > 0 else 0.0


class OtherMovie(Movie):
    """One channel of one layer of a File."""

    stamp = 0
    other = True

    def __init__(self, file: File, layer: int = 0, channel: int = 0):
        self.path, self.records, self.channel = file.path, None, int(channel)
        self._file = file
        self.layers, self.layer = len(file.layers), min(max(0, int(layer)), len(file.layers) - 1)
        self.layer_names = file.layer_names()
        part, self._depth = file.layers[self.layer]
        self.suffix, self.height, self.width = part.channels[self.channel], part.height, part.width
        self.n = part.times * (part.depths if self._depth is None else 1)
        self._whole = not file.by_lines
        self.problems, self.notes = [], list(part.notes)
        self.info = {"pyris.flyback_lines": "0"}  # as in the .ini of a two-photon recording: there is none to be left out
        if min(part.um) > 0:
            self.info["pyris.scan.um_per_px"] = f"{part.um[0]:.6g} {part.um[1]:.6g}"
        self._aspect = part.um[1] / part.um[0] if min(part.um) > 0 else 1.0
        series = self._depth is None and part.depths > 1
        # with one z series alone the images follow each other in depth, and nothing says how quickly
        self.fps = (part.hz * (part.depths if series and not part.first_all_times else 1)) or None
        self.first_s = part.first_s
        self.layout = self._layout(part) if series else None
        self.blank = np.array([self._at(i, part) in part.missing for i in range(self.n)], bool) if part.missing else np.zeros(self.n, bool)
        self.dtype = part.dtype.newbyteorder("=")
        self.factor = 1.0
        if self.dtype not in KEPT:
            self._fit(part)

    @property
    def source(self) -> str:
        return f"{self.path}|{self.channel}"

    @property
    def whole_frames(self) -> bool:
        return self._whole

    @property
    def aspect(self) -> float:
        return self._aspect

    @property
    def file(self) -> File:
        if self._file is None:  # in another process
            from . import open_file
            _last[:] = [open_file(self.path)]
            self._file = _last[0]
        return self._file

    def __getstate__(self):
        return {**self.__dict__, "_file": None}

    def _layout(self, p: Part) -> Layout:
        step = p.step_um or 1.0
        frames, stacks = (p.times, 1) if p.first_all_times else (1, p.times)
        return Layout(frames, tuple(step * k for k in range(p.depths)), stacks, um_per_px=tuple(p.um) if min(p.um) > 0 else (0.0, 0.0),
                      known=bool(p.step_um) and min(p.um) > 0, step_known=bool(p.step_um))

    @property
    def may_be_depths(self) -> bool:
        """The file has one image after the other and does not say of what: they are shown as a time series."""
        part, depth = self.file.layers[self.layer]
        return depth is None and part.depths == 1 and not part.hz and self.n >= 3

    def as_depths(self, on: bool) -> None:
        """The user says that they are a z series, or that they are not. The step has to be entered (Layout.with_step)."""
        part = self.file.layers[self.layer][0]
        self.layout = Layout(1, tuple(map(float, range(self.n))), um_per_px=tuple(part.um) if min(part.um) > 0 else (0.0, 0.0), known=False, step_known=False) if on else None

    def _at(self, i: int, part: Part) -> tuple[int, int]:
        """(time, depth) of a frame."""
        if self._depth is not None:
            return i, self._depth
        if part.first_all_times:
            return i % part.times, i // part.times
        return divmod(i, part.depths)

    def _fit(self, part: Part) -> None:
        """Values that the images and traces of the data viewer cannot have. The factor is the same for the whole file, so that ΔF/F stays what it is."""
        known = self._file.factors.get((self.layer, self.channel))
        if known is None:
            some = [self._raw(int(i), 0, self.height) for i in np.unique(np.linspace(0, self.n - 1, 5).astype(int))]
            some = [a[np.isfinite(a)] for a in some]
            low = min((float(a.min()) for a in some if a.size), default=0.0)
            high = max((float(a.max()) for a in some if a.size), default=0.0)
            most, whole = max(high, -low), all(np.array_equal(a, np.round(a)) for a in some)
            dtype = np.dtype(np.int16 if low < 0 else np.uint16)
            factor = 1.0 if not most or whole and most <= np.iinfo(dtype).max else 10.0 ** np.floor(np.log10(ROOM / most))
            known = self._file.factors[self.layer, self.channel] = (dtype, float(factor))
        self.dtype, self.factor = known
        if self.factor != 1:
            self.notes.append(f"values of {self.suffix} x {self.factor:g}")

    def _raw(self, i: int, y0: int, y1: int) -> np.ndarray:
        part = self.file.layers[self.layer][0]
        return self.file.image(part, self.channel, *self._at(i, part), y0, y1)

    def _lines(self, i: int, y0: int, y1: int) -> np.ndarray:
        image = self._raw(i, y0, y1)
        if image.dtype == self.dtype:
            return image
        if image.dtype.kind in "bui" and self.factor == 1 and image.dtype.itemsize <= 2:
            return image.astype(self.dtype)
        ends = np.iinfo(self.dtype)
        return np.clip(np.round(np.nan_to_num(image.astype(np.float64)) * self.factor), ends.min, ends.max).astype(self.dtype)

    def frame(self, i: int, whole: bool = False) -> np.ndarray:
        return self._lines(int(i), 0, self.height)

    def rows(self, indices, y0: int, y1: int):
        for i in indices:
            yield self._lines(int(i), y0, y1)

    def _frames_csv(self):
        return None
