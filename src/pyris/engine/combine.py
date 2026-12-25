"""All files of one recording, from all computers, in one .h5 file with the layout of NWB (Neurodata Without Borders). Started by hand:

    pyris-combine S1-T350012 <folder> <folder> ...    makes S1-T350012.h5 in the first of these folders
    pyris-combine --check S1-T350012.h5               every original can still be made of it, byte for byte
    pyris-combine --restore S1-T350012.h5 --out <folder>

The recording is still made in the formats of each program, and the originals stay as they are: nothing here writes into them or deletes them.

What is in the file
  acquisition/    images, signals, videos (a link: the .avi stays beside the .h5, because it is compressed already), digital inputs
  stimulus/       the pulses that were given
  general/        mouse and experimenter, if the files say them
  general/pyris/  what NWB has no place for:
    originals/<name>  every file. Small ones as they are. Of a large one only what is not in `acquisition`: `rest` holds the bytes between
                      its numbers (headers, the end of a frame that was cut off), the attributes say where the numbers go. bytes, blake2b: of the original
    clocks/<name>     how the times of a signal were found: its own rate, by how much it was stretched, and in words
    channels/<name>   names, units and factors of the channels of a signal
    notes             what the programs said about it, see notes.py
    about             JSON: when it was combined, what is missing, problems

Time 0 is the start trigger, by the clock of the images. What was recorded before it has times below 0. Nothing is resampled: each signal keeps its
samples, and its rate says what the clock of the images found. See ephys/trace.py.

The file is made under the name .h5.partial, read again and compared with the originals, and only then gets its name.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import datetime
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import uuid
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import helpers, notes
from .auxrec.lvdfile import HEAD, read_head
from .behaviour.eyefile import META, open_eye
from .behaviour.film import Camera, Video
from .compression import _filter_kwargs, _set_low_priority, h5_to_wid
from .ephys.trace import Board, Fibers, Lights, Recorder
from .files import stack_id_of
from .playback import FIBER_H5, open_movie
from .recorded import base_of, everything, files_of
from .savefile import replace
from .twophoton.binfile import HEADER as BIN_HEADER
from .widfile import HEADER as WID_HEADER

MISSING = "The library for NWB files is not installed. In the folder of pyRIS: uv sync --extra combine"
AT_ONCE = 32 * 1024 * 1024  # bytes that are read and compressed at once
RAW = re.compile(r"\.(wid|bin|tif|lvd|dat|eye\w*|avi)$|_aux\.h5$", re.IGNORECASE)  # data that nobody changes after the recording
OURS = "general/pyris"
SI = {"V": (1.0, "volts"), "mV": (1e-3, "volts"), "uV": (1e-6, "volts"), "µV": (1e-6, "volts"), "pA": (1e-12, "amperes"), "nA": (1e-9, "amperes")}
WHOLE, ARRAY, BESIDE = "whole", "array", "beside"  # how an original is kept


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


def layout_of(path: Path) -> Layout | None:
    """None: a file that is kept as it is. ValueError, OSError: it is damaged, or of a kind that is not known."""
    end, size = path.suffix.lower(), path.stat().st_size
    if end == ".wid":
        with open(path, "rb") as f:
            w, h = WID_HEADER.unpack(_exactly(f, WID_HEADER.size))
        out = Layout(np.dtype("<u2"), (h, w), 0, 0, WID_HEADER.size)
    elif end == ".bin":
        with open(path, "rb") as f:
            out = Layout(np.dtype("<i2"), BIN_HEADER.unpack(_exactly(f, BIN_HEADER.size)), 0, BIN_HEADER.size)
    elif end == ".tif":
        return _tif(path)
    elif end == ".lvd":
        out = Layout(np.dtype(">f8"), (read_head(path)[1],), 0, HEAD)
    elif end == ".dat":
        out = Layout(np.dtype("<i2"), (Board(path.with_suffix(".oebin")).count,), 0)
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


def put_together(data, rest: np.ndarray, lay: Layout, step: int, between=lambda: None):
    """The bytes of the original, piece by piece. data: the dataset with all its rows."""
    def back(a, b) -> np.ndarray:
        rows = np.ascontiguousarray(data[a:b])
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
    blake2b: str
    bytes: int
    source: str = ""  # who has recorded it, from the notes
    layout: Layout | None = None
    series: str = ""  # where its numbers are
    keep: str = WHOLE


@dataclass
class Files:
    base: str
    originals: dict[str, Original] = field(default_factory=dict)  # by name
    notes: list[dict] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def _is_combined(base: str, name: str) -> bool:
    return name.lower() in (f"{base}.h5".lower(), f"{base}.h5.partial".lower())


def collect(base: str, folders, noted: list[dict], temp: Path, say=print) -> Files:
    """Every file of the recording in these folders, compared with what the programs have noted. temp: for a .wid that is there only as its compressed copy."""
    out, folders = Files(base, notes=noted), [Path(f) for f in folders]
    for f in folders:
        if not f.is_dir():
            raise CombineError(f"There is no folder {f}.")
    told = {f["name"]: (n, f) for n in noted for f in n.get("files") or ()}
    paths = [p for p in files_of(base, folders) if not _is_combined(base, p.name) and p.suffix not in (".partial", ".done", ".tmp")]
    names = {p.name for p in paths}
    for name in told.keys() - names:  # in a folder of another computer that can be reached from here, or without its stack ID in the name
        paths += [p for p in dict.fromkeys(Path(f) / name for f in (*folders, told[name][1].get("folder") or ".")) if p.is_file()][:1]
    places: dict[str, list[Path]] = {}
    for p in paths:
        if p.suffix == ".h5" and not p.name.endswith(FIBER_H5):  # the compressed copy of a .wid
            wid = p.with_suffix(".wid").name
            if wid in names:
                continue
            say(f"{p.name} is unpacked: its .wid is not there")
            p = h5_to_wid(p, temp / wid)
        places.setdefault(p.name, []).append(p)
    for name, found in sorted(places.items()):
        sums = {}
        for p in found:
            sums.setdefault(notes.checksum(p, wait), p)
        if len(sums) > 1:
            raise CombineError(f"There are two different files with the name {name}: {' and '.join(str(p) for p in sums.values())}. "
                               "Find out which one belongs to this recording, and leave the folder of the other one out.")
        (digest, path), = sums.items()
        note, about = told.get(name, ({}, {}))
        if about.get("blake2b") not in (None, digest):
            words = f"{path} is not the file that {note['setup']} has recorded: its content has changed since then"
            if RAW.search(name):
                raise CombineError(f"{words}. Nothing was combined.")
            out.problems.append(words)
        out.originals[name] = Original(path, digest, path.stat().st_size, " ".join(note[k] for k in ("setup", "kind") if k in note))
    if not out.originals:
        raise CombineError(f"There are no files of {base} in {', '.join(map(str, folders))}.")
    out.missing = _missing(out, told)
    return out


def _missing(files: Files, told) -> list[str]:
    out = [f"{name}, recorded by {note['setup']}" for name, (note, _) in sorted(told.items())
           if name not in files.originals and not (name.endswith(".h5") and Path(name).with_suffix(".wid").name in files.originals)]
    out += [f"{n['setup']} ({n['kind']}) began to record and has not said that its files are complete" for n in files.notes if not n.get("finished")]
    there = {n["kind"] for n in files.notes}
    there |= {kind for kind, end in (("auxiliary", ".lvd"), ("ephys", ".oebin"), ("camera", ".avi")) if any(n.endswith(end) for n in files.originals)}
    expected = {(e["kind"], e["setup"]) for n in files.notes for e in n.get("expects") or ()}
    return out + [f"{setup} ({kind}) belongs to this setup, and there is nothing of it" for kind, setup in sorted(expected) if kind not in there]


# ------------------------------------------------------------------ the parts of the NWB file
class _Build:
    """Everything that is known about the recording, put into an NWBFile. The numbers of the large files are filled in later."""

    def __init__(self, files: Files, codec: str, level: int):
        import pynwb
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
        if (lvd := self.at.get(f"{self.base}.lvd")) and lvd.stat().st_size >= HEAD:
            texts.append(f"{np.fromfile(lvd, '>f8', 4)[2]:.0f}")
        texts += [self._json(name[len(self.base):]).get("started") for name in self.at if name.endswith(".json")]
        for text in filter(None, texts):
            for read in (datetime.datetime.fromisoformat, lambda t: datetime.datetime.strptime(t, "%Y%m%d%H%M%S")):
                with contextlib.suppress(ValueError, TypeError):
                    return read(text).astimezone(), True  # without a time zone it is the one of this computer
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
    def _empty(self, name: str, original: Original, images: bool):
        """A place for the numbers of a file."""
        from hdmf.backends.hdf5.h5_utils import H5DataIO
        lay = original.layout
        chunk = min(lay.rows, max(1, (512 if images else 1024) * 1024 // lay.size))
        self.steps[name] = chunk if lay.offsets is not None else chunk * max(1, AT_ONCE // (chunk * lay.size))
        original.series, original.keep = f"acquisition/{name}/data", ARRAY
        return H5DataIO(shape=(lay.rows, *lay.shape), dtype=lay.kept, chunks=(chunk, *lay.shape), **({**self.images, "allow_plugin_filters": True} if images else self.signals))

    def _small(self, values):
        from hdmf.backends.hdf5.h5_utils import H5DataIO
        values = np.asarray(values)
        return H5DataIO(values, compression="gzip", shuffle=True) if values.size else values

    def movies(self) -> float | None:
        """The images of the imaging computer. Returns how long they lasted."""
        ophys, lasted = self.nwb.ophys, []
        channels = {c.get("suffix"): c for c in self.meta.get("channels") or () if isinstance(c, dict)}
        for name, o in self.files.originals.items():
            end = o.path.suffix.lower()
            if end not in (".wid", ".bin", ".tif") or o.layout is None:
                continue
            suffix = name[len(self.base):-len(end)].strip("_")
            try:
                movie = open_movie(o.path)
                fps, layers = movie.fps, getattr(movie, "layers", 1)
                self.files.problems += movie.problems
            except (ValueError, OSError, KeyError) as error:
                self.files.problems.append(f"{name}: {error}")
                fps, layers = None, 1
            if fps:
                lasted.append(o.layout.rows / layers / fps)
            kind = {".wid": "widefield", ".bin": "twophoton", ".tif": "fibers"}[end]
            called = self._name(f"{kind}_{suffix}" if suffix else kind)
            nm = re.search(r"([3-9]\d\d)$", suffix)
            light = (channels.get(suffix) or {}).get("led_name")
            plane = self.file.create_imaging_plane(
                name=f"{called}_plane", device=self._device("microscope"), description=f"Channel {suffix or 'of the camera'}" + (f", light: {light}" if light else ""),
                optical_channel=ophys.OpticalChannel(name=suffix or "camera", description="As in the name of the file", emission_lambda=float(nm[1]) if nm else np.nan),
                excitation_lambda=np.nan, indicator="not known", location="not known")
            words = "Images as they were recorded [image, line, pixel of a line]"
            if layers > 1:
                words += f". The images of {layers} layers follow each other: layer 1, 2, ... {layers}, 1, 2, ..."
            if skip := getattr(movie, "skip", 0) if fps else 0:
                words += f". The first {skip} lines of each are not part of the image (the scanner flies back)"
            make = ophys.TwoPhotonSeries if end == ".bin" else ophys.OnePhotonSeries
            self.file.add_acquisition(make(name=called, description=words, data=self._empty(called, o, True), imaging_plane=plane, unit="counts",
                                           starting_time=0.0, rate=float(fps * layers) if fps else 1.0))
            self.clocks[called] = {"words": "This is the clock of the recording: the first image begins with the start trigger" if fps else
                                   "No file says how fast the images were taken: 1 image counts as 1 s", "own_rate_hz": float(fps * layers) if fps else 0.0,
                                   "stretch": 1.0, "lined_up": bool(fps)}
        return max(lasted, default=None)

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

    def sources(self, found) -> None:
        for s in found.sources:
            o = self.files.originals.get(s.path.name)
            if isinstance(s, (Board, Recorder)) and o is not None and o.layout is not None:
                recorder = isinstance(s, Recorder)
                self._signal("auxiliary" if recorder else s.kind, s, o, "Auxiliary recorder" if recorder else f"Raw data of the {s.kind}")
            elif isinstance(s, Fibers):
                self._signal("fiber_traces", s, s.data(), "Mean of each fiber in each image")
            elif isinstance(s, Lights):
                self._lights(s)
            elif isinstance(s, Camera):
                self._camera(s)

    def _lights(self, s) -> None:
        """Fibre photometry: every pulse of light, as in its table."""
        with open(s.path, encoding="utf-8", newline="") as f:
            rows = [(r["light"], float(r["time_s"]), float(r["volts"])) for r in csv.DictReader(f)]
        r = s._recorder
        begin = r.start / r.rate if r else 0.0  # its times count from the first sample
        for light in dict.fromkeys(r[0] for r in rows):
            t, v = np.array([row[1:] for row in rows if row[0] == light]).T
            name = self._name(f"photometry_{light}")
            self.file.add_acquisition(self.nwb.TimeSeries(name=name, description=f"Detector during each pulse of {light}, without the dark value", unit="volts",
                                                          data=self._small(v), timestamps=self._small((t - begin) * s.stretch)))
            self._clock(name, s)

    def _camera(self, s) -> None:
        word = "eye" if s.kind == "Camera" else s.kind.removeprefix("Camera ")
        if s.film is not None and (o := self.files.originals.get(s.film.path.name)) is not None:
            name = self._name(f"camera_{word}")
            how = {"name": name, "unit": "counts"}
            if isinstance(s.film, Video):
                o.keep = BESIDE
                at = s.film._at
                self.file.add_acquisition(self.nwb.image.ImageSeries(
                    **how, description="Behaviour camera. The video is beside this file" + (", and there are no times of its images" if at is None else ""), format="external",
                    external_file=[f"./{o.path.name}"], starting_frame=[0],
                    **({"starting_time": 0.0, "rate": 30.0} if at is None else {"timestamps": self._small(at * s.stretch)})))
            elif o.layout is not None:
                at = open_eye(o.path)["meta"][:, 0] / 1000
                self.file.add_acquisition(self.nwb.image.ImageSeries(**how, description="Behaviour camera [image, line, pixel of a line]", format="raw",
                                                                     data=self._empty(name, o, True), timestamps=self._small(at * s.stretch)))
            self._clock(name, s)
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
def combine(base: str, folders, out=None, noted=(), codec: str = "zstd", level: int = 1, again: bool = False, say=print) -> Path:
    """Makes <out>/<base>.h5 and returns it. out: the first of the folders, if nothing is given. noted: from notes.read(). again: one that is there already
    is replaced, if everything in it is still there. Raises CombineError."""
    pynwb = library()
    import h5py
    if not folders:
        raise CombineError("Say in which folders the files are.")
    if stack_id_of(base) is None:
        raise CombineError(f"{base} has no stack ID in its name, so nobody knows which files belong together. Give its files the name of their recording first.")
    folder = Path(out or folders[0])
    final = folder / f"{base}.h5"
    if final.exists() and not again:
        raise CombineError(f"{final} is there already. With --again it is made again.")
    part = final.with_name(final.name + ".partial")
    with tempfile.TemporaryDirectory(prefix="pyris-combine-", dir=folder) as temp, warnings.catch_warnings():
        warnings.filterwarnings("ignore", module=r"(hdmf|pynwb)\b.*")
        warnings.filterwarnings("ignore", message=".*(compression may not be available|does not end with|\\.nwb).*")
        files = collect(base, folders, list(noted), Path(temp), say)
        total = sum(o.bytes for o in files.originals.values())
        if (free := shutil.disk_usage(folder).free) < 1.05 * total + 1e8:
            raise CombineError(f"The disk of {folder} has {free / 1e9:.1f} GB free, up to {total / 1e9:.1f} GB are needed.")
        if final.exists():
            _nothing_lost(final, files)
        for name, o in files.originals.items():
            try:
                o.layout = layout_of(o.path)
            except (ValueError, OSError) as error:
                files.problems.append(f"{name} is kept only as it is: {error}")
        b = _Build(files, codec, level)
        seconds = b.movies()
        found = everything(base, list(dict.fromkeys(o.path.parent for o in files.originals.values())), seconds=seconds)
        files.problems += found.problems
        b.sources(found)
        b.moments(found.stim, b.file.add_stimulus, "")
        b.moments(found.events, b.file.add_acquisition, "")
        for name, o in files.originals.items():  # nothing else has said what it is
            if o.path.suffix.lower() == ".avi":
                o.keep = BESIDE
        try:
            with h5py.File(part, "w", libver=("earliest", "v110")) as f, pynwb.NWBHDF5IO(file=f, mode="w") as io:
                io.write(b.file)
                _fill(f, files, b, say)
            say("Compare it with the originals")
            if wrong := [name for name, right in check(part, videos=False).items() if not right]:
                raise CombineError(f"{', '.join(wrong)} would not come out of it as it was. The originals are untouched, and no file was made.")
            for name, o in files.originals.items():
                if o.keep == BESIDE:
                    _beside(o, folder / name)
            replace(part, final)
        finally:
            part.unlink(missing_ok=True)
    for text in files.missing:
        say(f"Not in it: {text}")
    for text in files.problems:
        say(f"Note: {text}")
    return final


def _nothing_lost(old: Path, files: Files) -> None:
    """The file that is replaced may be the only place where an original still is."""
    import h5py
    with h5py.File(old, "r") as f:
        if f"{OURS}/originals" not in f:
            raise CombineError(f"{old} was not made by this program. It stays as it is.")
        gone = [name for name, d in f[f"{OURS}/originals"].items()
                if name not in files.originals or RAW.search(name) and files.originals[name].blake2b != d.attrs["blake2b"]]
    if gone:
        raise CombineError(f"{old} holds what is not in these folders any more: {', '.join(gone)}. It stays as it is. Restore them first, or name their folder too.")


def _beside(o: Original, to: Path) -> None:
    """A video goes into the folder of the .h5, which only has its name."""
    if to.exists():
        if to.stat().st_size != o.bytes or notes.checksum(to, wait) != o.blake2b:
            raise CombineError(f"There is another file {to} already.")
        return
    new = to.with_name(to.name + ".part")
    try:
        shutil.copy2(o.path, new)
        if notes.checksum(new, wait) != o.blake2b:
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
            lay, g, data = o.layout, kept.create_group(name), f[o.series]

            def put(a, rows, data=data):
                data[a:a + len(rows)] = rows
            rest = take_apart(o.path, lay, put, b.steps[data.name.split("/")[-2]], wait)
            _bytes(g, "rest", rest)
            g.attrs.update(numbers=f"/{o.series}", dtype=lay.dtype.str, head=lay.head, lead=lay.lead)
            if lay.offsets is not None:
                g.create_dataset("offsets", data=lay.offsets, compression="gzip", shuffle=True)
        elif o.keep == BESIDE:
            g = kept.create_group(name)
        else:
            g = _bytes(kept, name, o.path.read_bytes())
        g.attrs.update(kept=o.keep, bytes=o.bytes, blake2b=o.blake2b, recorded_by=o.source, modified=o.path.stat().st_mtime)
    clocks = ours.create_group("clocks")
    for name, about in b.clocks.items():
        clocks.create_group(name).attrs.update(about)
    channels = ours.create_group("channels")
    for name, rows in b.channels.items():
        channels.create_dataset(name, data=np.array(rows, dtype=[("name", text), ("unit", text), ("factor", "<f8")]))
    ours.create_dataset("notes", data=[json.dumps(n) for n in files.notes], shape=(len(files.notes),), dtype=text)
    ours.create_dataset("about", data=json.dumps({"combined": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "missing": files.missing,
                                                  "problems": files.problems}, ensure_ascii=False), dtype=text)
    ours.attrs["complete"] = not files.missing


def _bytes(group, name: str, data: bytes):
    values = np.frombuffer(data, np.uint8)
    return group.create_dataset(name, data=values, **({"compression": "gzip", "chunks": (min(len(values), 1 << 20),)} if len(values) else {}))


# ------------------------------------------------------------------ read
def _originals(f):
    try:
        return f[f"{OURS}/originals"]
    except KeyError:
        raise CombineError(f"{Path(f.filename).name} was not made by pyris-combine.") from None


def _pieces(f, g):
    """The bytes of an original."""
    if g.attrs["kept"] == WHOLE:
        yield g[()].tobytes()
        return
    data = f[g.attrs["numbers"]]
    lay = Layout(np.dtype(g.attrs["dtype"]), data.shape[1:], len(data), int(g.attrs["head"]), int(g.attrs["lead"]), g["offsets"][()] if "offsets" in g else None)
    chunk = data.chunks[0]
    yield from put_together(data, g["rest"][()], lay, chunk * max(1, AT_ONCE // (chunk * lay.size)), wait)


def check(file, videos: bool = True) -> dict[str, bool]:
    """Of each original: whether it comes out of the file as it was. videos: also those beside it."""
    import h5py
    import hdf5plugin  # noqa: F401  registers the zstd filter
    out = {}
    with h5py.File(file, "r") as f:
        for name, g in _originals(f).items():
            if g.attrs["kept"] == BESIDE:
                if videos:
                    path = Path(file).with_name(name)
                    out[name] = path.is_file() and notes.checksum(path, wait) == g.attrs["blake2b"]
                continue
            h = hashlib.blake2b(digest_size=20)
            try:
                for piece in _pieces(f, g):
                    h.update(piece)
                out[name] = h.hexdigest() == g.attrs["blake2b"]
            except (OSError, ValueError, KeyError):  # damaged
                out[name] = False
    return out


def restore(file, folder, say=print) -> list[Path]:
    """Every original as a file of its own again. Never over one that is there. A video is beside the .h5 already."""
    import h5py
    import hdf5plugin  # noqa: F401
    folder, out = Path(folder), []
    folder.mkdir(parents=True, exist_ok=True)
    with h5py.File(file, "r") as f:
        originals = _originals(f)
        if there := [n for n, g in originals.items() if g.attrs["kept"] != BESIDE and (folder / n).exists()]:
            raise CombineError(f"{', '.join(there)} is in {folder} already. Nothing was restored.")
        for name, g in originals.items():
            if g.attrs["kept"] == BESIDE:
                say(f"{name}: a file beside {Path(file).name}")
                continue
            h, new = hashlib.blake2b(digest_size=20), folder / f"{name}.part"
            try:
                with open(new, "wb") as to:
                    for piece in _pieces(f, g):
                        h.update(piece)
                        to.write(piece)
                if h.hexdigest() != g.attrs["blake2b"]:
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
    p.add_argument("--codec", default="zstd", choices=["zstd", "gzip"], help="for the images. gzip needs nothing in MATLAB, and is slower")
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
            got = check(path)
            for name, right in got.items():
                print(f"{'as it was' if right else 'DAMAGED OR MISSING'}  {name}")
            return 0 if all(got.values()) else 1
        if a.restore:
            for made in restore(path, a.out or path.parent):
                print(made)
            return 0
        file = path.is_file()
        base = base_of(path.name) if file else a.recording
        folders = [*([path.parent] if file else []), *map(Path, a.folders)]
        made = combine(base, folders, a.out, _noted(base, a.notes), a.codec, a.level, a.again)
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
    import h5py
    with h5py.File(file, "r") as f:
        return [dict(g.attrs) for g in _originals(f).values() if g.attrs["kept"] != BESIDE]


if __name__ == "__main__":
    raise SystemExit(main())
