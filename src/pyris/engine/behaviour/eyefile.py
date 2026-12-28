"""The files of a recording.

.eye: the format of the LabVIEW program eye_monitor (revision 687); calliopy reads it with load_eye_monitor_data. One record per
    image, little-endian: nine doubles, then the pixels as uint8, row after row.
      0  ms since the start signal rose
      1  ms on the clock of this program; the analysis takes the times of the images from it
      2, 3  position of the whisker pad, 6, 7  position of the pupil, 8  its radius: not measured here, so -1, as eye_monitor
            wrote it where it found none
      4, 5  width and height of the image

    Another ending than eye (save.ending) has the same format; eyeR is the right eye.

_eye.avi and _eye_times.csv: the images as Motion JPEG and their times, instead of .eye, see video.py.
_few.eye and _eye_times.csv: not every image is saved (save.images: some or none), see TimesWriter. The name is another one, because a program that takes
    these few images for a whole recording gives wrong values. Without _few.eye there is no image at all.
_eye_points.csv: one line per image that was followed, see PointsWriter. Not every image is: compare the column `image`.
_eye_stim.csv: one line per pulse at the inputs for the stimulation, see PulseWriter. Not there if there was none.
_eye_exposures.csv: when each image was exposed, if the pulses of the camera are recorded, see exposures.py.
_eye_camera.csv: the time stamps of the camera itself, if it gives any, see stamps.py.
_eye.json: the settings, the camera, what followed the body parts, what was lost, and problems.

tools/deeplabcut/ uses this file on the computer with DeepLabCut, where only numpy is there: of others nothing is imported here.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

META = 9
FIRST = ("image", "saved", "ms", "clock_ms", "delay_ms")  # columns of the files with points, before those of the body parts
POINT = ("x", "y", "likelihood")


def ends(save: dict) -> dict[str, str]:
    """What follows the name of the recording in its files: images, points, pulses of the stimulation, exposures, time stamps of the camera, everything about
    it, and the times if the images are a video or are not all saved. save: cfg["save"]"""
    e = save["ending"]
    names = {"images": f".{e}", "points": f"_{e}_points.csv", "stim": f"_{e}_stim.csv", "exposures": f"_{e}_exposures.csv", "camera": f"_{e}_camera.csv", "about": f"_{e}.json"}
    if save["images"] != "all":
        names["images"] = f"_few.{e}"
    elif save["format"] == "avi":
        names["images"] = f"_{e}.avi"
    else:
        return names
    return {**names, "times": f"_{e}_times.csv"}


def about_of(path) -> Path:
    """The .json file of the recording, from the one with its images."""
    path = Path(path)
    return path.with_suffix(".json") if path.suffix.lower() == ".avi" else path.with_name(f"{path.stem.removesuffix('_few')}_{path.suffix[1:]}.json")


class _File:
    """Never over an older one. Every write goes to Windows at once: safe if this program ends unexpectedly. One that failed can be given again."""

    def __init__(self, path, head: bytes = b""):
        from ..growing import GrowingFile  # only what writes needs it, see above
        self.path, self._closed = Path(path), False
        self._file = GrowingFile(self.path)
        if head:
            try:
                self._put(head)
            except OSError:
                self.discard()
                raise

    @property
    def bytes(self) -> int:
        return self._file.size

    def _put(self, *data) -> None:
        self._file.append(*data)

    def close(self) -> None:
        if not self._closed:
            self._file.close()
            self._closed = True

    def discard(self) -> None:
        """Nothing is in it."""
        try:
            self.close()
            self.path.unlink()
        except OSError:
            pass  # it stays, empty


class EyeWriter(_File):
    def __init__(self, path):
        super().__init__(path)
        self.images = 0

    def write(self, image: np.ndarray, ms: float, clock_ms: float, index: int = -1) -> None:
        """index: which image of the recording. There is no place for it in this file."""
        if image.dtype != np.uint8 or image.ndim != 2:
            raise ValueError(f"{image.dtype} {image.shape} is not an image of the behaviour camera")
        h, w = image.shape
        self._put(np.array([ms, clock_ms, -1, -1, w, h, -1, -1, -1], "<f8"), np.ascontiguousarray(image))
        self.images += 1


class TimesWriter(_File):
    """When each image was taken, if not all of them are saved, with the columns of the times of a video (video.py). saved: which one in the _few.eye, empty if
    it is not there. Its values are in the line of the points with the same number in the column `image`."""

    def __init__(self, path):
        super().__init__(path, b"saved,image,ms,clock_ms\r\n")

    def write(self, saved: int, index: int, ms: float, clock_ms: float) -> None:
        self._put(f"{saved if saved >= 0 else ''},{index},{ms:.3f},{clock_ms:.3f}\r\n".encode())


class PointsWriter(_File):
    """image: which one of the recording, counted from 0. saved: which one in the file with the images, empty if it was not saved, or not yet: if not all
    images are saved, _eye_times.csv says it. ms, clock_ms: as in the .eye file. delay_ms: from the arrival of the image until its points were there.
    Then x, y (pixels of the camera image, the middle of the first pixel is 0) and the likelihood of each body part, as in DeepLabCut, and other values.
    Empty: not found."""

    def __init__(self, path, parts, others=()):
        super().__init__(path)
        self.lines = 0
        names = [str(p).replace(",", " ") for p in parts]
        self._put((",".join([*FIRST, *(f"{p}_{c}" for p in names for c in POINT), *others]) + "\r\n").encode())

    def write(self, index: int, saved: int, ms: float, clock_ms: float, delay_ms: float, points: np.ndarray, others=()) -> None:
        values = [f"{v:.4g}" if k % 3 == 2 else f"{v:.2f}" for k, v in enumerate(np.ravel(points).tolist())] + [f"{v:.3f}" for v in others]
        self._put((",".join([str(index), str(saved) if saved >= 0 else "", f"{ms:.3f}", f"{clock_ms:.3f}", f"{delay_ms:.1f}",
                             *("" if v == "nan" else v for v in values)]) + "\r\n").encode())
        self.lines += 1


class PulseWriter(_File):
    """The columns of the _stim.csv of an imaging computer, so that the same programs read it (engine/stim/rows.py). module: the name of the input. on_s,
    off_s: s since the start signal rose. A pulse that lasted longer than the recording ends with it; one from before has a time below 0."""

    def __init__(self, path):
        super().__init__(path)
        self._put(b"module,signal,on_s,off_s,shape\r\n")

    def write(self, name: str, on_s: float, off_s: float) -> None:
        if any(c in name for c in ',"\r\n'):
            name = '"' + name.replace('"', '""') + '"'
        self._put(f"{name},trigger,{on_s:.4f},{off_s:.4f},ttl\r\n".encode())


def join_points(files) -> None:
    """All lines into the first of these files, with the columns of all: a body part that was added during the recording has no values before."""
    from .. import savefile
    texts = [Path(f).read_text(encoding="utf-8").splitlines() for f in files]
    heads = [text[0].split(",") for text in texts]
    columns = list(dict.fromkeys(c for head in reversed(heads) for c in head[len(FIRST):]))
    lines = [",".join([*FIRST, *columns])]
    for head, text in zip(heads, texts):
        at = [head.index(c) if c in head else None for c in columns]
        for line in text[1:]:
            v = line.split(",")
            lines.append(",".join(v[:len(FIRST)] + ["" if k is None else v[k] for k in at]))
    savefile.write_text(files[0], "\r\n".join(lines) + "\r\n", newline="")
    for f in files[1:]:
        Path(f).unlink()


def open_eye(path) -> np.ndarray:
    """The records of an .eye file, not loaded into memory: meta [9] and image [rows x columns] of each. Only the first one is looked at: in a long file
    each of them is at another place of the disk. The big-endian files of the early years are not read; calliopy does that."""
    path = Path(path)
    head = np.fromfile(path, "<f8", META)
    w, h = (head[4], head[5]) if len(head) == META else (0, 0)
    if not (1 <= w <= 20000 and 1 <= h <= 20000 and w % 1 == 0 and h % 1 == 0):
        raise ValueError(f"{path.name} is not an .eye file, or one from before the present format")
    kind = np.dtype([("meta", "<f8", (META,)), ("image", "u1", (int(h), int(w)))])
    return np.memmap(path, kind, "r", shape=(path.stat().st_size // kind.itemsize,))


def read_eye(path) -> tuple[np.ndarray, np.ndarray]:
    """(meta [images x 9], images [images x rows x columns]) of an .eye file, not loaded into memory."""
    data = open_eye(path)
    meta = data["meta"]
    if not np.all(meta[:, 4:6] == meta[:1, 4:6]):
        raise ValueError(f"{Path(path).name}: the size of the images changes within the file")
    return meta, data["image"]
