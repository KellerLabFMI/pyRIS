"""Body parts that DeepLabCut has followed in a video, with that video, as one more camera for the data viewer; and the ready-made network for people. No Qt.

    pose = Pose("trial1DLC_Resnet50.h5")         # its video is found beside it: trial1.mp4
    follow("trial1.mp4", "trial1DLC_pyris-human.csv", network)      # makes such a result

A result has a line for each image and no times. Those come from the frame rate of the video and one time for its first image, or from the pulses of the camera.
Several cameras are several of these. Of a result with several animals or people, each body part has the name of its individual in front.

The network is DeepLabCut's RTMPose for people (body7, 17 body parts; huggingface.co/DeepLabCut/HumanBody, Apache-2.0), exported to ONNX. It expects one
person in the image, who fills most of it.
"""

from __future__ import annotations

import csv
import io
import os
import pickle
from pathlib import Path

import numpy as np

from .. import foreign
from ..behaviour.video import library as videos
from ..ephys.trace import Timed
from ..savefile import replace

MOVIES = (".mp4", ".avi", ".mov", ".mkv", ".m4v", ".webm", ".mpg", ".wmv")
LEAST = 0.4  # likelihood: below it a body part has no place
PARTS = ("nose", "left_eye", "right_eye", "left_ear", "right_ear", "left_shoulder", "right_shoulder", "left_elbow", "right_elbow", "left_wrist", "right_wrist",
         "left_hip", "right_hip", "left_knee", "right_knee", "left_ankle", "right_ankle")
JOINTS = (("shoulder", "elbow"), ("elbow", "wrist"), ("shoulder", "hip"), ("hip", "knee"), ("knee", "ankle"))  # on both sides
ACROSS = ("shoulder", "hip")
SIZE = 288, 384  # width and height of what the network sees
MEAN, SPREAD = np.array([123.675, 116.28, 103.53], np.float32), np.array([58.395, 57.12, 57.375], np.float32)
MADE = "DLC_pyris-human"


def is_result(path) -> bool:
    path = Path(path)
    try:
        if path.suffix.lower() == ".h5":
            with foreign.open_h5(path) as f:
                return "df_with_missing" in f
        with open(path, encoding="utf-8", newline="") as f:
            return f.readline().startswith("scorer,")
    except (OSError, ValueError):  # also UnicodeDecodeError
        return False


class _Names(pickle.Unpickler):
    """Only lists of words: nothing in the file is run."""

    def find_class(self, module, name):
        raise ValueError("the names of its body parts cannot be read")


def _read_h5(path: Path) -> tuple[list[tuple], np.ndarray]:
    with foreign.open_h5(path) as f:
        if "df_with_missing/table" not in f:
            raise ValueError(f"{path.name} is no result of DeepLabCut that this can read. Save it as .csv there.")
        table = f["df_with_missing/table"]
        names = [n for n in table.dtype.names if n.startswith("values_block")]
        rows = table[:]
        values = np.column_stack([rows[n].reshape(len(rows), -1) for n in names]).astype(float)
        columns = []
        for n in names:
            told = table.attrs[f"{n}_kind"]
            told = told.tobytes() if hasattr(told, "tobytes") else told.encode("latin-1") if isinstance(told, str) else bytes(told)
            columns += _Names(io.BytesIO(told), encoding="latin-1").load()
        order = np.argsort(rows["index"], kind="stable")
    return [tuple(map(str, c)) for c in columns], values[order]


def _read_csv(path: Path) -> tuple[list[tuple], np.ndarray]:
    with open(path, encoding="utf-8", newline="") as f:
        lines = csv.reader(f)
        head = []
        for line in lines:
            if line and line[0] in ("scorer", "individuals", "bodyparts", "coords"):
                head.append(line[1:])
                if line[0] == "coords":
                    break
            else:
                raise ValueError(f"{path.name} is no result of DeepLabCut.")
        values = np.array([[float(v or "nan") for v in line[1:]] for line in lines if len(line) == len(head[0]) + 1], float).reshape(-1, len(head[0]))
    return list(zip(*head)), values


