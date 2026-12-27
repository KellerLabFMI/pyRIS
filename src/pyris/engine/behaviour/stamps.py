"""The time stamp that the camera itself gave each image, and the same moment on the clock of the computer. No Qt.

The camera counts on a clock of its own: when that began nobody knows, unless it follows the clock of the network (PTP), and it runs a little faster or slower than the one of the
computer. An image can arrive late, but never early: so the images that arrived soonest say how the two clocks belong together. The times found this way come as evenly as
the camera took the images. They all lie late by the shortest way from the camera to this program, which only the pulses of the exposures can tell (exposures.py).
"""

from __future__ import annotations

import numpy as np

from .eyefile import _File

SPAN_S = 10.0  # only a longer recording tells how much faster one clock is
MOST = 5e-4  # so much faster at most. Those of cameras and computers differ by less than 0.0001
JUMP_S = 1.0  # the clock of the camera was set


def on_computer(stamps: np.ndarray, arrived: np.ndarray) -> np.ndarray | None:
    """stamps: ns, int64; arrived: s. The time of each image in s, on the clock of arrived. None: the clock of the camera was set in between."""
    since = (stamps - stamps[0]) / 1e9
    step = np.diff(since)
    if (step <= 0).any() or (step - np.diff(arrived) > JUMP_S).any():
        return None
    late = arrived - arrived[0] - since
    faster = 0.0
    if since[-1] >= SPAN_S:
        first = np.unique(since.astype(int), return_index=True)[1]
        soonest = [a + int(late[a:b].argmin()) for a, b in zip(first, [*first[1:], len(late)])]  # of each second
        below: list[int] = []  # the line that lies under all of them, bent as little as can be
        for k in soonest:
            while len(below) > 1 and _slope(since, late, below[-2], k) <= _slope(since, late, below[-2], below[-1]):
                below.pop()
            below.append(k)
        right = max(1, int(np.searchsorted(since[below], since[-1] / 2)))
        if right < len(below):
            faster = float(np.clip(_slope(since, late, below[right - 1], below[right]), -MOST, MOST))
    late = late - faster * since
    return arrived[0] + since * (1 + faster) + late.min()


def _slope(x, y, a: int, b: int) -> float:
    return (y[b] - y[a]) / (x[b] - x[a])


class StampsWriter(_File):
    """image: which one of the recording, counted from 0, as in the other files. camera_ns: the time stamp as the camera gave it. ms: the same moment since the start signal
    rose, on the clock of the computer; empty if that is not known."""

    def write(self, images, stamps: np.ndarray, times, rise: float) -> None:
        ms = [""] * len(stamps) if times is None else [f"{1000 * (t - rise):.3f}" for t in times.tolist()]
        self._put(b"image,camera_ns,ms\r\n", "".join(f"{i},{ns},{t}\r\n" for i, ns, t in zip(images, stamps.tolist(), ms)).encode())
