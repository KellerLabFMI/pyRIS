"""Which frames a file of a running recording has lost, in a temporary file in the pyRIS folder (lost_frames_folder).

A recording has a _frames.csv (in records_folder) only if frames were lost. While it runs, the number of each lost frame is on the
disk at once, so it is known even if the process ends. The temporary file is deleted when the movie is complete.
"""

from __future__ import annotations

from pathlib import Path


class LostFrames:
    """A recording never fails because of this file."""

    def __init__(self, path):
        self.path, self.numbers, self._f = Path(path), [], None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._f = open(self.path, "w", encoding="utf-8", newline="")
        except OSError:
            pass

    def add(self, number: int) -> None:
        self.numbers.append(number)
        try:
            if self._f is not None:
                self._f.write(f"{number}\n")
                self._f.flush()
        except OSError:
            self._f = None

    def delete(self) -> None:
        """To be called when the _frames.csv is written, if one is needed; if that fails, the temporary file stays."""
        if self._f is not None:
            try:
                self._f.close()
            except OSError:  # a full disk: what counts is in the details of the recording
                pass
        remove(self.path)

    @staticmethod
    def read(path) -> list[int]:
        try:
            lines = Path(path).read_text(encoding="utf-8").split("\n")[:-1]  # what follows the last end of line is not complete
        except OSError:
            return []
        return [int(x) for x in lines if x.isdecimal()]


def remove(path) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass  # only a leftover
