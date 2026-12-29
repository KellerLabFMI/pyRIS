"""The stimulator in the FPGA of the XDAQ: the registers for one electrode, and an imitation of what it does with them.

There is one sequencer for each electrode. Its counter is 0 at the sample at which its trigger is on, and goes up by one with each sample. When the
counter has the value of a register, that event happens at that very sample. After a pulse that is not the last one of the run, the counter
goes from EVENT_REPEAT back to EVENT_START. After the last one it goes on to EVENT_END, and then waits for the trigger again: with ON_EDGE this has to
be off for at least one sample first, without it the next run follows at once while the trigger is on.

Written after the published source of Intan's stimulation controller (stim_sequencer.v, main.v), whose registers the maker's package pyxdaq
uses. That the FPGA of KonteX does the same has to be checked with a real device: keller-lab-setups/rigs/xdaq-lfp/TODO.md.
"""

from __future__ import annotations

import numpy as np

from ..engine.ephys.electrical import Program

TRIGGER, PARAM, SETTLE_ON, SETTLE_OFF, EVENT_START, EVENT_PHASE2, EVENT_PHASE3, EVENT_STOP, EVENT_REPEAT, RECOVERY_ON, RECOVERY_OFF, \
    SETTLE_ON_REPEAT, SETTLE_OFF_REPEAT, EVENT_END = range(14)
NEVER = 0xFFFF  # the counter does not get there: EVENT_END is at most one less
MANUAL = 24  # number of the first trigger that the program switches; the ones before are digital and analog inputs
ON_EDGE, ENABLED = 1 << 5, 1 << 7  # in TRIGGER. Bit 6 is 0: a trigger is on while it is high
GAP, NEGATIVE_FIRST = 1 << 8, 1 << 10  # in PARAM
OFF = {TRIGGER: 0}


def registers(p: Program, source: int, reverse: bool = False) -> dict[int, int]:
    """source: number of the trigger, from 0. reverse: for the second electrode of a pair, the same current the other way round."""
    out = {TRIGGER: MANUAL + source | ENABLED | ON_EDGE * (p.runs == 1),
           PARAM: p.pulses - 1 | GAP * bool(p.gap) | NEGATIVE_FIRST * ((p.first == "negative") != reverse),
           SETTLE_ON: NEVER, SETTLE_OFF: NEVER, SETTLE_ON_REPEAT: NEVER, SETTLE_OFF_REPEAT: NEVER,
           EVENT_START: 0, EVENT_PHASE2: p.phase, EVENT_PHASE3: p.phase + p.gap if p.gap else NEVER, EVENT_STOP: p.width,
           EVENT_REPEAT: p.period - 1 if p.pulses > 1 else NEVER,
           RECOVERY_ON: p.width + 1 if p.recovery else NEVER, RECOVERY_OFF: p.width + 1 + p.recovery if p.recovery else NEVER,
           EVENT_END: p.length - (p.pulses - 1) * p.period - 1}
    if not all(0 <= v <= NEVER for v in out.values()) or out[EVENT_END] >= NEVER:
        raise ValueError(f"{p.name}: the stimulator cannot count so far.")
    return out


class Sequencer:
    """The imitation of one electrode."""

    def __init__(self, r: dict[int, int]):
        self.r = r
        self.first = -1 if r[PARAM] & NEGATIVE_FIRST else 1
        self.stop()

    def stop(self) -> None:
        self.waiting, self.counter, self.left, self.now = True, 0, 0, 0
        self.held = True  # the trigger was not off since the last run

    def run(self, n: int, triggers: int) -> np.ndarray:
        """The next n samples: -1, 0 or 1, the direction of the current. triggers: those that are on, one bit each."""
        r, out, t = self.r, np.zeros(n, np.int8), 0
        high = r[TRIGGER] & ENABLED and triggers >> (r[TRIGGER] & 31) & 1
        while t < n:
            if self.waiting:
                self.held = self.held and bool(high)
                if not high or self.held and r[TRIGGER] & ON_EDGE:
                    self.now = 0
                    break
                self.waiting, self.counter, self.left = False, 0, r[PARAM] & 0xFF
            c = self.counter
            if c == r[EVENT_START]:
                self.now = self.first
            if c == r[EVENT_PHASE2]:
                self.now = 0 if r[PARAM] & GAP else -self.first
            if c == r[EVENT_PHASE3] and r[PARAM] & GAP:
                self.now = -self.first
            if c == r[EVENT_STOP]:
                self.now = 0
            turn = r[EVENT_REPEAT] if self.left else r[EVENT_END]
            if c == turn:
                step, then = 1, r[EVENT_START]
            else:
                then = min(v for v in (r[EVENT_START], r[EVENT_PHASE2], r[EVENT_PHASE3], r[EVENT_STOP], turn) if v > c)
                step = then - c
            some = min(step, n - t)
            out[t:t + some] = self.now
            t += some
            if some < step:
                self.counter = c + some
            else:
                self.counter = then
                if c == turn:
                    self.waiting, self.left = not self.left, max(0, self.left - 1)
                    self.held = True
        return out
