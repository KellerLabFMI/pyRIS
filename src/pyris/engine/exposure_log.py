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

A camera that runs at its own rate (board.frames_started_by: camera) has no triggers. There ExposureFollower takes the
place of ExposureMatcher: each exposure edge has played the LED pattern of the next channel, so the edges say which
channel each exposure of the camera belongs to.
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


class ExposureFollower:
    """Board side, for a camera that runs at its own rate: exposure edges -> (cycle, slot, tick) of each exposure of
    the camera, or None for one that the board did not see, whose frame is dark (no edge, no light).

    An edge starts a burst, unless the burst of the last edge is still playing. Burst b lights channel b % n_out.
    The exposures of the camera are counted by time: two periods between two edges mean that one was not seen."""

    def __init__(self, n_out: int, period_ticks: float, burst_ticks: int):
        self.n_out, self.period, self.burst_ticks = n_out, float(period_ticks), int(burst_ticks)
        self.bursts = 0  # started so far
        self.exposures = 0  # of the camera, seen or not
        self.unseen = 0
        self.extra: list[int] = []  # edges that are no exposures
        self._first = self._last = None
        self._waiting: list[list] = []  # one entry per burst: what is known of the exposures up to it
        self._played = 0

    def edges(self, ticks) -> None:
        for t in ticks:
            t = int(t)
            if self._last is None:
                n = 1
            else:
                dt = t - self._last
                if dt < self.burst_ticks:
                    self.extra.append(t)
                    continue
                n = max(1, round(dt / self.period))
                if self.bursts == 1 and abs(dt / self.period - n) > 0.1:
                    # the first edge came before the camera ran: it has played a pattern, but no frame belongs to it
                    self.extra.append(self._last)
                    self.exposures, n, self._first, self._waiting[0] = 0, 1, None, []
            self._last = t
            self._first = t if self._first is None else self._first
            self.unseen += n - 1
            self.exposures += n
            self._waiting.append([None] * (n - 1)
                                 + [((self.exposures - 1) // self.n_out, self.bursts % self.n_out, t)])
            self.bursts += 1

    def played(self, bursts: int, last: bool = False) -> list:
        """What can be told now that so many bursts have been played to their end. The first one waits for the second."""
        n = min(bursts, self.bursts)
        if self.bursts < 2 and not last:
            n = 0
        out = [e for burst in self._waiting[self._played:n] for e in burst]
        self._waiting[self._played:n] = [None] * max(0, n - self._played)
        self._played = max(self._played, n)
        return out

    @property
    def measured_period(self) -> float | None:
        return (self._last - self._first) / (self.exposures - 1) if self.exposures > 1 else None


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


def first_image(counter: int) -> int:
    """Number that the camera gave to the first image of this run, from the first one that arrived: the count starts at 1
    (CHECK: on every camera). If it does not, no loss before the first frame can be known."""
    return 1 if 1 <= int(counter) <= 50 else int(counter)


class EveryExposure:
    """An exposure log known in advance: a Listener's board switches the LEDs (ledswitch.py), exposure e has the light of channel e % n_out, and
    nothing about it comes here during the recording."""

    def __init__(self, n_out: int, frames_per_channel: int):
        self.n_out, self.total = n_out, n_out * frames_per_channel

    def __len__(self):
        return self.total

    def __getitem__(self, e: int) -> tuple[int, int]:
        return e // self.n_out, e % self.n_out


class FrameAssigner:
    """Camera side: frames in arrival order + the exposure log -> (channel, frame number) for each,
    with blank frames where a trigger started no exposure or a frame was lost.

    camera_timed: the camera runs at its own rate. It goes on after the board has ended, and those frames are not
    wanted. A frame lost before the first one that came is known too, as the camera counts its images from 1."""

    def __init__(self, n_out: int, frames_per_channel: int, wait_s: float = 2.0, camera_timed: bool = False):
        self.camera_timed = camera_timed
        self.n_out = n_out
        self.frames_per_channel = frames_per_channel
        self.wait_s = wait_s
        self.log: list[tuple[int, int]] | EveryExposure = []  # (cycle, slot) per exposure, in order
        self.log_total = None  # set when the board has finished: number of exposures
        self.sent_cycles = 0  # cycles whose triggers the board sent (known when it has finished)
        self._last_e = -1
        self.pending = deque()  # (frame, counter, arrival_s, what the camera said about it)
        self.first_counter = None
        self.next = [0] * n_out  # next frame number expected per channel
        self.blanks = [0] * n_out
        self.fallback = 0  # frames placed without the log (log late or not wired)
        self.notes: list[str] = []

    def by_count(self) -> None:
        self.log = EveryExposure(self.n_out, self.frames_per_channel)
        self.log_total, self.sent_cycles = len(self.log), self.frames_per_channel

    def add_log(self, item) -> None:
        kind, data = item
        if kind == "exp":
            self.log.extend(x and tuple(x) for x in data)
        elif kind == "end":
            self.log_total = int(data["exposures"])
            self.sent_cycles = int(data["cycles"])

    def add_frame(self, frame, counter, arrival_s, values=None) -> None:
        if self.first_counter is None:
            self.first_counter = first_image(counter) if self.camera_timed else int(counter)
        self.pending.append((frame, int(counter), arrival_s, values))

    def ready(self, now_s: float, flush: bool = False):
        """Frames that can be written now: list of (channel, frame or None for blank, row dict)."""
        out = []
        while self.pending:
            frame, counter, arrival, values = self.pending[0]
            e = counter - self.first_counter  # exposure number (counts frames lost in transfer)
            tick = []
            if e < len(self.log):
                if self.log[e] is None:  # dark: the board did not see this exposure
                    self.pending.popleft()
                    self._last_e = e
                    continue
                cyc, slot, *tick = self.log[e]
            elif self.camera_timed and self.log_total is not None:  # made after the last LED pattern
                self.pending.popleft()
                self._last_e = e  # so all before it have come, or were lost
                continue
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
                                      "status": "ok", **({"tick": tick[0]} if tick else {}), **({"values": values} if values else {})}))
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
