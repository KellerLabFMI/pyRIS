"""What a camera says about each frame besides the image (Camera.values), as a table beside the movie: one line per saved frame.

A miniscope: number of the frame in the DAQ, trigger input, head orientation, light, gain, focus. The movie comes first: if this file cannot be written,
it is said once and the recording goes on."""

from __future__ import annotations

import csv
from pathlib import Path


class ValuesFile:
    FLUSH = 100  # frames: so many lines at most are missing after a crash

    def __init__(self, path, more=None):
        """more(values): further columns that are computed from the others, as {name: value}."""
        self.more = more
        self.path, self._file, self._names, self._failed, self._n = Path(path), None, None, False, 0

    def add(self, frame: int, row: dict) -> str:
        """frame: number in this movie, from 0. Returns what went wrong, once."""
        if self._failed:
            return ""
        try:
            values = row.get("values") or {}
            if values and self.more is not None:
                values = {**values, **self.more(values)}
            if self._file is None:
                if not values:
                    return ""
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._file = open(self.path, "x", encoding="utf-8", newline="")
                self._names = list(values)
                csv.writer(self._file).writerow(["frame", "camera_counter", *self._names])
            csv.writer(self._file).writerow([frame, row["counter"], *(_short(values.get(n, "")) for n in self._names)])
            self._n += 1
            if self._n % self.FLUSH == 0:
                self._file.flush()
        except Exception as error:
            return self._gave_up(error)
        return ""

    def _gave_up(self, error) -> str:
        self._failed = True
        return f"{self.path.name} could not be written ({error}). The images are not affected."

    def close(self) -> str:
        file, self._file = self._file, None
        try:
            if file is not None:
                file.close()
        except Exception as error:
            return "" if self._failed else self._gave_up(error)
        return ""


def _short(value):
    return f"{value:.6g}" if isinstance(value, float) and abs(value) < 1e3 else f"{value:.4f}" if isinstance(value, float) else value


def read(path) -> dict[str, list]:
    """{column: values}; numbers where all are numbers."""
    with open(path, encoding="utf-8", newline="") as file:
        rows = csv.reader(file)
        names = next(rows, [])
        kept = [r for r in rows if len(r) == len(names)]  # the last line of a program that crashed can be half
    out = {}
    for name, column in zip(names, zip(*kept) if kept else [()] * len(names)):
        try:
            out[name] = [float(v) for v in column]
        except ValueError:
            out[name] = list(column)
    return out
