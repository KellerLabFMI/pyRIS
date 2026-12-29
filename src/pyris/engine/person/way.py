"""The file ..._walk.csv beside a recording: where the head of the person was with every picture, and how the world moved (columns: walk.HEAD).

It is written while the recording runs, by the thread that listens to the process that shows, with the clock of the computer. When the recording is complete, its own time is put in front: each event of the
stimuli is in the list of events of the recording and here with the clock, and in between the time runs evenly."""

from __future__ import annotations

import csv
import io
import threading
from pathlib import Path

import numpy as np

from .. import savefile
from .walk import HEAD

CLOCK = "computer_clock_s"


class WayFile:
    def __init__(self, msg):
        self._msg = msg
        self._lock = threading.Lock()
        self._file, self._to = None, None

    def add(self, rows: list, to: tuple | None) -> None:
        """rows: walk.HEAD, with time.perf_counter() as the time. to: (folder, beginning of the name) of the recording that runs. None: there is none, and nothing is saved."""
        with self._lock:
            if to != self._to:
                self._close()
                self._to = to
                if to is not None:
                    try:
                        self._file = open(Path(to[0]) / f"{to[1]}_walk.csv", "w", encoding="utf-8", newline="")  # noqa: SIM115: stays open while it is recorded
                        self._file.write(",".join((CLOCK, *HEAD[1:])) + "\n")
                    except OSError as error:
                        self._gone(error)
            if self._file is not None:
                try:
                    self._file.write("".join(f"{t:.6f}," + ",".join(f"{x:.5g}" if k not in (3, 4) else f"{x:.4f}" for k, x in enumerate(more)) + "\n" for t, *more in rows))
                    self._file.flush()
                except OSError as error:
                    self._gone(error)

    def _gone(self, error) -> None:
        self._close()
        self._msg(f"Where the participant was cannot be saved: {error}. The recording goes on.", "ERROR")

    def _close(self) -> None:
        file, self._file = self._file, None
        if file is not None:
            try:
                file.close()
            except OSError:
                pass

    def close(self, name: str | None = None) -> None:
        """name: only that of this recording."""
        with self._lock:
            if name is None or self._to and self._to[1] == name:
                self._close()


def give_time(file: Path, events_file: Path, marks: list[tuple[float, str]]) -> str:
    """Put the time of the recording into the file. marks: (time.perf_counter(), name) of the events that were put into the recording. Returns what went wrong."""
    names = {name for _, name in marks}
    try:
        with open(events_file, encoding="utf-8", newline="") as f:
            found = [(float(r["time_s"]), r["name"]) for r in csv.DictReader(f) if r["kind"] == "marker" and r["name"] in names]
        with open(file, encoding="utf-8", newline="") as f:
            head, *rows = csv.reader(f)
        clock = np.array([float(r[0]) for r in rows])
    except (OSError, ValueError, KeyError) as error:
        return f"{file.name} keeps the clock of the computer: {error}"
    said = [name for _, name in marks]
    first = next((k for k in range(len(marks) - len(found), -1, -1) if said[k:k + len(found)] == [name for _, name in found]), None) if found else None
    if first is None:
        return f"{file.name} keeps the clock of the computer, because its events were not found in the recording"
    here, there = np.array([at for at, _ in marks[first:first + len(found)]]), np.array([t for t, _ in found])
    here, once = np.unique(here, return_index=True)
    there = there[once]
    time = np.interp(clock, here, there) + np.minimum(clock - here[0], 0) + np.maximum(clock - here[-1], 0)
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows([(*HEAD, CLOCK), *([f"{t:.4f}", *r[1:], r[0]] for t, r in zip(time, rows))])
    savefile.write_text(file, out.getvalue(), newline="")
    return ""
