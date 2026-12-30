"""The movie of one channel, recorded straight into an NWB file (Neurodata Without Borders) that needs no other file beside it.

An HDF5 file that is being written by the HDF5 library cannot be read any more if the program is killed. So the library does nothing during the recording:

  before     the file is made whole, with all settings and room for all planned images, and closed. Where each image goes is noted
  recording  each image is written to its place as plain bytes, as into a .wid, and nothing else by that thread. Another one notes about every second how many
             there are (general/pyris/images_written): to write that after each image would hold up the images while the system brings the same place to the disk
  after      the room that is not used is given back, and what is only known now is added to the settings

So the file can be opened at any moment. After a kill it has its planned length, and what was not written is zero: complete() finds the last image and ends such a file.
Until it is closed there is a small file beside it (.nwb.places) with the place of each image: with it the images are found even if the inside of the file is damaged.

  acquisition/<channel>/data      [image, line, pixel], as the camera gives them. One piece for each image, not compressed
  general/pyris/settings          attributes: what the .wii says of a .wid, or the .ini of a .bin
  general/pyris/frames            only if images were lost: a list for each column of the _frames.csv, one value per image. `blank` is 1 where there was none

NWB has its images as [image, x, y]. To swap lines and pixels of each image would cost about a third of the speed at the disk, so that is not done during the recording:
the dimensions of `data` are labelled (AXES) and its description says it. A program that does not look there shows the images mirrored at their diagonal. The file of the
whole recording (combine.py) is made afterwards, and has them as NWB wants.
"""

from __future__ import annotations

import datetime
import json
import os
import socket
import threading
import time
import uuid
from pathlib import Path

import numpy as np

from . import foreign

OURS, SETTINGS, WRITTEN, FRAMES = "general/pyris", "general/pyris/settings", "general/pyris/images_written", "general/pyris/frames"
WIDEFIELD, TWO_PHOTON = "<u2", "<i2"  # the numbers of their images
PLACES = ".places"  # added to the name of the file while it is open
NOTE_S = 1.0  # so often it is noted how many images there are
AXES = ("image", "line", "pixel")  # labels of the dimensions


def make(path: Path, channel: str, frame_shape, images: int, fps: float, settings: dict,
         dtype: str = WIDEFIELD) -> tuple[list[int], int]:
    """The whole file, without its images. Returns the place of each image and that of their number, in bytes from the beginning."""
    import h5py
    from hdmf.backends.hdf5.h5_utils import H5DataIO
    from pynwb import NWBHDF5IO, NWBFile, ophys
    if path.exists():
        raise FileExistsError(f"{path.name} is there already")
    n_lines, line_length = frame_shape
    f = NWBFile(session_description=f"Recording {path.stem}", identifier=f"{path.stem} {uuid.uuid4()}",
                session_start_time=datetime.datetime.now().astimezone())  # put right by complete()
    nm = "".join(c for c in channel if c.isdigit())
    light = float(nm) if len(nm) == 3 else np.nan
    device = f.create_device(name="microscope")
    plane = f.create_imaging_plane(name=f"{channel}_plane", device=device, description=f"Channel {channel}", excitation_lambda=np.nan, indicator="not known",
                                   location="not known", imaging_rate=float(fps),
                                   optical_channel=ophys.OpticalChannel(name=channel, description="As in the name of the file", emission_lambda=light))
    empty = H5DataIO(shape=(1, n_lines, line_length), dtype=np.dtype(dtype), chunks=(1, n_lines, line_length))
    scanned = dtype == TWO_PHOTON
    two = scanned and str(settings.get("pyris.excitation_photons")) != "1"
    f.add_acquisition((ophys.TwoPhotonSeries if two else ophys.OnePhotonSeries)(name=channel, data=empty, imaging_plane=plane, unit="counts", rate=float(fps), starting_time=0.0,
                                            description=f"Raw images of the {'scanner' if scanned else 'camera'}, stored as [image, line, pixel]"))
    with NWBHDF5IO(str(path), "x") as io:
        io.write(f)
    # the list of the places gets one block in front of the images: parts of it between them would keep the room that is not used
    with h5py.File(path, "r+", meta_block_size=200 * images + 1_000_000) as h:
        name = f"acquisition/{channel}/data"
        about = dict(h[name].attrs)
        del h[name]
        kept = h.require_group(SETTINGS)
        for k, v in {**settings, "Images_per_second": fps}.items():
            kept.attrs[k] = str(v)
        how = h5py.h5p.create(h5py.h5p.DATASET_CREATE)
        how.set_layout(h5py.h5d.CONTIGUOUS)
        how.set_alloc_time(h5py.h5d.ALLOC_TIME_EARLY)
        count = h5py.Dataset(h5py.h5d.create(h.id, WRITTEN.encode(), h5py.h5t.STD_I64LE, h5py.h5s.create_simple((1,)), how))
        count[0] = 0
        # all pieces get their place at once, and nothing is written into them
        how = h5py.h5p.create(h5py.h5p.DATASET_CREATE)
        how.set_chunk((1, n_lines, line_length))
        how.set_alloc_time(h5py.h5d.ALLOC_TIME_EARLY)
        how.set_fill_time(h5py.h5d.FILL_TIME_NEVER)
        space = h5py.h5s.create_simple((0, n_lines, line_length), (h5py.h5s.UNLIMITED, n_lines, line_length))
        data = h5py.Dataset(h5py.h5d.create(h.id, name.encode(), h5py.h5t.STD_I16LE if two else h5py.h5t.STD_U16LE, space, how))
        for k, v in about.items():
            data.attrs[k] = v
        for i, axis in enumerate(AXES):
            data.dims[i].label = axis
        h.flush()
        data.resize(images, 0)  # last: nothing may stand behind the images, or the room that is not used cannot be given back
        places: dict[int, int] = {}
        data.id.chunk_iter(lambda piece: places.__setitem__(piece.chunk_offset[0], piece.byte_offset))
        h.flush()
        number_at = count.id.get_offset()
    if len(places) != images or number_at is None:
        raise RuntimeError(f"{path.name}: no room could be made for {images} images")
    return [places[i] for i in range(images)], number_at


