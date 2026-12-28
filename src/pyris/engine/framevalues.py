"""What a camera says about each frame besides the image (Camera.values), as a table beside the movie: one line per saved frame.

A miniscope: number of the frame in the DAQ, trigger input, head orientation, light, gain, focus. The movie comes first: if this file cannot be written,
it is said once and the recording goes on."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from .growing import LinesBeside


class ValuesFile:
    def __init__(self, path, more=None):
        """more(values): further columns that are computed from the others, as {name: value}."""
        self.path, self.more = Path(path), more
        self._file: LinesBeside | None = None
        self._names, self._failed = None, False

    def add(self, frame: int, row: dict) -> str:
        """frame: number in this movie, from 0. Never waits for the disk. Returns what went wrong, once."""
        if self._failed:
            return ""
        try:
            values = row.get("values") or {}
            if values and self.more is not None:
                values = {**values, **self.more(values)}
            if self._file is None:
                if not values:
                    return ""
                self._names = list(values)
                self._file = LinesBeside(self.path, _line(["frame", "camera_counter", *self._names]))
            self._file.write(_line([frame, row["counter"], *(_short(values.get(n, "")) for n in self._names)]))
        except Exception as error:
            self._failed = True
            return f"{self.path.name} could not be written ({error}). The images are not affected."
        return ""

    def close(self) -> str:
        file, self._file = self._file, None
        if file is None or not (problem := file.close()) or self._failed:
            return ""
        return f"{problem}. The images are not affected."


def _line(cells) -> str:
    out = io.StringIO()
    csv.writer(out).writerow(cells)
    return out.getvalue()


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
