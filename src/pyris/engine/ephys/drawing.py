"""How much of the live view is drawn while something is recorded and the closed loop is on: raw data and control signals come first.

The acceptable delay of the closed loop (closed_loop.latency_ms) says where a recording begins. If the delay that is reached is longer, the live view
goes down one step after the other, down to a progress bar. If that is not enough either, the user is told what this computer reaches. A step that was
found to be needed is kept for the next recordings, until the closed loop is switched off or the acceptable delay is changed: trying again whether more
can be drawn would cost late answers.

Measured with two simulated cameras (170 MB/s) and 40 channels at 30 kHz on 4 processors: 99 of 100 answers within 1 ms with the full view as well as
with none, because the board is read by a process of its own. So the full view is the rule from 1 ms on. With 419 MB/s, the full size of both cameras,
it is 1.45 ms with the full view, 1.1 ms with less of it and 0.8 ms with the progress bar: there, or with a computer that has less to spare, it goes down.

Without the closed loop nothing depends on the time at which a sample is seen, so everything is drawn.
"""

from __future__ import annotations

from .settings import latency_ms

FULL, LESS, BAR = 0, 1, 2
WORDS = {FULL: "Full live view", LESS: "Live view twice per second", BAR: "No live view, only a progress bar"}
FULL_MS = 1.0  # with an acceptable delay from this on a recording begins with the full view, below with less of it
LESS_S = 0.5  # between two pictures
TWICE = 2  # times in a row, one second each, that the delay is too long before anything is changed


class Drawing:
    def __init__(self, cfg: dict, tell):
        """tell(words, level): into the log."""
        self.cfg, self.tell = cfg, tell
        self.found = None  # (acceptable delay, step), as found in a recording
        self.level, self.missed = FULL, None  # missed: ms that are reached, if even the progress bar alone is not enough
        self._late, self._seen, self._on = 0, 0, False

    def look(self, recording: bool, loop: dict) -> int:
        """Called again and again. loop: as the core tells it, with reached_ms and the number of that measurement."""
        ms = latency_ms(self.cfg)
        if not (recording and self.cfg["closed_loop"]["on"]):
            self.level, self.missed, self._on = FULL, None, False
            self.found = self.found if self.cfg["closed_loop"]["on"] else None
            return self.level
        if not self._on or self.found and self.found[0] != ms:
            self.found = self.found if self.found and self.found[0] == ms else (ms, FULL if ms >= FULL_MS else LESS)
            self.level, self._on, self._late, self._seen = self.found[1], True, 0, loop.get("measured", 0)
        number, reached = loop.get("measured", 0), loop.get("reached_ms")
        boards = (loop.get("start_ms") or 0.0) + (loop.get("board_ms") or 0.0)
        if number == self._seen or reached is None:
            return self.level
        self._seen = number
        self._late = self._late + 1 if reached > ms else 0
        if self._late >= TWICE:
            self._late = 0
            if self.level < BAR and boards < ms:  # otherwise the boards are the reason, and nothing that is drawn
                self.level += 1
                self.found = ms, self.level
                self.tell(f"The closed loop answers within {reached:.1f} ms, {ms:g} ms are asked for. {WORDS[self.level]} from now on.", "WARN")
            elif self.missed is None:
                self.missed = reached
                self.tell(f"The closed loop does not reach {ms:g} ms, it answers within {reached:.1f} ms: "
                          + (f"sending the samples and starting the output alone take the board {boards:.1f} ms." if boards >= ms else
                             "this computer is not quick enough, also without the live view."), "ERROR")
        return self.level
