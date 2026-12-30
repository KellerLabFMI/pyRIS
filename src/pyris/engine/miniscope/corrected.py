"""A copy of a one-photon movie without the movement of the brain and without the uneven light from out of focus, for the traces and for programs that find cells.

The recorded file is only read. Beside it a new one is written, <recording>_<channel>-corrected.wid with its .wii, and into the records folder
<recording>_<channel>-corrected.csv, which says for each frame by how many lines and pixels it was moved, and if its place was clear.

  movement     each frame is moved as a whole, by whole pixels, onto the mean of FIRST frames from all over the recording (registration.py). What bends or
               turns within the image stays
  background   what is much wider than a neuron is subtracted from each frame, and its mean over the recording added again (background.py). So the
               counts stay above 0, and ΔF/F can be computed; it is smaller than that of the neuron alone, because the background is part of F
  counts       times COUNTS, so that the parts of a count that the moving mean of the background gives are not lost

It gives way to everything: it stands still while anything is recorded on this computer.
"""

from __future__ import annotations

import csv
import time
from pathlib import Path

import numpy as np

from ..copying import RESERVE_GB, Copying
from ..registration import FIRST, Reference, shifted
from ..widfile import WidWriter
from .background import background

ENDING = "-corrected"
COUNTS = 16  # an 8-bit camera: 255 x 16 fits well into 16 bits
MEAN_OF = 100  # frames for the mean of the background


def fits(movie) -> bool:
    """It was made by a miniscope, and is not such a copy itself."""
    return {"Focus", "LED_percent"} <= set(movie.info) and "Corrected_from" not in movie.info and movie.format == ".wid" and not movie.other


def path_of(movie) -> Path:
    return movie.path.with_name(f"{movie.path.stem}{ENDING}.wid")


class Copy(Copying):
    """One copy, made in a thread."""

    def __init__(self, movie, records, waits=lambda: False):
        super().__init__(waits)
        self.movie, self.path, self.total, self.unclear = movie, path_of(movie), movie.n, 0  # unclear: frames
        self.table = Path(records) / f"{self.path.stem}.csv"
        self.reserve_gb = RESERVE_GB

    def files(self) -> list[Path]:
        return [self.table, self.path.with_suffix(".wii"), self.path]

    def bytes(self) -> int:
        return self.movie.n * (4 + 2 * self.movie.width * self.movie.height)

    # ---- in the thread
    def write(self, new: dict[Path, Path]) -> bool:
        if not self._write(new[self.path], new[self.table]):
            return False
        self._write_wii(new[self.path.with_suffix(".wii")])
        return True

    def _good(self, n: int) -> np.ndarray:
        """So many frames from all over the recording, without blank ones."""
        there = np.flatnonzero(~self.movie.blank)
        if not len(there):
            raise ValueError("All images are blank.")
        return there[np.unique(np.linspace(0, len(there) - 1, min(n, len(there))).astype(int))]

    def _write(self, movie_file: Path, table: Path) -> bool:
        m = self.movie
        if not m.info.get("Neuron_px"):
            raise ValueError(f"{m.path.stem}.wii does not say how large a neuron is (Neuron_px).")
        neuron = float(m.info["Neuron_px"])
        reference = Reference(wide=neuron)
        for i in self._good(FIRST):
            if not self.go_on():
                return False
            reference.find({0: m.frame(int(i))})
        reference.n = max(reference.n, FIRST)  # of a short recording: complete all the same
        mean, some = np.zeros((m.height, m.width), np.float32), self._good(MEAN_OF)
        for i in some:
            if not self.go_on():
                return False
            mean += background(m.frame(int(i)), neuron) / len(some)
        out = WidWriter(movie_file)
        try:
            with open(table, "w", encoding="utf-8", newline="") as f:
                rows = csv.writer(f)
                rows.writerow(["frame", "lines", "pixels", "clear"])
                for i in range(m.n):
                    if not self.go_on():
                        return False
                    frame = m.frame(i)
                    if m.blank[i]:
                        by, clear = (0, 0), 0
                    else:
                        by = tuple(int(v) for v in np.round(reference.find({0: frame})))
                        clear = int(reference.unclear == 0)
                        self.unclear += not clear
                    flat = shifted(frame - background(frame, neuron), by) + mean
                    out.write(np.clip(np.rint(flat * COUNTS), 0, 65535).astype(np.uint16))
                    rows.writerow([i, *by, clear])
                    self.done = i + 1
                    time.sleep(0)  # the window and the devices come first
        finally:
            out.close()
        return True

    def _write_wii(self, file: Path) -> None:
        info = {k: v for k, v in self.movie.info.items() if k != "Bits_per_pixel"}
        info.update(Corrected_from=self.movie.path.name, Counts_multiplied_by=COUNTS)
        with open(file, "w", encoding="ascii", errors="replace", newline="\r\n") as f:
            f.write("\n".join(["[widefield config]", *(f"{k} = {v}" for k, v in info.items())]) + "\n")
