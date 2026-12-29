"""A copy of a widefield recording in which all cameras see the brain the same way round, for programs that know nothing of how they lie.

The recorded files stay as they are. The copy is a recording of its own beside them, <recording>-aligned, with a .wid and a .wii for each channel:

  aligned channels     each frame is laid as the first channel lies (coregister.py), between the pixels where that is needed. Where the camera saw nothing it is 0
  others               only flipped, pixel by pixel, so no count changes
  the first channel    as it is flipped on the screen, and all others with it
  time stamp           of the camera, in the first pixels: it stays there
  lost frames          the same as in the recording

Each .wii says of which file it is, and what was done.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from . import coregister
from .copying import Copying
from .files import record_folder
from .widfile import WidWriter, decode_pco_timestamp, write_wii

ENDING = "-aligned"
OF = "Aligned_from"
KEEP = ("Bits_per_pixel",)  # of the .wii. The rest is about the camera: its region, planes, an image splitter


def free_name(folder: Path, base: str, suffixes) -> str:
    """No digit at the end: that would be a stack ID."""
    for more in ("", *(f"-{letter}" for letter in "bcdefghijklmnopqrstuvwxyz")):
        name = f"{base}{ENDING}{more}"
        if not any((folder / f"{name}_{s}{e}").exists() for s in suffixes for e in (".wid", ".h5")):
            return name
    raise FileExistsError(f"There are too many aligned copies of {base}.")


class Lay:
    """How the frames of one channel are laid: flipped, or moved onto the first channel and then flipped."""

    def __init__(self, first, movie, flip: tuple[bool, bool]):
        self.flip, self.placed = flip, movie.placed
        self.shape = (movie.height, movie.width) if self.placed is None else (first.height, first.width)
        if self.placed is not None:  # from the middle of a pixel of the copy to a place on the recorded image, both as line and pixel
            def there(y, x):
                y, x = self.shape[0] - 1 - y if flip[1] else y, self.shape[1] - 1 - x if flip[0] else x
                z = complex(coregister.moved(x + 0.5 + 1j * (y + 0.5), self.placed))
                return np.array([z.imag - 0.5, z.real - 0.5])
            self.offset = there(0, 0)
            self.matrix = np.stack([there(1, 0) - self.offset, there(0, 1) - self.offset], axis=1)

    def __call__(self, frame: np.ndarray, stamp: int = 0) -> np.ndarray:
        """stamp: so many first pixels are the time, not the brain."""
        time = frame[0, :stamp].copy()
        if stamp and len(frame) > 1:
            frame = frame.copy()
            frame[0, :stamp] = frame[1, :stamp]
        if self.placed is None:
            out = frame[::-1 if self.flip[1] else 1, ::-1 if self.flip[0] else 1].copy()
        else:
            from scipy import ndimage
            out = ndimage.affine_transform(frame.astype(np.float32), self.matrix, self.offset, self.shape, order=1, mode="constant", cval=0.0)
            out = np.rint(out).astype(np.uint16)  # between counts, so never above the largest one
        if stamp:
            out[0, :stamp] = time
        return out


class Aligned(Copying):
    """Of all channels of rec, as they lie at this moment. flips: for each channel (left to right, top to bottom). records: the records_folder."""

    def __init__(self, rec, flips: list, records=None, waits=lambda: False):
        super().__init__(waits)
        first = rec.movies[0]
        self.lays = [(m, Lay(first, m, tuple(map(bool, f)))) for m, f in zip(rec.movies, flips, strict=True)]
        self.total = sum(m.n for m in rec.movies)
        folder, names = first.path.parent, [m.suffix for m in rec.movies]
        self.base = free_name(folder, rec.base, names)
        self.movies = [folder / f"{self.base}_{name}.wid" for name in names]
        self.path = self.movies[0]
        about = record_folder(records, self.base) if records else folder
        self.lost = {k: about / f"{p.stem}_frames.csv" for k, p in enumerate(self.movies) if rec.movies[k].part is None and rec.movies[k].layers == 1 and rec.movies[k]._frames_csv()}
        placed = {m.suffix: coregister.SAME for m in rec.movies[1:] if m.placed is not None}
        self.alignment = coregister.file_of(about, self.base) if placed else None
        self._first, self._placed = first.suffix, placed

    def files(self) -> list[Path]:
        return [*self.lost.values(), *([self.alignment] if self.alignment else []), *(p.with_suffix(".wii") for p in self.movies), *self.movies]

    def bytes(self) -> int:
        return sum(m.n * (4 + 2 * lay.shape[0] * lay.shape[1]) for m, lay in self.lays)

    def write(self, new: dict[Path, Path]) -> bool:
        for (m, lay), path in zip(self.lays, self.movies):
            stamp = m.stamp if m.stamp and decode_pco_timestamp(m.frame(0)) else 0
            out = WidWriter(new[path])
            try:
                for i in range(m.n):
                    if not self.go_on():
                        return False
                    out.write(lay(m.frame(i), stamp))
                    self.done += 1
            finally:
                out.close()
            self._write_wii(new[path.with_suffix(".wii")], m, lay)
        for k, file in self.lost.items():
            new[file].write_bytes(self.lays[k][0]._frames_csv().read_bytes())
        if self.alignment:  # they lie on each other now
            coregister.write(new[self.alignment], self._first, self._placed, "aligned copy")
        return True

    @staticmethod
    def _write_wii(file: Path, m, lay: Lay) -> None:
        try:
            exposure = float(m.info.get("ExpTime (90% duty cycle)", 0))
        except ValueError:
            exposure = 0.0
        height, width = lay.shape
        extra = {k: m.info[k] for k in KEEP if k in m.info}
        extra |= {OF: m.path.name, "Aligned_flipped_left_right": int(lay.flip[0]), "Aligned_flipped_top_bottom": int(lay.flip[1])}
        if lay.placed is not None:
            extra["Aligned_placed"] = " ".join(f"{float(v):.6f}" for v in lay.placed)
        write_wii(file, m.fps or 0, exposure, (0, 0, width, height), lay.shape, extra)
