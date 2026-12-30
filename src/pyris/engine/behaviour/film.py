"""What a behaviour camera has recorded, for the data viewer: the body parts and the pupil over time, and its images. Read only, no Qt.

    camera = Camera("S1-T350012_eye.json")     # signals like those of the other devices, see ephys/trace.py. This file itself can be missing
    camera.film                                # its images, None: there are none
    reader = FilmReader(camera)
    reader.want(t)                             # returns at once
    reader.take()                              # Shown: the image that was on at this time, once it has been read, else None

Which files there are, says eyefile.py. Another word than eye in their names is another camera. The points are those that the window showed during the
recording: a body part has no place where its likelihood was below the least one.

Times are s from the start signal, by the clock of the computer with the camera. The end of the signal shows how much that clock differs from the one of the
images, as for all other devices. An image is at the beginning of its exposure if that was recorded (exposures.py) and is certain, else at the time
stamp of the camera (stamps.py), else at its arrival.
"""

from __future__ import annotations

import csv
import json
import os
import re
import threading
from pathlib import Path
from typing import NamedTuple

import numpy as np

from ..ephys.trace import Nothing, Timed
from ..stim.rows import rows_of_files
from .eyefile import FIRST, POINT, open_eye
from .arena import UNITS as OF_ARENA
from .trackers import PUPIL, SHAPE
from .video import AviImages

FILE = re.compile(r"_([^\W_]+)(?:(?:_repaired)?\.avi|_points\.csv|\.json)|(?:_few)?\.(eye[^\W_]*)", re.IGNORECASE)
NOT_THESE = {"acq", "rois"}  # .json files of the imaging programs
PROGRAM = "pyRIS behaviour camera"
UNITS = {"pupil_diameter": "px", "pupil_long_axis": "px", "pupil_short_axis": "px", "pupil_angle": "°", **OF_ARENA}


def cameras_of(folder, base: str) -> list[Path]:
    """The .json file of each behaviour camera that has files of this recording in a folder. It is written at the end, so it can be missing."""
    names = [e.name[len(base):] for e in os.scandir(folder) if e.name.startswith((f"{base}_", f"{base}."))]
    words = {m[1] or m[2] for n in names if (m := FILE.fullmatch(n))}
    return [Path(folder) / f"{base}_{word}.json" for word in sorted(words - NOT_THESE)]


def _table(path) -> dict[str, np.ndarray]:
    """The columns of a .csv file with numbers. An empty place is NaN. A last line that was cut off is left out."""
    with open(path, encoding="utf-8", newline="") as f:
        head, *lines = [*csv.reader(f)] or [[]]
    try:
        rows = [[float(v or "nan") for v in line] for line in lines if len(line) == len(head)]
    except ValueError as error:
        raise ValueError(f"{path.name}: {error}") from None
    return dict(zip(head, np.array(rows, dtype=float).reshape(len(rows), len(head)).T))


def _in_words(name: str) -> str:
    return (name[:1].upper() + name[1:]).replace("_", " ")


