"""All files of one recording, from all computers, in one .h5 file with the layout of NWB (Neurodata Without Borders). Started by hand:

    pyris-combine S1-T350012 <folder> <folder> ...    makes S1-T350012.h5 in the first of these folders
    pyris-combine --images S1-T350012 <folder> ...    the .wid and .bin files are put into it too
    pyris-combine --nwb S1-T350012 <folder> ...       the same with images, called S1-T350012.nwb: the ending that programs for NWB look for
    pyris-combine --check S1-T350012.h5               every original can still be made of it, byte for byte
    pyris-combine --restore S1-T350012.h5 --out <folder>

The setups that have `nwb` in their settings get such an .nwb file after each recording, see nwb.py.

The images of the microscope (.wid, .bin) stay the files that they are, unless --images is given: they are deleted once the activity of the ROIs was taken
from them and checked (Adata). The .h5 has their name, checksum, size and the time of every image, and keeps that when they are gone.

The recording is still made in the formats of each program, and the originals stay as they are: nothing here writes into them or deletes them.

What is in the file
  acquisition/    images, signals, videos (a link: the .avi stays beside the .h5, because it is compressed already), digital inputs
  stimulus/       the pulses that were given
  processing/     of FLIM: the decay of every pixel, made from the photons
  general/        mouse and experimenter, if the files say them; the electrodes of an EEG; fibres, lights and detectors of a photometry
  general/pyris/  what NWB has no place for:
    originals/<name>  every file. Small ones as they are. Of a large one only what is not in `acquisition`: `rest` holds the bytes between
                      its numbers (headers, the end of a frame that was cut off), the attributes say where the numbers go. bytes, blake3 or sha256: of the original
                      Photons: see nwbtypes/photons.py
    clocks/<name>     how the times of a signal were found: its own rate, by how much it was stretched, and in words
    channels/<name>   names, units and factors of the channels of a signal
    notes             what the programs said about it, see notes.py
    about             JSON: when it was combined, what is missing, problems

What NWB has no type for (photons with their arrival times, the EEG of people) has one of ours, and fibre photometry that of a published extension: nwbtypes/. Their
definitions, with a description of every field, are in the file as well.

Time 0 is the start trigger, by the clock of the images. What was recorded before it has times below 0. Nothing is resampled: each signal keeps its
samples, and its rate says what the clock of the images found. See ephys/trace.py. Files of older programs say less: see lineup.py. Images whose times
are not even (the camera has lost some, or only the galvo signal says when they came) have `timestamps` instead of a rate.

The file is made under the name .h5.partial, read again and compared with the originals, and only then gets its name.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import datetime
import json
import os
import re
import shutil
import sys
import tempfile
import time
import uuid
import warnings
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import checksums, foreign, framelog, helpers, lineup, notes, nwbtypes
from .auxrec.lvdfile import HEAD, read_head
from .behaviour.eyefile import META, open_eye
from .behaviour.film import Camera, Video
from .compression import _filter_kwargs, _set_low_priority, h5_to_wid
from .endings import format_of, raw_beside
from .ephys.trace import Board, Fibers, Lights, Recorder
from .fiber.fiberfile import read_h5, rois_from_config
from .files import stack_id_of
from .formats import is_recorded
from .nwbtypes import photons, photometry, scalp
from .nwbmovie import TWO_PHOTON, Images, settings_of
from .playback import FIBER_H5, open_movie
from .recorded import base_of, everything, files_of
from .savefile import replace
from .twophoton.binfile import HEADER as BIN_HEADER
from .twophoton.binfile import read_ini
from .twophoton.flim import offline, ptu
from .widfile import HEADER as WID_HEADER

MISSING = "The library for NWB files is not installed. In the folder of pyRIS: uv sync"
LOG = "_check.log"  # beside the combined file: every check of it
AT_ONCE = 32 * 1024 * 1024  # bytes that are read and compressed at once
RAW = re.compile(r"\.(wid|bin|tif|lvd|dat|ptu|eye\w*|avi|nwb)$|_aux\.h5$", re.IGNORECASE)  # data that nobody changes after the recording
OURS = "general/pyris"
SI = {"V": (1.0, "volts"), "mV": (1e-3, "volts"), "uV": (1e-6, "volts"), "µV": (1e-6, "volts"), "pA": (1e-12, "amperes"), "nA": (1e-9, "amperes")}
MORE = 5  # images that the two-photon scanner makes at the end without saving them, at most
PHOTONS = photons.KEPT
TEMP = "pyris-combine-"  # how the folder for what is unpacked begins, beside the file that is made
WHOLE, ARRAY, BESIDE, LEFT = "whole", "array", "beside", "left where it is"  # how an original is kept
ENDINGS = (".h5", ".nwb")  # of what is made here
WIDEFIELD, TWOPHOTON, FIBERS = "widefield", "twophoton", "fibers"
IMAGES = (".wid", ".bin")  # left where they are, if nobody wants them in it


def images_in(o: Original) -> str:
    """What images of pyRIS a file has: of the camera, the scanner, or the fibers. Empty: none."""
    if is_recorded(o.path):
        return TWOPHOTON if settings_of(o.path)[1] else WIDEFIELD
    return {".wid": WIDEFIELD, ".bin": TWOPHOTON, ".tif": FIBERS}.get(o.end, "")


def is_apart(o: Original) -> bool:
    """Images that stay a file of their own, if nobody wants them in it."""
    return o.end in IMAGES or is_recorded(o.path)


class CombineError(Exception):
    """In words for the user. Nothing was written."""


def library():
    try:
        import pynwb
    except ImportError as error:
        raise CombineError(f"{MISSING} ({error})") from None
    return pynwb


def wait() -> None:
    """A recording on this computer comes first."""
    while helpers.recording():
        time.sleep(0.5)


# ------------------------------------------------------------------ a file as numbers and the bytes between them
@dataclass
class Layout:
    """head bytes, then rows records of `lead` bytes and an array [shape] of numbers, then what is left. offsets: where each array begins, if that is not regular."""
    dtype: np.dtype
    shape: tuple
    rows: int
    head: int = 0
    lead: int = 0
    offsets: np.ndarray | None = None

    @property
    def size(self) -> int:
        """Bytes of one array."""
        return self.dtype.itemsize * int(np.prod(self.shape))

    @property
    def kept(self) -> np.dtype:
        """All numbers are little-endian in the .h5."""
        return self.dtype.newbyteorder("<")


def layout_of(path: Path, end: str) -> Layout | None:
    """end: the usual ending of what is in it. None: a file that is kept as it is. ValueError, OSError: it is damaged, or of a kind that is not known."""
    size = path.stat().st_size
    if end == ".wid":
        with open(path, "rb") as f:
            w, h = WID_HEADER.unpack(_exactly(f, WID_HEADER.size))
        out = Layout(np.dtype("<u2"), (h, w), 0, 0, WID_HEADER.size)
    elif end == ".bin":
        with open(path, "rb") as f:
            out = Layout(np.dtype("<i2"), BIN_HEADER.unpack(_exactly(f, BIN_HEADER.size)), 0, BIN_HEADER.size)
    elif end == ".tif":
        return _tif(path)
    elif is_recorded(path):  # all but its images is `rest`
        images = Images(path, alone=True)
        if not len(images):
            raise ValueError(f"{path.name} has no data")
        return Layout(np.dtype(images.dtype), images.shape, len(images), offsets=images.places[:, 1])
    elif end == ".lvd":
        out = Layout(np.dtype(">f8"), (read_head(path)[1],), 0, HEAD)
    elif end == ".dat":
        board = Board(path.with_suffix(".oebin"))
        out = Layout(board.dtype, (board.count,), 0)
    elif end.startswith(".eye"):
        out = Layout(np.dtype("u1"), open_eye(path)["image"].shape[1:], 0, 0, 8 * META)
    else:
        return None
    if min(out.shape) < 1:
        raise ValueError(f"{path.name} says that its images have no size")
    out.rows = (size - out.head) // (out.lead + out.size)
    if not out.rows:
        raise ValueError(f"{path.name} has no data")
    return out


def _exactly(f, n: int) -> bytes:
    got = f.read(n)
    if len(got) < n:
        raise ValueError(f"{Path(f.name).name} is empty or was cut off")
    return got


def _tif(path) -> Layout:
    import tifffile
    with tifffile.TiffFile(path) as f:
        first = f.pages[0]
        dtype, shape = np.dtype(first.dtype).newbyteorder(f.byteorder), first.shape
        offsets = []
        for page in f.pages:
            if not page.is_contiguous or page.shape != shape or page.dtype != first.dtype:
                raise ValueError(f"{path.name} is compressed, or its images are of different sizes")
            offsets.append(page.dataoffsets[0])
    out = Layout(dtype, shape, len(offsets), offsets=np.array(offsets, np.int64))
    if np.any(np.diff(out.offsets) < out.size) or offsets[-1] + out.size > path.stat().st_size:
        raise ValueError(f"the images in {path.name} do not follow each other")
    return out


def take_apart(path: Path, lay: Layout, put, step: int, between=lambda: None) -> bytes:
    """put(first row, array) for `step` rows at a time. Returns all bytes that are not in these arrays, in their order."""
    rest = []
    with open(path, "rb") as f:
        if lay.offsets is None:
            rest.append(_exactly(f, lay.head))
            record = lay.lead + lay.size
            for a in range(0, lay.rows, step):
                between()
                n = min(step, lay.rows - a)
                data = np.frombuffer(_exactly(f, n * record), np.uint8).reshape(n, record)
                if lay.lead:
                    rest.append(data[:, :lay.lead].tobytes())
                    data = np.ascontiguousarray(data[:, lay.lead:])
                put(a, _numbers(data, lay, n))
        else:
            for a, at in enumerate(lay.offsets.tolist()):
                between()
                rest.append(_exactly(f, at - f.tell()))
                put(a, _numbers(np.frombuffer(_exactly(f, lay.size), np.uint8), lay, 1))
        rest.append(f.read())
    return b"".join(rest)


def _numbers(data: np.ndarray, lay: Layout, n: int) -> np.ndarray:
    out = data.reshape(-1).view(lay.dtype).reshape(n, *lay.shape)
    return out if lay.dtype == lay.kept else out.byteswap().view(lay.kept)  # no calculation: every bit stays, also those of a NaN


def _turn(rows):
    """NWB has its images as [image, x, y], the files as [image, line, pixel]. Signals [sample, channel] stay."""
    return rows.swapaxes(1, 2) if rows.ndim == 3 else rows


def put_together(data, rest: np.ndarray, lay: Layout, step: int, between=lambda: None):
    """The bytes of the original, piece by piece. data: the dataset with all its rows."""
    def back(a, b) -> np.ndarray:
        rows = np.ascontiguousarray(_turn(data[a:b]))
        return (rows if lay.dtype == lay.kept else rows.byteswap()).reshape(b - a, -1).view(np.uint8)
    if lay.offsets is None:
        yield rest[:lay.head].tobytes()
        at = lay.head
        for a in range(0, lay.rows, step):
            between()
            b = min(lay.rows, a + step)
            rows = back(a, b)
            if lay.lead:
                rows = np.hstack([rest[at:at + (b - a) * lay.lead].reshape(b - a, lay.lead), rows])
                at += (b - a) * lay.lead
            yield rows.tobytes()
    else:
        at = done = 0
        for a, begin in enumerate(lay.offsets.tolist()):
            between()
            n = begin - done
            yield rest[at:at + n].tobytes()
            yield back(a, a + 1).tobytes()
            at, done = at + n, begin + lay.size
    yield rest[at:].tobytes()


# ------------------------------------------------------------------ which files
@dataclass
class Original:
    path: Path
    end: str  # the usual ending of what is in it: .wid also for a widefield movie with an ending of its own (endings.py)
    sums: dict  # its checksums
    bytes: int
    source: str = ""  # who has recorded it, from the notes
    layout: Layout | None = None
    series: str = ""  # where its numbers are
    more: dict = field(default_factory=dict)  # if they are in several series: {where: its columns}
    keep: str = WHOLE
    at: str = ""  # the way to it from the .h5, if it stays outside


@dataclass
class Files:
    base: str
    originals: dict[str, Original] = field(default_factory=dict)  # by name
    notes: list[dict] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def _is_combined(base: str, name: str) -> bool:
    return name.lower() in [f"{base}{end}{part}".lower() for end in ENDINGS for part in ("", ".partial")] + [f"{base}{LOG}".lower()]


def collect(base: str, folders, noted: list[dict], temp: Path, say=print, checksum: str = checksums.USUAL) -> Files:
    """Every file of the recording in these folders, compared with what the programs have noted. temp: for a .wid that is there only as its compressed copy."""
    out, folders = Files(base, notes=noted), [Path(f) for f in folders]
    for f in folders:
        if not f.is_dir():
            raise CombineError(f"There is no folder {f}.")
    told = {f["name"]: (n, f) for n in noted for f in n.get("files") or ()}
    if wrong := [str(name) for name in told if not foreign.is_name(name)]:
        raise CombineError(f"The notes of the recording name {', '.join(wrong)}, which is no name of a file. Nothing was combined.")
    paths = [p for p in files_of(base, folders) if not _is_combined(base, p.name) and p.suffix not in (".partial", ".done", ".tmp", ".places")]
    names = {p.name for p in paths}
    for name in told.keys() - names:  # in a folder of another computer that can be reached from here, or without its stack ID in the name
        paths += [p for p in dict.fromkeys(Path(f) / name for f in (*folders, told[name][1].get("folder") or ".")) if p.is_file()][:1]
    places: dict[str, list[Path]] = {}
    for p in paths:
        if p.suffix == ".h5" and not p.name.endswith(FIBER_H5):  # the compressed copy of a .wid
            wid = raw_beside(p.with_suffix(".wii")).name
            if wid in names:
                continue
            say(f"{p.name} is unpacked: its {Path(wid).suffix} is not there")
            places.setdefault(wid, []).append(h5_to_wid(p, (temp / wid).with_suffix(".wid")))
            continue
        places.setdefault(p.name, []).append(p)
    for name, found in sorted(places.items()):
        note, about = told.get(name, ({}, {}))
        before = checksums.told(about)
        different = {}
        for p in found:
            sums = checksums.all_of(p, dict.fromkeys((*before, *checksums.kinds_of(checksum))), wait)
            different.setdefault(tuple(sums.items()), p)
        if len(different) > 1:
            raise CombineError(f"There are two different files with the name {name}: {' and '.join(str(p) for p in different.values())}. "
                               "Find out which one belongs to this recording, and leave the folder of the other one out.")
        (sums, path), = different.items()
        sums = dict(sums)
        if any(sums[kind] != value for kind, value in before.items()):
            words = f"{path} is not the file that {note['setup']} has recorded: its content has changed since then"
            if RAW.search(Path(name).stem + format_of(path)):
                raise CombineError(f"{words}. Nothing was combined.")
            out.problems.append(words)
        out.originals[name] = Original(path, format_of(path).lower(), sums, path.stat().st_size, " ".join(note[k] for k in ("setup", "kind") if k in note))
    if not out.originals:
        raise CombineError(f"There are no files of {base} in {', '.join(map(str, folders))}.")
    out.missing = _missing(out, told)
    return out


def _missing(files: Files, told) -> list[str]:
    out = [f"{name}, recorded by {note['setup']}" for name, (note, _) in sorted(told.items())
           if name not in files.originals and not (name.endswith(".h5") and any(o.end == ".wid" and Path(n).stem == Path(name).stem for n, o in files.originals.items()))]
    out += [f"{n['setup']} ({n['kind']}) began to record and has not said that its files are complete" for n in files.notes if not n.get("finished")]
    there = {n["kind"] for n in files.notes}
    there |= {kind for kind, end in (("auxiliary", ".lvd"), ("ephys", ".oebin"), ("camera", ".avi")) if any(o.end == end for o in files.originals.values())}
    expected = {(e["kind"], e["setup"]) for n in files.notes for e in n.get("expects") or ()}
    return out + [f"{setup} ({kind}) belongs to this setup, and there is nothing of it" for kind, setup in sorted(expected) if kind not in there]


# ------------------------------------------------------------------ the parts of the NWB file
class _Build:
    """Everything that is known about the recording, put into an NWBFile. The numbers of the large files are filled in later."""

    def __init__(self, files: Files, codec: str, level: int, images: bool, room: Path):
        """room: a folder for what is too large for the memory, as long as the file is written."""
        import pynwb
        self.room = room
        self.with_images = images
        self.nwb, self.files, self.base = pynwb, files, files.base
        self.images = _filter_kwargs(codec, level)
        self.signals = {"compression": "gzip", "compression_opts": 4, "shuffle": True}  # any program can read these
        self.steps: dict[str, int] = {}  # rows that are written at once
        self.clocks: dict[str, dict] = {}
        self.channels: dict[str, list] = {}  # name, unit, factor
        self._names: set[str] = set()
        self.at = {name: o.path for name, o in files.originals.items()}
        self.meta = self._json("_acq.json")
        session = self.meta.get("session") or {}
        started, said = self._started()
        if not said:
            files.problems.append("No file says when the recording was made: the time of the oldest file is used")
        mouse, person, text = (str(v or "") for v in (session.get("mouse_id"), session.get("experimenter"), self.meta.get("notes")))
        self.file = pynwb.NWBFile(session_description=text or f"Recording {self.base}", identifier=f"{self.base} {uuid.uuid4()}", session_start_time=started,
                                  session_id=str(stack_id_of(self.base) or self.base), experimenter=[person] if person else None,
                                  subject=pynwb.file.Subject(subject_id=mouse) if mouse else None)
        self._devices: dict = {}
        self._movies: dict[str, tuple] = {}  # images per second, layers, first lines that are no image, numbers of the images
        self._kinds: dict[str, str] = {}  # see images_in
        self._shown: set[str] = set()  # videos that are in the file
        self.photometry = photometry.Photometry(self.file)
        self.first_image: float | None = None  # when the first two-photon image began, s

    # ---------------- what the files say
    def _json(self, ending: str) -> dict:
        path = self.at.get(self.base + ending)
        try:
            out = json.loads(path.read_text(encoding="utf-8")) if path else {}
            return out if isinstance(out, dict) else {}
        except ValueError as error:
            self.files.problems.append(f"{path.name} cannot be read: {error}")
            return {}

    def _started(self) -> tuple[datetime.datetime, bool]:
        texts = [self.meta.get("started"), *(n.get("started") for n in self.files.notes)]
        lvd = next((o for name, o in self.files.originals.items() if o.end == ".lvd" and Path(name).stem == self.base), None)
        if lvd and lvd.bytes >= HEAD:
            texts.append(f"{np.fromfile(lvd.path, '>f8', 4)[2]:.0f}")
        texts += [self._json(name[len(self.base):]).get("started") for name in self.at if name.endswith(".json")]
        texts += [read_ini(path).get("time") for name, path in self.at.items() if name.endswith(".ini")]
        texts += [settings_of(path)[0].get("Started") for name, path in self.at.items() if is_recorded(path)]
        for text in filter(None, texts):
            for read in (datetime.datetime.fromisoformat, lambda t: datetime.datetime.strptime(t, "%Y%m%d%H%M%S")):
                with contextlib.suppress(ValueError, TypeError):
                    return read(str(text).strip()).astimezone(), True  # without a time zone it is the one of this computer
        return datetime.datetime.fromtimestamp(min(p.stat().st_mtime for p in self.at.values())).astimezone(), False

    def _name(self, words: str) -> str:
        name = first = re.sub(r"[^\w-]+", "_", words).strip("_") or "signal"
        n = 1
        while name in self._names:
            n += 1
            name = f"{first}_{n}"
        self._names.add(name)
        return name

    def _device(self, name: str):
        if name not in self._devices:
            self._devices[name] = self.file.create_device(name=name)
        return self._devices[name]

    # ---------------- data
    def _empty(self, name: str, original: Original, images: bool, columns: list[int] | None = None):
        """A place for the numbers of a file. columns: only these channels of a signal, the others are in another series."""
        from hdmf.backends.hdf5.h5_utils import H5DataIO
        lay = original.layout
        chunk = min(lay.rows, max(1, (512 if images else 1024) * 1024 // lay.size))
        self.steps[name] = chunk if lay.offsets is not None else chunk * max(1, AT_ONCE // (chunk * lay.size))
        original.series, original.keep, shape = f"acquisition/{name}/data", ARRAY, lay.shape[::-1]
        if columns is not None:
            original.more[original.series], shape = columns, (len(columns),)
        return H5DataIO(shape=(lay.rows, *shape), dtype=lay.kept, chunks=(chunk, *shape), **({**self.images, "allow_plugin_filters": True} if images else self.signals))

    def _small(self, values):
        from hdmf.backends.hdf5.h5_utils import H5DataIO
        values = np.asarray(values)
        return H5DataIO(values, compression="gzip", shuffle=True) if values.size else values

    def look(self) -> float | None:
        """Into the movies of the imaging computer. Returns how long the images lasted, None: there are none, or their files do not say it."""
        lasted = []
        for name, o in self.files.originals.items():
            if not (kind := images_in(o)) or o.layout is None:
                continue
            numbers = lineup.image_numbers(o.path, o.layout, wait) if kind == WIDEFIELD else None
            try:
                movie = open_movie(o.path)
                fps, layers, skip = movie.fps, getattr(movie, "layers", 1), getattr(movie, "skip", 0)
                self.files.problems += movie.problems
            except (ValueError, OSError, KeyError) as error:
                self.files.problems.append(f"{name}: {error}")
                fps, layers, skip = None, 1, 0
            if numbers is not None and (gaps := np.flatnonzero(np.diff(numbers) > 1)).size:
                self.files.problems.append(f"{name}: the camera has counted {numbers[-1] + 1 - len(numbers)} more images than there are. They are missing after image "
                                           + ", ".join(str(g + 1) for g in gaps[:10]) + (", ..." if len(gaps) > 10 else ""))
            else:
                numbers = None
            if fps:
                lasted.append((o.layout.rows if numbers is None else numbers[-1] + 1) / layers / fps)
            self._movies[name] = fps, layers, skip, numbers
            self._kinds[name] = kind
        return max(lasted, default=None)

    def _by_one_photon(self, o: Original) -> bool:
        """Images of a scanner whose laser excites with one photon."""
        if is_recorded(o.path):
            said = [settings_of(o.path)[0]]
        else:
            said = [read_ini(path) for name, path in self.at.items() if name.endswith(".ini")]
        return any(values.get("pyris.excitation_photons") == "1" for values in said)

    def line_up(self, sources) -> None:
        """The clock of the auxiliary recorder first: the boards get theirs from it."""
        fps = next((fps for name, (fps, *_) in self._movies.items() if fps and self._kinds[name] == WIDEFIELD), None)
        lineup.by_exposures(sources, fps, wait)
        lineup.by_sync(sources, wait)

    def movies(self, sources) -> None:
        """The images of the imaging computer. sources: the signals, already lined up."""
        ophys = self.nwb.ophys
        channels = {c.get("suffix"): c for c in self.meta.get("channels") or () if isinstance(c, dict)}
        for name, (fps, layers, skip, numbers) in self._movies.items():
            o = self.files.originals[name]
            end = o.end
            suffix = Path(name).stem[len(self.base):].strip("_")
            kind = self._kinds[name]
            called = self._name(f"{kind}_{suffix}" if suffix else kind)
            nm = re.search(r"([3-9]\d\d)$", suffix)
            light = (channels.get(suffix) or {}).get("led_name")
            plane = self.file.create_imaging_plane(
                name=f"{called}_plane", device=self._device("microscope"), description=f"Channel {suffix or 'of the camera'}" + (f", light: {light}" if light else ""),
                optical_channel=ophys.OpticalChannel(name=suffix or "camera", description="As in the name of the file", emission_lambda=float(nm[1]) if nm else np.nan),
                excitation_lambda=np.nan, indicator="not known", location="not known")
            words = "Images as they were recorded [image, pixel of a line, line]"
            if layers > 1:
                words += f". The images of {layers} layers follow each other: layer 1, 2, ... {layers}, 1, 2, ..."
            if skip:
                words += f". The first {skip} lines of each are not part of the image (the scanner flies back)"
            first = int(settings_of(o.path)[0].get("First_frame_in_movie", 0)) if is_recorded(o.path) else 0  # it is the rest of another file
            times, clock = self._times(o, fps and float(fps * layers), numbers, sources, first)
            if self.with_images or not is_apart(o):
                where = {"data": self._empty(called, o, True)}
            else:
                words += f". They are in {o.path.name}, not in this file"
                where = {"format": "external", "external_file": [o.at], "starting_frame": [0], "dimension": list(o.layout.shape[::-1]),  # width, height
                         **({"num_samples": o.layout.rows} if "rate" in times else {})}
            one = kind != TWOPHOTON or self._by_one_photon(o)
            make = ophys.OnePhotonSeries if one else ophys.TwoPhotonSeries
            self.file.add_acquisition(make(name=called, description=words, imaging_plane=plane, unit="counts", **where, **times))
            self.clocks[called] = clock
            if kind == TWOPHOTON and self.first_image is None and clock["lined_up"]:
                self.first_image = float(times["starting_time"] if "rate" in times else np.asarray(times["timestamps"].data)[0])

    def _times(self, o: Original, rate: float | None, numbers, sources, first: int = 0) -> tuple[dict, dict]:
        """When the images were taken, for NWB, and how that is known. rate: images per second, None: the files do not say it. first: images before this file."""
        clock = {"own_rate_hz": rate or 0.0, "stretch": 1.0, "lined_up": bool(rate)}
        if rate:
            words = "This is the clock of the recording: the first image begins with the start trigger"
            if numbers is None:
                return {"starting_time": first / rate, "rate": rate}, {"words": words, **clock}
            return {"timestamps": self._small((numbers + first) / rate)}, {"words": f"{words}. The camera has lost images: the times are those of its image counter", **clock}
        recorder = next((s for s in sources if isinstance(s, Recorder) and s.known), None) if self._kinds.get(o.path.name) == TWOPHOTON else None
        starts = lineup.image_starts(recorder, wait) if recorder else None
        n = o.layout.rows
        if starts is None or len(starts) < n:
            if starts is not None:
                self.files.problems.append(f"{o.path.name} has {n} images, and the auxiliary recorder has seen only {len(starts)}: its galvo signal is not used")
            return {"starting_time": 0.0, "rate": 1.0}, {"words": "No file says how fast the images were taken: 1 image counts as 1 s", **clock}
        t = recorder.time(starts[:n])
        words = f"From the galvo signal of the auxiliary recorder: the first image begins {t[0]:.3f} s after the start trigger"
        if more := len(starts) - n:
            words += f". The scanner has made {more} more than there are in the file, and they are taken to be the last ones"
            if more > MORE:
                self.files.problems.append(f"{o.path.name} has {more} images fewer than the scanner has made. If they are not missing at its end, the times are wrong")
        own = recorder.rate * (len(starts) - 1) / float(starts[-1] - starts[0]) if len(starts) > 1 else 0.0
        return {"timestamps": self._small(t)}, {**clock, "words": words, "own_rate_hz": own, "stretch": float(recorder.stretch), "lined_up": more <= MORE}

    def _clock(self, name: str, s) -> None:
        self.clocks[name] = {"words": s.words, "own_rate_hz": float(s.rate), "stretch": float(s.stretch), "lined_up": bool(s.exact),
                             **({"start_trigger_at_sample": int(s.start)} if s.known else {})}

    def _signal(self, words: str, s, data, text: str) -> None:
        """All channels of one device, sampled evenly."""
        name = self._name(words)
        factor, unit = 1.0, "see channels"
        units, factors = {u for _, u in s.channels}, {float(b) for b in s.per_bit}
        if len(units) == len(factors) == 1:
            scale, unit = SI.get(own := units.pop(), (1.0, own))
            factor = factors.pop() * scale
        self.channels[name] = [(n, u, float(b)) for (n, u), b in zip(s.channels, s.per_bit)]
        self.file.add_acquisition(self.nwb.TimeSeries(
            name=name, description=f"{text} [sample, channel]. Channels: {', '.join(n for n, _ in s.channels)}", unit=unit or "n.a.", conversion=factor,
            data=self._empty(name, data, False) if isinstance(data, Original) else self._small(data), starting_time=float(s.time(0)), rate=float(s.rate / s.stretch)))
        self._clock(name, s)

    # ---------------- photons with their times
    def photons(self) -> None:
        """Of FLIM. Each board of the unit has a file of its own."""
        there = {}
        for name, o in self.files.originals.items():
            if o.end == ".ptu" and photons.is_ours(o.path):
                called = self._name(Path(name).stem[len(self.base):].strip("_") or "photons")
                there[name] = self.file.add_acquisition(photons.container(called, o.path)) or self.file.acquisition[called]
                o.series, o.keep = f"acquisition/{called}", PHOTONS
                self.clocks[called] = {"words": "The clock of the laser pulses. Lined up by the pulse of the first line of the first image" if self.first_image is not None else
                                       "Not lined up: nobody knows when the images began", "own_rate_hz": 1 / there[name].laser_pulse__resolution, "stretch": 1.0,
                                       "lined_up": self.first_image is not None}
        if there:
            self._decays(there)

    def _decays(self, there: dict) -> None:
        """Of every pixel, so that nobody needs the pulses of the lines to see lifetimes."""
        first = self.files.originals[min(there, key=lambda name: (len(name), name))].path
        try:
            all_of_them = offline.by_pixel(first, self.room, wait)
            boards = [p.name for p, _ in offline.boards(first, ptu.details_of(first))]
        except (ValueError, OSError) as error:
            self.files.problems.append(f"No decays of the pixels were made: {error}")
            return
        if all_of_them is None:
            self.files.problems.append("No decays of the pixels were made: there would be too many. All photons are in the file")
            return
        from hdmf.backends.hdf5.h5_utils import H5DataIO
        place = self.file.create_processing_module(name="ophys", description="Made from the recorded photons by pyRIS")
        channels = ptu.details_of(first)["channels"]
        for d in all_of_them:
            what = "All images of a place together" if d.depths is None else "All images of a depth together"
            if d.layers > 1:
                what += f". The images of {d.layers} layers follow each other: layer 1, 2, ... {d.layers}"
            clock, counts = d.clock, d.counts.transpose(0, 2, 1, 3)  # [image, x, y] as all images in NWB
            small = np.uint16 if counts.size and counts.max() < 1 << 16 else np.uint32
            place.add(nwbtypes.types()["LifetimeDecays"](
                name=self._name(f"decays_{channels[d.detector]}"), description=f"{what}. Lines and pixels are those of the images", laser_period=clock.period * 1e-9,
                detector=str(channels[d.detector]), photons=there[boards[d.board]], bin_time=clock.centers * 1e-9, bin_steps=clock.width.astype(np.uint16),
                data=H5DataIO(counts.astype(small), chunks=(1, *(min(32, n) for n in counts.shape[1:3]), clock.bins), compression="gzip", compression_opts=1, shuffle=True),
                **{f"response_{k}": getattr(d.response, a) * 1e-9 if d.response else float("nan") for k, a in (("time", "t0_ns"), ("width", "sigma_ns"))},
                **({"depth": np.array(d.depths, float)} if d.depths else {})))

    def _person(self, s, o: Original) -> bool:
        """The EEG of a person. False: these are other signals."""
        if (split := scalp.columns_of(s.path.with_suffix(".oebin"))) is None:
            return False
        electrodes, others, about = split
        name, times = self._name(s.kind), {"start": float(s.time(0)), "rate": float(s.rate / s.stretch)}
        self.file.add_acquisition(scalp.series(self.file, name, about, electrodes, self._empty(name, o, False, electrodes if others else None), **times))
        self._clock(name, s)
        self.channels[name] = [(*s.channels[k], float(s.per_bit[k])) for k in electrodes]
        if others:
            name = self._name(f"{s.kind}_inputs")
            self.channels[name] = [(*s.channels[k], float(s.per_bit[k])) for k in others]
            self.file.add_acquisition(self.nwb.TimeSeries(
                name=name, unit="see channels", description=f"What the amplifier recorded beside the EEG [sample, channel]. Channels: {', '.join(s.channels[k][0] for k in others)}",
                data=self._empty(name, o, False, others), starting_time=times["start"], rate=times["rate"]))
            self._clock(name, s)
        return True

    def _fibers(self, s) -> None:
        """Fibre photometry with a camera: the mean of each fibre in each image."""
        config = next((p for name, p in self.at.items() if name == f"{self.base}_config.h5"), None)
        camera, light, nm = photometry.camera_and_light(config) if config else (photometry.UNKNOWN, photometry.UNKNOWN, np.nan)
        try:
            grounds = [r.name for r in rois_from_config(read_h5(config)) if r.is_background] if config else []
        except (OSError, ValueError, KeyError):
            grounds = []
        name = self._name("fiber_traces")
        rows = [self.photometry.add(f"Mean of {n} in each image", light, nm, n, camera, notes="Background, no fibre" if n in grounds else "") for n, _ in s.channels]
        self.channels[name] = [(n, u, float(b)) for (n, u), b in zip(s.channels, s.per_bit)]
        self.photometry.series(name, rows, f"Mean of each fiber in each image, without any correction [image, fiber]. Fibers: {', '.join(n for n, _ in s.channels)}",
                               s.channels[0][1] or "n.a.", self._small(s.data()), starting_time=float(s.time(0)), rate=float(s.rate / s.stretch))
        self._clock(name, s)

    def sources(self, found) -> None:
        for s in found.sources:
            o = self.files.originals.get(s.path.name)
            if isinstance(s, Board) and o is not None and o.layout is not None and self._person(s, o):
                continue
            if isinstance(s, (Board, Recorder)) and o is not None and o.layout is not None:
                recorder = isinstance(s, Recorder)
                self._signal("auxiliary" if recorder else s.kind, s, o, "Auxiliary recorder" if recorder else f"Raw data of the {s.kind}")
            elif isinstance(s, Fibers):
                self._fibers(s)
            elif isinstance(s, Lights):
                self._lights(s)
            elif isinstance(s, Camera):
                self._camera(s)

    def _lights(self, s) -> None:
        """Fibre photometry with a point detector: every pulse of light, as in its table."""
        with open(s.path, encoding="utf-8", newline="") as f:
            rows = [(r["light"], float(r["time_s"]), float(r["volts"])) for r in csv.DictReader(f)]
        r = s._recorder
        begin = r.start / r.rate if r else 0.0  # its times count from the first sample
        for light in dict.fromkeys(r[0] for r in rows):
            t, v = np.array([row[1:] for row in rows if row[0] == light]).T
            name = self._name(f"photometry_{light}")
            words, about = f"Detector during each pulse of {light}, without the dark value", s.of_light(light)
            detector = about.get("detector") or "detector"
            row = self.photometry.add(words, light, about.get("nm"), "1", detector, "Point detector", about.get("watt"), "Control light: does not follow the activity" if about.get("control") else "")
            self.photometry.series(name, [row], words, "volts", self._small(v), timestamps=self._small((t - begin) * s.stretch))
            self._clock(name, s)

    def _video(self, name: str, o: Original, at, description: str) -> float:
        """A video stays beside the file. at: s of its images, None: nobody knows them. Returns its images per second, 0: not known."""
        o.keep = BESIDE
        self._shown.add(o.path.name)
        rate, count = _head_of(o.path) if at is None else (0.0, 0)
        self.file.add_acquisition(self.nwb.image.ImageSeries(
            name=name, unit="counts", description=description, format="external", external_file=[f"./{o.path.name}"], starting_frame=[0],
            **({"starting_time": 0.0, "rate": rate or 30.0, "num_samples": count} if at is None else {"timestamps": self._small(at)})))
        return rate

    def videos(self) -> None:
        """Those that no program of the lab's knows: only their name says that they belong to the recording."""
        for name, o in self.files.originals.items():
            if o.end == ".avi" and name not in self._shown:
                called = self._name(f"video{name[len(self.base):-4]}")
                rate = self._video(called, o, None, "A video. It is beside this file, and there are no times of its images")
                self.clocks[called] = {"words": "Not lined up: no file says when its images were taken. The first is at 0 s" + ("" if rate else ", with 30 images per second"),
                                       "own_rate_hz": rate, "stretch": 1.0, "lined_up": False}
                self.files.problems.append(f"{name}: no file says when its images were taken")

    def _camera(self, s) -> None:
        word = "eye" if s.kind == "Camera" else s.kind.removeprefix("Camera ")
        if s.film is not None and (o := self.files.originals.get(s.film.path.name)) is not None:
            name, at, rate = self._name(f"camera_{word}"), None, 0.0
            if isinstance(s.film, Video):
                at = s.film._at
                rate = self._video(name, o, None if at is None else at * s.stretch,
                                   "Behaviour camera. The video is beside this file" + (", and there are no times of its images" if at is None else ""))
            elif o.layout is not None:
                at = open_eye(o.path)["meta"][:, 0] / 1000
                self.file.add_acquisition(self.nwb.image.ImageSeries(name=name, unit="counts", description="Behaviour camera [image, pixel of a line, line]", format="raw",
                                                                     data=self._empty(name, o, True), timestamps=self._small(at * s.stretch)))
            self._clock(name, s)
            if at is not None:  # that of the source is the rate of the points
                rate = (len(at) - 1) / float(at[-1] - at[0]) if len(at) > 1 and at[-1] > at[0] else 0.0
            self.clocks[name]["own_rate_hz"] = rate
        if s.samples:
            name = self._name(f"camera_{word}_points")
            self.channels[name] = [(n, u, 1.0) for n, u in s.channels]
            self.file.add_acquisition(self.nwb.TimeSeries(name=name, description="Body parts and pupil in the images of the behaviour camera [image, value]. Values: "
                                                          + ", ".join(n for n, _ in s.channels), unit="see channels", data=self._small(s.data()),
                                                          timestamps=self._small(s.time(np.arange(s.samples)))))
            self._clock(name, s)

    def moments(self, rows, add, before: str) -> None:
        """Pulses, digital inputs and events."""
        for r in rows:
            if not len(r.on):
                continue
            name, on, off = self._name(f"{before}{r.name}"), np.asarray(r.on, float), np.asarray(r.off, float)
            if np.array_equal(on, off):
                add(self.nwb.misc.AnnotationSeries(name=name, description=r.name, data=[r.name] * len(on), timestamps=self._small(on)))
            else:
                add(self.nwb.misc.IntervalSeries(name=name, description=f"{r.name}: 1 where it begins, -1 where it ends",
                                                 data=self._small(np.tile(np.array([1, -1], np.int8), len(on))), timestamps=self._small(np.column_stack([on, off]).ravel())))


