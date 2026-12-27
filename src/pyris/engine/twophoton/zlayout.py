"""How the frames of a z series are divided into depths. The data viewer asks this of every recording that is opened, so nothing slow to load is needed
here (scipy is).

A file is one or several stacks, each `depths` times `frames` frames (one piezo layer; order "depths": one stack with a time series at
each depth). Files of pyRIS say this in their .ini. Those of Iris give only the frames and the step per depth, and no size of a pixel:
the user completes it (Layout).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np


@dataclass(frozen=True)
class Layout:
    """How the frames of one channel and layer are divided. z_um: depth of each image, as recorded (up or down)."""

    frames: int  # per depth
    z_um: tuple
    stacks: int = 1
    first: int = 0  # number of the first frame of this file in the recording
    um_per_px: tuple = (0.0, 0.0)  # x, y; 0: not known
    known: bool = True  # False: the file does not say it all
    timed: bool = False  # a time series, too: stack after stack, or one at each depth
    step_known: bool = True  # False: the file says nothing about the depths, z_um has 1 µm from one to the next

    @property
    def step_um(self) -> float:
        return abs(self.z_um[-1] - self.z_um[0]) / (len(self.z_um) - 1) if len(self.z_um) > 1 else 0.0

    def numbers(self, n: int, stack: int) -> list[tuple[int, range]]:
        """(number of the depth, its frames in this file) of a stack, for a file of n frames. Depths that are in another file are left out."""
        out = []
        for d in range(len(self.z_um)):
            a = (stack * len(self.z_um) + d) * self.frames - self.first
            frames = range(max(0, a), min(n, a + self.frames))
            if len(frames):
                out.append((d, frames))
        return out

    def places(self, frames) -> tuple[np.ndarray, np.ndarray]:
        """(stack, number of the depth) of frames of this file. Those after the last stack have one that is not in range(stacks)."""
        return np.divmod((self.first + np.asarray(frames)) // self.frames, len(self.z_um))

    def stacks_in(self, n: int) -> list[int]:
        """Those of which this file has more than one depth."""
        return [s for s in range(self.stacks) if len(self.numbers(n, s)) > 1]

    def with_step(self, step_um: float) -> "Layout":
        """The user has entered it."""
        way = -step_um if self.z_um[-1] < self.z_um[0] else step_um
        return replace(self, z_um=tuple(way * k for k in range(len(self.z_um))), step_known=True)

    def changed(self, n: int, frames: int, step_um: float, um_per_px) -> "Layout":
        """With what the user has entered. A step that is not that of the file gives new depths."""
        out = replace(self, um_per_px=tuple(float(v) for v in um_per_px))
        if not self.known and frames != self.frames:
            way = -self.step_um if self.z_um[-1] < self.z_um[0] else self.step_um or 1.0
            out = replace(out, frames=frames, z_um=tuple(way * k for k in range(max(1, n // frames))))
        if abs(step_um - out.step_um) > 1e-6:
            way = -1.0 if out.z_um[-1] < out.z_um[0] else 1.0
            out = replace(out, z_um=tuple(out.z_um[0] + way * step_um * k for k in range(len(out.z_um))))
        return out


def _numbers(text) -> list[float]:
    try:
        return [float(v) for v in str(text or "").split()]
    except ValueError:
        return []


def zoom_of(movie) -> tuple | None:
    """(volt of the resonant scanner, volt of the y galvo, pixels, lines) of a file of Iris, which decide the size of a pixel. None: it does not say them."""
    info = getattr(movie, "info", None) or {}
    volts = [(_numbers(info.get(f"CRS.{k}")) or [0.0])[0] for k in ("amplitude", "FrameGalvoAmp")]
    return (*volts, int(movie.width), int(movie.height)) if min(volts) > 0 else None


def um_for(settings: dict, movie) -> tuple:
    """Size of a pixel (x, y) for a file that does not say it: as it was entered or found for its zoom. For another zoom it follows from the size that was entered last, because
    the field is as large as the voltage of the scanners. settings: cfg["stack3d"]. (0, 0): not known."""
    zoom, known = zoom_of(movie), settings.get("um_by_zoom") or []
    if zoom is not None and known:
        for *of, x, y in known:
            if tuple(of) == zoom:
                return float(x), float(y)
        *of, x, y = known[-1]
        return x * zoom[0] / of[0] * of[2] / zoom[2], y * zoom[1] / of[1] * of[3] / zoom[3]
    return tuple(float(v) for v in settings.get("um_per_px") or (0.0, 0.0))


def keep_um(settings: dict, movie, um) -> None:
    """For this file and others that do not say it. um: x, y."""
    um = [float(v) for v in um]
    settings["um_per_px"] = um
    if (zoom := zoom_of(movie)) is not None:
        keep_for_zoom(settings, zoom, um)


def keep_for_zoom(settings: dict, zoom: tuple, um) -> None:
    """zoom: as zoom_of gives it. um: x, y; 0: forgotten."""
    others = [k for k in settings.get("um_by_zoom") or [] if tuple(k[:4]) != tuple(zoom)]
    settings["um_by_zoom"] = others + ([[*zoom, *(float(v) for v in um)]] if min(um) > 0 else [])


def layout_of(movie, um_per_px=(0.0, 0.0)) -> Layout | None:
    """Of a channel of a two-photon recording (playback.BinMovie). None: it is no z series. um_per_px: x, y for a file that does not say it."""
    if (own := getattr(movie, "layout", None)) is not None:
        return own if min(own.um_per_px) > 0 else replace(own, um_per_px=tuple(float(v) for v in um_per_px))
    info = getattr(movie, "info", None)
    if info is None or getattr(movie, "format", movie.path.suffix) != ".bin":
        return None

    def one(key, other=0.0):
        return (_numbers(info.get(key)) or [other])[0]
    kind = info.get("pyris.scan.acquisition")
    um = tuple(_numbers(info.get("pyris.scan.um_per_px")))
    if len(um) != 2 or min(um) <= 0:
        um = tuple(float(v) for v in um_per_px)
    if kind:
        z = _numbers(info.get("pyris.scan.z_depths_um"))
        frames = int(one("pyris.scan.z_frames_per_depth"))
        if kind == "time" or len(z) < 2 or frames < 1:
            return None
        return Layout(frames, tuple(z), max(1, int(one("pyris.scan.z_stacks", 1))), int(one("pyris.first_frame_in_recording")), um,
                      timed=kind == "time_z")
    # framesperzstep > 0 says that it is a z series; the frames of a depth are framesperlayer (so does calliope, and the images agree)
    frames, step = int(one("FPGA.framesperzstep")), one("FPGA.zstep")
    if frames > 0:
        frames = int(one("FPGA.framesperlayer")) or frames
    if frames < 1 or step == 0 or movie.n // frames < 2:
        return None
    return Layout(frames, tuple(step * k for k in range(movie.n // frames)), um_per_px=um, known=False)
