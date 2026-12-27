"""The movie of one channel, recorded straight into an NWB file (Neurodata Without Borders) that needs no other file beside it.

An HDF5 file that is being written by the HDF5 library cannot be read any more if the program is killed. So the library does nothing during the recording:

  before     the file is made whole, with all settings and room for all planned images, and closed. Where each image goes is noted
  recording  each image is written to its place as plain bytes, as into a .wid. After it, how many there are (general/pyris/images_written)
  after      the room that is not used is given back, and what is only known now is added to the settings

So the file can be opened at any moment. After a kill it has its planned length, and images_written says how many images are real: complete() ends such a file.
Until it is closed there is a small file beside it (.nwb.places) with the place of each image: with it the images are found even if the inside of the file is damaged.

  acquisition/<channel>/data      [image, x, y], as NWB has it. One piece for each image, not compressed
  general/pyris/settings          attributes: what the .wii says of a .wid
"""

from __future__ import annotations

import datetime
import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

OURS, SETTINGS, WRITTEN = "general/pyris", "general/pyris/settings", "general/pyris/images_written"
PLACES = ".places"  # added to the name of the file while it is open
LARGE = 1_000_000  # pixels: from here on several threads turn an image
STRIP, THREADS = 32, 4


def make(path: Path, channel: str, frame_shape, images: int, fps: float, settings: dict, started=None) -> tuple[list[int], int]:
    """The whole file, without its images. Returns the place of each image and that of their number, in bytes from the beginning."""
    import h5py
    from hdmf.backends.hdf5.h5_utils import H5DataIO
    from pynwb import NWBHDF5IO, NWBFile, ophys
    if path.exists():
        raise FileExistsError(f"{path.name} is there already")
    n_lines, line_length = frame_shape
    f = NWBFile(session_description=f"Recording {path.stem}", identifier=f"{path.stem} {uuid.uuid4()}",
                session_start_time=started or datetime.datetime.now().astimezone())
    nm = "".join(c for c in channel if c.isdigit())
    light = float(nm) if len(nm) == 3 else np.nan
    device = f.create_device(name="microscope")
    plane = f.create_imaging_plane(name=f"{channel}_plane", device=device, description=f"Channel {channel}", excitation_lambda=np.nan, indicator="not known",
                                   location="not known", imaging_rate=float(fps),
                                   optical_channel=ophys.OpticalChannel(name=channel, description="As in the name of the file", emission_lambda=light))
    empty = H5DataIO(shape=(1, line_length, n_lines), dtype=np.dtype("<u2"), chunks=(1, line_length, n_lines))
    f.add_acquisition(ophys.OnePhotonSeries(name=channel, data=empty, imaging_plane=plane, unit="counts", rate=float(fps), starting_time=0.0,
                                            description="Raw images of the camera"))
    with NWBHDF5IO(str(path), "x") as io:
        io.write(f)
    # the list of the places gets one block in front of the images: parts of it between them would keep the room that is not used
    with h5py.File(path, "r+", meta_block_size=200 * images + 1_000_000) as h:
        name = f"acquisition/{channel}/data"
        about = dict(h[name].attrs)
        del h[name]
        kept = h.require_group(SETTINGS)
        for k, v in settings.items():
            kept.attrs[k] = str(v)
        how = h5py.h5p.create(h5py.h5p.DATASET_CREATE)
        how.set_layout(h5py.h5d.CONTIGUOUS)
        how.set_alloc_time(h5py.h5d.ALLOC_TIME_EARLY)
        count = h5py.Dataset(h5py.h5d.create(h.id, WRITTEN.encode(), h5py.h5t.STD_I64LE, h5py.h5s.create_simple((1,)), how))
        count[0] = 0
        # all pieces get their place at once, and nothing is written into them
        how = h5py.h5p.create(h5py.h5p.DATASET_CREATE)
        how.set_chunk((1, line_length, n_lines))
        how.set_alloc_time(h5py.h5d.ALLOC_TIME_EARLY)
        how.set_fill_time(h5py.h5d.FILL_TIME_NEVER)
        space = h5py.h5s.create_simple((0, line_length, n_lines), (h5py.h5s.UNLIMITED, line_length, n_lines))
        data = h5py.Dataset(h5py.h5d.create(h.id, name.encode(), h5py.h5t.STD_U16LE, space, how))
        for k, v in about.items():
            data.attrs[k] = v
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

    def __init__(self, path, channel: str, frame_shape, images: int, fps: float, settings: dict | None = None):
        self.path, self.channel, self.shape = Path(path), channel, tuple(frame_shape)
        self.planned, self.fps, self.settings = max(1, int(images)), float(fps), dict(settings or {})
        self.frames = 0  # in all files
        self.files: list[list] = []  # [path, images in it]
        self._f = None
        self._pool = ThreadPoolExecutor(THREADS, "turn") if self.shape[0] * self.shape[1] >= LARGE else None
        self._turned = np.empty(self.shape[::-1], "<u2")
        self._open(self.path)

    def _open(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        extra = {"First_frame_in_movie": self.frames} if self.files else {}
        self._places, self._number_at = make(path, self.channel, self.shape, self.planned, self.fps, {**self.settings, **extra})
        beside(path).write_text(json.dumps({"shape": self.shape, "dtype": "<u2", "turned": True, "channel": self.channel, "fps": self.fps,
                                            "number_at": self._number_at, "settings": {k: str(v) for k, v in self.settings.items()}, "places": self._places}))
        self._f = open(path, "r+b", buffering=0)
        os.fsync(self._f.fileno())  # the inside of the file is on the disk before the first image
        self.files.append([path, 0])

    def _turn(self, frame: np.ndarray) -> None:
        def some(first: int, last: int) -> None:
            for y in range(first, last, STRIP):  # a few lines at a time stay in the cache of the processor
                end = min(last, y + STRIP)
                self._turned[:, y:end] = frame[y:end].T
        n = self.shape[0]
        if self._pool is None:
            some(0, n)
        else:
            each = -(-n // THREADS)
            list(self._pool.map(some, range(0, n, each), [min(n, y + each) for y in range(0, n, each)]))

    def write(self, frame: np.ndarray) -> None:
        if frame.shape != self.shape:
            raise ValueError(f"An image of {frame.shape[1]} x {frame.shape[0]} pixels does not belong into {self.path.name}")
        if self.files[-1][1] == len(self._places):
            self._shut(False)
            self._open(self.path.with_name(f"{self.path.stem}_{len(self.files) + 1}{self.path.suffix}"))
        now = self.files[-1]
        self._turn(frame)
        self._put(self._places[now[1]], memoryview(self._turned).cast("B"))
        now[1] += 1
        self._put(self._number_at, now[1].to_bytes(8, "little"))
        self.frames += 1

    def _put(self, at: int, data) -> None:
        self._f.seek(at)
        done, data = 0, memoryview(data)
        while done < len(data):
            done += self._f.write(data[done:])

    def flush(self) -> None:
        pass  # nothing is held back

    def _shut(self, wait_for_disk: bool) -> None:
        if self._f and not self._f.closed:
            if wait_for_disk:
                os.fsync(self._f.fileno())
            self._f.close()

    def close(self, wait_for_disk: bool = True) -> None:
        self._shut(wait_for_disk)
        if self._pool:
            self._pool.shutdown()

    def finish(self, settings: dict) -> None:
        for path, images in self.files:
            complete(path, settings if path == self.path else {**settings, "Frames_saved": images})


def beside(path: Path) -> Path:
    return path.with_name(path.name + PLACES)


def is_ours(path) -> bool:
    """It was recorded by this module."""
    import h5py
    try:
        with h5py.File(path, "r") as f:
            return WRITTEN in f
    except OSError:
        return False


def _data(f):
    return next(g["data"] for g in f["acquisition"].values() if "data" in g)


def written(f) -> int:
    """How many images of this open file are real."""
    return min(int(f[WRITTEN][0]), len(_data(f)))


def complete(path, settings: dict | None = None) -> int:
    """The end of a recording, also of one that was cut off: only the images that were written stay. Returns their number."""
    import h5py
    path = Path(path)
    with h5py.File(path, "r+") as f:
        n, data = written(f), _data(f)
        if len(data) != n:
            data.resize(n, 0)
    with h5py.File(path, "r+") as f:  # again, so that the room behind the images is given back first
        for k, v in (settings or {}).items():
            f[SETTINGS].attrs[k] = str(v)
    with h5py.File(path, "r") as f:  # the places are needed until it is known that it can be read
        if len(_data(f)) != n or (n and _data(f)[n - 1].size == 0):
            raise RuntimeError(f"{path.name} was not closed as it should be")
    beside(path).unlink(missing_ok=True)
    return n


def images_by_places(path):
    """The images [line, pixel] of a file whose inside is damaged, one after the other."""
    path = Path(path)
    about = json.loads(beside(path).read_text())
    n_lines, line_length = about["shape"]
    with open(path, "rb") as f:
        f.seek(about["number_at"])
        for at in about["places"][:int.from_bytes(f.read(8), "little")]:
            f.seek(at)
            yield np.frombuffer(f.read(2 * n_lines * line_length), about["dtype"]).reshape(line_length, n_lines).T