# ------------------------------------------------------------------ write
def combine(base: str, folders, out=None, noted=(), codec: str = "gzip", level: int = 1, again: bool = False, say=print,
            images: bool = False, ending: str = ".h5", checksum: str = checksums.USUAL, log=lambda line: None) -> Path:
    """Makes <out>/<base><ending> and returns it. out: the first of the folders, if nothing is given. noted: from notes.read(). again: one that is there already
    is replaced, if everything in it is still there. images: also the .wid and .bin files. checksum: its kind
    (checksums.CHOICES), beside the one that is in the note of a file. log: gets a line for each original that was compared. Raises CombineError."""
    pynwb = library()
    import h5py
    if not folders:
        raise CombineError("Say in which folders the files are.")
    if stack_id_of(base) is None:
        raise CombineError(f"{base} has no stack ID in its name, so nobody knows which files belong together. Give its files the name of their recording first.")
    folder = Path(out or folders[0])
    final = folder / f"{base}{ending}"
    if final.exists() and not again:
        raise CombineError(f"{final} is there already. With --again it is made again.")
    part = final.with_name(final.name + ".partial")
    with tempfile.TemporaryDirectory(prefix=f"{TEMP}{base}-", dir=folder) as temp, warnings.catch_warnings():
        warnings.filterwarnings("ignore", module=r"(hdmf|pynwb)\b.*")
        warnings.filterwarnings("ignore", message=".*(compression may not be available|does not end with|\\.nwb).*")
        files = collect(base, folders, list(noted), Path(temp), say, checksum)
        total = sum(o.bytes for o in files.originals.values() if images or not is_apart(o))
        if (free := shutil.disk_usage(folder).free) < 1.05 * total + 1e8:
            raise CombineError(f"The disk of {folder} has {free / 1e9:.1f} GB free, up to {total / 1e9:.1f} GB are needed.")
        if final.exists():
            _nothing_lost(final, files)
        for name, o in files.originals.items():
            try:
                o.layout = layout_of(o.path, o.end)
            except (ValueError, OSError) as error:
                files.problems.append(f"{name} is kept only as it is: {error}")
            if not images and is_apart(o):
                o.keep, o.at = LEFT, _way(folder, o.path, Path(temp))
        b = _Build(files, codec, level, images, Path(temp))
        seconds = b.look()
        found = everything(base, list(dict.fromkeys(o.path.parent for o in files.originals.values())), seconds=seconds, line_up=b.line_up)
        files.problems += found.problems
        b.movies(found.sources)
        framelog.tables(b)
        b.photons()
        b.sources(found)
        b.videos()
        b.moments(found.stim, b.file.add_stimulus, "")
        b.moments(found.events, b.file.add_acquisition, "")
        try:
            with h5py.File(part, "w", libver=("earliest", "v110")) as f, pynwb.NWBHDF5IO(file=f, mode="w") as io:
                io.write(b.file)
                _fill(f, files, b, say)
            say("Compare it with the originals")
            compared = list(examine(part, videos=False))
            if wrong := [c.name for c in compared if not c.right]:
                raise CombineError(f"{', '.join(wrong)} would not come out of it as it was. The originals are untouched, and no file was made.")
            for name, o in files.originals.items():
                if o.keep == BESIDE:
                    _beside(o, folder / name)
            replace(part, final)
            for c in compared:
                log(str(c))
            try:
                write_log(final, ["Made, read back and compared with the originals", *compared])
            except OSError as error:  # the file is good all the same
                say(f"The log of the check could not be saved: {error}")
        finally:
            part.unlink(missing_ok=True)
    for text in files.missing:
        say(f"Not in it: {text}")
    for text in files.problems:
        say(f"Note: {text}")
    return final