def read(path) -> tuple[list[str], np.ndarray]:
    """(body parts, [images x parts x (x, y, likelihood)]). ValueError if it is none."""
    path = Path(path)
    try:
        columns, values = _read_h5(path) if path.suffix.lower() == ".h5" else _read_csv(path)
    except (KeyError, IndexError, StopIteration, UnicodeDecodeError, pickle.UnpicklingError) as error:
        raise ValueError(f"{path.name} cannot be read: {type(error).__name__} {error}") from None
    several = len({c[1] for c in columns}) > 1 if columns and len(columns[0]) == 4 else False
    names, at = [], {}
    for k, c in enumerate(columns):
        name = (f"{c[1]} {c[2]}" if several and c[1] != "single" else c[-2])
        at[name, c[-1]] = k
        if name not in names:
            names.append(name)
    if not names or any((n, w) not in at for n in names for w in ("x", "y", "likelihood")):
        raise ValueError(f"{path.name} has no places of body parts.")
    return names, np.stack([values[:, [at[n, w] for w in ("x", "y", "likelihood")]] for n in names], 1)


def video_of(path) -> Path | None:
    """trial1.mp4 for trial1DLC_resnet50_….h5."""
    path = Path(path)
    stem = path.name.split("DLC")[0] if "DLC" in path.name else path.stem
    there = {p.suffix.lower(): p for p in path.parent.glob(f"{stem.replace('[', '[[]')}.*")}
    return next((there[e] for e in MOVIES if e in there), None)


def lines_of(parts: list[str]) -> list[tuple[int, int]]:
    """Which body parts are joined, by their names: those of people, on each side and across the body, for each person."""
    low, out = [p.lower().replace(" ", "_") for p in parts], []

    def find(who: str, joint: str, side: str):
        for name in (f"{who}{side}_{joint}", f"{who}{joint}_{side}", f"{who}{side[0]}_{joint}", f"{who}{side}{joint}", f"{who}{joint}{'12'[side == 'left']}"):
            if name in low:
                return low.index(name)
    whose = {""} | {p[:-len(w)] for p in low for w in ("left_shoulder",) if p.endswith(w)}
    for who in sorted(whose):
        for side in ("left", "right"):
            out += [(a, b) for one, two in JOINTS if (a := find(who, one, side)) is not None and (b := find(who, two, side)) is not None]
        out += [(a, b) for j in ACROSS if (a := find(who, j, "left")) is not None and (b := find(who, j, "right")) is not None]
    return out


class Movie:
    """The images of any video, for the reader of the data viewer (behaviour/film.py). To reach one, everything from the key image before it is decoded."""

    slow = True  # to open and to go back in: so it stays open

    def __init__(self, path, fps: float = 0.0):
        self.path, self.size, self.count, self.offset_s, self._file = Path(path), (), 0, 0.0, None
        self._at = None  # s of each image, if every one is known
        with self._opened() as f:
            v = f.streams.video[0]
            self.fps = float(fps or v.average_rate or v.guessed_rate or 30)
            self._own = float(v.average_rate or v.guessed_rate or self.fps)
            self.size = v.codec_context.width, v.codec_context.height
            seconds = float(v.duration * v.time_base) if v.duration else (f.duration or 0) / 1e6
            self.count = int(v.frames or round(seconds * self._own))
        self._next = 0

    def _opened(self):
        try:
            av = videos()
        except RuntimeError as error:
            raise ValueError(str(error)) from None
        try:
            f = av.open(str(self.path))
        except Exception as error:  # FFmpeg has errors of its own
            raise ValueError(f"{self.path.name} cannot be read: {error}") from None
        if not f.streams.video:
            f.close()
            raise ValueError(f"{self.path.name} has no images")
        return f

    @property
    def ends(self) -> tuple:
        return (self.at(0), self.at(self.count - 1)) if self.count else ()

    def open(self, _between=None) -> None:
        self._file = self._opened()
        self._stream = self._file.streams.video[0]
        self._stream.thread_type = "AUTO"
        self._first = float((self._stream.start_time or 0) * self._stream.time_base)
        self._frames, self._next, self._last = self._file.decode(self._stream), 0, None

    def close(self) -> None:
        if self._file is not None:
            self._file.close()
        self._file = None

    def at(self, k: int) -> float:
        return float(self._at[k]) if self._at is not None else self.offset_s + k / self.fps

    def image(self, k: int, gray: bool = True) -> np.ndarray:
        if self._last is not None and self._next is not None and k == self._next - 1:
            return self._as(self._last, gray)
        if self._next is None or not 0 <= k - self._next < 2 * self._own:  # None: nothing came after the last jump, the video is shorter than it says
            self._file.seek(int((self._first + max(0.0, (k - 0.5) / self._own)) / self._stream.time_base), stream=self._stream)
            self._frames, self._next = self._file.decode(self._stream), None
        for frame in self._frames:
            number = round((frame.time - self._first) * self._own) if self._next is None else self._next
            self._next, self._last = number + 1, frame
            if number >= k:
                break
        if self._last is None:
            raise ValueError("it has no images")
        return self._as(self._last, gray)

    @staticmethod
    def _as(frame, gray: bool) -> np.ndarray:
        return frame.to_ndarray(format="gray" if gray else "rgb24")


