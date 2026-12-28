"""FLIMage .flim (laboratory of Ryohei Yasuda): a TIFF in which each page is one image with the photons of all channels and steps of time, one after the other.
Its settings are text in the description of the page, "State.Acq.pixelsPerLine = 128;". Written from the files themselves; no code of FLIMage is in here (its
licence allows academic use only).

FLIMage saves a time course as numbered files with one image each: they are one time series, as numbered TIFFs are (tiff.py).
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import numpy as np
import tifffile

from .lifetimes import UNSURE, LifetimeFile
from .other import Part, names_of, rate
from .tiff import NUMBERED, numbered

_LINE = re.compile(r"^\s*([\w.]+)\s*=\s*(.*?);?\s*$", re.M)
ORDERS = {"Linear": "CYXH", "ZLinear": "ZCYXH", "ChTime_YX": "CHYX", "Time_ChYX": "HCYX", "ChYX_Time": "CYXH"}  # Format: how the numbers follow each other


def _value(text: str):
    """True, 12, 0.5, "words" or a list of them."""
    text = text.strip()
    if text.startswith("["):
        return [_value(t) for t in text.strip("[]").split(",") if t.strip()]
    if text in ("True", "False"):
        return text == "True"
    try:
        return float(text) if any(c in text for c in ".eE") else int(text)
    except ValueError:
        return text.strip('"')


def settings_of(text: str) -> dict:
    """{name without "State.": value}"""
    return {name.removeprefix("State."): _value(value) for name, value in _LINE.findall(text or "")}


def _first(value, k: int = 0):
    """Of one channel, where all channels may have the same."""
    return (value[k] if k < len(value) else value[-1] if value else None) if isinstance(value, list) else value


def _seconds(about: dict) -> float:
    try:
        return datetime.fromisoformat(str(about["Acquired_Time"])).timestamp()
    except (KeyError, ValueError):
        return np.nan


class Page:
    """What is where in a page. All pages of a file are alike."""

    def __init__(self, about: dict, count: int, name: str):
        """count: numbers in the page."""
        self.format = str(about.get("Format", "Linear"))
        if self.format not in ORDERS:
            raise ValueError(f"{name}: its photons are stored as {self.format}, which pyRIS does not know.")
        try:
            self.height, self.width = int(about["Acq.linesPerFrame"]), int(about["Acq.pixelsPerLine"])
            n, steps = int(about["Acq.nChannels"]), int(_first(about["Spc.spcData.n_dataPoint"]))
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"{name} does not say the size of its images, so it is no file of FLIMage.") from error
        self.depths = max(1, int(about.get("Acq.FastZ_nSlices", 1))) if about.get("Acq.fastZScan") is True else 1

        def yes(key, k):
            return _first(about.get(key, True), k) is not False
        said = [(k, steps if yes("Acq.acqFLIM", k) and yes("Acq.acqFLIMA", k) else 1) for k in range(n) if yes("SaveChannels", k) and yes("Acq.acquisition", k)]
        for channels in (said, [(k, steps) for k in range(n) if yes("SaveChannels", k)], [(k, steps) for k in range(n)]):
            if channels and count == self.height * self.width * self.depths * sum(h for _, h in channels):
                break
        else:
            raise ValueError(f"{name}: a page has {count:,} numbers, which does not fit its settings ({n} channels, {self.height} x {self.width} pixels, {steps} steps).")
        self.numbers, self.steps = [k for k, _ in channels], [h for _, h in channels]
        self.order = ORDERS[self.format]
        if self.depths > 1 and "Z" not in self.order:
            self.order = "Z" + self.order
        if len(set(self.steps)) > 1 and not self.order.endswith("CYXH"):
            raise ValueError(f"{name}: not all of its channels have lifetimes, and pyRIS does not know where they are in {self.format}.")

    def histogram(self, numbers: np.ndarray, channel: int, depth: int) -> np.ndarray:
        """[line, pixel, step]"""
        flat = numbers.ravel()
        if self.order.endswith("CYXH"):  # the channels need not have equally many steps
            size, one = self.height * self.width, sum(self.steps) * self.height * self.width
            start = depth * one + size * sum(self.steps[:channel])
            return flat[start:start + size * self.steps[channel]].reshape(self.height, self.width, -1)
        sizes = {"Z": self.depths, "C": len(self.steps), "Y": self.height, "X": self.width, "H": self.steps[0]}
        a = flat.reshape([sizes[d] for d in self.order])
        a = a[tuple({"Z": depth, "C": channel}.get(d, slice(None)) for d in self.order)]
        return np.moveaxis(a, 0, -1) if self.order.index("H") < self.order.index("Y") else a


class Flimage(LifetimeFile):
    def __init__(self, path, paths=()):
        """paths: of numbered files with one image each, this one among them."""
        super().__init__(path)
        self._paths, self._tif, self._page = list(paths), None if paths else tifffile.TiffFile(path), (None, None)
        with tifffile.TiffFile(path) as tif:
            first = tif.pages.first
            self.about = about = settings_of(first.description)
            self.inside = page = Page(about, int(np.prod(first.shape)), self.path.name)
            pages = len(tif.pages)
            some = [_seconds(settings_of(p.description)) for p in tif.pages[:NUMBERED]] if pages > 1 else []
        for p in self._paths[:NUMBERED]:
            with tifffile.TiffFile(p) as tif:
                some.append(_seconds(settings_of(tif.pages.first.description)))
        times, slices = pages, int(about.get("Acq.nSlices", 1)) if about.get("Acq.ZStack") is True else 1
        depths, first_all_times, step_um, notes = page.depths, False, 0.0, []
        if self._paths:
            times, notes = len(self._paths), [f"{len(self._paths):,} files with one image each"]
        elif page.depths > 1:
            step_um = float(about.get("Acq.FastZ_umPerSlice") or 0)
        elif slices > 1 and pages % slices == 0:
            depths, times, first_all_times, step_um = slices, pages // slices, pages > slices, float(about.get("Acq.sliceStep") or 0)
        if page.format != "Linear" or page.depths > 1:
            notes.append(f"stored as {page.format}{' with several depths' if page.depths > 1 else ''}, {UNSURE}")
        self._first_all_times = first_all_times
        self.parts = [Part(page.height, page.width, np.dtype(np.uint32), names_of([f"channel {k + 1}" for k in page.numbers], len(page.numbers)), "", times, depths,
                           self._um(about, page), step_um, rate(some) if times > 1 and depths == page.depths else 0.0, first_all_times=first_all_times, notes=notes)]
        self.unit = str(about.get("Spc.spcData.HW_Model") or about.get("Spc.spcData.BoardType") or "")
        self.ready()

    @staticmethod
    def _um(about: dict, page: Page) -> tuple:
        try:
            zoom = float(about["Acq.zoom"])
            part = about.get("Acq.scanVoltageMultiplier", [1, 1])
            return tuple(float(about["Acq.field_of_view"][k]) * float(part[k]) / zoom / n for k, n in enumerate((page.width, page.height)))
        except (KeyError, IndexError, TypeError, ValueError, ZeroDivisionError):
            return 0.0, 0.0

    def clock_of(self, part):
        about = self.about
        try:
            step = float(_first(about["Spc.spcData.resolution"]))
        except (KeyError, TypeError, ValueError):
            step = 0.0
        if not step > 0:
            raise ValueError(f"{self.path.name} does not say how long its steps of time are.")
        rates = about.get("Spc.datainfo.syncRate", 0)
        hz = max((float(r) for r in (rates if isinstance(rates, list) else [rates]) if isinstance(r, (int, float))), default=0.0)
        if not hz > 1e6:
            hz = 1e6 * float(about.get("Acq.ExpectedLaserPulseRate_MHz") or 0)
        return step, 1e9 / hz if hz > 0 else 0.0, 1

    def histogram(self, part, channel, time, depth):
        if self._paths:
            k = time
        elif self.inside.depths > 1 or part.depths == 1:
            k = time
        else:
            k = depth * part.times + time
        if self._page[0] != k:  # it has all channels
            self._page = (None, None)
            self._page = (k, self._read(k))
        return self.inside.histogram(self._page[1], channel, depth if self.inside.depths > 1 else 0)

    def _read(self, k: int) -> np.ndarray:
        if not self._paths:
            return self._tif.pages[k].asarray()
        with tifffile.TiffFile(self._paths[k]) as tif:
            page = tif.pages.first
            inside = Page(settings_of(page.description), int(np.prod(page.shape)), self._paths[k].name)
            if (inside.height, inside.width, inside.steps, inside.order) != (self.inside.height, self.inside.width, self.inside.steps, self.inside.order):
                raise ValueError(f"{self._paths[k].name} has another size than {self.path.name}")
            return page.asarray()

    def close(self):
        if self._tif is not None:
            self._tif.close()


def one_image(path) -> bool:
    try:
        with tifffile.TiffFile(path) as tif:
            return len(tif.pages) == 1
    except Exception:  # whatever is wrong with it: opening it says so
        return False


def open_file(path) -> LifetimeFile:
    if len(paths := numbered(path)) >= NUMBERED and one_image(path):
        return Flimage(path, paths)
    return Flimage(Path(path))
