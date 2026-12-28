"""PicoQuant .ptu with images, of SymPhoTime, Leica LAS X and others, with the package ptufile (Christoph Gohlke, BSD-3-Clause). The file is a list of all photons and of
the pulses with which lines and frames begin. ptufile counts the photons of each pixel; it gets only the records of the frame that is wanted, so that a long
file is not gone through again for each frame.

A file that pyRIS has recorded says itself how the scanner moved, and is read by twophoton/flim/offline.py. It is here only if its images are gone: then a
first image is made from its photons.
"""

from __future__ import annotations

import numpy as np

from ..twophoton.flim.ptu import DETAILS, read_header
from .lifetimes import LifetimeFile
from .other import Part, names_of

PIECE = 1 << 22  # records that are looked through at once
FIRST = 1 << 24  # records of a file of pyRIS for its image
STEPS = 320  # with more steps of time several are taken together: a unit can have thousands, and each pixel has all of them
ROOM = 1 << 25  # numbers that are made at once


class Ptu(LifetimeFile):
    def __init__(self, path):
        super().__init__(path)
        from ptufile import PtuFile
        self._ptu = f = PtuFile(path, memmap=True)
        if not f.is_t3 or not f.is_image or not {"Y", "X", "H"} <= set(f.dims):
            raise ValueError(f"{self.path.name} has no images: it is a measurement at one point, or its photons were not timed after laser pulses.")
        sizes = f.sizes
        times, depths = sizes.get("T", 1), sizes.get("Z", 1)
        um = float(f.tags.get("ImgHdr_PixResol") or 0)
        every = f.volume_time if depths > 1 else f.frame_time
        # the channels of a file are counted from 0 there, on the unit from 1
        self.parts = [Part(sizes["Y"], sizes["X"], np.dtype(np.uint32), names_of([f"channel {c + 1}" for c in f.active_channels], sizes.get("C", 1)), "", times, depths,
                           (um, um), hz=1 / every if every > 0 and times > 1 else 0.0)]
        self.unit = str(f.tags.get("HW_Type", ""))
        self._per = -(-sizes["H"] // STEPS)
        self._records = f.read_records(copy=False)
        self._cuts = self._frames(times * depths)
        self.ready()

    def _frames(self, n: int) -> list | None:
        """Where the records of each frame begin and end. None: it cannot be told."""
        if n == 1:
            return None
        f, found = self._ptu, []
        for k in range(0, len(self._records), PIECE):
            found.append(np.flatnonzero(f.decode_records(self._records[k:k + PIECE])["marker"] & f.frame_change_mask) + k)
        at, end = np.concatenate(found).tolist(), len(self._records)
        if f._info.skip_first_frame:  # what is before the first pulse is no whole frame: a frame begins with its pulse
            cuts = [(a, b) for a, b in zip(at, [*(b + 1 for b in at[1:]), end])]
        else:
            cuts = [(a, b) for a, b in zip([0, *(a + 1 for a in at)], [*(a + 1 for a in at), end])]
        return cuts[:n] if len(cuts) >= n else None

    def clock_of(self, part):
        f = self._ptu
        rate = float(f.frequency) or 0.0
        return f.tcspc_resolution * 1e12 * self._per, 1e9 / rate if rate > 0 else 0.0, max(1, round(f.global_resolution * rate))

    def _decoded(self, channel: int, times: range, depth: int, lines: slice, steps: slice) -> np.ndarray:
        """[line, pixel, step] of times that follow each other. Only one time if there are several depths, or if the frames were not found."""
        f, one, more = self._ptu, times[0], {}
        depths = f.sizes.get("Z", 1)
        if self._cuts:
            more["records"] = self._records[self._cuts[one * depths + depth][0]:self._cuts[times[-1] * depths + depth][1]]
        place = {"T": (slice(None, None, -1) if len(times) > 1 else 0) if self._cuts else one, "Z": 0 if self._cuts else depth, "Y": lines, "X": slice(None), "C": channel, "H": steps}
        out = f.decode_image([place[d] for d in f.dims], dtype=np.uint32 if steps.step == -1 else np.uint16, keepdims=False, **more)
        return out if out.ndim == 3 else out[..., None]

    def histogram(self, part, channel, time, depth):
        return self._decoded(channel, range(time, time + 1), depth, slice(None), slice(None, None, self._per))

    def summed(self, part, channel, times, depth):
        together = len(times) if self._cuts and part.depths == 1 else 1
        lines = max(1, ROOM * self._per // (part.width * self._ptu.sizes["H"]))
        for t in range(0, len(times), together):
            for y in range(0, part.height, lines):
                with self.lock:
                    piece = self._decoded(channel, times[t:t + together], depth, slice(y, min(part.height, y + lines)), slice(None, None, self._per))
                yield y, piece

    def plane(self, part, channel, time, depth, y0, y1):
        return self._decoded(channel, range(time, time + 1), depth, slice(None), slice(None, None, -1))[..., 0]

    def close(self):
        self._records = None
        self._ptu.close()


class Ours(LifetimeFile):
    """The photons of a recording of pyRIS whose images are not beside it."""

    ours = True

    def __init__(self, path, details: dict):
        super().__init__(path)
        from ..twophoton.flim import offline
        view, _ = offline.load(path, most=FIRST)
        self._counts = view.counts[:, view.info["flyback"]:].astype(np.uint32)
        note = f"the photons of the first {view.seconds:.3g} s: the images of this recording are not in its folder"
        self.parts = [Part(*self._counts.shape[1:], np.dtype(np.uint32), names_of([details["channels"][k] for k in view.detectors], len(view.detectors)), notes=[note])]
        self.ready()

    def plane(self, part, channel, time, depth, y0, y1):
        return self._counts[channel]


def has_images(path) -> bool:
    """Not a decay or a correlation, measured at one point."""
    try:
        tags = read_header(path)[0]
    except (OSError, ValueError):
        return False
    return tags.get("Measurement_SubMode") == 3 and min(tags.get("ImgHdr_PixX", 2), tags.get("ImgHdr_PixY", 2)) > 1


def open_file(path) -> LifetimeFile:
    if DETAILS in read_header(path)[0]:
        from ..twophoton.flim.ptu import details_of
        return Ours(path, details_of(path))
    return Ptu(path)
