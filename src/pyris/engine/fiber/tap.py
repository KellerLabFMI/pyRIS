"""The mean of each fiber ROI in every frame, sent from the camera process to the window in small batches."""

from __future__ import annotations

import time

import numpy as np

from .traces import roi_means


class RoiTap:
    EVERY_S = 0.05

    def __init__(self, version: int, rois: list, send, every_s: float = EVERY_S):
        self.send, self.every_s = send, every_s
        self._numbers, self._means, self._came = [], [], []
        self._sent = time.perf_counter()
        self.set(version, rois)

    def set(self, version: int, rois: list) -> None:
        """version: tells which ROIs the values belong to."""
        if self._numbers:
            self.flush()
        self.version, self.rois = version, rois

    def add(self, number: int, frame) -> None:
        """number: of the frame, 1 for the first; it goes on over lost frames."""
        self._numbers.append(number)
        self._came.append(time.perf_counter())
        self._means.append(roi_means(frame, self.rois))
        if time.perf_counter() - self._sent >= self.every_s:
            self.flush()

    def flush(self) -> None:
        self._sent = time.perf_counter()
        if self._numbers:
            self.send("traces", (self.version, np.array(self._numbers), np.array(self._means).reshape(len(self._numbers), -1), np.array(self._came)))
            self._numbers, self._means, self._came = [], [], []