def _way(folder: Path, to: Path, temp: Path) -> str:
    """Where a file is that stays outside, as seen from the .h5, so that both can be moved together. On another drive: its full path."""
    if to.is_relative_to(temp):  # it was unpacked only for this
        return f"./{to.name}"
    try:
        way = Path(os.path.relpath(to.resolve(), folder.resolve())).as_posix()
    except ValueError:
        return to.resolve().as_posix()
    return way if way.startswith("..") else f"./{way}"


def _head_of(video: Path) -> tuple[float, int]:
    """Images per second and number of images, as the head of an .avi says it. 0: it does not."""
    with open(video, "rb") as f:
        head = f.read(52)
    if len(head) < 52 or head[:4] != b"RIFF" or head[24:28] != b"avih":
        return 0.0, 0
    us, count = (int.from_bytes(head[a:a + 4], "little") for a in (32, 48))
    return (1e6 / us if us else 0.0), count


def _same(path: Path, about) -> bool:
    """A file is what its checksums say."""
    before = checksums.told(about)
    return bool(before) and checksums.all_of(path, before, wait) == before


def _nothing_lost(old: Path, files: Files) -> None:
    """The file that is replaced may be the only place where an original still is."""
    import h5py
    with h5py.File(old, "r") as f:
        if f"{OURS}/originals" not in f:
            raise CombineError(f"{old} was not made by this program. It stays as it is.")
        gone = [name for name, d in f[f"{OURS}/originals"].items()
                if name not in files.originals or RAW.search(name) and not _same(files.originals[name].path, d.attrs)]
    if gone:
        raise CombineError(f"{old} holds what is not in these folders any more: {', '.join(gone)}. It stays as it is. Restore them first, or name their folder too.")


