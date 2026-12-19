"""Board output, generated chunk by chunk from the schedule and the pulse table.

All digital lines are on one hardware-timed port (port0 on NI X-series boards), so one
uint32 word per sample holds every TTL. The galvos (and optionally laser power) are
analog outputs on the same sample clock. Nothing is precomputed for the whole recording,
so a 1 hour recording at 100 kHz costs no memory: the board writer asks for the next
chunk while the previous ones play.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .opto import PulseTable
from .timing import Schedule


def line_bit(line: str) -> int | None:
    """'port0/line5' -> 5. Empty -> None."""
    if not line:
        return None
    return int(str(line).lower().split("line")[-1])


@dataclass
class OutputLines:
    camera_trigger: list  # bit per camera index
    led: list  # bit per LED index
    laser: int | None
    marker: int | None = None
    active: int | None = None

    @classmethod
    def from_config(cls, cfg: dict) -> "OutputLines":
        b = cfg["board"]
        return cls(
            camera_trigger=[line_bit(x) for x in b["camera_trigger_lines"]],
            led=[line_bit(x["do_line"]) for x in cfg["leds"]],
            laser=line_bit(b["laser_line"]),
            marker=line_bit(b.get("frame_marker_line", "")),
            active=line_bit(b.get("acquisition_active_line", "")),
        )


class Generator:
    """Produces (digital, analog) samples for any range of ticks.

    Tick 0 is the start of the board task; the first camera trigger is at `preroll`.
    n_cycles=None plays forever (live view). Analog rows: galvo x, galvo y[, laser power].
    """

    def __init__(self, schedule: Schedule, lines: OutputLines, n_cycles: int | None,
                 table: PulseTable | None = None, park_v=(0.0, 0.0), preroll_s: float = 0.02,
                 tail_s: float = 0.02, leds_enabled: bool = True, blank_laser_during_led: bool = False,
                 power_analog: dict | None = None, laser_static_on: bool = False, active_signal: bool = False):
        self.s = schedule
        self.lines = lines
        self.n_cycles = n_cycles
        self.table = table or PulseTable.empty()
        self.park = np.asarray(park_v, dtype=float)
        rate = schedule.sample_rate_hz
        self.preroll = int(round(preroll_s * rate))
        self.active_signal = active_signal
        # end of the acquisition: the last camera has finished reading out its last frame
        if n_cycles is not None:
            last = max((c["trigger"] for c in schedule.cameras), default=0)
            self.active_end = (n_cycles - 1) * schedule.cycle_ticks + last + schedule.exposure_ticks \
                + schedule.readout_ticks
            self.quiet_from = max(n_cycles * schedule.cycle_ticks + 1, self.active_end)
        else:
            self.active_end = self.quiet_from = None
        self.tail = int(round(tail_s * rate)) + max(0, (self.quiet_from or 0) - (n_cycles or 0) * schedule.cycle_ticks)
        self.leds_enabled = leds_enabled
        self.blank = blank_laser_during_led
        self.power_analog = power_analog  # {'v_per_mw': float} or None
        self.laser_static_on = laser_static_on

    @property
    def n_ao(self) -> int:
        return 3 if self.power_analog else 2

    @property
    def total_ticks(self) -> int | None:
        if self.n_cycles is None:
            return None
        return self.preroll + self.n_cycles * self.s.cycle_ticks + self.tail

    def frame_tick(self, camera: int, frame: int) -> int:
        """Board tick of a camera's trigger for one frame (frame counted from 0)."""
        off = next(c["trigger"] for c in self.s.cameras if c["camera"] == camera)
        return self.preroll + frame * self.s.cycle_ticks + off

    def frame_at(self, tick_from_first_trigger: int) -> list:
        """Frame number per camera that is being exposed (or last started) at a tick."""
        out = []
        for c in self.s.cameras:
            out.append(int((tick_from_first_trigger - c["trigger"]) // self.s.cycle_ticks))
        return out

    def chunk(self, start: int, n: int) -> tuple[np.ndarray, np.ndarray]:
        s = self.s
        t = np.arange(start, start + n, dtype=np.int64) - self.preroll
        valid = t >= 0
        if self.n_cycles is not None:
            valid &= t < self.n_cycles * s.cycle_ticks
        ph = np.mod(t, s.cycle_ticks)
        do = np.zeros(n, dtype=np.uint32)

        for cam in s.cameras:
            bit = self.lines.camera_trigger[cam["camera"]]
            if bit is None:
                continue
            a = cam["trigger"]
            m = valid & (ph >= a) & (ph < a + s.trigger_ticks)
            do |= m.astype(np.uint32) << np.uint32(bit)

        any_led = np.zeros(n, dtype=bool)
        if self.leds_enabled:
            for led, wins in s.led_windows.items():
                if led >= len(self.lines.led) or self.lines.led[led] is None:
                    continue
                m = np.zeros(n, dtype=bool)
                for a, b in wins:
                    m |= (ph >= a) & (ph < b)
                m &= valid
                any_led |= m
                do |= m.astype(np.uint32) << np.uint32(self.lines.led[led])

        if self.lines.marker is not None:
            m = np.zeros(n, dtype=bool)
            for cam in s.cameras:
                a = cam["trigger"]
                m |= (np.mod(ph - a, s.cycle_ticks) < s.exposure_ticks + s.readout_ticks)
            do |= (m & valid).astype(np.uint32) << np.uint32(self.lines.marker)

        if self.active_signal and self.lines.active is not None:
            act = t >= 0
            if self.active_end is not None:
                act &= t < self.active_end
            do |= act.astype(np.uint32) << np.uint32(self.lines.active)

        # Laser TTL and galvo from the pulse table (ticks counted from the first trigger).
        laser = np.zeros(n, dtype=bool)
        tb = self.table
        if self.laser_static_on:
            laser[:] = True
        elif len(tb.laser_on):
            idx = np.searchsorted(tb.laser_on, t, side="right") - 1
            ok = idx >= 0
            laser[ok] = t[ok] < tb.laser_off[idx[ok]]
        if self.blank:
            laser &= ~any_led
        if self.lines.laser is not None:
            do |= laser.astype(np.uint32) << np.uint32(self.lines.laser)

        ao = np.empty((self.n_ao, n), dtype=np.float64)
        if len(tb.galvo_t):
            gi = np.searchsorted(tb.galvo_t, t, side="right") - 1
            ao[0] = np.where(gi >= 0, tb.galvo_v[np.clip(gi, 0, None), 0], self.park[0])
            ao[1] = np.where(gi >= 0, tb.galvo_v[np.clip(gi, 0, None), 1], self.park[1])
        else:
            ao[0] = self.park[0]
            ao[1] = self.park[1]
        if self.power_analog:
            if len(tb.power_t):
                pi = np.searchsorted(tb.power_t, t, side="right") - 1
                mw = np.where(pi >= 0, tb.power_mw[np.clip(pi, 0, None)], 0.0)
            else:
                mw = np.zeros(n)
            ao[2] = mw * float(self.power_analog["v_per_mw"])

        if self.n_cycles is not None:
            # After the last frame: everything low, galvos parked.
            end = t >= self.quiet_from
            if end.any():
                do[end] = 0
                ao[0, end] = self.park[0]
                ao[1, end] = self.park[1]
        return do, ao


def calibration_generator(schedule: Schedule, lines: OutputLines, volts: np.ndarray, park_v, settle_ticks: int,
                          preroll_s: float = 0.05) -> tuple[Generator, int]:
    """Frame 0: laser closed (background). Frame k>=1: laser at grid point k-1.

    The laser is open from the trigger until the last row has finished exposing, and the
    galvos move right after, so every row sees the spot for its whole exposure.
    Returns the generator and the number of frames per camera.
    """
    s = schedule
    on_len = s.exposure_ticks + s.readout_ticks
    n_points = len(volts)
    on, off, gt, gv = [], [], [], []
    trig = s.cameras[0]["trigger"]
    for k in range(n_points):
        f = k + 1
        t0 = f * s.cycle_ticks + trig
        gt.append(t0 - settle_ticks)
        gv.append(volts[k])
        on.append(t0)
        off.append(t0 + on_len)
    gt.append((n_points + 1) * s.cycle_ticks)
    gv.append(park_v)
    table = PulseTable(np.array(on, dtype=np.int64), np.array(off, dtype=np.int64), np.array(gt, dtype=np.int64),
                       np.asarray(gv, dtype=float).reshape(-1, 2), np.zeros(0, dtype=np.int64), np.zeros(0), [], [])
    gen = Generator(s, lines, n_points + 1, table, park_v=park_v, preroll_s=preroll_s, leds_enabled=False)
    return gen, n_points + 1
