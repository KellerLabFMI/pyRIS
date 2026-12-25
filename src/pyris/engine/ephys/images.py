"""Where the images begin and end in the files of a recording that was started here. The imaging on the other computer follows some tenths of a second
later, with the same stack IDs, and its start trigger comes back on a wire ("pyRIS start trigger in"). No Qt.
"""

from __future__ import annotations

import numpy as np

HIGH_S = 0.1  # images are recorded for longer: what is shorter is a wire that hangs free
LATEST_S = 30.0  # what rises later than this after the start here is not the imaging that follows


class Images:
    def __init__(self, rate: float):
        self.high = False
        self.of: dict[object, list] = {}  # file -> [sample at which the trigger has risen, and the one at which it has fallen, or None]
        self._least, self._latest = HIGH_S * rate, LATEST_S * rate
        self._first = True
        self._times: list[list] = []  # the last ones: [rise, fall]

    def feed(self, line: np.ndarray, first: int, files) -> list:
        """line: is the trigger high at each of these samples? The first one has the number first. files: that are being written (splitter.Part).
        Returns those of which it is known only now where their images begin."""
        if not len(line):
            return []
        was, self._first = bool(line[0]) if self._first else self.high, False
        for k in np.flatnonzero(np.diff(line, prepend=was)):
            at = first + int(k)
            if line[k]:
                self._times = [*self._times[-3:], [at, None]]
            elif self._times:
                self._times[-1][1] = at
                if at - self._times[-1][0] < self._least:
                    self._times.pop()
        self.high = bool(line[-1])
        out, now = [], first + len(line)
        for time in self._times:
            if (now if time[1] is None else time[1]) - time[0] < self._least:
                continue
            # every file of the imaging begins at nearly the same time as the one of the same number here, which may be the next one already
            file = min(files, key=lambda f: abs(time[0] - f.rise), default=None)
            if file is None or time[0] < file.first or time[0] - file.rise > self._latest:
                continue
            known = self.of.get(file)
            if known is None or abs(time[0] - file.rise) < abs(known[0] - file.rise):
                self.of[file] = time
                out.append(file)
        return out
