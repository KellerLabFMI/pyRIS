"""Signals of a file that was not made by pyRIS, of which each sample has its time in the file. All of them are in memory."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..ephys.trace import Timed

AT_FIRST = 12  # so many signals are drawn before somebody chooses


class Table(Timed):
    def __init__(self, path, kind: str, channels: list, at: np.ndarray, values: np.ndarray, words: str, exact: bool = True):
        """channels: name and unit of each. at: s, from the first image. values: [samples x channels]. words, exact: how it is lined up."""
        self.path, self.kind, self.label, self.channels, self._whose = Path(path), kind, kind, channels, (exact, words)
        order = np.argsort(at, kind="stable")
        order = order[np.isfinite(at[order])]
        self._fill(at[order, None], values[order])
        self.at_first = list(range(min(AT_FIRST, self.count)))

    def line_up(self, seconds, of="") -> None:
        self.stretch, (self.exact, self.words) = 1.0, self._whose
