"""Playback of finished recordings (the page Data viewer) and mean activity traces of drawn regions.

Files are opened read-only and never changed. A Player reads in two background threads, so nothing
slow runs in the GUI thread:
  frames  the newest requested frame of every channel (requests that come too fast are skipped)
  traces  the mean of the pixels in each region, for every frame: first about 500 frames spread
          over the recording, then all the others; all regions are read in one pass.
          With step > 1 only every step-th frame is read (kept as recorded, not averaged), and those of set_also()
  median  with show_dff(True): the median image of every channel, once per recording, from MEDIAN_FRAMES
          frames spread over it; the frames are then given as ΔF/F (float32): divided by it, baseline 1
The rest of the traces and the median images are computed on all cores, by processes with a low priority (helpers.py), but only while
nothing is recorded on this computer.
All stop while busy() is True. During a recording the engine lets them read only its finished files and
only while cameras and disk keep up; gentle() is then True and reading is held to GENTLE_BYTES_S.

Regions are in frame pixels (column x, row y of the frame as stored), the same for every channel.
The 14 pixels of the pco time stamp (start of the first line) are left out of the means. Frames
marked 'blank' in the _frames.csv (a trigger without a frame) have no value (NaN) in the traces.
With set_moved() the regions follow the images of a z series that are shown in line with each other. A region can also follow the movement of the animal by
itself (Region.moved): then the images are shown as recorded, and its pixels are taken from where the animal has moved them to.

A recording can be without movies: ephys, auxiliary recorder, photometry, behaviour camera or stimulation alone (recorded.py finds what there is).
It is then played on a clock of its own, RATE_HZ, from the first to the last thing in it. The images of the behaviour camera: behaviour/film.py.

Files that were not made by pyRIS (other microscopes, TIFF, NWB) are read by formats/. One of them is a whole recording, with all its channels.

Beside the movies there is an _acq.json if that was chosen. _frames.csv and _rois.json are in records_folder (files.py); without a setup,
where listing.py finds them in the chosen folder.
"""

from __future__ import annotations

import csv
import json
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, BrokenExecutor, CancelledError, wait
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
import numpy.ma  # noqa: F401  otherwise the first np.median loads it: in the thread of the window, after Record has been pressed

from . import coregister, foreign, formats, helpers, splitter
from .endings import format_of
from .files import record_folder
from .journal import commands
from .recorded import base_of
from .runningmean import RunningMean
from .widfile import HEADER, MAX_COUNTS, WidReader, read_wii

STAMP_PIXELS = 14
FIBER_CHANNEL = "fibers"  # a fiber recording has one movie, without a channel in its name, and two files that are no movies
FIBER_H5 = ("_config.h5", "_aux.h5")
FIRST_PASS = 500
RATE_HZ = 100.0  # positions per second in a recording without movies
GENTLE_BYTES_S = 80e6
MANY_FRAMES = 1000  # from here on the traces are read by several processes: for fewer it is not worth to start them
STRIP_BYTES = 32e6  # of the movie, for the median images
WHOLE_BYTES = 1e9  # the same for files of which only whole images can be read: each strip reads all of them once more
MEDIAN_FRAMES = 101  # enough for the median of a pixel, and read in seconds from a long recording
FULL_FIELD_V = {4.5: 3.5, 3.5: 2.0}  # of Iris: amplitude of the resonant scanner, and that of the y galvo with which the field has the usual shape. The second
#                                    pair is for z series: they are zoomed in both directions. In their images a pixel is 1.9 to 2 times as high as wide


# ------------------------------------------------------------------ files
def _split_name(stem: str) -> tuple[str, str]:
    """('S1-T286672', 'ch525') from 'S1-T286672_ch525'."""
    base, _, suffix = stem.rpartition("_")
    return (base, suffix) if base else (stem, "")


def _signals_in(name: str, beside, ext: str) -> tuple[str, str] | None:
    """The recording, and what there is of it, of a file that makes a recording without movies one. beside: the names of all files in its folder.
    ext: endings.format_of it."""
    stem = os.path.splitext(name)[0]
    if ext == ".oebin":
        return _split_name(stem)
    if ext == ".lvd":
        return stem, "Aux"
    if name.endswith("_photometry.csv"):
        return stem.removesuffix("_photometry"), "Photometry"
    base = stem.removesuffix("_few")
    if ext in (".eye", ".eyeR") or f"{base}_{ext[1:]}.json" in beside:  # a behaviour camera with another word, uncompressed
        return base, "Camera"
    base = stem.removesuffix("_repaired").removesuffix("_times")
    if ext == ".avi" or name.endswith("_times.csv") and f"{base}.json" in beside:  # there is no image at all if only the values were saved
        return _split_name(base)[0], "Camera"
    return None


def _movie_at(path) -> Path | None:
    """The movie, or its lossless .h5 copy when the raw file is gone."""
    path = Path(path)
    for p in (path, path.with_suffix(".h5")):
        if p.exists():
            return p
    return None


def find_recordings(folders, limit: int = 100, base: str = "", signals: bool = False) -> list[dict]:
    """Recordings in one or several folders, newest first; also those made by the older LabVIEW
    program (only .wid and .wii files). Channels in different folders are put together: by the file
    list in _acq.json (also when the folder settings have changed since), otherwise by name.
    Each: base, folder, modified (s), channels {suffix: movie path}, meta (path of _acq.json or None).
    Two-photon (.bin) and fiber recordings (.tif) are listed in the same way. base: only this one.
    signals: also those without movies, and signals {EEG, LFP, patch, Aux (auxiliary recorder), Photometry, Camera (behaviour camera): file} for each."""
    if isinstance(folders, (str, Path)):
        folders = [folders]
    found: dict[str, dict] = {}
    for folder in dict.fromkeys(Path(f) for f in folders):
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        names = {e.name for e in entries}
        for e in entries:
            if e.name in formats.NAMES or e.name.endswith(".bin") and f"{e.name[:-4]}.meta" in names:  # Open Ephys and SpikeGLX (formats/)
                continue
            stem, ext = os.path.splitext(e.name)[0], format_of(folder / e.name, names)
            beside = signals and _signals_in(e.name, names, ext)
            own = ext == ".nwb" and formats.is_recorded(folder / e.name)
            if own and formats.RECORDED.fullmatch(e.name)[3]:  # more images of the file without this number
                continue
            if ext not in (".wid", ".h5", ".bin", ".tif") and not own and not e.name.endswith("_acq.json") and not beside or e.name.endswith(FIBER_H5):
                continue
            if ext == ".h5" and formats.is_combined(folder / e.name):  # no movie
                continue
            try:
                modified = e.stat().st_mtime
            except OSError:  # deleted since: the raw file of one that was compressed
                continue
            name, suffix = beside or ((stem, FIBER_CHANNEL) if ext == ".tif" else _split_name(stem))
            if base and name != base:
                continue
            r = found.setdefault(name, {"base": name, "folder": str(folder), "modified": 0.0, "channels": {},
                                        "meta": None, **({"signals": {}} if signals else {})})
            r["modified"] = max(r["modified"], modified)
            if beside:
                r["signals"].setdefault(suffix, str(folder / e.name))
            elif ext == ".json":
                if r["meta"] is None:
                    r["meta"], r["folder"] = str(folder / e.name), str(folder)
            elif suffix not in r["channels"] or (ext != ".h5" and Path(r["channels"][suffix]).parent == folder):
                r["channels"][suffix] = str(folder / e.name)  # the .h5 copy only when the raw file is gone
    out = []
    for r in sorted(found.values(), key=lambda r: r["modified"], reverse=True):
        if len(out) >= limit:
            break
        if r["meta"]:
            try:
                files = json_dict(Path(r["meta"])).get("files") or {}
            except (OSError, ValueError):
                files = {}
            for suffix, path in files.items():
                movie = _movie_at(path)
                if movie is not None:
                    r["channels"][suffix] = str(movie)
        if r["channels"] or r.get("signals") or signals:
            r["channels"] = dict(sorted(r["channels"].items()))
            out.append(r)
    return out


