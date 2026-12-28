"""Scanbox (Neurolabware) .sbx: the numbers of all images one after the other, [frame, line, pixel, channel], turned upside down: 65535 is no light. The .mat with the
same name says what they are.

Its TTL inputs are moments, each with the frame and the line during which it came.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..stim.rows import Row
from .other import File, Part
from .pieces import counts_of

WIDTH = 796  # pixels of a line, where the .mat does not say it
LINES = 512
NAMES = ("PMT 0", "PMT 1", "PMT 2", "PMT 3")
AROUND = 1 << 16  # the counter of the frames of the inputs begins anew
MOST_ABOUT = 1 << 30


def _about(path: Path):
    """info in the .mat"""
    from scipy.io import loadmat
    mat = path.with_suffix(".mat")
    if mat.stat().st_size > MOST_ABOUT:
        raise ValueError(f"{mat.name} is too large.")
    try:
        return loadmat(mat, squeeze_me=True, struct_as_record=False, variable_names=["info"])["info"]
    except NotImplementedError:
        raise ValueError(f"{mat.name} is a MATLAB file of version 7.3. Load it in MATLAB and save it with -v7.") from None
    except (KeyError, TypeError) as error:
        raise ValueError(f"{mat.name} does not describe a recording of Scanbox.") from error


def _get(info, name: str, otherwise=None):
    """A value further in: "config.magnification"."""
    for part in name.split("."):
        info = getattr(info, part, None)
        if info is None:
            return otherwise
    return info


def _numbers(info, name: str) -> np.ndarray:
    x = np.atleast_1d(np.asarray(_get(info, name, ())))
    return x.astype(float).ravel() if x.dtype.kind in "biuf" else np.zeros(0)


class ScanboxFile(File):
    by_lines = True

    def __init__(self, path):
        super().__init__(path)
        info = self.info = _about(self.path)
        size = _numbers(info, "sz").astype(int)
        two_ways = int(_get(info, "scanmode", 1)) == 0
        lines = int(size[0]) if len(size) == 2 else int(_get(info, "recordsPerBuffer", LINES)) * (2 if two_ways else 1)
        width = int(size[1]) if len(size) == 2 else WIDTH
        chosen = int(_get(info, "channels", 0) or 0)
        many = int(_get(info, "chan.nchan", 0) or 0)  # since version 3
        if many:
            save = _numbers(info, "chan.save")
            names = [NAMES[k] for k in np.flatnonzero(save[:4])] if (save[:4] > 0).sum() == many else list(NAMES[:many])
        else:
            names = {1: list(NAMES[:2]), 2: ["PMT 0"], 3: ["PMT 1"]}.get(chosen)
        if not names or not 0 < lines <= 1 << 16 or not 0 < width <= 1 << 16:
            raise ValueError(f"{self.path.with_suffix('.mat').name} does not say the size of the images.")
        n = self.path.stat().st_size // (2 * lines * width * len(names))
        if not n:
            raise ValueError(f"{self.path.name} has no images.")
        resonant = float(_get(info, "resfreq", 0) or 0)
        self.hz = resonant * (2 if two_ways else 1) / lines
        planes, notes = 1, []
        if int(_get(info, "volscan", 0) or 0):
            wave, how = _numbers(info, "otwave"), _numbers(info, "otparam")
            planes = len(wave) or (int(how[2]) if len(how) > 2 else 1)
            planes = max(1, min(planes, n))
        um = _numbers(info, "otwave_um")
        step = float(um[1] - um[0]) if len(um) == planes > 1 and np.allclose(np.diff(um), um[1] - um[0], atol=0.01) else 0.0
        times = -(-n // planes)
        self._values = np.memmap(self.path, "<u2", "r", shape=(n, lines, width, len(names)))
        self.parts = [Part(lines, width, np.dtype(np.uint16), names, times=times, depths=planes, um=self._um(), step_um=step, hz=self.hz / planes,
                           missing={(times - 1, k) for k in range((n - 1) % planes + 1, planes)}, notes=notes)]
        self.n = n
        self.ready()

    def _um(self) -> tuple[float, float]:
        sizes, k = np.atleast_1d(_get(self.info, "calibration", np.zeros(0))), int(_get(self.info, "config.magnification", 0) or 0)
        if not 1 <= k <= len(sizes):
            return 0.0, 0.0
        x, y = (_numbers(sizes[k - 1], a) for a in "xy")
        return (float(x[0]), float(y[0])) if len(x) == len(y) == 1 and 0 < x[0] < 1000 and 0 < y[0] < 1000 else (0.0, 0.0)

    def plane(self, part, channel, time, depth, y0, y1):
        return ~self._values[time * part.depths + depth, y0:y1, :, channel]


def open_file(path) -> ScanboxFile:
    return ScanboxFile(path)


def signals_of(path, zero: float = 0.0) -> tuple[list, list[str]]:
    from . import open_file as opened
    file = opened(path)
    frame, line, which = (_numbers(file.info, n) for n in ("frame", "line", "event_id"))
    if not len(frame) or not len(frame) == len(line) == len(which) or not file.hz:
        return [], []
    frame = frame + AROUND * np.cumsum(np.r_[0, np.diff(frame) < -AROUND / 2])
    at = (frame + line / file.parts[0].height) / file.hz
    here = (at >= 0) & (at <= file.n / file.hz)
    at, which = at[here], which[here].astype(int)
    rows = [Row(f"TTL {bit}", np.sort(at[which >> bit & 1 != 0]), np.sort(at[which >> bit & 1 != 0])) for bit in range(2)]
    rows = [r for r in rows if len(r.on)]
    if not rows:
        return [], []
    return [counts_of(path, rows, "When the inputs of Scanbox changed, to a line of the images", "Scanbox, TTL per second", (0.0, file.n / file.hz))], []


