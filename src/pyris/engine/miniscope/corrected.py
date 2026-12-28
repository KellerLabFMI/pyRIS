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
import threading
import time
from pathlib import Path

import numpy as np

from ..files import check_disk
from ..registration import FIRST, Reference, shifted
from ..savefile import replace
from ..widfile import WidWriter
from .background import background

ENDING = "-corrected"
COUNTS = 16  # an 8-bit camera: 255 x 16 fits well into 16 bits
MEAN_OF = 100  # frames for the mean of the background
RESERVE_GB = 20.0  # that stay free on the disk: it is the one that recordings go to


def fits(movie) -> bool:
    """It was made by a miniscope, and is not such a copy itself."""
    return {"Focus", "LED_percent"} <= set(movie.info) and "Corrected_from" not in movie.info and movie.format == ".wid" and not movie.other


def path_of(movie) -> Path:
    return movie.path.with_name(f"{movie.path.stem}{ENDING}.wid")


class Copy:
    """One copy, made in a thread. waits(): True while it has to stand still."""

    def __init__(self, movie, records, waits=lambda: False):
        self.movie, self.records, self.waits = movie, Path(records), waits
        self.path = path_of(movie)
        self.done, self.unclear = 0, 0  # frames
        self.error, self.finished = "", False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="corrected copy", daemon=True)

    def start(self) -> "Copy":
        self._thread.start()
        return self

    def running(self) -> bool:
        return self._thread.is_alive()

    def stop(self, wait_s: float = 5.0) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(wait_s)

    def _go_on(self) -> bool:
        while not self._stop.is_set() and self.waits():
            self._stop.wait(0.2)
        return not self._stop.is_set()

    # ---- in the thread
    def _run(self) -> None:
        begun = []
        try:
            if self.path.exists():
                raise FileExistsError(f"{self.path.name} is there already.")
            m = self.movie
            if problem := check_disk(self.path.parent, m.n * (4 + 2 * m.width * m.height), RESERVE_GB):
                raise OSError(problem.replace("the recording needs", "the copy needs"))
            self.records.mkdir(parents=True, exist_ok=True)
            table = self.records / f"{self.path.stem}.csv"
            new = {final: final.with_name(final.name + ".tmp") for final in (table, self.path.with_suffix(".wii"), self.path)}  # the movie comes last
            for file in new.values():
                file.unlink(missing_ok=True)  # of a program that was ended
            begun = list(new.values())
            if self._write(new[self.path], new[table]):
                self._write_wii(new[self.path.with_suffix(".wii")])
                for final, file in new.items():
                    replace(file, final)
                self.finished = True
        except Exception as error:
            self.error = str(error) or type(error).__name__
        finally:
            for file in begun:
                try:
                    file.unlink(missing_ok=True)
                except OSError:
                    pass  # it is written over the next time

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
            if not self._go_on():
                return False
            reference.find({0: m.frame(int(i))})
        reference.n = max(reference.n, FIRST)  # of a short recording: complete all the same
        mean, some = np.zeros((m.height, m.width), np.float32), self._good(MEAN_OF)
        for i in some:
            if not self._go_on():
                return False
            mean += background(m.frame(int(i)), neuron) / len(some)
        out = WidWriter(movie_file)
        try:
            with open(table, "w", encoding="utf-8", newline="") as f:
                rows = csv.writer(f)
                rows.writerow(["frame", "lines", "pixels", "clear"])
                for i in range(m.n):
                    if not self._go_on():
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