class Movie:
    """One channel of a recording (.wid, or the lossless .h5 copy), read-only."""

    stamp, dtype = STAMP_PIXELS, np.uint16
    skip = 0  # first lines of every frame that are not part of the image (two-photon: flyback)
    aspect = 1.0  # width / height of a pixel on the screen
    both_ways = False  # every second line was scanned in the other direction, so they can lie beside each other (twophoton/lines.py)
    layout = None  # how the frames are divided into depths (zlayout.Layout), if it is known without the .ini of a two-photon recording
    first_s = 0.0  # time of its first frame, by the clock of the signals in the same file (NWB)
    other = False  # it is a file of formats/
    format = ".wid"  # the usual ending of such images, see endings.py: .bin also for those of the scanner in a .nwb
    distortion = None  # two-photon miniscope: how to put its images straight (twophoton/distortion.py)

    placed = None  # another camera than that of the first channel: where a pixel of that one is on this image (coregister.py). None: at the same place

    part, view, layer, layers, _split = None, None, 0, 1, None  # of an image splitter: which image, and its (y, x, height, width) in the frame; plane of a volume

    @property
    def source(self) -> str:
        """What open_movie() needs, as text."""
        return str(self.path) if self.part is None else f"{self.path}|{self.part}"

    @property
    def whole_frames(self) -> bool:
        """Some lines cannot be read without the rest of the frame."""
        return self.path.suffix == ".h5"

    def full_field(self) -> list[int] | None:
        """Two-photon: width and height of the whole field."""
        return None

    def __init__(self, path, records=None, layer: int = 0, part: int | None = None):
        """records: the folder with its _frames.csv. None: there is no records_folder, it is looked for beside the movie. layer: plane of a volume. part: 0 or 1, one image of an image splitter."""
        self.path, self.records = Path(path), records
        self.suffix = _split_name(self.path.stem)[1] or self.path.stem
        self.problems: list[str] = []
        if self.path.suffix == ".h5":
            import hdf5plugin  # noqa: F401  registers the zstd filter
            with foreign.open_h5(self.path) as f:
                frames = f.get("frames")
                if len(getattr(frames, "shape", ())) != 3:
                    raise ValueError(f"{self.path.name} holds no images of a recording.")
                self.n, self.height, self.width = frames.shape
                self.info = {k: str(v) for k, v in f.attrs.items()}
            self._wid = None
        else:
            self._wid = WidReader(self.path)
            self.height, self.width = self._wid.shape
            self.n = len(self._wid)
            left = os.path.getsize(self.path) % self._wid.record
            if left:
                self.problems.append(f"{self.path.name} ends inside a frame ({left} extra bytes)")
            if self.n:  # every frame must have the size of the first
                with open(self.path, "rb") as f:
                    f.seek((self.n - 1) * self._wid.record)
                    if f.read(4) != HEADER.pack(self.width, self.height):
                        raise ValueError(f"{self.path.name} is damaged: its last frame does not start where it should.")
            wii = self.path.with_suffix(".wii")
            self.info = read_wii(wii) if wii.exists() else {}
        if self.n < 1:
            raise ValueError(f"{self.path.name} has no frames.")
        try:
            self.fps = float(self.info.get("FrameRate", 0)) or None
        except ValueError:
            self.fps = None
        if self.fps is None:
            self.problems.append(f"{self.path.name}: no frame rate in the .wii file")
        self._choose(layer, part)
        self.blank = self._blank_frames()

    def _choose(self, layer: int, part: int | None) -> None:
        """One plane of a volume and one image of an image splitter, as the .wii describes them."""
        planes = str(self.info.get("Focus_planes", ""))
        self._all = self.n
        self.layers = max(1, int(planes)) if planes.isdigit() else 1
        self.layer = min(int(layer), self.layers - 1)
        if self.layers > 1:
            self.n = len(range(self.layer, self._all, self.layers))
            if not self.n:
                raise ValueError(f"{self.path.name} ended before plane {self.layer + 1}.")
            self.fps = self.fps and self.fps / self.layers
        self._split = None
        try:
            self._split = splitter.of_info(self.info)
        except (KeyError, ValueError) as error:
            self.problems.append(f"{self.path.name}: the two images of the image splitter are not found ({error})")
        if part is not None and self._split is not None:
            self.part = int(part)
            self.view = self._split[0][self.part]
            y, x, self.height, self.width = self.view
            self.suffix = f"{self.suffix} {self._split[1][self.part]}"
            self.stamp = self.stamp if (y, x) == (0, 0) else 0

    @property
    def parts(self) -> int:
        return 0 if self._split is None else 2

    def _frames_csv(self) -> Path | None:
        p = Path(self.records or self.path.parent) / f"{self.path.stem}_frames.csv"
        return p if p.exists() else None

    @property
    def top_count(self) -> int:
        """The largest count that the camera could report: the .wii says it if it read with fewer than 16 bits."""
        bits = str(self.info.get("Bits_per_pixel", ""))
        return 2 ** int(bits) - 1 if bits.isdigit() else MAX_COUNTS

    def _blank_frames(self) -> np.ndarray:
        return self._read_blank(self._all)[self.layer::self.layers]

    def _read_blank(self, n: int) -> np.ndarray:
        blank = np.zeros(n, dtype=bool)
        p = self._frames_csv()
        if p is not None:
            with open(p, encoding="utf-8", newline="") as f:
                rows = [row.get("status") == "blank" for row in csv.DictReader(f)]
            if p.parent == self.path.parent or len(rows) == n:  # otherwise of another recording with the same test number
                blank[:len(rows)] = rows[:n]
        return blank

    def sensor_region(self) -> list[int] | None:
        """[x0, y0, width, height] on the sensor, or None when the files do not say (older recordings)."""
        try:
            roi = [int(self.info[k]) for k in ("ROI_x0", "ROI_y0", "ROI_sensor_width", "ROI_sensor_height")]
        except (KeyError, ValueError):
            return None
        if self.view:
            b = int(self.info.get("Binning", 1))
            roi = [roi[0] + self.view[1] * b, roi[1] + self.view[0] * b, self.width * b, self.height * b]
        return roi if min(roi) >= 0 and roi[2] > 0 and roi[3] > 0 else None

    def frame(self, i: int, whole: bool = False) -> np.ndarray:
        """whole: with its first skip lines, which are not part of the image."""
        i = self.layer + int(i) * self.layers
        if self._wid is not None:
            image = self._wid.frame(i)
        else:
            import h5py
            with h5py.File(self.path, "r") as f:
                image = f["frames"][i]
        if self.view:
            y, x, h, w = self.view
            image = image[y:y + h, x:x + w]
        return image

    def rows(self, indices, y0: int, y1: int):
        """Lines y0..y1 of the given frames, one array at a time."""
        indices = (self.layer + int(i) * self.layers for i in indices)
        if not self.view:
            yield from self._rows(indices, y0, y1)
            return
        y, x, _, w = self.view
        for rows in self._rows(indices, y0 + y, y1 + y):
            yield rows[:, x:x + w]

    def _rows(self, indices, y0: int, y1: int):
        """Whole lines, of frames as they are counted in the file."""
        if self._wid is None:
            import h5py
            with h5py.File(self.path, "r") as f:
                ds = f["frames"]
                for i in indices:
                    yield ds[int(i), y0:y1]
            return
        rec, w = self._wid.record, self._wid.shape[1]
        size = 2 * w * (y1 - y0)
        with open(self.path, "rb", buffering=0) as f:
            for i in indices:
                f.seek(int(i) * rec + 4 + 2 * w * y0)
                buf = f.read(size)
                if len(buf) < size:
                    raise ValueError(f"{self.path.name} ends inside frame {i}.")
                yield np.frombuffer(buf, dtype="<u2").reshape(y1 - y0, w)


def _number(text) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _cut_off(path, images) -> list[str]:
    return [f"{path.name} was cut off while it was recorded: it has {len(images)} images"] if images.cut_off else []


