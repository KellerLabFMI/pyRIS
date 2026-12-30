"""A table beside each recording with what came from outside of pyRIS (outside.py), written while the recording runs: <recording>_bonsai.csv, <recording>_harp.csv or _inputs.csv.

Who lays a row down never waits: each file has a queue and a thread of its own. Like the .lvd file it has a temporary name until the recording is completed. A recording in which
nothing came gets no file.
"""

from __future__ import annotations

import csv
import queue
import threading
import time
from collections import deque
from pathlib import Path

from .. import savefile

KEPT_S = 65.0  # rows from before a recording: a little more than the longest time before the start trigger (settings.LONGEST_S)
MOST_KEPT = 200_000
MOST_WAITING = 500_000  # rows for a disk that does not answer; further ones are lost and counted
FLUSH_S = 1.0


class _Open:
    def __init__(self, path: Path, head, rise: int, rate: float):
        self.path, self.head, self.rise, self.rate = path, head, rise, rate
        self.rows: queue.Queue = queue.Queue()
        self.lost, self.written, self.problem = 0, 0, ""
        self.over = self.gap = False
        self.thread = threading.Thread(target=self._write, name=f"write {path.name}", daemon=True)
        self.thread.start()

    def lay(self, sample: float, cells) -> None:
        if self.over:
            return
        if self.rows.qsize() >= MOST_WAITING or self.problem:
            self.lost += 1
        else:
            self.rows.put((sample, cells))

    def _write(self) -> None:
        file = None
        try:
            if (row := self.rows.get()) is None:
                return
            file = open(self.path, "x", encoding="utf-8", newline="")
            out, flushed = csv.writer(file, lineterminator="\n"), time.monotonic()
            out.writerow(("time_s", *self.head))
            while row is not None:
                sample, cells = row
                out.writerow((f"{(sample - self.rise) / self.rate:.4f}", *cells))
                self.written += 1
                if self.rows.empty() or time.monotonic() - flushed > FLUSH_S:
                    file.flush()
                    flushed = time.monotonic()
                row = self.rows.get()
        except OSError as error:
            self.problem = str(error)
        finally:
            if file is not None:
                try:
                    file.close()
                except OSError as error:
                    self.problem = self.problem or str(error)


class SideFile:
    def __init__(self, ending: str, head):
        self.ending, self.head = ending, tuple(head)
        self._kept: deque = deque(maxlen=MOST_KEPT)  # (sample, cells)
        self._files: dict = {}  # part of the recorder -> _Open
        self._lock = threading.Lock()  # for moments only

    def listen(self, rate: float) -> None:
        """The samples are counted from 0 again."""
        with self._lock:
            self._rate = rate
            self._kept.clear()

    def lay(self, sample: float, cells) -> None:
        with self._lock:
            self._kept.append((sample, cells))
            while sample - self._kept[0][0] > KEPT_S * self._rate:
                self._kept.popleft()
            for f in self._files.values():
                f.lay(sample, cells)

    def begin(self, part, path: Path, rate: float) -> None:
        """A recording has begun; path: its file without an ending."""
        f = _Open(path.with_name(f"{path.name}{self.ending}"), self.head, part.rise, rate)
        with self._lock:
            for sample, cells in self._kept:
                if sample >= part.first:
                    f.lay(sample, cells)
            self._files[part] = f

    def gap(self) -> None:
        """Nothing comes now although it should: the recordings that run say so."""
        for f in list(self._files.values()):
            f.gap = f.gap or not f.over

    def end(self, part) -> None:
        """Nothing that comes from now on belongs to it."""
        if (f := self._files.get(part)) is not None:
            f.over = True
            f.rows.put(None)

    def complete(self, part, path: Path) -> list[str]:
        """The file gets the name of its recording. Returns what is wrong. Waits for the disk."""
        with self._lock:
            f = self._files.pop(part, None)
        if f is None:
            return []
        f.thread.join(timeout=30)
        out, new = [], path.with_name(f"{path.name}{self.ending}")
        if f.thread.is_alive():
            return [f"{f.path.name} is not written yet, and keeps this name"]
        if f.problem or f.lost:
            out.append(f"{new.name}: {f.lost + f.rows.qsize()} rows could not be written{': ' * bool(f.problem)}{f.problem}")
        if f.gap:
            out.append(f"{new.name}: the device did not answer for a while, so rows are missing")
        if f.written and new != f.path:
            if new.exists():
                out.append(f"there is a {new.name} already, it was not touched: see {f.path.name}")
            else:
                savefile.replace(f.path, new)
        return out