class Pose(Timed):
    """The places of the body parts over time, and the images of their video, if it is there."""

    few, corner, by_hand = False, (0, 0), True

    def __init__(self, path, video=None, fps: float = 0.0):
        """path: a result, or a video without one. OSError or ValueError if it cannot be read."""
        self.path = path = Path(path)
        alone = path.suffix.lower() in MOVIES
        self.parts, self._raw = ([], np.zeros((0, 0, 3))) if alone else read(path)
        video = path if alone else Path(video) if video else video_of(path)
        self.film, self.problems = None, []
        if video is not None:
            try:
                self.film = Movie(video, fps)
            except (OSError, ValueError) as error:
                if alone:
                    raise
                self.problems = [str(error)]
        elif not alone:
            self.problems = ["its video is not beside it, so only the traces are shown"]
        self.fps = self.film.fps if self.film else float(fps) or 30.0
        if self.film is None and not fps:
            self.problems.append("without the video its frame rate is not known: 30 images per second are assumed")
        name = path.name.split("DLC")[0] if "DLC" in path.name else path.stem
        self.kind = self.label = f"Video {name}"
        self.joints = lines_of(self.parts)
        self.places = self._raw.copy()
        self.places[~(self.places[:, :, 2] >= LEAST), :2] = np.nan
        n = len(self.places)
        self.channels = [*((f"{p.replace('_', ' ')} {c}", "px") for p in self.parts for c in "xy"), *((f"{p.replace('_', ' ')} speed", "px/s") for p in self.parts),
                         *((f"{p.replace('_', ' ')} likelihood", "") for p in self.parts)]
        speed = np.full((n, len(self.parts)), np.nan)
        if n > 2:
            speed[1:-1] = np.linalg.norm(self.places[2:, :, :2] - self.places[:-2, :, :2], axis=2) * self.fps / 2
        self._table = np.column_stack([self.places[:, :, :2].reshape(n, 2 * len(self.parts)), speed, self.places[:, :, 2]]) if self.parts else np.zeros((n, 0))
        m = len(self.parts)
        self.part = {c: c // 2 if c < 2 * m else (c - 2 * m) % m for c in range(len(self.channels))}
        wrists = [k for k, p in enumerate(self.parts) if "wrist" in p.lower()] or list(range(min(3, m)))
        self.at_first = [2 * m + k for k in wrists]
        self.put(0.0)

    def _place(self, at: np.ndarray, words: str, exact: bool) -> None:
        self._fill(at[:, None], self._table)
        self.words, self.exact = words, exact

    def line_up(self, seconds, of="") -> None:
        self.stretch = 1.0  # put() and put_images() say how

    def put(self, first_s: float) -> None:
        """The first image was taken at this time of the recording."""
        if self.film:
            self.film.offset_s, self.film._at = first_s, None
        self._place(first_s + np.arange(len(self._table)) / self.fps, f"Lined up by hand: its first image is at {first_s:.3f} s, {self.fps:g} images per second", True)

    def put_images(self, at: np.ndarray, name: str) -> None:
        """at: when each image was taken. ValueError if there are fewer of them than images."""
        n = max(len(self._table), self.film.count if self.film else 0)
        if len(at) < n:
            raise ValueError(f"{len(at)} pulses ({name}) for {n} images: they cannot be lined up image by image")
        if self.film:
            self.film._at = np.asarray(at[:self.film.count], float)
        more = len(at) - n
        self._place(np.asarray(at[:len(self._table)], float), f"Lined up by {n} pulses of the camera ({name})" + (f", {more} more than images" if more else ""), not more)

    @property
    def span(self) -> tuple[float, float]:
        ends = [*(self._at[[0, -1], 0].tolist() if self.samples else ()), *(self.film.ends if self.film else ())]
        return (min(ends), max(ends)) if ends else (0.0, 0.0)

    def points(self, image: int) -> tuple[np.ndarray, None]:
        if not 0 <= image < len(self.places):
            return np.full((len(self.parts), 3), np.nan), None
        return self.places[image], None


# ------------------------------------------------------------------ the ready-made network
def _seen(rgb: np.ndarray) -> tuple[np.ndarray, float, float, float]:
    """(what the network gets, pixels of the image for one of it, x and y of its corner in the image). The whole image, with grey beside it."""
    h, w = rgb.shape[:2]
    wide, high = SIZE
    k = max(w / wide, h / high)
    x0, y0 = (w - k * wide) / 2, (h - k * high) / 2
    import av
    small = av.VideoFrame.from_ndarray(rgb, format="rgb24").reformat(max(2, round(w / k)), max(2, round(h / k)), interpolation="AREA" if k > 1 else "BILINEAR").to_ndarray()
    out = np.empty((high, wide, 3), np.float32)
    out[:] = MEAN
    a, b = max(0, round(-y0 / k)), max(0, round(-x0 / k))
    small = small[:high - a, :wide - b]
    out[a:a + small.shape[0], b:b + small.shape[1]] = small
    return ((out - MEAN) / SPREAD).transpose(2, 0, 1)[None], k, x0, y0


def places_in(session, rgb: np.ndarray) -> np.ndarray:
    """[17 x (x, y, likelihood)] in pixels of the image."""
    seen, k, x0, y0 = _seen(rgb)
    x, y = session.run(None, {session.get_inputs()[0].name: seen})[:2]
    if x.shape[-1] != 2 * SIZE[0] or y.shape[-1] != 2 * SIZE[1] or x.shape[1] != len(PARTS):
        raise ValueError("this network does not give the 17 body parts of one human")
    at = np.column_stack([x[0].argmax(1) / 2 * k + x0, y[0].argmax(1) / 2 * k + y0])
    return np.column_stack([at, np.clip(np.minimum(x[0].max(1), y[0].max(1)), 0, 1)])


def follow(video, out, network, tell=lambda share: None, wait=lambda: None) -> Path:
    """Writes a result in the form of DeepLabCut. wait: called before each image; it may hold, or raise to stop. ValueError if something is missing."""
    try:
        import onnxruntime
    except ImportError as error:
        raise ValueError(f"The library for networks is not installed ({error}). In the folder of pyRIS: uv sync --extra behaviour-camera.") from None
    out, film = Path(out), Movie(video)
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) // 2))
    session = onnxruntime.InferenceSession(str(network), options, providers=["CPUExecutionProvider"])
    part = out.with_name(out.name + ".part")
    film.open()
    try:
        with open(part, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["scorer", *[MADE] * (3 * len(PARTS))])
            w.writerow(["bodyparts", *(p for p in PARTS for _ in range(3))])
            w.writerow(["coords", *["x", "y", "likelihood"] * len(PARTS)])
            for k, frame in enumerate(film._frames):
                wait()
                w.writerow([k, *(f"{v:.3f}" for v in places_in(session, film._as(frame, False)).ravel())])
                tell(min(1.0, (k + 1) / max(film.count, 1)))
        replace(part, out)
    finally:
        film.close()
        part.unlink(missing_ok=True)
    return out
