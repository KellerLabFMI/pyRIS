"""The files of a recording.

.eye (left eye), .eyeR (right eye): the format of the LabVIEW program eye_monitor (revision 687); calliopy reads it with
    load_eye_monitor_data. One record per image, little-endian: nine doubles, then the pixels as uint8, row after row.
      0  ms since the shutter signal rose
      1  ms on the clock of this program; the analysis takes the times of the images from it
      2, 3  position of the whisker pad (x, y), in pixels of the camera image
      4, 5  width and height of the saved image
      6, 7  position of the pupil (x, y), in pixels of the saved image
      8  radius of the pupil
    -1 is written for the pupil and the whisker pad where they were not found, as eye_monitor did for the pupil.

_eye.csv, _eyeR.csv (new): one line per image with everything that was measured, see COLUMNS. Empty: not found.
_eye.json, _eyeR.json (new): the settings, the camera, what was lost, and problems.
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np

META = 9
COLUMNS = ("image", "ms", "clock_ms", "pupil_x", "pupil_y", "pupil_diameter", "pupil_long_axis", "pupil_short_axis",
           "pupil_brightness", "pupil_quality", "pad_x", "pad_y", "pad_match", "pad_motion", "saved_image")
SUFFIX = {"left": ("eye", "_eye"), "right": ("eyeR", "_eyeR")}  # of the images, of the other two


class _File:
    """Never over an older one. Every write goes to Windows at once: safe if this program ends unexpectedly."""

    def __init__(self, path):
        self.path = Path(path)
        self._file = open(self.path, "xb")

    def _put(self, data: bytes) -> None:
        self._file.write(data)
        self._file.flush()

    def close(self) -> None:
        if not self._file.closed:
            try:
                self._file.flush()
                os.fsync(self._file.fileno())
            finally:
                self._file.close()


class EyeWriter(_File):
    def __init__(self, path):
        super().__init__(path)
        self.images = 0

    def write(self, image: np.ndarray, ms: float, clock_ms: float, pupil, pad, origin=(0, 0)) -> None:
        """origin: x and y of the saved image in the image of the camera."""
        if image.dtype != np.uint8 or image.ndim != 2:
            raise ValueError(f"{image.dtype} {image.shape} is not an image of the eye camera")
        h, w = image.shape
        eye = (pupil.x - origin[0], pupil.y - origin[1], pupil.diameter / 2) if pupil.found else (-1, -1, -1)
        place = (pad.x, pad.y) if pad.x == pad.x else (-1, -1)
        head = np.array([ms, clock_ms, *place, w, h, *eye], dtype="<f8")
        self._put(head.tobytes() + np.ascontiguousarray(image).tobytes())
        self.images += 1


class TraceWriter(_File):
    def __init__(self, path):
        super().__init__(path)
        self.lines = 0
        self._put((",".join(COLUMNS) + "\r\n").encode())

    def write(self, number: int, ms: float, clock_ms: float, pupil, pad, saved: bool) -> None:
        values = (pupil.x, pupil.y, pupil.diameter, pupil.long_axis, pupil.short_axis, pupil.brightness, pupil.quality, *pad)
        text = ["" if v != v else f"{v:.3f}" for v in values]
        self._put((",".join([str(number), f"{ms:.3f}", f"{clock_ms:.3f}", *text, str(int(saved))]) + "\r\n").encode())
        self.lines += 1


def read_eye(path) -> tuple[np.ndarray, np.ndarray]:
    """(meta [images x 9], images [images x rows x columns]) of an .eye file, not loaded into memory. The big-endian files
    of the early years are not read; calliopy does that."""
    path = Path(path)
    head = np.fromfile(path, "<f8", META)
    w, h = (head[4], head[5]) if len(head) == META else (0, 0)
    if not (1 <= w <= 20000 and 1 <= h <= 20000 and w % 1 == 0 and h % 1 == 0):
        raise ValueError(f"{path.name} is not an .eye file, or one from before the present format")
    kind = np.dtype([("meta", "<f8", (META,)), ("image", "u1", (int(h), int(w)))])
    data = np.memmap(path, kind, "r", shape=(path.stat().st_size // kind.itemsize,))
    if not (np.all(data["meta"][:, 4] == w) and np.all(data["meta"][:, 5] == h)):
        raise ValueError(f"{path.name}: the size of the images changes within the file")
    return data["meta"], data["image"]