class NwbMovie(Movie):
    """One channel that was recorded straight into NWB (nwbmovie.py)."""

    whole_frames = False

    def __init__(self, path, records=None, images=None, layer: int = 0, part: int | None = None):
        """images: nwbmovie.Images of this file. layer, part: see Movie."""
        self.path, self.records, self._images = Path(path), records, images
        self.suffix = _split_name(self.path.stem)[1]
        self.problems = _cut_off(self.path, images)
        self.n, (self.height, self.width), self.info = len(self._images), self._images.shape, self._images.info
        if self.n < 1:
            raise ValueError(f"{self.path.name} has no frames.")
        self.fps = float(self.info["Images_per_second"])
        self._choose(layer, part)
        self.blank = self._blank_frames()

    def _read_blank(self, n: int) -> np.ndarray:
        return self._images.blank

    def frame(self, i: int, whole: bool = False) -> np.ndarray:
        return next(self.rows([i], 0, self.height))

    def _rows(self, indices, y0: int, y1: int):
        yield from self._images.rows(indices, y0, y1)


class _LayerOf:
    """The images of one piezo layer of nwbmovie.Images, as binfile.BinReader."""

    left_over = 0

    def __init__(self, images, layers: int, layer: int):
        self.images, self.layers, self.layer, self.shape, self.total = images, layers, layer, images.shape, len(images)
        self.n = self.total // layers

    def rows(self, indices, y0: int, y1: int):
        return self.images.rows((int(i) * self.layers + self.layer for i in indices), y0, y1)

    def frame(self, i: int) -> np.ndarray:
        return next(self.rows([i], 0, self.shape[0]))


class BinMovie(Movie):
    """One channel of a two-photon recording (.bin, or .nwb of nwbmovie.py), one piezo layer of it."""

    stamp, dtype, format, whole_frames = 0, np.int16, ".bin", False

    def __init__(self, path, layer: int = 0, records=None, images=None):
        """images: nwbmovie.Images of a .nwb."""
        from .twophoton.binfile import BinReader, read_ini
        from .twophoton.scan import layer_names
        self.path, self.records = Path(path), records
        self.suffix = _split_name(self.path.stem)[1] or self.path.stem
        self.problems, self._images = _cut_off(self.path, images) if images else [], images
        ini = self.path.with_suffix(".ini")
        self.info = images.info if images else read_ini(ini) if ini.exists() else {}
        try:
            self.layers = max(1, int(float(self.info.get("piezo.nbrlayers", 1))))
        except ValueError:
            self.layers = 1
        self.lasers = 2 if self.info.get("pyris.scan.lasers") == "2" and self.layers % 2 == 0 else 1  # that took turns, frame by frame
        self.layer_names = layer_names(self.layers, self.lasers, [_number(self.info.get(f"pyris.scan.{k}")) for k in ("wavelength_nm", "second_wavelength_nm")])
        self.layer = min(int(layer), self.layers - 1)
        self._bin = _LayerOf(images, self.layers, self.layer) if images else BinReader(self.path, self.layers, self.layer)
        # first lines, not part of the image. Older files do not say it
        self.skip = (self._region("flyback_lines") or [0])[0]
        self.height, self.width = self._bin.shape
        if not 0 <= self.skip < self.height:
            self.skip = 0
        self.height -= self.skip
        self.n = self._bin.n
        if self._bin.left_over:
            self.problems.append(f"{self.path.name} ends inside a frame ({self._bin.left_over} extra bytes)")
        if self.n < 1:
            raise ValueError(f"{self.path.name} has no frames.")
        try:
            self.fps = float(self.info.get("pyris.framerate_per_layer_hz", 0)) or None
        except ValueError:
            self.fps = None
        if self.fps is None:
            self.problems.append(f"{self.path.name}: no frame rate in {'it' if images else 'the .ini file'}")
        self.blank = self._blank_frames()
        averaged = (_number(self.info.get("pyris.scan.line_average")) or 1) > 1  # each line is then the mean of both directions
        self.both_ways = not averaged and (self.height + self.skip) % 2 == 0  # with an odd number the directions change places in every frame
        if self.info.get("pyris.scan.distortion_order") and self.full_field():
            from .twophoton.distortion import Distortion
            try:
                self.distortion = Distortion.from_block({k.removeprefix("pyris.scan."): v for k, v in self.info.items()}, self.full_field(), self.skip)
            except (KeyError, ValueError) as error:
                self.problems.append(f"{self.path.name}: the distortion cannot be corrected ({error})")

    def straight(self, z_um: float | None = None):
        """The Correction of the images of this layer. z_um: depth in a z series (fine + coarse), None: where it was during a time series."""
        try:
            fine, coarse = (float(self.info.get(f"pyris.stage_z_{k}_um", 0) or 0) for k in ("fine", "coarse"))
            focus = fine if z_um is None else float(z_um) - coarse
            planes = [float(v) for v in str(self.info.get("pyris.scan.lens_planes_um", "")).split()]
        except ValueError:
            focus, planes = 0.0, []
        return self.distortion.at(focus + (planes[self.layer] if self.layer < len(planes) else 0.0))

    def _blank_frames(self) -> np.ndarray:
        return (self._images.blank if self._images else self._read_blank(self._bin.total))[self.layer::self.layers][:self.n]

    def _region(self, *names) -> list[int] | None:
        try:
            return [int(float(self.info[f"pyris.{k}"])) for k in names]
        except (KeyError, ValueError):
            return None

    def sensor_region(self) -> list[int] | None:
        r = self._region("roi_x0", "roi_y0", "roi_width", "roi_height")
        return r and [r[0], r[1] + self.skip, r[2], r[3] - self.skip]

    def full_field(self) -> list[int] | None:
        return self._region("full_width", "full_height")

    @property
    def aspect(self) -> float:
        """As ScanPlan.aspect: the scanned field, with the flyback, is a square. A file that does not say its field (Iris) counts as the
        whole of it; if the y galvo moved less than usual beside the resonant scanner, the lines are closer together."""
        if field_ := self.full_field():
            return field_[1] / field_[0]
        try:
            along, across = (float(self.info.get(f"CRS.{k}", 0)) for k in ("amplitude", "FrameGalvoAmp"))
        except ValueError:
            along = across = 0.0
        return (self.height + self.skip) / self.width * (FULL_FIELD_V.get(along, across) / across if across > 0 else 1.0)

    def frame(self, i: int, whole: bool = False) -> np.ndarray:
        return self._bin.frame(i)[0 if whole else self.skip:]

    def rows(self, indices, y0: int, y1: int):
        yield from self._bin.rows(indices, y0 + self.skip, y1 + self.skip)


class TifMovie(Movie):
    """The movie of a fiber recording (engine/fiber/fiberfile.py)."""

    stamp = 0

    def __init__(self, path, records=None):
        import tifffile

        from .fiber.fiberfile import read_h5
        self.path, self.records, self.suffix = Path(path), records, FIBER_CHANNEL
        self.problems, self.info = [], {}
        with tifffile.TiffFile(self.path) as tif:
            self.n = len(tif.pages)
            if not self.n:
                raise ValueError(f"{self.path.name} has no frames.")
            first, last = tif.pages[0], tif.pages[self.n - 1]
            if first.dtype != np.uint16 or first.ndim != 2 or not first.is_contiguous or last.shape != first.shape:
                raise ValueError(f"{self.path.name} is not a movie of pyRIS or FiberQuest.")
            self.height, self.width = first.shape
            self._offsets = [tif.pages[i].dataoffsets[0] for i in range(self.n)]
            self._order = tif.byteorder
        try:
            config = read_h5(self.path.with_name(f"{self.path.stem}_config.h5"))
        except (OSError, KeyError, ValueError) as error:
            config = {}
            self.problems.append(f"{self.path.stem}_config.h5 cannot be read: {error}")
        cam = config.get("camera") or {}
        for key, value in {"FrameRate": config.get("fps"), "ROI_x0": cam.get("roi_x"), "ROI_y0": cam.get("roi_y"),
                           "ROI_sensor_width": cam.get("roi_width"), "ROI_sensor_height": cam.get("roi_height")}.items():
            if value is not None:
                self.info[key] = str(value)
        self.fps = float(config.get("fps") or 0) or None
        if config and not config.get("finished"):
            self.problems.append("the recording did not end in the normal way")
        if config.get("stimulation_problem"):
            self.problems.append(str(config["stimulation_problem"]))
        self._choose(0, None)
        self.blank = self._blank_frames()

    def _frames_csv(self) -> Path | None:
        p = Path(self.records or self.path.parent) / f"{self.path.stem}_{self.suffix}_frames.csv"
        return p if p.exists() else None

    def frame(self, i: int, whole: bool = False) -> np.ndarray:
        return next(self.rows([i], 0, self.height))

    def rows(self, indices, y0: int, y1: int):
        size = 2 * self.width * (y1 - y0)
        with open(self.path, "rb", buffering=0) as f:
            for i in indices:
                f.seek(self._offsets[int(i)] + 2 * self.width * y0)
                buf = f.read(size)
                if len(buf) < size:
                    raise ValueError(f"{self.path.name} ends inside frame {i}.")
                yield np.frombuffer(buf, dtype=f"{self._order}u2").reshape(y1 - y0, self.width)