class NwbWriter:
    """write(frame), frames, close(wait_for_disk), as a WidWriter. finish(settings) after close: what is only known at the end.
    If there are more images than planned it goes on in another file, <name>_2.nwb: the recording never waits for the HDF5 library to make room."""

    def __init__(self, path, channel: str, frame_shape, images: int, fps: float, settings: dict | None = None, dtype: str = WIDEFIELD):
        self.path, self.channel, self.shape, self.dtype = Path(path), channel, tuple(frame_shape), dtype
        self.planned, self.fps, self.settings = max(1, int(images)), float(fps), dict(settings or {})
        self.frames = 0  # in all files
        self.files: list[list] = []  # [path, images in it, when the first one came]
        self._f = None
        self._over = threading.Event()
        self._noter = None
        self._open(self.path)

    def _open(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        extra = {"First_frame_in_movie": self.frames} if self.files else {}
        self._places, self._number_at = make(path, self.channel, self.shape, self.planned, self.fps, {**self.settings, **extra}, self.dtype)
        beside(path).write_text(json.dumps({"computer": socket.gethostname().lower(), "shape": self.shape, "dtype": self.dtype, "channel": self.channel, "fps": self.fps,
                                            "number_at": self._number_at, "settings": {k: str(v) for k, v in self.settings.items()}, "places": self._places}))
        self._f = open(path, "r+b", buffering=0)
        os.fsync(self._f.fileno())  # the inside of the file is on the disk before the first image
        self.files.append(now := [path, 0, None])
        self._over = threading.Event()
        self._noter = threading.Thread(target=self._note, args=(path, self._number_at, now, self._over), name="images written", daemon=True)
        self._noter.start()

    @staticmethod
    def _note(path: Path, at: int, now: list, over: threading.Event) -> None:
        try:
            with open(path, "r+b", buffering=0) as f:
                last = 0
                while not over.wait(NOTE_S):
                    if now[1] != last:
                        last = now[1]
                        f.seek(at)
                        f.write(last.to_bytes(8, "little"))
        except OSError:  # the images are found without it, only not as fast
            pass

    def write(self, frame: np.ndarray) -> None:
        if frame.shape != self.shape:
            raise ValueError(f"An image of {frame.shape[1]} x {frame.shape[0]} pixels does not belong into {self.path.name}")
        if self.files[-1][1] == len(self._places):
            self._shut(False)
            self._open(self.path.with_name(f"{self.path.stem}_{len(self.files) + 1}{self.path.suffix}"))
        now = self.files[-1]
        if not now[1]:
            now[2] = datetime.datetime.now().astimezone()
        self._put(self._places[now[1]], memoryview(np.ascontiguousarray(frame, self.dtype)).cast("B"))
        now[1] += 1
        self.frames += 1

    @property
    def can_go_on(self) -> bool:
        """For growing.Insist: an image that could not be written can be given again. Not if another file has to be made for it."""
        return self.files[-1][1] < len(self._places)

    def _put(self, at: int, data) -> None:
        try:
            if self._f is None:
                self._f = open(self.files[-1][0], "r+b", buffering=0)
            self._f.seek(at)
            done, data = 0, memoryview(data)
            while done < len(data):
                if not (n := self._f.write(data[done:])):
                    raise OSError(f"{self.path.name}: the disk takes no more")
                done += n
        except OSError:
            f, self._f = self._f, None  # after a server was gone the handle is of no use any more
            try:
                if f is not None:
                    f.close()
            except OSError:
                pass
            raise

    def flush(self) -> None:
        pass  # nothing is held back

    def _shut(self, wait_for_disk: bool) -> None:
        self._over.set()
        if self._noter:
            self._noter.join(5)
        if self._f and not self._f.closed:
            if wait_for_disk:
                os.fsync(self._f.fileno())
            self._f.close()

    def close(self, wait_for_disk: bool = True) -> None:
        self._shut(wait_for_disk)

    def discard(self) -> None:
        """It was made ahead, and is not needed. A file with images stays."""
        self._shut(False)
        if not self.frames:
            self.path.unlink(missing_ok=True)
            beside(self.path).unlink(missing_ok=True)

    def finish(self, settings: dict, frames: dict | None = None) -> None:
        """settings: what is only known now. frames: the columns of `frames`, with a value for each image."""
        first = 0
        for path, images, started in self.files:
            own = {k: v[first:first + images] for k, v in (frames or {}).items()}
            complete(path, settings if path == self.path else {**settings, "Frames_saved": images}, images, started, own)
            first += images


class Ahead:
    """Files that are made in a thread before they are needed, because that takes a moment: the images do not wait for it."""

    def __init__(self, *makers):
        """Functions without arguments, each gives an NwbWriter."""
        self.writers, self.error = [], None
        self._thread = threading.Thread(target=self._make, args=(makers,), name="next files", daemon=True)
        self._thread.start()

    def _make(self, makers) -> None:
        try:
            for make_one in makers:
                self.writers.append(make_one())
        except Exception as error:
            self.error = error

    def take(self) -> list:
        self._thread.join()
        if self.error:
            self.discard()
            raise self.error
        return self.writers

    def discard(self) -> None:
        """The recording ended before."""
        self._thread.join()
        for w in self.writers:
            w.discard()


def takes_all_room(cfg: dict) -> bool:
    """The planned files have their room on the disk already: on Windows as soon as they are made, elsewhere image by image."""
    return os.name == "nt" and bool(cfg["storage"].get("record_nwb"))


def beside(path: Path) -> Path:
    return path.with_name(path.name + PLACES)


def settings_of(path) -> tuple[dict, bool]:
    """(the settings in this file, whether it is of a two-photon setup). Empty if it cannot be read."""
    try:
        with foreign.open_h5(path) as f:
            return {k: str(v) for k, v in f[SETTINGS].attrs.items()}, _data(f).dtype == TWO_PHOTON
    except (OSError, ValueError, KeyError, StopIteration):
        return {}, False


def _data(f):
    return next(g["data"] for g in f["acquisition"].values() if "data" in g)


def written(f) -> int:
    """How many images of this open file are real. After a kill there may be more than were noted: they are looked for."""
    data = _data(f)
    return _last(int(f[WRITTEN][0]), len(data), lambda i: bool(np.any(data[i])), float(f[SETTINGS].attrs["Images_per_second"]))


def _last(noted: int, planned: int, is_there, fps: float) -> int:
    """An image of zeros can be one that was lost: only after many of them nothing more is expected."""
    n = at = min(noted, planned)
    patience = max(200, int(10 * NOTE_S * fps))
    while at < planned and at - n < patience:
        at += 1
        if is_there(at - 1):
            n = at
    return n


def complete(path, settings: dict | None = None, images: int | None = None, started: datetime.datetime | None = None, frames: dict | None = None) -> int:
    """The end of a recording, also of one that was cut off: only the images that were written stay. images: how many, if it is known. started: when the
    first one came. frames: see NwbWriter.finish. Returns the number of images."""
    import h5py
    path = Path(path)
    with h5py.File(path, "r+") as f:
        n, data = written(f) if images is None else images, _data(f)
        if len(data) != n:
            data.resize(n, 0)
        f[WRITTEN][0] = n
    with h5py.File(path, "r+") as f:  # again, so that the room behind the images is given back first
        for k, v in (settings or {}).items():
            f[SETTINGS].attrs[k] = str(v)
        if started:
            for name in ("session_start_time", "timestamps_reference_time"):
                f[name][()] = started.isoformat()
            f[SETTINGS].attrs["Started"] = started.isoformat(timespec="milliseconds")
        for k, v in (frames or {}).items():
            f.require_group(FRAMES).create_dataset(k, data=np.asarray(v))
    with h5py.File(path, "r") as f:  # the places are needed until it is known that it can be read
        if len(_data(f)) != n or (n and _data(f)[n - 1].size == 0):
            raise RuntimeError(f"{path.name} was not closed as it should be")
    beside(path).unlink(missing_ok=True)
    return n


def written_elsewhere(path) -> str:
    """The computer that may still write into this unfinished file, or an empty text: it was this one, or nothing has come for a day."""
    try:
        computer = json.loads(beside(path).read_text()).get("computer", "")
        return "" if computer == socket.gethostname().lower() or time.time() - Path(path).stat().st_mtime > 86400 else computer or "another computer"
    except FileNotFoundError:
        return ""


def recover(path, lost=()) -> int:
    """After the process that wrote it has ended unexpectedly: the end of this file. lost: numbers of the images that are blank. One without any image is deleted.
    Returns the number of images."""
    import h5py
    path = Path(path)
    with h5py.File(path, "r") as f:
        n = written(f)
    if not n:
        path.unlink()
        beside(path).unlink(missing_ok=True)
        return 0
    blank = np.isin(np.arange(n), list(lost)).astype(np.uint8)
    return complete(path, {"Frames_saved": n}, n, frames={"blank": blank} if blank.any() else None)


class Images:
    """The images of a recording: where each is in its file, also in the files with which it went on (_2, _3, ...). They are read as plain bytes, as from a .wid."""

    def __init__(self, path, alone: bool = False):
        """alone: only this file, not those with which it went on."""
        path, self.info, self.cut_off, blank = Path(path), {}, False, []
        self.files: list[Path] = []
        places = []
        while path.exists():
            with foreign.open_h5(path) as f:
                if WRITTEN not in f:
                    raise ValueError(f"{path.name} was not recorded by pyRIS.")
                data = _data(f)
                shape = data.shape[1:]
                if data.chunks != (1, *shape) or data.compression or data.dtype not in (WIDEFIELD, TWO_PHOTON):
                    raise ValueError(f"{path.name} was changed by another program: its images are not where pyRIS has put them.")
                if not self.files:
                    self.shape, self.dtype, self.info = shape, data.dtype, {k: str(v) for k, v in f[SETTINGS].attrs.items()}
                elif shape != self.shape:
                    raise ValueError(f"{path.name} has images of another size.")
                n = len(data)
                if beside(path).exists():
                    self.cut_off, n = True, written(f)
                blank.append(f[f"{FRAMES}/blank"][:n].astype(bool) if f"{FRAMES}/blank" in f else np.zeros(n, bool))
                at = np.zeros(n, np.int64)

                def note(piece):
                    if piece.chunk_offset[0] < n:
                        at[piece.chunk_offset[0]] = piece.byte_offset
                data.id.chunk_iter(note)
            places += [np.stack([np.full(n, len(self.files)), at], 1)]
            self.files.append(path)
            if alone:
                break
            path = self.files[0].with_name(f"{self.files[0].stem}_{len(self.files) + 1}{path.suffix}")
        if not self.files:
            raise FileNotFoundError(f"{path.name} is not there")
        self.places, self.blank = np.concatenate(places), np.concatenate(blank)

    @property
    def two_photon(self) -> bool:
        return self.dtype == TWO_PHOTON

    def __len__(self) -> int:
        return len(self.places)

    def rows(self, indices, y0: int, y1: int):
        """Lines y0..y1 of these images, one array at a time."""
        width = self.shape[1]
        size, f, opened = 2 * width * (y1 - y0), None, -1
        try:
            for i in indices:
                k, at = self.places[int(i)].tolist()
                if k != opened:
                    if f:
                        f.close()
                    f, opened = open(self.files[k], "rb", buffering=0), k
                f.seek(at + 2 * width * y0)
                got = f.read(size)
                if len(got) < size:
                    raise ValueError(f"{self.files[k].name} ends inside image {i}.")
                yield np.frombuffer(got, self.dtype).reshape(y1 - y0, width)
        finally:
            if f:
                f.close()


def images_by_places(path):
    """The images [line, pixel] of a file whose inside is damaged, one after the other."""
    path = Path(path)
    about = json.loads(beside(path).read_text())
    n_lines, line_length = about["shape"]
    places = about["places"]
    with open(path, "rb") as f:
        def image(i: int) -> np.ndarray:
            f.seek(places[i])
            data = np.frombuffer(f.read(2 * n_lines * line_length), about["dtype"])
            return data.reshape(n_lines, line_length) if data.size == n_lines * line_length else np.zeros((n_lines, line_length), "<u2")
        f.seek(about["number_at"])
        for i in range(_last(int.from_bytes(f.read(8), "little"), len(places), lambda i: bool(np.any(image(i))), about["fps"])):
            yield image(i)
