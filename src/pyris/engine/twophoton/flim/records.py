"""From the records of a photon timing unit to photons with a pixel.

A resonant mirror is so quick that a pixel lasts about 20 ns: hardly longer than the time from one laser pulse to the next. So counting pulses is not
enough to say where a photon came from. Its place is its whole time after the pulse of its line: the pulses since then, and the time after the last one.

Lines are numbered by the time between their pulses, not only counted: where a pulse is missing, the next line has the right number all the same.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SPECIAL, OVERFLOW = 1 << 31, 0x3F
WRAP = 1024  # pulses after which the counter in the records starts anew
CHANNELS = 1 << 15  # of the time after the pulse


@dataclass
class Block:
    """Photons and markers of some records. Pulses are counted from the start of the measurement."""
    pulse: np.ndarray  # of each photon
    dtime: np.ndarray  # time after it, in units of the resolution
    input: np.ndarray
    marker: np.ndarray  # pulse of each marker
    bits: np.ndarray  # which marker inputs: 1, 2, 4, 8
    before: np.ndarray  # photons that came before each marker


class Decoder:
    """T3 records of TimeHarp 260, MultiHarp and PicoHarp 330: special (1 bit), input (6), dtime (15), pulse (10)."""

    def __init__(self):
        self.base = 0

    def feed(self, records: np.ndarray) -> Block:
        r = np.asarray(records, np.uint32)
        at = np.flatnonzero(r & SPECIAL)
        s = r[at]
        what, count = (s >> 25) & OVERFLOW, (s & (WRAP - 1)).astype(np.int64)
        over = what == OVERFLOW
        base = self.base + WRAP * np.cumsum(np.where(over, np.maximum(count, 1), 0))
        gaps = np.diff(np.concatenate([[-1], at, [len(r)]])) - 1  # photons before, between and after them
        photons = r[(r & SPECIAL) == 0] if len(at) else r
        pulse = np.repeat(np.concatenate([[self.base], base]), gaps) + (photons & (WRAP - 1))
        m = np.flatnonzero(~over & (what > 0) & (what < 16))
        if len(base):
            self.base = int(base[-1])
        return Block(pulse, ((photons >> 10) & (CHANNELS - 1)).astype(np.uint16), ((photons >> 25) & OVERFLOW).astype(np.uint8),
                     base[m] + count[m], what[m].astype(np.uint8), np.cumsum(gaps)[m])


def encode(pulse, dtime, source, special) -> np.ndarray:
    """The records of events in the order of their pulses, with the overflows between them. For the simulated unit and the tests."""
    pulse = np.asarray(pulse, np.int64)
    turns = pulse // WRAP
    steps = np.diff(turns, prepend=0)
    r = (np.asarray(special, np.uint32) << 31) | (np.asarray(source, np.uint32) << 25) | (np.asarray(dtime, np.uint32) << 10) | (pulse % WRAP).astype(np.uint32)
    most = WRAP - 1  # turns that one record can tell
    n = -(-steps // most)
    at = np.repeat(np.arange(len(r)), n)
    turned = np.full(len(at), most)
    turned[np.cumsum(n)[n > 0] - 1] = (steps - most * (n - 1))[n > 0]
    return np.insert(r, at, np.uint32(SPECIAL | OVERFLOW << 25) | turned.astype(np.uint32))


@dataclass(frozen=True)
class Raster:
    """When which pixel is lit after the pulse of a line, in µs."""
    line_us: float
    delay_us: float  # from the pulse to the first pixel
    pixel_us: float
    width: int  # of the full field
    x0: int
    pixels: int  # of the region
    sine: bool = False  # places as the mirror moves, instead of pixels that all last equally long, as in the .bin files

    def place(self, t: np.ndarray, back: np.ndarray) -> np.ndarray:
        """Pixel of the region for a time after the pulse; -1: outside. back: lines from right to left."""
        x = (t - self.delay_us) / self.pixel_us
        if self.sine:  # the mirror is quicker in the middle of a line than near its ends; the ends of the image stay where they are
            half = self.width / 2
            turn = np.pi * self.pixel_us / self.line_us
            inside = (x >= 0) & (x < self.width)
            x = np.where(inside, half + half * np.sin((x - half) * turn) / np.sin(half * turn), x)
        x = np.floor(x).astype(np.int32)
        x = np.where(back, self.width - 1 - x, x) - self.x0
        return np.where((x >= 0) & (x < self.pixels), x, -1)


def raster_of(plan, digitizer: dict, line_offset: int, lifetime: dict, sine: bool = False) -> Raster:
    """The pixels of the digitizer, so that both images fit on each other. lifetime.shift_us: the unit gets the pulse of a line by so much earlier."""
    rate = float(digitizer["sample_rate_mhz"])
    return Raster(1e6 / plan.line_rate_hz, (int(digitizer["start_delay"]) + int(line_offset)) / rate + float(lifetime["shift_us"]),
                  int(digitizer["samples_per_pixel"]) / rate, plan.full[0], plan.roi[0], plan.roi[2], sine)


class Lines:
    """The number of each line, from 0 at the first pulse. Also says what is wrong with the pulses."""

    NEAR = 0.2  # of a line: a pulse farther from its place than this is not one of a line

    def __init__(self, per_line: float):
        """per_line: laser pulses from one line to the next, about."""
        self.per_line, self.last, self.line, self.missed, self.extra = per_line, None, -1, 0, 0

    def feed(self, at: np.ndarray) -> np.ndarray:
        """Number of the line of each marker; -1: it was none."""
        if not len(at):
            return np.zeros(0, np.int64)
        if self.last is not None:
            steps = np.diff(at, prepend=self.last) / self.per_line
            if np.abs(steps - 1).max() < self.NEAR:
                self.per_line += 0.05 * (float(steps.mean()) - 1) * self.per_line  # the mirror is not exactly as fast as the settings say
                out = self.line + 1 + np.arange(len(at))
                self.last, self.line = int(at[-1]), int(out[-1])
                return out
        out = np.empty(len(at), np.int64)
        for k, now in enumerate(at.tolist()):
            if self.last is None:
                self.last, self.line, out[k] = now, 0, 0
                continue
            step = (now - self.last) / self.per_line
            n = round(step)
            if n < 1 or abs(step - n) > self.NEAR + 0.002 * n:
                self.extra, out[k] = self.extra + 1, -1
                continue
            self.missed += n - 1
            self.last, self.line, out[k] = now, self.line + n, self.line + n
        return out


@dataclass
class Placed:
    """Photons in the images. pixel: line * width + column of the region."""
    pixel: np.ndarray
    dtime: np.ndarray
    input: np.ndarray
    line: np.ndarray  # as scanned, from the first pulse on
    lines: int  # so many lines have begun so far


class Placer:
    """Photons -> pixels, for one scan."""

    FIRST = 24  # line pulses that show how the unit counts

    def __init__(self, plan, raster: Raster, unit: dict, sync_hz: float):
        """unit: {"resolution_ps", "divider", "line_marker", "frame_marker"}. sync_hz: laser pulses per second."""
        self.plan, self.raster, self.unit, self.sync_hz = plan, raster, unit, sync_hz
        self.pulse_us = None  # from one counted pulse to the next, once it is known
        self.lines, self.at, self.number, self.slipped = None, None, -1, 0  # at, number: the last line pulse
        self._waiting: list = []
        self.problem = ""

    @property
    def missed(self) -> int:
        return self.lines.missed if self.lines else 0

    def feed(self, block: Block) -> Placed | None:
        """None: not enough line pulses yet to know the clock, or they are not those of this scan (problem)."""
        if self.pulse_us is None:
            self._waiting.append(block)
            if not self._clock():
                return None
            blocks, self._waiting = self._waiting, []
            done = [self._place(b) for b in blocks]
            return Placed(*(np.concatenate([getattr(p, k) for p in done]) for k in ("pixel", "dtime", "input", "line")), done[-1].lines)
        return self._place(block)

    def _clock(self) -> bool:
        """With a divider some units count every pulse in the records and others only those that they timed: the lines tell."""
        at = np.concatenate([self._line_pulses(b) for b in self._waiting])
        if len(at) < self.FIRST:
            return False
        step = float(np.median(np.diff(at)))
        ways = {1e6 * n / self.sync_hz for n in (1, self.unit["divider"])}
        self.pulse_us = best = min(ways, key=lambda us: abs(step * us / self.raster.line_us - 1))
        if abs(step * best / self.raster.line_us - 1) > 0.1:
            self.pulse_us = None
            self._waiting = []
            self.problem = (f"The line pulses come every {step * min(ways):.1f} µs, but a line of this scan lasts {self.raster.line_us:.1f} µs. Check the marker "
                            "input, and that the pulses are one for each line")
            return False
        self.problem, self.lines = "", Lines(step)
        return True

    def _line_pulses(self, b: Block) -> np.ndarray:
        return b.marker[(b.bits & 1 << self.unit["line_marker"] - 1) != 0]

    def _place(self, b: Block) -> Placed:
        mine = (b.bits & 1 << self.unit["line_marker"] - 1) != 0
        at, before = b.marker[mine], b.before[mine]
        number = self.lines.feed(at)
        good = number >= 0
        at, before, number = at[good], before[good], number[good]
        if self.unit["frame_marker"] and len(number):
            number = self._by_frames(b.marker[(b.bits & 1 << self.unit["frame_marker"] - 1) != 0], at, number)
        gaps = np.diff(np.concatenate([[0], before, [len(b.pulse)]]))
        line = np.repeat(np.concatenate([[self.number], number]), gaps)
        start = np.repeat(np.concatenate([[self.at or 0], at]), gaps)
        if len(at):
            self.at, self.number = int(at[-1]), int(number[-1])
        t = ((b.pulse - start) * self.pulse_us + b.dtime * (self.unit["resolution_ps"] * 1e-6)).astype(np.float64)
        later = np.floor(t / self.raster.line_us).astype(np.int64)  # lines whose own pulse is missing
        begun = line >= 0  # photons before the first line pulse belong nowhere
        line, t = line + later, t - later * self.raster.line_us
        x = self.raster.place(t, line % 2 == 1)
        use = begun & (x >= 0)
        line = line[use]
        y = line % self.plan.swept_lines // self.plan.line_average
        return Placed(y * self.raster.pixels + x[use], b.dtime[use], b.input[use], line, self.number + 1)

    def _by_frames(self, frames, at, number) -> np.ndarray:
        """A frame begins with a line whose number is a whole number of frames. If not, pulses were lost that the time between lines did not show."""
        for f in frames.tolist():
            k = int(np.argmin(np.abs(at - f)))
            if abs(at[k] - f) > self.lines.per_line:  # its line is in other records
                continue
            off = (int(number[k]) + round((f - at[k]) / self.lines.per_line)) % self.plan.swept_lines
            off -= self.plan.swept_lines * (off > self.plan.swept_lines // 2)
            if off:
                number = number.copy()
                number[k:] -= off
                self.lines.line -= off
                self.slipped += 1
        return number