class Camera(Timed):
    """The pupil and the places of the body parts, one line for each image that was followed: none, if nothing was."""

    def __init__(self, about):
        """about: the .json file. OSError or ValueError if one of the files cannot be read."""
        self.path = about = Path(about)
        base, word = about.stem.rsplit("_", 1)
        told = json.loads(about.read_text(encoding="utf-8")) if about.exists() else {"program": PROGRAM}
        if not isinstance(told, dict) or told.get("program") != PROGRAM:
            raise Nothing(f"{about.name} is of another program")
        self.kind, self.label = ("Camera", "Behaviour camera") if word == "eye" else (f"Camera {word}", f"Behaviour camera, {word}")
        self.by_hand, self.problems = told.get("started_by") == "hand", list(told.get("problems") or ())
        exposed = _exposures(about.with_name(f"{base}_{word}_exposures.csv")) if (told.get("exposures") or {}).get("certain") else None
        if exposed is None:
            exposed = _stamps(about.with_name(f"{base}_{word}_camera.csv"))
        whole = told.get("images") is not None and told["images"] == told.get("images_in_file")
        self.film, self.few = _film(about, base, word, told.get("image_size"), exposed, whole)
        self.corner = tuple(((told.get("saved") or {}).get("region") or (0, 0))[:2])  # where its first pixel is in the whole image of the camera
        points = about.with_name(f"{base}_{word}_points.csv")
        columns = _table(points) if points.exists() else {c: np.zeros(0) for c in FIRST}
        if missing := [c for c in FIRST if c not in columns]:
            raise ValueError(f"{points.name} has no column {missing[0]}")
        times = about.with_name(f"{base}_{word}_times.csv")
        if self.few and times.exists():  # it says which ones are in the film
            t = _table(times)
            there = np.flatnonzero(np.isfinite(t["saved"]))
            _, line, k = np.intersect1d(columns["image"], t["image"][there], return_indices=True)
            columns["saved"][line] = t["saved"][there[k]]
        if exposed is not None and len(columns["image"]):
            columns["ms"] = _when(columns["image"], columns["ms"], exposed)
        values = self._body_parts(columns, told.get("tracking") or {})
        self._fill(columns["ms"][:, None] / 1000, values, None if self.by_hand else told.get("seconds"))

    def _body_parts(self, columns: dict, tracking: dict) -> np.ndarray:
        n, settings, clicked = len(columns["ms"]), tracking.get("settings") or {}, tracking.get("clicked") or ()
        self.parts = parts = [c[:-2] for c in columns if c.endswith("_x") and all(f"{c[:-2]}_{end}" in columns for end in POINT)]
        of_parts = [f"{p}_{end}" for p in parts for end in POINT]
        others = [c for c in columns if c not in FIRST and c not in of_parts]
        self.places = np.array([columns[c] for c in of_parts]).reshape(len(parts), 3, n).transpose(2, 0, 1)
        least = np.array([float(settings.get("min_likelihood") or 0) if settings.get("method") == "network" or p in clicked else 0.0 for p in parts])
        self.places[~(self.places[:, :, 2] >= least), :2] = np.nan
        self._shape = [columns.get(c) for c in SHAPE[1:]]
        self._line = np.flatnonzero(np.isfinite(columns["saved"]))  # the lines of images that are in the film, and which ones these are
        self._image = columns["saved"][self._line].astype(int)

        a, b = len(others), len(others) + 2 * len(parts)  # first the other values, then x and y of all parts, then their likelihoods
        self.channels = [*((_in_words(c), UNITS.get(c, "")) for c in others), *((f"{_in_words(p)} {c}", "px") for p in parts for c in "xy"),
                         *((f"{_in_words(p)} likelihood", "") for p in parts)]
        edge = tracking.get("pupil_points") or ()
        self.at_first = [k for k, c in enumerate(others) if c == SHAPE[0] or c in OF_ARENA] + [a + 2 * k + i for k, p in enumerate(parts) if p not in edge for i in (0, 1)]
        self.part = {c: (c - a) // 2 if c < b else c - b for c in range(a, len(self.channels))}
        if PUPIL in parts:
            self.part.update({k: parts.index(PUPIL) for k, c in enumerate(others) if c.startswith(PUPIL)})
        return np.column_stack([np.zeros((n, 0)), *(columns[c] for c in others), self.places[:, :, :2].reshape(n, 2 * len(parts)), self.places[:, :, 2]])

    def line_up(self, seconds, of="") -> None:
        super().line_up(seconds, of)
        if self.by_hand:
            self.words, self.exact = "Started by hand: its times count from its own beginning", not seconds

    @property
    def span(self) -> tuple[float, float]:
        ends = [*(self._at[[0, -1], 0].tolist() if self.samples else ()), *(self.film.ends if self.film else ()), self.high_s or 0.0]
        return min(ends) * self.stretch, max(ends) * self.stretch

    def events(self, places):
        """The pulses at its inputs."""
        rows = rows_of_files([self.path.parent], self.path.stem)
        return [r._replace(name=f"{r.name} (camera)", on=self.from_start(r.on), off=self.from_start(r.off)) for r in rows]

    def points(self, image: int) -> tuple[np.ndarray, tuple | None]:
        """In this image of the film: the places [parts x (x, y, likelihood)], NaN: not found, and the ellipse of the pupil (x, y, long axis, short axis,
        angle), if there is one."""
        k = int(np.searchsorted(self._image, image))
        if k == len(self._image) or self._image[k] != image:
            return np.full((len(self.parts), 3), np.nan), None  # it was not followed
        line = self._line[k]
        if PUPIL not in self.parts or any(c is None for c in self._shape):
            return self.places[line], None
        ellipse = (*self.places[line, self.parts.index(PUPIL), :2].tolist(), *(float(c[line]) for c in self._shape))
        return self.places[line], ellipse if np.isfinite(ellipse).all() else None


def _exposures(path) -> dict[str, np.ndarray] | None:
    """The exposures that have an image."""
    try:
        columns = _table(path)
        there = np.isfinite(columns["image"])
    except (OSError, KeyError):
        return None
    return {c: values[there] for c, values in columns.items()} if there.any() else None


def _stamps(path) -> dict[str, np.ndarray] | None:
    """The same of the time stamps of the camera, where they are known on the clock of the computer."""
    try:
        columns = _table(path)
        there = np.isfinite(columns["ms"])
        return {"image": columns["image"][there], "on_ms": columns["ms"][there]} if there.any() else None
    except (OSError, KeyError):
        return None


def _when(image: np.ndarray, arrived: np.ndarray, exposed: dict) -> np.ndarray:
    """The time in ms of each of these images: the beginning of its exposure or the time stamp of the camera, where that is not known its arrival."""
    began = dict(zip(exposed["image"].tolist(), exposed["on_ms"].tolist()))
    return np.array([began.get(n, t) for n, t in zip(image.tolist(), arrived.tolist())], float)


# ------------------------------------------------------------------ images
def _film(about: Path, base: str, word: str, size, exposed=None, whole=False) -> tuple:
    """(the images, whether these are only a few of the recording). size: (width, height) of the images, if it is known. exposed: of _exposures() or _stamps().
    whole: every image is in the file. An .eye file does not say which one was left out, so without this its images keep the times of their arrival."""
    times = about.with_name(f"{base}_{word}_times.csv")
    for name in (f"{base}_{word}_repaired.avi", f"{base}_{word}.avi"):  # the first is a copy with an index
        if (path := about.with_name(name)).exists():
            return Video(path, times, size, exposed), False
    if (path := about.with_name(f"{base}.{word}")).exists() and path.stat().st_size:
        known = dict(zip(exposed["image"].astype(int).tolist(), (exposed["on_ms"] / 1000).tolist())) if whole and exposed is not None else {}
        return Raw(path, known), False
    if (path := about.with_name(f"{base}_few.{word}")).exists() and path.stat().st_size:
        return Raw(path, _when_saved(times, exposed)), True
    return None, False


def _when_saved(times: Path, exposed) -> dict[int, float]:
    """The time in s of each of the few images, where another one than that of its arrival is known."""
    if exposed is None or not times.exists():
        return {}
    columns = _table(times)
    there = np.isfinite(columns["saved"])
    ms = _when(columns["image"][there], columns["ms"][there], exposed)
    return dict(zip(columns["saved"][there].astype(int).tolist(), (ms / 1000).tolist()))


class Video:
    """Motion JPEG, and its times in a file beside it. Without that one it has only a rate."""

    def __init__(self, path, times, size=None, exposed=None):
        self.path, self.size, self.count, self._images = path, tuple(size or ()), 0, None  # count: of the images, once it is open
        columns = _table(times) if times.exists() else {}
        at = columns.get("ms")
        if at is not None and exposed is not None and "image" in columns:
            at = _when(columns["image"], at, exposed)
        self._at = None if at is None else at / 1000
        self.ends = () if at is None or not len(at) else (self.at(0), self.at(-1))  # when its first and its last image were taken, if that is known
        self.slow = False  # to open: so it stays open

    def open(self, between) -> None:
        """between: called now and then if it takes long."""
        try:
            self._images = AviImages(self.path, between)
        except RuntimeError:
            raise ValueError("the library for videos is not installed. In the folder of pyRIS: uv sync --extra behaviour-camera") from None
        if self._at is None:
            self._at = np.arange(len(self._images)) / self._images.rate
        self.count = min(len(self._images), len(self._at))  # not the same if the program ended between the two
        self.size, self.slow = self.size or self._images.shape[:0:-1], not self._images.indexed

    def close(self) -> None:
        if self._images is not None:
            self._images.close()
        self._images = None

    def at(self, k: int) -> float:
        return float(self._at[k])

    def image(self, k: int) -> np.ndarray:
        w, h = self.size  # those of the video are always even numbers
        return self._images[k][:h, :w]


class Raw:
    """An .eye file. The time of each image is beside it, all over a long file: only those that are needed are read."""

    def __init__(self, path, times=()):
        """times: in s, of the images for which it is not the one in the file."""
        self.path, self.slow, self._times = path, False, dict(times)
        self.open()
        self.size = self._data["image"].shape[:0:-1]
        self.ends = (self.at(0), self.at(self.count - 1)) if self.count else ()
        self.close()

    def open(self, _between=None) -> None:
        self._data = open_eye(self.path)
        self.count = len(self._data)

    def close(self) -> None:
        self._data = None

    def at(self, k: int) -> float:
        if k not in self._times:
            self._times[k] = float(self._data["meta"][k, 0]) / 1000
        return self._times[k]

    def image(self, k: int) -> np.ndarray:
        if tuple(self._data["meta"][k, 4:6]) != self.size:
            raise ValueError("the size of the images changes within the file")
        return np.array(self._data["image"][k])


def image_at(film, t: float) -> int:
    """The last image that was taken until then, or the first one. The images come regularly, so this looks at the times of a few only."""
    low, high, n = 0, film.count - 1, 0
    if t <= film.at(low) or t >= film.at(high):
        return low if t <= film.at(low) else high
    while high - low > 1:
        a, b = film.at(low), film.at(high)
        k = low + int((t - a) / (b - a) * (high - low)) if n % 3 < 2 else (low + high) // 2
        k, n = min(max(k, low + 1), high - 1), n + 1
        low, high = (k, high) if film.at(k) <= t else (low, k)
    return low


class _Closed(Exception):
    pass


class Shown(NamedTuple):
    number: int  # which one in the film
    time: float
    image: np.ndarray


class FilmReader:
    """Reads the images of one camera in a thread of its own. The newest wish counts."""

    IDLE_S = 2.0  # then its thread ends and the file is closed, until something is wanted again

    def __init__(self, camera: Camera, busy=lambda: False):
        """busy: nothing is read meanwhile."""
        self.camera, self.busy, self.error = camera, busy, ""
        self._want = self._got = self._thread = None
        self._lock, self._wake, self._closing = threading.Lock(), threading.Event(), False

    def want(self, t: float) -> None:
        if self.error or self._closing:
            return
        with self._lock:
            self._want = float(t)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="images of the behaviour camera", daemon=True)
                self._thread.start()
        self._wake.set()

    def take(self) -> Shown | None:
        """Once for each other image."""
        with self._lock:
            got, self._got = self._got, None
        return got

    def close(self) -> None:
        self._closing = True
        self._wake.set()

    # ------------------------------------------------------------------ thread
    def _between(self) -> None:
        """Goes on when something may be read."""
        while self.busy() and not self._closing:
            self._wake.wait(0.2)
            self._wake.clear()
        if self._closing:
            raise _Closed

    def _run(self) -> None:
        film, stretch, last = self.camera.film, self.camera.stretch, None
        try:
            self._between()
            film.open(self._between)
            if not film.count:
                raise ValueError("it has no images")
            while True:
                self._between()
                with self._lock:
                    want, self._want = self._want, None
                if want is not None:
                    k = image_at(film, want / stretch)
                    if k != last:
                        got = Shown(k, film.at(k) * stretch, film.image(k))
                        with self._lock:
                            self._got = got
                        last = k
                elif self._wake.wait(None if film.slow else self.IDLE_S):
                    self._wake.clear()
                else:
                    with self._lock:
                        if self._want is None:
                            film.close()  # before another thread can open it
                            self._thread = None
                            return
        except _Closed:
            film.close()
        except Exception as error:  # the libraries for videos have errors of their own
            film.close()
            self.error = f"{film.path.name} cannot be read: {error}"
