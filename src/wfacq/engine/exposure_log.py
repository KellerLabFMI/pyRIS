"""Which trigger made which frame: the cameras' exposure outputs, recorded by the board.

Each pco.edge has a status output ("Status Expos") that goes high while it exposes. Its rising
edges are counted by the board on the same sample clock as the triggers (one counter per camera),
so every exposure has a board tick. ExposureMatcher (board process) turns those ticks into
(cycle, slot): the trigger that started the exposure, slot = which of the camera's triggers in a
cycle (one per channel when LEDs are multiplexed). FrameAssigner (camera process) gives every
frame read from the camera its trigger, so

  - a trigger the camera ignored (still busy, a noisy edge) is found: its channel gets a blank
    frame (all zeros, marked in the frames csv), so every later frame stays at its time and, when
    multiplexed, in the right channel file. Without the exposure log, one ignored trigger would
    swap the channels of every later frame.
  - a frame lost between camera and computer is found from the camera's image counter (as before)
    and gets a blank frame in the same way.
  - an exposure without a trigger (wiring, noise) is reported.

Nothing here is used when board.camera_exposure_in is empty for a camera; frames are then given
to channels in arrival order, as before. No Qt; only the camera and board processes use this.
"""

from __future__ import annotations

from collections import deque

import numpy as np

BLANK = "blank"


class ExposureMatcher:
    """Board side, one per camera: exposure edge ticks -> (cycle, slot)."""

    def __init__(self, gen, camera: int, tolerance_ticks: int, delay_ticks: int = 0):
        offs = sorted(c["trigger"] for c in gen.s.cameras if c["camera"] == camera)
        self.offsets = np.asarray(offs, dtype=np.int64)
        self.cycle = int(gen.s.cycle_ticks)
        self.preroll = int(gen.preroll)
        self.n_cycles = gen.n_cycles
        self.tol = int(tolerance_ticks)
        self.delay = int(delay_ticks)
        self.matched = 0
        self.unexpected: list[int] = []
        self.seen: set = set()

    def match(self, ticks) -> list[tuple[int, int]]:
        out = []
        for t in ticks:
            rel = int(t) - self.preroll - self.delay
            best = None
            for j, o in enumerate(self.offsets):
                k = int(np.floor((rel - int(o)) / self.cycle))
                for kk in (k, k + 1):
                    resid = rel - (kk * self.cycle + int(o))
                    if -1 <= resid <= self.tol and kk >= 0 and (self.n_cycles is None or kk < self.n_cycles):
                        if best is None or abs(resid) < best[2]:
                            best = (kk, j, abs(resid))
            if best is None or (best[0], best[1]) in self.seen:
                self.unexpected.append(int(t))
                continue
            self.seen.add((best[0], best[1]))
            self.matched += 1
            out.append((best[0], best[1]))
        return out

    def missed(self, triggers_sent: int) -> list[tuple[int, int]]:
        """Triggers sent that started no exposure, as (cycle, slot)."""
        n = len(self.offsets)
        return [(i // n, i % n) for i in range(triggers_sent) if (i // n, i % n) not in self.seen]


def edge_ticks(counts: np.ndarray, start_tick: int, last_count: int) -> tuple[list[int], int]:
    """Ticks at which a sampled edge counter went up (one tick per edge)."""
    c = np.asarray(counts, dtype=np.int64)
    if not len(c):
        return [], last_count
    d = np.diff(np.concatenate(([last_count], c)))
    ticks = []
    for i in np.flatnonzero(d > 0):
        ticks += [start_tick + int(i)] * int(d[i])
    return ticks, int(c[-1])


class FrameAssigner:
    """Camera side: frames in arrival order + the exposure log -> (channel, frame number) for each,
    with blank frames where a trigger started no exposure or a frame was lost."""

    def __init__(self, n_out: int, frames_per_channel: int, wait_s: float = 2.0):
        self.n_out = n_out
        self.frames_per_channel = frames_per_channel
        self.wait_s = wait_s
        self.log: list[tuple[int, int]] = []  # (cycle, slot) per exposure, in order
        self.log_total = None  # set when the board has finished: number of exposures
        self.sent_cycles = 0  # cycles whose triggers the board sent (known when it has finished)
        self._last_e = -1
        self.pending = deque()  # (frame, counter, arrival_s)
        self.first_counter = None
        self.next = [0] * n_out  # next frame number expected per channel
        self.blanks = [0] * n_out
        self.fallback = 0  # frames placed without the log (log late or not wired)
        self.notes: list[str] = []

    def add_log(self, item) -> None:
        kind, data = item
        if kind == "exp":
            self.log.extend(tuple(x) for x in data)
        elif kind == "end":
            self.log_total = int(data["exposures"])
            self.sent_cycles = int(data["cycles"])

    def add_frame(self, frame, counter, arrival_s) -> None:
        if self.first_counter is None:
            self.first_counter = int(counter)
        self.pending.append((frame, int(counter), arrival_s))

    def ready(self, now_s: float, flush: bool = False):
        """Frames that can be written now: list of (channel, frame or None for blank, row dict)."""
        out = []
        while self.pending:
            frame, counter, arrival = self.pending[0]
            e = counter - self.first_counter  # exposure number (counts frames lost in transfer)
            if e < len(self.log):
                cyc, slot = self.log[e]
            elif flush or (self.log_total is not None) or now_s - arrival > self.wait_s:
                # no log entry for it: keep arrival order (as without the exposure log)
                if self.fallback == 0:
                    self.notes.append(f"exposure log has {len(self.log)} entries but the camera made more "
                                      f"exposures; frames from exposure {e} on are placed in arrival order")
                self.fallback += 1
                cyc, slot = e // self.n_out, e % self.n_out
            else:
                break
            self.pending.popleft()
            self._last_e = e
            slot = min(slot, self.n_out - 1)
            while self.next[slot] < cyc and self.next[slot] < self.frames_per_channel:
                out.append((slot, None, {"frame": self.next[slot], "counter": "", "arrival": "",
                                         "cycle": self.next[slot], "status": BLANK}))
                self.blanks[slot] += 1
                self.next[slot] += 1
            if cyc < self.next[slot] or cyc >= self.frames_per_channel:
                self.notes.append(f"exposure {e} (cycle {cyc}, slot {slot}) out of order or past the end: dropped")
                continue
            out.append((slot, frame, {"frame": cyc, "counter": counter, "arrival": arrival, "cycle": cyc,
                                      "status": "ok"}))
            self.next[slot] = cyc + 1
        return out

    def complete(self) -> bool:
        """All exposures the board saw are placed (only known once the board has finished)."""
        # a log with no exposures (output not wired) or one that ran short never ends the recording:
        # then the planned frame count (or the stall timeout) does
        return bool(self.log_total) and self.fallback == 0 and not self.pending and \
            self._last_e + 1 >= self.log_total

    def pad_end(self):
        """Blank frames for triggers at the end that started no exposure (or whose frame never came)."""
        out = []
        for slot in range(self.n_out):
            while self.next[slot] < min(self.sent_cycles, self.frames_per_channel):
                out.append((slot, None, {"frame": self.next[slot], "counter": "", "arrival": "",
                                         "cycle": self.next[slot], "status": BLANK}))
                self.blanks[slot] += 1
                self.next[slot] += 1
        return out
