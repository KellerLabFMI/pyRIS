"""Board output, generated chunk by chunk from the schedule and the pulse table.

All digital lines are on one hardware-timed port (port0 on NI X-series boards), so one
uint32 word per sample holds every TTL. The galvos (and optionally laser power) are
analog outputs on the same sample clock. Nothing is precomputed for the whole recording,
so a 1 hour recording at 100 kHz costs no memory: the board writer asks for the next
chunk while the previous ones play.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from itertools import zip_longest

import numpy as np

from . import focus as focus_mod
from .config import START_OUT, board_simulated, camera_timed, leds_apart, plays_opto, stands_in
from .galvo_steps import HandMoves, Steps, divide
from .opto import PulseTable
from .timing import Schedule, rest_ticks


def line_bit(line: str) -> int | None:
    """'port0/line5' -> 5. Empty -> None."""
    if not line:
        return None
    return int(str(line).lower().split("line")[-1])


def shutters_from_config(cfg: dict) -> dict:
    out = {}
    for sh in cfg.get("shutters") or []:
        name = str(sh["name"])
        mode = str(sh.get("mode", "auto"))
        if mode not in ("auto", "manual"):
            raise ValueError(f"Shutter {name}: mode must be auto or manual, not {mode}.")
        covers = [str(c) for c in sh.get("covers", [])]
        for c in covers:
            if not (c == "laser" or re.fullmatch(r"led:\d+", c)):
                raise ValueError(f"Shutter {name}: covers entries are led:<index> or laser, not {c}.")
        out[name] = {"bit": line_bit(sh.get("line", "")), "mode": mode, "covers": covers,
                     "open_ms": float(sh.get("open_ms", 20.0))}
    return out


@dataclass
class OutputLines:
    camera_trigger: list  # bit per camera index
    led: list  # bit per LED index
    laser: int | None
    marker: int | None = None
    active: int | None = None
    recording: int | None = None  # start trigger for the auxiliary recorder
    # shutters: name -> {"bit", "mode" (auto | manual), "covers" [led:j | laser], "open_ms"}
    shutters: dict = field(default_factory=dict)

    def shutter_word(self, names) -> int:
        w = 0
        for n in names:
            sh = self.shutters.get(n)
            if sh is not None and sh["bit"] is not None:
                w |= 1 << sh["bit"]
        return w

    def auto_shutters(self) -> list:
        return [n for n, sh in self.shutters.items() if sh["mode"] == "auto"]

    def shutter_preroll_s(self) -> float:
        """Auto shutters open at the start of the run: the first trigger waits until they are open."""
        ms = [float(sh.get("open_ms", 0)) for sh in self.shutters.values() if sh["mode"] == "auto"]
        return (max(ms) + 5.0) / 1000.0 if ms else 0.0

    def check(self) -> None:
        self.used()

    def used(self) -> dict:
        """bit -> name of its output. Every output needs its own line of the hardware-timed port (two outputs on one line
        would switch each other, for example an LED and the laser)."""
        used = {}
        named = [(f"camera {i} trigger", b) for i, b in enumerate(self.camera_trigger)]
        named += [(f"LED {j}", b) for j, b in enumerate(self.led)]
        named += [("laser", self.laser), ("frame marker", self.marker), ("acquisition active", self.active),
                  (START_OUT, self.recording)]
        named += [(f"shutter {n}", sh["bit"]) for n, sh in self.shutters.items()]
        for name, bit in named:
            if bit is None:
                continue
            if not 0 <= bit < 32:
                raise ValueError(f"{name}: line {bit} is not on the board's port0 (lines 0-31).")
            if bit in used:
                raise ValueError(f"{name} and {used[bit]} are both on port0/line{bit}: give each its own line.")
            used[bit] = name
        return used

    @classmethod
    def from_config(cls, cfg: dict) -> "OutputLines":
        out = cls._from_config(cfg)
        out.check()
        if stands_in(cfg):
            out._stand_in(cfg)
        return out

    def _stand_in(self, cfg: dict) -> None:
        """Camera, LED or laser whose line nobody has entered take a free one, or nothing would be seen (config.stands_in)."""
        used = {self.laser, self.marker, self.active, self.recording, *self.camera_trigger, *self.led, *(s["bit"] for s in self.shutters.values())}
        free = (b for b in range(32) if b not in used)
        if not camera_timed(cfg):
            self.camera_trigger = [next(free) if b is None and c.get("installed", True) else b
                                   for b, c in zip(self.camera_trigger, cfg["cameras"])]
        self.led = [next(free) if b is None else b for b in self.led]
        if self.laser is None and plays_opto(cfg):
            self.laser = next(free)

    @classmethod
    def _from_config(cls, cfg: dict) -> "OutputLines":
        b = cfg["board"]
        return cls(
            camera_trigger=[line_bit(x) if c.get("installed", True) and not camera_timed(cfg) else None
                            for c, x in zip_longest(cfg["cameras"], b["camera_trigger_lines"][:len(cfg["cameras"])],
                                                    fillvalue="")],
            # those of a Listener's board are not lines of this one; the simulated board stands for both
            led=[line_bit(x["do_line"]) if board_simulated(cfg) or not leds_apart(cfg) else None for x in cfg["leds"]],
            laser=line_bit(b["laser_line"]) if plays_opto(cfg) else None,
            marker=line_bit(b.get("frame_marker_line", "")),
            active=line_bit(b.get("acquisition_active_line", "")),
            recording=line_bit(b.get("recording_trigger_line", "")),
            shutters=shutters_from_config(cfg),
        )


def pulses_at(on: np.ndarray, off: np.ndarray, t: np.ndarray) -> np.ndarray:
    """Is one of these pulses there at the ticks t? on: rising; off: the first tick after each pulse."""
    high = np.zeros(len(t), dtype=bool)
    if len(on):
        idx = np.searchsorted(on, t, side="right") - 1
        ok = idx >= 0
        high[ok] = t[ok] < off[idx[ok]]
    return high


FROM_THE_START = 2 ** 40  # ticks before the first trigger: a place that the mirrors have when the run starts


class Generator:
    """Produces (digital, analog) samples for any range of ticks.

    Tick 0 is the start of the board task; the first camera trigger is at `preroll`.
    n_cycles=None plays forever (live view). Analog rows: galvo x, galvo y[, laser power].
    until_stopped: a recording whose end the camera decides, because it runs at its own rate (n_cycles is None).
    """

    follows: int | None = None  # number of the camera whose exposures clock the samples (ExposureClocked)
    stim = ()  # pulses on further lines (stim/control.py): (bit, on, off), in ticks from the first trigger like the laser's
    focus: focus_mod.Steps | None = None  # a volume, or one depth, during this run
    camera_waits = False  # the camera starts only when this is playing, and not the other way round

    def __init__(self, schedule: Schedule, lines: OutputLines, n_cycles: int | None,
                 table: PulseTable | None = None, park_v=(0.0, 0.0), preroll_s: float = 0.02,
                 tail_s: float = 0.02, leds_enabled: bool = True, blank_laser_during_led: bool = False,
                 power_analog: dict | None = None, laser_static_on: bool = False, active_signal: bool = False,
                 manual_shutters_open=(), recording_signal: bool = False, cycles_per_file: int | None = None,
                 file_gap_s: float = 0.01, until_stopped: bool = False, focus: focus_mod.Steps | None = None):
        self.s, self.focus = schedule, focus
        # auto shutters: open for the whole run (the preroll covers their opening time);
        # manual shutters: as set by the user, may be changed while the run plays
        self.auto_shutter_word = lines.shutter_word(lines.auto_shutters())
        self.manual_shutter_word = lines.shutter_word(manual_shutters_open)
        self.led_lead = int(schedule.led_lead_ticks)  # the first LED is on this long before the first trigger
        preroll_s = max(preroll_s, lines.shutter_preroll_s(), self.led_lead / schedule.sample_rate_hz + 1e-3)
        if focus is not None:  # it goes to the first plane when the run starts
            preroll_s = max(preroll_s, focus.settle_s + 1e-3)
        self.lines = lines
        self.n_cycles = n_cycles
        self.table = table or PulseTable.empty()
        self.steps = self._hand = None  # see limit_steps
        moves = self.table.galvo_t
        if len(moves) and -FROM_THE_START < moves[0] < 0:  # the way to the first place takes longer than the start of the run
            preroll_s = max(preroll_s, -int(moves[0]) / schedule.sample_rate_hz + 1e-3)
        self.park = np.asarray(park_v, dtype=float)
        rate = schedule.sample_rate_hz
        self.preroll = int(round(preroll_s * rate))
        self.active_signal = active_signal
        self.recording_signal = recording_signal and (n_cycles is not None or until_stopped)
        self.file_ticks = int(cycles_per_file or n_cycles or 1) * schedule.cycle_ticks
        # low before the next file: at least one tick, never more than half a file
        self.file_gap = min(max(1, int(round(file_gap_s * rate))), max(1, self.file_ticks // 2))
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
        self.laser_blocked = False  # True: no laser light for the rest of this run, whatever the table says
        self.by_hand = None  # (galvo x, galvo y, laser on) instead of the table, changed while the run plays (fiber aiming)
        self.buffer_s = None  # how far ahead the samples are written, if not board.buffer_s: a change by hand waits as long

    @property
    def n_ao(self) -> int:
        return 3 if self.power_analog else 2

    @property
    def total_ticks(self) -> int | None:
        if self.n_cycles is None:
            return None
        extra = self.steps.dark + (self.steps.most + 1) * self.steps.settle if self.steps else 0  # to park in steps
        return self.preroll + self.n_cycles * self.s.cycle_ticks + self.tail + extra

    def limit_steps(self, steps: Steps | None) -> None:
        """Before the run: the mirrors never move further at once than steps.volts, also at its end and by hand. The moves of the table are
        divided where it is made (galvo_steps.divide), so that a plan without the time for it is refused before anything starts."""
        self.steps = steps
        if steps is None:
            return
        self._hand, tb = HandMoves(steps), self.table
        first = 1 if len(tb.galvo_t) and tb.galvo_t[0] <= -FROM_THE_START else 0  # there already when the run starts
        places = tb.galvo_v if first else np.vstack([self.park, tb.galvo_v])
        if steps.longest(places) > 1:
            raise RuntimeError(f"A move of the mirrors is longer than the largest step ({steps.volts:g} V).")
        if self.n_cycles is not None and steps.count(places[-1], self.park) > 1:
            begin = max(self.quiet_from, int(tb.galvo_t[-1]) + steps.settle, int(tb.laser_off[-1]) + steps.dark if len(tb.laser_off) else 0)
            way = steps.path(places[-1], self.park)
            self.table = replace(tb, galvo_t=np.concatenate([tb.galvo_t, begin + steps.settle * np.arange(len(way), dtype=np.int64)]),
                                 galvo_v=np.vstack([tb.galvo_v, way]))

    def frame_tick(self, channel: int, frame: int) -> int:
        """Board tick of a channel's trigger for one frame (frame counted from 0)."""
        off = self.s.cameras[channel]["trigger"]
        return self.preroll + frame * self.s.cycle_ticks + off

    def frame_at(self, tick_from_first_trigger: int) -> list:
        """Frame number per channel that is being exposed (or last started) at a tick."""
        out = []
        for c in self.s.cameras:
            out.append(int((tick_from_first_trigger - c["trigger"]) // self.s.cycle_ticks))
        return out

    def focus_v(self, start: int, n: int) -> np.ndarray | None:
        """Volts for the focus in this range of ticks. None: it stays at 0 µm."""
        if self.focus is None:
            return None
        t = np.arange(start, start + n, dtype=np.int64) - self.preroll
        out = self.focus.at(t, self.s.focus_ticks, self.s.cycle_ticks)
        if self.n_cycles is not None:  # back as soon as the last frame has ended
            out[t >= (self.active_end if self.focus.planes == 1 else (self.n_cycles - 1) * self.s.cycle_ticks + self.s.focus_ticks)] = self.focus.rest_v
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
                # in sequential mode the LED of the first frame is on a little before its trigger
                m &= valid | ((t < 0) & (t >= -self.led_lead))
                if self.n_cycles is not None:  # and not on again for a frame that does not come
                    m &= t < self.n_cycles * s.cycle_ticks - self.led_lead
                any_led |= m
                do |= m.astype(np.uint32) << np.uint32(self.lines.led[led])

        if self.lines.marker is not None:
            m = np.zeros(n, dtype=bool)
            for cam in s.cameras:
                a = cam["trigger"]
                m |= (np.mod(ph - a, s.cycle_ticks) < s.exposing_ticks)
            do |= (m & valid).astype(np.uint32) << np.uint32(self.lines.marker)

        if self.active_signal and self.lines.active is not None:
            act = t >= 0
            if self.active_end is not None:
                act &= t < self.active_end
            do |= act.astype(np.uint32) << np.uint32(self.lines.active)

        if self.recording_signal and self.lines.recording is not None:
            # up with the first trigger of every file, down shortly before the next file or at the very end
            rec = t >= 0
            before_gap = t % self.file_ticks < self.file_ticks - self.file_gap
            if self.n_cycles is not None:
                rec &= t < self.active_end
                left = self.n_cycles * s.cycle_ticks - (t - t % self.file_ticks)  # from the start of this file
                before_gap |= left <= self.file_ticks
            rec &= before_gap
            do |= rec.astype(np.uint32) << np.uint32(self.lines.recording)

        # Laser TTL and galvo from the pulse table (ticks counted from the first trigger).
        laser = np.zeros(n, dtype=bool)
        tb, hand, by_hand = self.table, self.by_hand, None
        if hand is not None:
            if self._hand is None:
                laser[:] = hand[2]
            else:
                end = None if self.quiet_from is None else self.preroll + self.quiet_from
                by_hand, laser = self._hand.at(hand, start, n, self.park, end)
        elif self.laser_static_on:
            laser[:] = True
        elif len(tb.laser_on):
            laser = pulses_at(tb.laser_on, tb.laser_off, t)
        if self.laser_blocked:
            laser[:] = False
        if self.blank:
            laser &= ~any_led
        if self.lines.laser is not None:
            do |= laser.astype(np.uint32) << np.uint32(self.lines.laser)

        for bit, on, off in self.stim:
            do |= pulses_at(on, off, t).astype(np.uint32) << np.uint32(bit)

        ao = np.empty((self.n_ao, n), dtype=np.float64)
        if hand is not None:
            ao[:2] = by_hand if by_hand is not None else np.reshape(hand[:2], (2, 1))
        elif len(tb.galvo_t):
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
                if self.steps is None:  # else in steps, as limit_steps has planned it
                    ao[0, end] = self.park[0]
                    ao[1, end] = self.park[1]
                if self.power_analog:
                    ao[2, end] = 0.0
        do |= np.uint32(self.auto_shutter_word | self.manual_shutter_word)
        return do, ao


class ExposureClocked(Generator):
    """For a camera that runs at its own rate: the samples are played in bursts, one for each exposure of the camera.

    The rising edge of the camera's exposure output starts a burst: `burst_ticks` samples at the board's sample rate.
    After it the lines hold the last sample until the next exposure. Burst k holds the samples that the Generator has
    for the k-th frame of the camera, so the LEDs go from channel to channel with the exposures, and nothing drifts,
    however exact the camera's clock is. Digital lines only: laser and galvos stay off (see engine.py)."""

    FIRST = 1  # the first sample is out one tick after the edge

    def __init__(self, schedule: Schedule, lines: OutputLines, n_cycles: int | None, camera: int, **kw):
        super().__init__(schedule, lines, n_cycles, **kw)
        self.follows = int(camera)
        self.camera_waits = True
        self.starts = [c["trigger"] for c in schedule.cameras]
        self.period_ticks = float(schedule.cycle_ticks / len(self.starts))  # the engine enters what the camera says
        planned = schedule.cycle_ticks // len(self.starts)
        self.burst_ticks = planned - rest_ticks(schedule.sample_rate_hz, planned)
        if any(sum(b - a for a, b in w) < schedule.cycle_ticks for w in schedule.led_windows.values()):
            self.burst_ticks = max(self.burst_ticks, schedule.exposure_ticks)  # up to the LED's falling edge
        # the drop before the next file must reach into the last burst of the file
        self.file_gap = max(self.file_gap, planned - self.burst_ticks + 2)

    @property
    def n_bursts(self) -> int | None:
        return None if self.n_cycles is None else self.n_cycles * len(self.starts)

    @property
    def total_ticks(self) -> int | None:
        return None if self.n_cycles is None else self.n_bursts * self.burst_ticks

    def burst(self, k: int) -> np.ndarray:
        """Digital samples of the k-th exposure (from 0)."""
        cycle, j = divmod(k, len(self.starts))
        return self.chunk(self.preroll + cycle * self.s.cycle_ticks + self.starts[j] + self.FIRST, self.burst_ticks)[0]

    def bursts(self, first: int, n: int) -> np.ndarray:
        return np.concatenate([self.burst(k) for k in range(first, first + n)])

    def waiting_word(self) -> int:
        """Lines before the first exposure: shutters are open, and an LED that is never switched is on already."""
        word = self.auto_shutter_word | self.manual_shutter_word
        for led, wins in self.s.led_windows.items():
            if self.leds_enabled and self.lines.led[led] is not None and sum(b - a for a, b in wins) >= self.s.cycle_ticks:
                word |= 1 << self.lines.led[led]
        return word


def pulse_generator(cfg: dict, lines: OutputLines, seconds: float, galvo_v=None, power_mw: float = 0.0,
                    power_analog: dict | None = None) -> Generator:
    """One laser pulse timed by the board, without cameras: the galvos go to galvo_v, then the laser opens."""
    rate = float(cfg["board"]["sample_rate_hz"])
    n = max(1, int(round(seconds * rate)))
    s = Schedule("test", rate, n + 1, n, 0, 1)
    before = np.array([-FROM_THE_START], dtype=np.int64)  # from the start of the run
    park = cfg["galvo"]["park_v"]
    table = PulseTable(np.array([0], dtype=np.int64), np.array([n], dtype=np.int64), before,
                       np.asarray([galvo_v if galvo_v is not None else park], dtype=float),
                       before if power_analog else np.zeros(0, dtype=np.int64),
                       np.array([power_mw]) if power_analog else np.zeros(0), [], [])
    return Generator(s, lines, 1, table, park_v=park, power_analog=power_analog)


class SineGenerator:
    """Test of the galvos: a sine on one or both axes, forever, while the digital outputs stay as they are.
    An axis that is not tested waits at the centre."""

    total_ticks = None
    follows, camera_waits, focus = None, False, None
    preroll = 0
    manual_shutter_word = 0  # part of word

    def __init__(self, rate: float, word: int, center_v, axes: dict, amplitude_v: float, hz: float,
                 power_v: float | None = None):
        self.s = Schedule("test", rate, 1, 1, 0, 1)
        self.rate, self.word, self.center, self.axes = rate, int(word), center_v, axes
        self.amplitude, self.hz, self.power_v = float(amplitude_v), float(hz), power_v

    def chunk(self, start: int, n: int) -> tuple[np.ndarray, np.ndarray]:
        t = np.arange(start, start + n, dtype=np.int64) / self.rate
        wave = self.amplitude * np.sin(2 * np.pi * np.mod(t * self.hz, 1.0))
        ao = [c + (wave if self.axes.get(a) else np.zeros(n)) for a, c in zip("xy", self.center)]
        if self.power_v is not None:
            ao.append(np.full(n, float(self.power_v)))
        return np.full(n, self.word, dtype=np.uint32), np.array(ao, dtype=np.float64)


def steps_time(steps: Steps | None, volts) -> int:
    """Ticks that the longest way of a grid takes beyond that of a single step."""
    return 0 if steps is None else (steps.longest(volts) - 1) * steps.settle


def calibration_generator(schedule: Schedule, lines: OutputLines, volts: np.ndarray, park_v, settle_ticks: int,
                          preroll_s: float = 0.05, power_mw: float = 0.0,
                          power_analog: dict | None = None, steps: Steps | None = None) -> tuple[Generator, int]:
    """Frame 0: laser closed (background). Frame k>=1: laser at grid point k-1.

    The laser is open from the trigger until the last row has finished exposing, and the
    galvos move right after, so every row sees the spot for its whole exposure.
    settle_ticks: dark time of one step. A grid with places further apart than the largest step needs steps_time() between them.
    Returns the generator and the number of frames per camera.
    """
    s = schedule
    settle_ticks += steps_time(steps, volts)
    on_len = s.exposing_ticks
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
    pt = np.zeros(1 if power_analog else 0, dtype=np.int64)
    table = PulseTable(np.array(on, dtype=np.int64), np.array(off, dtype=np.int64), np.array(gt, dtype=np.int64),
                       np.asarray(gv, dtype=float).reshape(-1, 2), pt, np.full(len(pt), float(power_mw)), [], [])
    table = divide(table, park_v, steps, s.sample_rate_hz)
    gen = Generator(s, lines, n_points + 1, table, park_v=park_v, preroll_s=preroll_s, leds_enabled=False,
                    power_analog=power_analog)
    return gen, n_points + 1
