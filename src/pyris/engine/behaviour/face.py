"""Two values of an image with a pupil that the lab's analysis (calliopy, find_saccades) takes from all images of a recording: whether the eye is closed,
and how much the face moves. They are measured live, because not every image has to be saved.

    eye_brightness   the mean of 21 x 21 pixels around the place where the pupil was seen last. It changes when the animal blinks
    face_motion      how much brighter the image became since the one before: the sum over all pixels that did, in a square of 50 x 50 pixels in each
                     corner of the saved part, and of these four the mean. Not known if the image before was not followed, or if the saved part is smaller
"""

from __future__ import annotations

import numpy as np


class Face:
    NAMES = ("eye_brightness", "face_motion")
    AROUND, CORNER = 10, 50  # pixels of the camera image

    def __init__(self):
        self._at = None  # of the pupil
        self._before = None, None, None  # of the image before: its number, the saved part, and its corners

    def measure(self, image: np.ndarray, x: float, y: float, number: int, saved=None) -> tuple[float, float]:
        """x, y: of the pupil, NaN if it was not found. number: of the image, as the camera counts. saved: the part that is saved (x, y, width, height)."""
        rows, columns = image.shape
        if np.isfinite(x) and np.isfinite(y):
            self._at = min(max(int(x + 0.5), 0), columns - 1), min(max(int(y + 0.5), 0), rows - 1)
        brightness = motion = np.nan
        if self._at is not None:
            (x, y), n = self._at, self.AROUND
            brightness = float(image[max(0, y - n):y + n + 1, max(0, x - n):x + n + 1].mean())
        corners = self._corners(image, saved)
        last, there, before = self._before
        self._before = number, saved, corners
        if corners is not None and last == number - 1 and there == saved:
            motion = int((np.maximum(corners, before) - before).sum()) / len(corners)
        return brightness, motion

    def _corners(self, image: np.ndarray, saved) -> np.ndarray | None:
        x, y, w, h = saved or (0, 0, *image.shape[::-1])
        n = self.CORNER
        return None if min(w, h) < n else np.stack([image[r:r + n, c:c + n] for r in (y, y + h - n) for c in (x, x + w - n)])