def open_movie(path, layer: int = 0, records=None) -> Movie:
    """path: or a Movie.source."""
    if formats.kind_of(formats.split(path)[0]):
        return formats.movie_of(path, layer)
    path, part = formats.split(path) if "|" in str(path) else (Path(path), None)
    ext = format_of(path)
    if ext == ".nwb":
        from .nwbmovie import Images
        images = Images(path)
        return BinMovie(path, layer, records, images) if images.two_photon else NwbMovie(path, records, images, layer, part)
    return BinMovie(path, layer, records) if ext == ".bin" else TifMovie(path, records) if ext == ".tif" else Movie(path, records, layer, part)


def open_movies(path, layer: int = 0, records=None) -> list[Movie]:
    """All channels that are in one file."""
    if formats.kind_of(path):
        return formats.movies_of(path, layer)
    movie = open_movie(path, layer, records)
    return [open_movie(f"{path}|{k}", layer, records) for k in range(movie.parts)] or [movie]


def photons_in(nwb) -> Path | None:
    """The photons in the NWB file of a recording, if lifetimes can be seen from it alone: its images do not say which layer is on screen."""
    from .nwbtypes.photons import first_in
    from .twophoton.flim.ptu import details_of
    path = first_in(nwb)
    return path if path is not None and int(details_of(path)["scan"].get("layers", 1)) == 1 else None