def _beside(o: Original, to: Path) -> None:
    """A video goes into the folder of the .h5, which only has its name."""
    if to.exists():
        if to.stat().st_size != o.bytes or not _same(to, o.sums):
            raise CombineError(f"There is another file {to} already.")
        return
    new = to.with_name(to.name + ".part")
    try:
        shutil.copy2(o.path, new)
        if not _same(new, o.sums):
            raise CombineError(f"{o.path} could not be copied to {to.parent} without a fault.")
        replace(new, to)
    finally:
        new.unlink(missing_ok=True)


def _fill(f, files: Files, b: _Build, say) -> None:
    """The numbers of the large files, and general/pyris."""
    import h5py
    text = h5py.string_dtype()
    ours = f.create_group(OURS)
    kept = ours.create_group("originals")
    for name, o in files.originals.items():
        if o.keep == ARRAY:
            say(f"{name}, {o.bytes / 1e6:.1f} MB")
            lay, g = o.layout, kept.create_group(name)
            parts = [(f[at], columns) for at, columns in (o.more or {o.series: None}).items()]
            with ThreadPoolExecutor(max(1, helpers.cores() // 2)) as pool:
                def put(a, rows, parts=parts, pool=pool):
                    for data, columns in parts:
                        _put(data, a, _turn(rows) if columns is None else rows[:, columns], pool)
                rest = take_apart(o.path, lay, put, b.steps[o.series.split("/")[-2]], wait)
            _bytes(g, "rest", rest)
            g.attrs.update(numbers=f"/{next(iter(o.more), o.series)}", dtype=lay.dtype.str, head=lay.head, lead=lay.lead)
            if lay.offsets is not None:
                g.create_dataset("offsets", data=lay.offsets, compression="gzip", shuffle=True)
            for k, (at, columns) in enumerate(o.more.items()):  # the channels are in several series
                g.create_dataset(f"columns_{k}", data=np.array(columns)).attrs["numbers"] = f"/{at}"
        elif o.keep == PHOTONS:
            say(f"{name}, {o.bytes / 1e6:.1f} MB")
            g = kept.create_group(name)
            photons.fill(o.path, f[o.series], g, b.first_image, wait)
            g.attrs["numbers"] = f"/{o.series}"
        elif o.keep in (BESIDE, LEFT):
            g = kept.create_group(name)
            g.attrs["at"] = o.at or f"./{name}"
        else:
            g = _bytes(kept, name, o.path.read_bytes())
        g.attrs.update(kept=o.keep, bytes=o.bytes, recorded_by=o.source, modified=o.path.stat().st_mtime, **o.sums)
    clocks = ours.create_group("clocks")
    for name, about in b.clocks.items():
        clocks.create_group(name).attrs.update(about)
    channels = ours.create_group("channels")
    for name, rows in b.channels.items():
        channels.create_dataset(name, data=np.array(rows, dtype=[("name", text), ("unit", text), ("factor", "<f8")]))
    ours.create_dataset("notes", data=[json.dumps(n) for n in files.notes], shape=(len(files.notes),), dtype=text)
    ours.create_dataset("about", data=json.dumps({"combined": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "missing": files.missing,
                                                  "problems": files.problems}, ensure_ascii=False), dtype=text)
    ours.attrs["complete"] = bool(files.notes) and not files.missing  # without notes nobody knows what else there was


def _put(data, a: int, rows, pool) -> None:
    """data[a:a + len(rows)] = rows. HDF5 compresses with one core. Where it does no more than gzip, several do it here: the file is the same."""
    n, plist = data.chunks[0], data.id.get_create_plist()
    filters = [plist.get_filter(i)[0] for i in range(plist.get_nfilters())]
    if data.compression != "gzip" or filters != [2, 1] or a % n or len(rows) <= n or data.chunks[1:] != data.shape[1:]:  # 2: shuffle, 1: gzip
        data[a:a + len(rows)] = rows
        return

    def pressed(k: int) -> bytes:
        block = np.ascontiguousarray(rows[k:k + n])
        if len(block) < n:
            block = np.concatenate([block, np.zeros((n - len(block), *block.shape[1:]), block.dtype)])
        return zlib.compress(block.reshape(-1).view(np.uint8).reshape(-1, block.itemsize).T.tobytes(), data.compression_opts)
    for k, piece in zip(range(0, len(rows), n), pool.map(pressed, range(0, len(rows), n))):
        data.id.write_direct_chunk((a + k, *[0] * (rows.ndim - 1)), piece)


def _bytes(group, name: str, data: bytes):
    values = np.frombuffer(data, np.uint8)
    return group.create_dataset(name, data=values, **({"compression": "gzip", "chunks": (min(len(values), 1 << 20),)} if len(values) else {}))


# ------------------------------------------------------------------ read
def _read(file):
    try:
        return foreign.open_h5(file)
    except ValueError as error:
        raise CombineError(str(error)) from None


def _originals(f):
    try:
        out = f[f"{OURS}/originals"]
    except KeyError:
        raise CombineError(f"{Path(f.filename).name} was not made by pyRIS.") from None
    if wrong := [name for name in out if not foreign.is_name(name)]:
        raise CombineError(f"{Path(f.filename).name} was not made by pyRIS, or is damaged: {', '.join(wrong)} is no name of a file.")
    return out


class _Columns:
    """The channels of a file that are in several series, together again."""

    def __init__(self, f, g):
        self._parts = [(f[c.attrs["numbers"]], c[()]) for name, c in g.items() if name.startswith("columns_")]
        first = self._parts[0][0]
        self.shape, self.chunks, self._dtype = (len(first), sum(len(c) for _, c in self._parts)), first.chunks, first.dtype

    def __len__(self) -> int:
        return self.shape[0]

    def __getitem__(self, some):
        rows = [(data[some], columns) for data, columns in self._parts]
        out = np.empty((len(rows[0][0]), self.shape[1]), self._dtype)
        for values, columns in rows:
            out[:, columns] = values
        return out


def _pieces(f, g):
    """The bytes of an original."""
    if g.attrs["kept"] == WHOLE:
        yield g[()].tobytes()
        return
    if g.attrs["kept"] == PHOTONS:
        yield from photons.pieces(f, g, wait)
        return
    data = _Columns(f, g) if "columns_0" in g else f[g.attrs["numbers"]]
    lay = Layout(np.dtype(g.attrs["dtype"]), data.shape[:0:-1], len(data), int(g.attrs["head"]), int(g.attrs["lead"]), g["offsets"][()] if "offsets" in g else None)
    chunk = data.chunks[0]
    yield from put_together(data, g["rest"][()], lay, chunk * max(1, AT_ONCE // (chunk * lay.size)), wait)


@dataclass
class Checked:
    """An original as it comes out of the combined file now, compared with what it was."""
    name: str
    bytes: int
    kept: str
    before: dict  # its checksums when the file was made
    now: dict | None  # None: it does not come out, or it is beside the file and is not there
    apart: Path | None = None  # the separate file, if there is one beside the combined one and it was compared too
    apart_now: dict | None = None
    apart_was: tuple = ()  # its size and time when it was read

    @property
    def right(self) -> bool:
        return bool(self.before) and self.now is not None and all(self.now[kind] == value for kind, value in self.before.items()) \
            and (self.apart is None or self.apart_now == self.now)

    def __str__(self) -> str:
        sums = "  ".join(f"{checksums.KINDS[kind]} {value}" for kind, value in (self.now or self.before).items())
        what = "same" if self.right else "MISSING" if self.now is None and self.kept in (BESIDE, LEFT) else "DIFFERENT"
        where = "" if self.apart is None else ", the separate file too" if self.right else ", compared with the separate file"
        return f"{what}{where}  {self.name}  {self.bytes:,} bytes  {sums}"


def examine(file, choice: str = "", videos: bool = True, apart: bool = False):
    """Checked for each original, one after the other. choice: these checksums, beside those that are in the file. videos: also what is beside it, not in it.
    apart: compare the separate files beside it too."""
    import hdf5plugin  # noqa: F401  registers the zstd filter
    file, more = Path(file), checksums.kinds_of(choice) if choice else ()
    with _read(file) as f:
        for name, g in _originals(f).items():
            keep, before = g.attrs["kept"], checksums.told(g.attrs)
            kinds, now, path = dict.fromkeys((*before, *more)), None, file.with_name(name)
            out = Checked(name, int(g.attrs["bytes"]), keep, before, None)
            if keep in (BESIDE, LEFT):
                if keep == LEFT and not path.is_file():
                    path = file.parent / g.attrs.get("at", name)
                if not videos or keep == LEFT and not path.is_file():  # the images may be deleted by now
                    continue
                if path.is_file():
                    out.now = checksums.all_of(path, kinds, wait)
                yield out
                continue
            h = checksums.Several(kinds)
            try:
                for piece in _pieces(f, g):
                    h.update(piece)
                now = h.sums()
            except (OSError, ValueError, KeyError):  # damaged
                pass
            out.now = now
            if apart and path.is_file():
                s = path.stat()
                out.apart, out.apart_was, out.apart_now = path, (s.st_size, s.st_mtime_ns), checksums.all_of(path, kinds, wait)
            yield out


def how_many(file) -> int:
    """Originals that a file has or names."""
    with _read(file) as f:
        return len(_originals(f))


def check(file, videos: bool = True) -> dict[str, bool]:
    """Of each original: whether it comes out of the file as it was."""
    return {c.name: c.right for c in examine(file, videos=videos)}


def write_log(file, lines) -> Path:
    """Adds a check to the log beside a combined file, which is called as its recording."""
    path = Path(file).with_name(Path(file).stem + LOG)
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join((f"{datetime.datetime.now().astimezone().isoformat(sep=' ', timespec='seconds')}  {Path(file).name}", *map(str, lines), "", "")))
    return path


def restore(file, folder, say=print) -> list[Path]:
    """Every original as a file of its own again. Never over one that is there. A video is beside the .h5 already."""
    import hdf5plugin  # noqa: F401
    folder, out = Path(folder), []
    folder.mkdir(parents=True, exist_ok=True)
    with _read(file) as f:
        originals = _originals(f)
        if there := [n for n, g in originals.items() if g.attrs["kept"] not in (BESIDE, LEFT) and (folder / n).exists()]:
            raise CombineError(f"{', '.join(there)} is in {folder} already. Nothing was restored.")
        for name, g in originals.items():
            if g.attrs["kept"] in (BESIDE, LEFT):
                say(f"{name} is not in {Path(file).name}: it has stayed a file of its own")
                continue
            before = checksums.told(g.attrs)
            h, new = checksums.Several(before), folder / f"{name}.part"
            try:
                with open(new, "wb") as to:
                    for piece in _pieces(f, g):
                        h.update(piece)
                        to.write(piece)
                if not before or h.sums() != before:
                    raise CombineError(f"{name} does not come out of {Path(file).name} as it was: the file is damaged.")
                os.utime(new, (g.attrs["modified"],) * 2)
                replace(new, folder / name)
            finally:
                new.unlink(missing_ok=True)
            out.append(folder / name)
    return out


# ------------------------------------------------------------------ command
def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Puts all files of one recording into one .h5 file (NWB), checks it, and restores the files from it. The originals stay.")
    p.add_argument("recording", help="its name, such as S1-T350012, or one of its files; with --check and --restore the .h5 file")
    p.add_argument("folders", nargs="*", help="where its files are, on all computers")
    p.add_argument("--out", help="folder for the .h5 file, or for the files that are restored")
    p.add_argument("--images", action="store_true", help="put the .wid and .bin files into it too. Without this they stay as they are")
    p.add_argument("--nwb", action="store_true", help="with these images, and .nwb as its ending: for the programs of other laboratories")
    p.add_argument("--codec", default="gzip", choices=["gzip", "zstd"], help="for images. zstd is faster, and MATLAB needs a plugin for it")
    p.add_argument("--checksum", default=checksums.USUAL, choices=list(checksums.CHOICES), help="beside the one that is in the note of a file. With --check: also of files that have none of this kind yet")
    p.add_argument("--level", type=int, default=1)
    p.add_argument("--notes", help="folder with the notes of the programs, if it is not the one in rigs/lab.yaml")
    p.add_argument("--again", action="store_true", help="make it again, although it is there")
    p.add_argument("--check", action="store_true", help="can every original still be made of this .h5 file?")
    p.add_argument("--restore", action="store_true", help="make the original files of this .h5 file")
    a = p.parse_args(argv)
    _set_low_priority()
    began, path = time.time(), Path(a.recording)
    try:
        if a.check:
            lines = []
            for c in examine(path, a.checksum, apart=True):
                lines.append(c)
                print(c)
            print(f"Log: {write_log(path, ['Checked again', *lines])}")
            return 0 if lines and all(c.right for c in lines) else 1
        if a.restore:
            for made in restore(path, a.out or path.parent):
                print(made)
            return 0
        file = path.is_file()
        base = base_of(path.name) if file else a.recording
        folders = [*([path.parent] if file else []), *map(Path, a.folders)]
        made = combine(base, folders, a.out, _noted(base, a.notes), a.codec, a.level, a.again, images=a.images or a.nwb, ending=".nwb" if a.nwb else ".h5",
                       checksum=a.checksum, log=print)
        size = sum(o["bytes"] for o in _about(made))
        print(f"{made}: {made.stat().st_size / 1e6:.1f} MB for {size / 1e6:.1f} MB of originals, checked ({time.time() - began:.0f} s)")
        return 0
    except (CombineError, OSError) as error:
        print(error, file=sys.stderr)
        return 1


def _noted(base: str, folder) -> list[dict]:
    top, number = Path(folder) if folder else notes.shared_folder()[0], stack_id_of(base)
    if top is None or number is None:
        return []
    try:
        return notes.read(top, number)
    except ValueError as error:
        raise CombineError(str(error)) from None


def _about(file) -> list[dict]:
    with _read(file) as f:
        return [dict(g.attrs) for g in _originals(f).values() if g.attrs["kept"] not in (BESIDE, LEFT)]


if __name__ == "__main__":
    raise SystemExit(main())