def json_dict(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("it has no settings in it")
    return data


class Recording:
    """All channels of one recording with what is known about it. A recording without movies has n positions, RATE_HZ of them per second; time() and
    index() say when each is, in s from the start trigger."""

    def __init__(self, entry: dict, records=None, look=None):
        """records: the records_folder. look: gives recorded.Found for a recording without movies."""
        self.base = entry["base"]
        self.folder = Path(entry["folder"])
        self.layer = int(entry.get("layer", 0))
        meta = Path(entry.get("meta") or self.folder / f"{self.base}_acq.json")
        self.records = Path(entry["records"]) if entry.get("records") else record_folder(records, self.base) if records else self.folder  # its frame lists and ROIs
        self.movies = []
        failed = []  # one damaged file does not hide the other channels
        for p in entry["channels"].values():
            try:
                self.movies += open_movies(p, self.layer, self.records)
            except (OSError, ValueError, KeyError, RuntimeError) as error:
                failed.append(error)
        if failed and not self.movies:
            raise failed[0]
        self.layers = max((getattr(m, "layers", 1) for m in self.movies), default=1)
        self.layer_names = next((m.layer_names for m in self.movies if m.other or getattr(m, "lasers", 1) > 1), None) or [f"{k + 1} of {self.layers}" for k in range(self.layers)]
        self.notes = list(dict.fromkeys(note for m in self.movies if m.other for note in m.notes))  # what the user should know, but is no problem
        self.other = next((Path(p) for p in entry["channels"].values() if formats.kind_of(p)), None)  # the file, if it was not made by pyRIS
        self.entry = entry
        self.start_s, self.found = 0.0, None
        if not self.movies and look is None:
            raise ValueError(f"{self.base} has no movie files.")
        self.problems = [p for m in self.movies for p in m.problems] + [str(error) for error in failed]
        self.meta = {}
        if meta.exists():
            try:
                self.meta = json_dict(meta)
            except (OSError, ValueError) as error:
                self.problems.append(f"{meta.name} cannot be read: {error}")
        if self.other and not self.meta:
            self.meta = {"session": {"mouse_id": formats.open_file(self.other).mouse}}
        rois = self.own_rois
        if not self.meta and rois is not None:  # of a two-photon recording: they also say the mouse and where the stage was
            try:
                stage = json_dict(rois).get("stage") or {}
                self.meta = {"session": {"mouse_id": stage.get("mouse", "")}, "at_start": {"stage": stage}}
            except (OSError, ValueError):
                pass
        if not self.movies:
            self._without_movies(look)
            return
        absent = set() if self.other else set(self.meta.get("files") or {}) - set(entry["channels"])
        if absent:
            self.problems.append("no movie file found for " + ", ".join(sorted(absent)))
        self.problems += [str(p) for p in ((self.meta.get("result") or {}).get("problems") or [])]
        ns = [m.n for m in self.movies]
        if len(set(ns)) > 1:
            self.problems.append("the channels have different lengths: "
                                 + ", ".join(f"{m.suffix} {m.n}" for m in self.movies) + " frames")
        if len({m.fps for m in self.movies}) > 1:
            self.problems.append("the channels have different frame rates")
        self.n = max(ns)
        self.fps = self.movies[0].fps or 1.0  # without a rate one frame counts as one second
        self.rate_known = self.movies[0].fps is not None
        self.photons = self._photons()

        self.alignment = self._saved_alignment()
        self.align(self.alignment)

    alignment: dict = {}  # {channel: where a place of the first channel is on it, in pixels of the sensor}: how the cameras were aligned (coregister.py)

    @property
    def alignment_file(self) -> Path:
        return coregister.file_of(self.records, self.base)

    def _saved_alignment(self) -> dict:
        if len(self.movies) < 2:
            return {}
        try:
            return coregister.seen_from(self.movies[0].suffix, *coregister.read(self.alignment_file))
        except (OSError, ValueError) as error:
            self.problems.append(str(error))
            return {}

    def align(self, channels: dict) -> None:
        """Regions are drawn on the first channel. From now on they lie at the same place of the brain on the others."""
        self.alignment, first = dict(channels), self.movies[0]
        for m in self.movies[1:]:
            placed = channels.get(m.suffix)
            m.placed = None if placed is None else coregister.on_images(placed, (first.sensor_region(), first.width), (m.sensor_region(), m.width))

    photons: Path | None = None  # the file from which its lifetimes can be seen

    def _photons(self) -> Path | None:
        if self.other:
            if formats.with_lifetimes(self.other):
                return self.other
            return photons_in(self.other) if self.other.suffix.lower() == ".nwb" else None
        path = self.movies[0].path.with_name(f"{self.base}_photons.ptu")  # of a setup with a photon timing unit (twophoton/flim/)
        return path if path.exists() else None

    def _without_movies(self, look) -> None:
        self.found = look(self)
        first, last = self.found.span()
        if last <= first:
            raise ValueError(" ".join([f"no images, no signals and no stimulation of {self.base} were found.", *self.found.problems]))
        self.start_s, self.fps, self.rate_known = first, RATE_HZ, True
        self.n = max(1, round((last - first) * RATE_HZ))

    def time(self, index: float) -> float:
        return self.start_s + index / self.fps

    def index(self, t: float) -> float:
        return (t - self.start_s) * self.fps

    @property
    def own_rois(self) -> Path | None:
        """The ROIs that were saved with it."""
        return p if (p := self.records / f"{self.base}_rois.json").exists() else None

    @property
    def brain_regions(self) -> Path | None:
        """The regions on the brain that were saved with it (brainmap.py)."""
        return p if (p := self.records / f"{self.base}_brain.json").exists() else None

    @property
    def mouse(self) -> str:
        return (self.meta.get("session") or {}).get("mouse_id") or ""

    @classmethod
    def from_file(cls, path, folders=(), records=None, look=None) -> "Recording":
        """The recording that a chosen file belongs to; its other channels may be in folders. Of any other file than a movie: look has to be given."""
        path = formats.main_of(path)
        if formats.kind_of(path):
            return cls(formats.entry_of(path), records, look)
        if look is not None and (format_of(path) not in (".wid", ".h5", ".bin", ".tif", ".nwb") or path.name.endswith(FIBER_H5)):
            base = base_of(path.stem + format_of(path))
            found = find_recordings([path.parent, *folders], base=base, signals=True)
            return cls({**(found[0] if found else {"base": base, "folder": str(path.parent), "channels": {}}), "beside": str(path.parent)}, records, look)
        if path.name.endswith(FIBER_H5):  # chosen for its movie
            path = path.with_name(path.stem.rpartition("_")[0] + ".tif")
        base = path.stem if path.suffix == ".tif" else _split_name(path.stem)[0]
        for r in find_recordings([path.parent, *folders], base=base):
            if path not in map(Path, r["channels"].values()):  # another recording with this name
                r = find_recordings(path.parent, base=base)[0]
            return cls(r, records)
        raise ValueError(f"{path} is no recording, and no other file with images that pyRIS can read.")


# ------------------------------------------------------------------ regions
@dataclass
class Region:
    name: str
    shape: str  # rect | circle | polygon
    x: float  # centre, frame pixels
    y: float
    radius: float = 0.0
    width: float = 0.0
    height: float = 0.0
    corners: tuple = ()  # polygon: (x, y) of each corner; x, y, width and height are its bounding box
    layer: int = 0  # piezo layer it was drawn on (two-photon)
    aspect: float = 1.0  # circle: half its height / radius in pixels. It is round where a pixel is shown this much wider than high
    # [frame, (lines, pixels)], whole numbers, by which each frame of this recording has to be moved so that the region lies on what it is meant for. None: it
    # stays at its place in the images as they are shown
    moved: np.ndarray | None = field(default=None, repr=False, compare=False)

    @classmethod
    def polygon(cls, name: str, corners, layer: int = 0) -> "Region":
        c = tuple((float(x), float(y)) for x, y in corners)
        if len(c) < 3:
            raise ValueError("a polygon needs at least 3 corners")
        (x0, y0), (x1, y1) = np.min(c, axis=0).tolist(), np.max(c, axis=0).tolist()
        return cls(name, "polygon", (x0 + x1) / 2, (y0 + y1) / 2, width=x1 - x0, height=y1 - y0, corners=c,
                   layer=layer)

    def points(self):
        return []

    def beside(self, frame: int | None) -> tuple[int, int]:
        """(lines, pixels) from its place to where it is in this frame as recorded. None: in an image of all frames, in which the movement is corrected."""
        if self.moved is None or frame is None:
            return 0, 0
        lines, pixels = self.moved[min(max(0, frame), len(self.moved) - 1)]
        return -int(lines), -int(pixels)

    def on(self, placed) -> "Region":
        """On the image of another camera (Movie.placed). None: it is at the same place."""
        if placed is None:
            return self
        if self.shape == "circle" and self.aspect == 1:
            z = complex(coregister.moved(complex(self.x, self.y), placed))
            return replace(self, x=z.real, y=z.imag, radius=self.radius * float(np.hypot(*placed[:2])))
        if self.shape == "polygon":
            corners = np.array([complex(*c) for c in self.corners])
        elif self.shape == "circle":
            way = np.exp(2j * np.pi * np.arange(32) / 32)
            corners = complex(self.x, self.y) + self.radius * (way.real + 1j * self.aspect * way.imag)
        else:
            corners = complex(self.x, self.y) + np.array([-1 - 1j, 1 - 1j, 1 + 1j, -1 + 1j]).real * self.width / 2 + 1j * np.array([-1, -1, 1, 1]) * self.height / 2
        z = coregister.moved(corners, placed)
        return replace(Region.polygon(self.name, zip(z.real, z.imag), self.layer), moved=self.moved)

    @property
    def key(self) -> tuple:
        return (self.shape, round(self.x, 2), round(self.y, 2), round(self.radius, 2), round(self.width, 2),
                round(self.height, 2), tuple((round(x, 2), round(y, 2)) for x, y in self.corners),
                round(self.aspect, 4), 0 if self.moved is None else id(self.moved))

    def mask(self, height: int, width: int, stamp: int = STAMP_PIXELS) -> tuple[int, int, np.ndarray]:
        """(first line, last line + 1, mask of those lines): pixels whose centre is inside. stamp: pixels of the time
        stamp at the start of the first line, which are left out."""
        hx = self.radius if self.shape == "circle" else self.width / 2
        hy = self.radius * self.aspect if self.shape == "circle" else self.height / 2
        y0, y1 = max(0, int(np.floor(self.y - hy))), min(height, int(np.ceil(self.y + hy)))
        if y1 <= y0:
            return 0, 0, np.zeros((0, width), dtype=bool)
        if self.shape == "polygon":
            m = self._inside(y0, y1, width)
            if y0 == 0:
                m[0, :stamp] = False
            return y0, y1, m
        yy = np.arange(y0, y1)[:, None] + 0.5 - self.y
        xx = np.arange(width)[None, :] + 0.5 - self.x
        if self.shape == "circle":
            m = (yy / self.aspect) ** 2 + xx ** 2 <= self.radius ** 2
        else:
            m = (np.abs(yy) <= hy) & (np.abs(xx) <= hx)
        if y0 == 0:
            m[0, :stamp] = False
        return y0, y1, m

    def _inside(self, y0: int, y1: int, width: int) -> np.ndarray:
        """Even-odd rule: along a line, every crossing of an edge switches between outside and inside."""
        switch = np.zeros((y1 - y0, width + 1), dtype=np.int32)
        yc = np.arange(y0, y1) + 0.5
        for (ax, ay), (bx, by) in zip(self.corners, self.corners[1:] + self.corners[:1]):
            rows = np.flatnonzero((yc >= min(ay, by)) & (yc < max(ay, by)))
            if len(rows):
                x = ax + (yc[rows] - ay) * (bx - ax) / (by - ay)
                switch[rows, np.clip(np.ceil(x - 0.5), 0, width).astype(int)] += 1  # first pixel past the edge
        return (np.cumsum(switch, axis=1)[:, :width] % 2).astype(bool)


def divide_by_median(values: np.ndarray) -> np.ndarray:
    """ΔF/F as in the lab's metafiles (act): the trace divided by its own median, so baseline is 1.
    NaN (blank frames) are ignored; without a positive median there is no ΔF/F (all NaN)."""
    ok = np.isfinite(values)
    median = float(np.median(values[ok])) if ok.any() else 0.0
    return values / median if median > 0 else np.full(len(values), np.nan)


def dff_image(frame: np.ndarray, median: np.ndarray, stamp: int = STAMP_PIXELS) -> np.ndarray:
    """Each pixel divided by its own median over the recording, baseline 1, as divide_by_median() does for traces.
    The time stamp and pixels without a positive median are shown as baseline."""
    ok = median > 0
    out = np.ones(frame.shape, dtype=np.float32)
    np.divide(frame, median, out=out, where=ok, dtype=np.float32, casting="unsafe")
    out[0, :stamp] = 1.0
    return out


# ------------------------------------------------------------------ in processes of their own (helpers.py)
def median_of_lines(movie: Movie, use: np.ndarray, y0: int, y1: int) -> np.ndarray | None:
    """Of each pixel of these lines over the given frames."""
    stack = np.empty((len(use), y1 - y0, movie.width), dtype=movie.dtype)
    for j, part in enumerate(movie.rows(use, y0, y1)):
        if helpers.stopped():
            return None
        stack[j] = part
    return np.median(stack, axis=0, overwrite_input=True).astype(np.float32)


def means_of_regions(movie: Movie, frames: np.ndarray, cuts: list, top: int, bottom: int, ways: list) -> np.ndarray | None:
    """[region, frame]; NaN for blank frames. cuts: for each region what mean_in wants, and which of the ways it goes; ways: [one of these frames, (lines,
    pixels)], or None for the regions that stay."""
    out = np.full((len(cuts), len(frames)), np.nan)
    for j, (i, lines) in enumerate(zip(frames, movie.rows(frames, top, bottom))):
        if helpers.stopped():
            return None
        if not movie.blank[i]:
            for k, (*cut, way) in enumerate(cuts):
                out[k, j] = mean_in(lines, top, *cut, None if ways[way] is None else ways[way][j])
    return out


def mean_in(lines: np.ndarray, top: int, y0: int, y1: int, x0: int, x1: int, inside: np.ndarray | None, by=None) -> float:
    """lines: those of a frame from `top` on. inside: which pixels of the part y0..y1, x0..x1 count, None: all. by: (lines, pixels) by which the image
    has to be moved first; what then lies outside of it does not count: NaN if that is all."""
    if by is not None:
        dy, dx = int(by[0]), int(by[1])
        a, b = max(y0, top + dy), min(y1, top + dy + len(lines))
        c, d = max(x0, dx), min(x1, dx + lines.shape[1])
        if a >= b or c >= d:
            return np.nan
        inside = None if inside is None else inside[a - y0:b - y0, c - x0:d - x0]
        y0, y1, x0, x1 = a - dy, b - dy, c - dx, d - dx
    cut = lines[y0 - top:y1 - top, x0:x1]
    if inside is not None:
        cut = cut[inside]
    return cut.mean() if cut.size else np.nan


@dataclass
class Trace:
    values: np.ndarray  # NaN: not computed yet, or a blank frame
    done: np.ndarray
    n_pixels: int
    error: str = ""
    count: int = 0

    def missing(self, step: int = 1) -> int:
        """Frames of every step-th frame that are not computed yet."""
        return int(np.count_nonzero(~self.done[::step]))

    @property
    def complete(self) -> bool:
        return self.count >= len(self.done)

    def share(self, frames: np.ndarray) -> float:
        """Of these frames, how much is computed."""
        done = self.done[frames[frames < len(self.done)]]
        return float(done.mean()) if len(done) else 1.0


# ------------------------------------------------------------------ player
@dataclass
class _Shown:
    index: int = -1
    frames: dict = field(default_factory=dict)  # channel number -> frame


@commands(name="playback", but=("median_progress", "request", "take_frames", "trace", "take_errors", "set_moved", "set_also"))
class Player:
    def __init__(self, busy=None, folders=None, gentle=None, records=None):
        """look: set by who shows it, for recordings without movies: see Recording."""
        self.look = None
        self.busy = busy or (lambda: False)
        self.hold = lambda: False  # set by who shows it: what is opened or on screen must not be read now, another recording can be opened
        own = gentle or (lambda: False)
        self.gentle = lambda: own() or helpers.recording()  # here, or in another window or program
        self._pool: helpers.Pool | None = None
        self._pool_lock = threading.Lock()
        self._alone = False  # its processes do not work: everything is computed here
        self.folders = folders or (lambda: [])  # where the other channels of a chosen file may be
        self.records = records or (lambda: None)  # the records_folder
        self.recording: Recording | None = None
        self.regions: list[Region] = []
        self.step = 1  # traces use every step-th frame
        self.also = np.zeros(0, int)  # and these
        self.errors: list[str] = []  # taken by the GUI with take_errors()
        self._lock = threading.Lock()
        self._generation = 0  # goes up when another recording is opened
        self._want: int | None = None
        self._shown: _Shown | None = None
        self._traces: dict[tuple, Trace] = {}  # (channel number, region key) -> Trace
        self._dff = self._whole = False
        self._medians: dict[int, np.ndarray] = {}  # channel number -> median image with the lines of the flyback, of this recording
        self._median_part = 0.0  # share that is computed
        self._last_index = 0  # frame on screen
        self._average, self._per_depth = 1, None  # see set_average
        self._sums: dict[int, RunningMean] = {}  # channel number: only for the thread that reads the frames
        self._average_part: float | None = None
        self._lines = False  # see show_straight_lines
        self.line_shift = None  # lines.Found of this recording, once it is measured
        self._left = False  # an average was left for a frame far away; the next one is finished, so that something is seen while the slider is drawn
        self._wake_median = threading.Event()
        self._wake_frame = threading.Event()
        self._wake_trace = threading.Event()
        self._new_regions = False
        self._moved: np.ndarray | None = None  # [frame, (lines, pixels)], see set_moved
        self._closing = False
        self._opening = None
        self._threads: list[threading.Thread] = []
        self.beside: list = []  # what else has to end with it: each has shutdown()

    # ---------------- commands (return at once)
    def open(self, source) -> None:
        """source: an entry of find_recordings(), or the path of a .wid or .h5 file. The result
        arrives in .recording (or in take_errors())."""
        if self.busy():
            raise RuntimeError("The data viewer waits until the recording has finished.")
        self.close_recording()
        with self._lock:
            self._opening = source
        self._start()
        self._wake_frame.set()

    def _waits(self) -> bool:
        return self.busy() or self.hold()

    def _helpers(self) -> helpers.Pool:
        with self._pool_lock:
            if self._pool is None:
                self._pool = helpers.Pool()
            return self._pool

    def _may_help(self, frames: int) -> bool:
        return not self._alone and not self.gentle() and frames >= (MANY_FRAMES if self._pool is None else FIRST_PASS // 2)

    def _without_helpers(self) -> None:
        with self._pool_lock:
            pool, self._pool = self._pool, None
        if pool is not None:
            pool.close()

    def _in_parallel(self, f, parts, take, still) -> bool:
        """f(*part) for each part, in other processes; take(part, result) here, in any order. Stops at once when still() is False or
        something is recorded, and gives False then."""
        pool = self._helpers()
        job, waiting, parts = pool.job(), {}, iter(parts)
        try:
            while True:
                while len(waiting) < 2 * pool.size and (part := next(parts, None)) is not None:
                    waiting[job.submit(f, *part)] = part
                if not waiting:
                    return True
                done, _ = wait(waiting, 0.02, FIRST_COMPLETED)
                if self._closing or self._waits() or self.gentle() or not still():
                    return False
                for future in done:
                    take(waiting.pop(future), future.result())
        except BrokenExecutor as error:
            self._alone = True
            self._error(f"The data viewer computes slowly now, without its helper processes: {error}")
            return False
        except (CancelledError, RuntimeError):
            if self._pool is pool:
                raise
            return False  # the recording was closed meanwhile
        finally:
            job.cancel()

    def close_recording(self) -> None:
        self._without_helpers()
        with self._lock:
            self._generation += 1
            self.recording = None
            self._opening = None
            self._want = None
            self._shown = None
            self._traces = {}
            self._moved = None
            self.also = np.zeros(0, int)
            self._medians = {}
            self._median_part = 0.0
            self._last_index = 0
            self._per_depth = None
            self.line_shift = None
        self._sums = {}

    def show_dff(self, on: bool) -> None:
        """Give the frames as ΔF/F. Until the median image is ready they still come as counts."""
        self._dff = bool(on)
        self._wake_median.set()
        self._again()

    def show_flyback(self, on: bool) -> None:
        """Give the frames with their first movie.skip lines."""
        self._whole = bool(on)
        self._again()

    def show_straight_lines(self, on: bool) -> None:
        """Give the frames of a scan in both directions with their lines in line, as twophoton/lines.py measures it once for a recording. Until then they come
        as recorded, and so do the traces always."""
        self._lines = bool(on)
        self._wake_median.set()
        self._again()

    def set_average(self, frames: int, per_depth: tuple | None = None) -> None:
        """Give the mean of so many frames, up to and with the one that is asked for. The traces keep every frame. per_depth: of a z series, frames of a
        depth and number of its first frame (zlayout.Layout); then only frames of the same depth are averaged."""
        if (frames, per_depth) != (self._average, self._per_depth):
            self._average, self._per_depth = max(1, int(frames)), per_depth
            self._again()

    def averaged_from(self, index: int) -> int:
        """The first of the frames that are averaged for this one."""
        first = max(0, index - self._average + 1)
        if self._per_depth is not None:
            frames, start = self._per_depth
            first = max(first, index - (index + start) % frames)
        return first

    def average_progress(self) -> float | None:
        """Share of the frames for the image that is averaged just now."""
        return self._average_part

    def _frame(self, k: int, movie: Movie, index: int, whole: bool, gen: int) -> np.ndarray | None:
        """One image: of a frame, or the mean of some, with decimals. None: something else comes first."""
        first = self.averaged_from(index)
        if first == index:
            self._sums.pop(k, None)
            image = movie.frame(index, whole)
            self._pace(image.nbytes)
            return image
        known = self._sums.get(k)
        if known is None or known.movie is not movie or known.whole != whole:
            known = self._sums[k] = RunningMean(movie, whole)

        def go_on(n_bytes, part):
            self._average_part = part
            self._pace(n_bytes)
            want = self._want
            far = want is not None and not first <= want <= index + self._average
            if far and not self._left:
                self._left = True
                return False
            return not (self._closing or self._waits() or gen != self._generation)
        try:
            image = known.of(first, index, go_on)
        finally:
            self._average_part = None
        if image is None:
            return movie.frame(index, whole) if known.blank else None
        self._left = False
        if movie.stamp:
            image[0, :movie.stamp] = next(movie.rows([index], 0, 1))[0, :movie.stamp]
        return image

    def _again(self) -> None:
        """Load the frame on screen once more, unless another one is already asked for."""
        with self._lock:
            if self.recording is not None and self._want is None:
                self._want = self._last_index
        self._wake_frame.set()

    def median_progress(self) -> float | None:
        """Share of the median images that is computed, None when they are ready or not wanted."""
        with self._lock:
            ready = self.recording is None or len(self._medians) == len(self.recording.movies)
            return None if ready or not self._dff else self._median_part

    @property
    def opening(self) -> bool:
        return self._opening is not None

    def request(self, index: int) -> None:
        with self._lock:
            if self.recording is not None:
                self._want = int(np.clip(index, 0, self.recording.n - 1))
        self._wake_frame.set()

    def take_frames(self):
        """(index, {channel number: frame}) once per loaded frame, else None. uint16: counts, float32: ΔF/F."""
        with self._lock:
            got, self._shown = self._shown, None
        return None if got is None else (got.index, got.frames)

    def set_regions(self, regions: list[Region]) -> None:
        with self._lock:
            self.regions = list(regions)
            self._new_regions = True
            keep = {r.key for r in regions}
            self._traces = {k: t for k, t in self._traces.items() if k[1] in keep}
        self._wake_trace.set()

    def align(self, channels: dict) -> None:
        """Recording.align of the one that is open: the traces of the other channels are read again."""
        with self._lock:
            if self.recording is not None and self.recording.movies:
                self.recording.align(channels)
                self._traces = {k: t for k, t in self._traces.items() if k[0] == 0}
                self._new_regions = True
        self._wake_trace.set()

    def set_step(self, step: int) -> None:
        """Use every step-th frame for the traces. Values already read are kept."""
        with self._lock:
            self.step = max(1, int(step))
            self._new_regions = True
        self._wake_trace.set()

    def set_also(self, frames) -> None:
        """Numbers of frames that the traces need whatever the step is: those around the triggers (responses.py). They are read after the others."""
        frames = np.unique(np.asarray(frames, int))
        with self._lock:
            if np.array_equal(frames, self.also):
                return
            self.also = frames
            self._new_regions = True
        self._wake_trace.set()

    def set_moved(self, moved: np.ndarray | None) -> None:
        """[frame, (lines, pixels)] by which each frame is shown beside its place in the file, or None. A region then stays on what it was drawn on."""
        with self._lock:
            self._moved = None if moved is None else np.round(moved).astype(int)
            self._traces = {}
            self._new_regions = True
        self._wake_trace.set()

    def trace(self, channel: int, region: Region) -> Trace | None:
        with self._lock:
            return self._traces.get((channel, region.key))

    def take_errors(self) -> list[str]:
        with self._lock:
            out, self.errors = self.errors, []
        return out

    def shutdown(self) -> None:
        self._closing = True
        self._without_helpers()
        self._wake_frame.set()
        self._wake_trace.set()
        self._wake_median.set()
        for t in self._threads:
            t.join(timeout=5)
        for other in self.beside:
            other.shutdown()

    # ---------------- threads
    def _start(self):
        if not self._threads:
            for name, fn in (("playback", self._frame_loop), ("traces", self._trace_loop),
                             ("median", self._median_loop)):
                t = threading.Thread(target=fn, name=name, daemon=True)
                t.start()
                self._threads.append(t)

    def _pace(self, n_bytes: float) -> None:
        """During a recording: wait as long as reading this much may take."""
        if self.gentle():
            time.sleep(min(1.0, n_bytes / (GENTLE_BYTES_S / 2)))  # two threads share it

    def _error(self, text: str) -> None:
        with self._lock:
            self.errors.append(text)

    def _frame_loop(self):
        while not self._closing:
            self._wake_frame.wait(0.5)
            self._wake_frame.clear()
            if self._closing or self._waits():
                continue
            with self._lock:
                source, gen = self._opening, self._generation
            if source is not None:
                if isinstance(source, dict) and not source["channels"] and self.gentle():
                    continue  # its signals are read when nothing is recorded any more
                try:
                    rec = Recording(source, self.records(), self.look) if isinstance(source, dict) else \
                        Recording.from_file(source, self.folders(), self.records(), self.look)
                    with self._lock:
                        if gen == self._generation:
                            self.recording, self._opening, self._want = rec, None, 0
                    self._wake_trace.set()
                    self._wake_median.set()
                except Exception as error:
                    with self._lock:
                        if gen == self._generation:
                            self._opening = None
                    self._error(f"Cannot open the recording: {error}")
                    continue
            with self._lock:
                rec, want, gen = self.recording, self._want, self._generation
                self._want = None
                if want is not None:
                    self._last_index = want
                medians, whole = dict(self._medians) if self._dff else {}, self._whole
                beside = self.line_shift.px if self._lines and self.line_shift is not None else 0.0
            if rec is None or want is None or not rec.movies:
                continue
            try:
                frames = {k: self._frame(k, m, want, whole, gen) for k, m in enumerate(rec.movies) if want < m.n}
                if any(f is None for f in frames.values()):
                    continue
                if len(medians) == len(rec.movies):  # all channels change together
                    frames = {k: dff_image(f, medians[k][-len(f):], rec.movies[k].stamp) for k, f in frames.items()}
                else:  # counts are whole numbers, also when they are a mean
                    frames = {k: f if f.dtype.kind != "f" else np.round(f).astype(rec.movies[k].dtype) for k, f in frames.items()}
                if beside:
                    from .twophoton.lines import straight
                    frames = {k: straight(f, beside, 0 if whole else rec.movies[k].skip) for k, f in frames.items()}
            except Exception as error:
                self._error(f"Cannot read frame {want} of {rec.base}: {error}")
                continue
            with self._lock:
                if gen == self._generation:
                    self._shown = _Shown(want, frames)

    def _measure_lines(self, rec: Recording, gen: int) -> None:
        """One shift for all channels, from the one that shows it best: they were scanned at the same time."""
        from .twophoton import lines
        found = lines.Found(0.0, False, 0.0)

        def go_on(n_bytes):
            self._pace(n_bytes)
            return not (self._closing or self._waits() or gen != self._generation or not self._lines)
        try:
            for movie in rec.movies:
                if (one := lines.measure(movie, go_on)) is None:
                    return  # interrupted: it begins again later
                found = max(found, one, key=lambda f: (f.clear, f.sure))
        except Exception as error:
            self._error(f"The lines of {rec.base} could not be compared: {error}")
        with self._lock:
            if gen == self._generation:
                self.line_shift = found
        if found.px:
            self._again()

    def _median_loop(self):
        while not self._closing:
            with self._lock:
                rec, gen = self.recording, self._generation
            if rec is not None and self._lines and self.line_shift is None and rec.movies and rec.movies[0].both_ways and not self._waits():
                self._measure_lines(rec, gen)
                continue
            with self._lock:
                todo = [] if rec is None or not self._dff else [k for k in range(len(rec.movies))
                                                                if k not in self._medians]
            if not todo or self._waits():
                self._wake_median.wait(0.5)
                self._wake_median.clear()
                continue
            k = todo[0]
            try:
                image = self._median_image(rec.movies[k], gen, k / len(rec.movies), 1 / len(rec.movies))
            except Exception as error:
                self._error(f"ΔF/F images of {rec.movies[k].suffix}: {error}")
                self._dff = False  # said once; the images stay in counts
                continue
            if image is None:
                continue  # interrupted: a recording has started, or another file was opened
            with self._lock:
                if gen == self._generation:
                    self._medians[k] = image
            self._again()

    def _median_image(self, movie: Movie, gen: int, done: float, share: float) -> np.ndarray | None:
        use = np.flatnonzero(~movie.blank)
        if not len(use):
            raise ValueError("every frame is blank")
        use = use[np.unique(np.linspace(0, len(use) - 1, min(len(use), MEDIAN_FRAMES)).round().astype(int))]
        # a strip of lines from all frames at a time, so that little memory is needed; as few strips as possible if each needs the whole frames
        skip = movie.skip
        lines = int(np.clip((WHOLE_BYTES if movie.whole_frames else STRIP_BYTES) // (2 * movie.width * len(use)), 1, skip + movie.height))
        out = np.empty((skip + movie.height, movie.width), dtype=np.float32)
        strips = [(y0, min(movie.height, y0 + lines)) for y0 in range(-skip, movie.height, lines)]  # lines before 0: flyback
        if len(strips) > 1 and self._may_help(MANY_FRAMES):
            ready = [0]

            def take(part, image):
                _, _, y0, y1 = part
                out[y0 + skip:y1 + skip] = image
                ready[0] += y1 - y0
                self._median_part = done + share * ready[0] / len(out)
            whole = self._in_parallel(median_of_lines, [(movie, use, *s) for s in strips], take, lambda: gen == self._generation and self._dff)
            return out if whole else None
        for y0, y1 in strips:
            stack = np.empty((len(use), y1 - y0, movie.width), dtype=movie.dtype)
            for j, part in enumerate(movie.rows(use, y0, y1)):
                if self._closing or self._waits() or gen != self._generation or not self._dff:
                    return None
                stack[j] = part
                self._pace(part.nbytes)
            out[y0 + skip:y1 + skip] = np.median(stack, axis=0, overwrite_input=True)
            self._median_part = done + share * y1 / movie.height
        return out

    def _next_traces(self):
        """(movie, frames still to read, [(key, region, trace)]) or None. First the overview of every
        channel, then all other frames of the chosen step; regions waiting for the same frames share one pass."""
        with self._lock:
            rec = self.recording
            if rec is None:
                return None
            step, also = self.step, self.also
            open_traces = []
            for k, m in enumerate(rec.movies):
                todo = []
                for region in self.regions:
                    key = (k, region.key)
                    t = self._traces.get(key)
                    if t is None:
                        t = self._traces[key] = Trace(np.full(m.n, np.nan), np.zeros(m.n, dtype=bool), 0)
                    if not t.error and (t.missing(step) or not t.done[also[also < m.n]].all()):
                        todo.append((key, region, t))
                open_traces.append((m, todo))
        for part in ("overview", "step", "also"):
            for m, todo in open_traces:
                frames = np.arange(0, m.n, step) if part != "also" else also[also < m.n]
                if part == "overview":
                    frames = frames[::max(1, len(frames) // FIRST_PASS)]
                waiting = [x for x in todo if not x[2].done[frames].all()]
                if waiting:
                    need = ~np.logical_and.reduce([t.done[frames] for _, _, t in waiting])
                    return m, frames[need], waiting
        return None

    def _trace_loop(self):
        while not self._closing:
            if self._pool is not None and (self._waits() or self.gentle()):
                self._without_helpers()  # they also need memory
            job = None if self._waits() else self._next_traces()
            if job is None:
                self._wake_trace.wait(0.5)
                self._wake_trace.clear()
                continue
            movie, frames, waiting = job
            try:
                self._compute(movie, frames, waiting)
            except Exception as error:
                for _, region, t in waiting:
                    t.error = str(error)
                self._error(f"Traces of {movie.suffix}: {error}")

    def _changed(self, jobs) -> bool:
        """The regions or the step: the loop then continues with the frames that are still missing."""
        with self._lock:
            if any(self._traces.get(j[0]) is not j[1] for j in jobs) or self._new_regions:
                self._new_regions = False
                return True
        return False

    def _compute_in_parallel(self, movie: Movie, frames: np.ndarray, jobs: list, top: int, bottom: int, ways: list) -> None:
        cuts = [j[2:] for j in jobs]

        def take(part, means):
            block = part[1]
            for (_, t, *_), values in zip(jobs, means):
                new = ~t.done[block]
                t.values[block[new]] = values[new]
                t.done[block] = True
                t.count += int(new.sum())
        parts = ((movie, block, cuts, top, bottom, [None if way is None else way[block] for way in ways])
                 for block in np.array_split(frames, max(1, len(frames) // 50)))
        self._in_parallel(means_of_regions, parts, take, lambda: not self._changed(jobs))

    def _compute(self, movie: Movie, frames: np.ndarray, waiting: list) -> None:
        jobs, ways, shown = [], [], self._moved
        for key, region, t in waiting:
            y0, y1, mask = region.on(movie.placed).mask(movie.height, movie.width, movie.stamp)
            t.n_pixels = int(mask.sum())
            if t.n_pixels == 0:
                t.error = f"{region.name} is outside the image of {movie.suffix}"
                continue
            cols = np.flatnonzero(mask.any(axis=0))
            x0, x1 = int(cols[0]), int(cols[-1]) + 1
            inside = mask[:, x0:x1]
            moved = shown if region.moved is None else region.moved
            way = next((k for k, w in enumerate(ways) if w is moved), len(ways))
            if way == len(ways):
                ways.append(moved)
            jobs.append((key, t, y0, y1, x0, x1, None if inside.all() else inside, way))
        if not jobs:
            return
        edge = max(0 if way is None else int(np.abs(way[:, 0]).max()) for way in ways)
        top, bottom = max(0, min(j[2] for j in jobs) - edge), min(movie.height, max(j[3] for j in jobs) + edge)
        if self._may_help(len(frames)):
            self._compute_in_parallel(movie, frames, jobs, top, bottom, ways)
            return
        for block in np.array_split(frames, max(1, len(frames) // 50)):
            if self._closing or self._waits() or self._changed(jobs):
                return
            for i, lines in zip(block, movie.rows(block, top, bottom)):
                if self.gentle():
                    self._pace(lines.nbytes if not movie.whole_frames else 2 * movie.width * movie.height)
                    if self._waits():
                        return
                for _, t, y0, y1, x0, x1, inside, way in jobs:
                    if t.done[i]:
                        continue
                    if not movie.blank[i]:
                        t.values[i] = mean_in(lines, top, y0, y1, x0, x1, inside, None if ways[way] is None else ways[way][i])
                    t.done[i] = True
                    t.count += 1
