"""Optogenetic targets and stimulation plans.

A plan is written before the recording starts (Opto tab, or a YAML file):

  targets   named places drawn on the live image: a point, a circle or a rectangle,
            in sensor pixels of the calibration camera. A circle or rectangle is
            filled with a set of points (spiral or grid) that the galvos visit.
  events    when and how to stimulate: start time (s from the first frame), the
            targets, pulse width, pulse frequency, number of pulses, laser power,
            and how often to repeat the event.

Before a run the plan is expanded into a pulse table: the laser TTL on/off times and
the galvo positions, all in board ticks. The board plays it on the same clock as the
camera triggers and LEDs, so every pulse lands at a known frame.

Several targets in one event: within each pulse the galvos hop from point to point;
the laser is blanked while the mirrors move (galvo settle time) and on while they dwell.
"""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np
import yaml

from .galvo_steps import Steps, divide
from .laser import shortest_pulse_us, shutter_ms
from .savefile import write_text

SHAPES = ("point", "circle", "rect")
FILLS = ("center", "spiral", "grid")


@dataclass
class OptoTarget:
    name: str
    shape: str = "point"
    x: float = 0.0  # centre, sensor pixels of the calibration camera
    y: float = 0.0
    radius: float = 0.0  # circle
    width: float = 0.0  # rect
    height: float = 0.0
    fill: str = "center"
    spacing_px: float = 20.0
    aspect: float = 1.0  # height / width in pixels of what is round or square in the tissue (two-photon: pixels are not square)
    z_um: float = 0.0  # below the imaging plane; only a hologram reaches other depths

    def points(self) -> list[tuple[float, float]]:
        if self.aspect == 1.0:
            return self._points()
        flat = replace(self, aspect=1.0, height=self.height / self.aspect)  # as if the pixels were square
        return [(x, self.y + (y - self.y) * self.aspect) for x, y in flat._points()]

    def _points(self) -> list[tuple[float, float]]:
        if self.shape == "point" or self.fill == "center":
            return [(self.x, self.y)]
        s = max(1.0, float(self.spacing_px))
        if self.fill == "grid":
            if self.shape == "circle":
                r = self.radius
                n = int(math.floor(r / s))
                pts = [(self.x + i * s, self.y + j * s) for j in range(-n, n + 1) for i in range(-n, n + 1)
                       if (i * s) ** 2 + (j * s) ** 2 <= r * r + 1e-9]
            else:
                nx = max(1, int(math.floor(self.width / s)) + 1)
                ny = max(1, int(math.floor(self.height / s)) + 1)
                xs = np.linspace(self.x - (nx - 1) * s / 2, self.x + (nx - 1) * s / 2, nx)
                ys = np.linspace(self.y - (ny - 1) * s / 2, self.y + (ny - 1) * s / 2, ny)
                pts = []
                for j, yy in enumerate(ys):  # serpentine: short galvo moves
                    row = xs if j % 2 == 0 else xs[::-1]
                    pts.extend((float(xx), float(yy)) for xx in row)
            return pts or [(self.x, self.y)]
        # spiral (Archimedean, constant spacing), from the centre outwards
        rmax = self.radius if self.shape == "circle" else min(self.width, self.height) / 2
        pts = [(self.x, self.y)]
        theta = 0.0
        while True:
            r = s * theta / (2 * math.pi)
            if r > rmax:
                break
            if r > 0:
                pts.append((self.x + r * math.cos(theta), self.y + r * math.sin(theta)))
            theta += s / max(r, s)  # about one spacing along the arc
        return pts

    def contains(self, sx: float, sy: float) -> bool:
        if self.shape == "circle":
            return (sx - self.x) ** 2 + (sy - self.y) ** 2 <= self.radius ** 2
        if self.shape == "rect":
            return abs(sx - self.x) <= self.width / 2 and abs(sy - self.y) <= self.height / 2
        return False


@dataclass
class StimEvent:
    start_s: float
    targets: list
    pulse_ms: float = 10.0
    freq_hz: float = 20.0
    n_pulses: int = 10
    power_mw: float = 5.0
    repeats: int = 1
    repeat_interval_s: float = 0.0
    dwell_us: float = 0.0  # time per point within a pulse; 0 = share the pulse equally
    label: str = ""

    def train_s(self) -> float:
        return (self.n_pulses - 1) / self.freq_hz + self.pulse_ms * 1e-3 if self.n_pulses > 0 else 0.0

    def end_s(self) -> float:
        return self.start_s + (self.repeats - 1) * self.repeat_interval_s + self.train_s()


@dataclass
class OptoPlan:
    name: str = "untitled"
    targets: list = field(default_factory=list)
    events: list = field(default_factory=list)

    def target(self, name: str) -> OptoTarget | None:
        for t in self.targets:
            if t.name == name:
                return t
        return None

    def to_dict(self) -> dict:
        return {"name": self.name, "targets": [asdict(t) for t in self.targets],
                "events": [asdict(e) for e in self.events]}

    @classmethod
    def from_dict(cls, d: dict) -> "OptoPlan":
        return cls(name=d.get("name", "untitled"),
                   targets=[OptoTarget(**t) for t in d.get("targets", [])],
                   events=[StimEvent(**e) for e in d.get("events", [])])

    def save(self, path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text(path, yaml.safe_dump(self.to_dict(), sort_keys=False))

    @classmethod
    def load(cls, path) -> "OptoPlan":
        with open(path, "r", encoding="utf-8") as f:
            return cls.from_dict(yaml.safe_load(f) or {})

    def sorted_events(self) -> list:
        return sorted(self.events, key=lambda e: e.start_s)


def make_sequence(target_names: list, start_s: float, interval_s: float, repeats: int = 1, order: str = "sequential",
                  seed: int | None = None, times: list | None = None, **pulse) -> list[StimEvent]:
    """One event per target per repeat, interval_s apart. order: sequential | random (shuffled per block).
    times: the start of every event instead; the targets take turns."""
    rng = random.Random(seed)
    each = max(1, len(target_names))  # without targets (no scan head) one event per block
    if times:
        repeats = math.ceil(len(times) / each)
    else:
        times = [start_s + k * interval_s for k in range(int(repeats) * each)]
    events = []
    for b in range(int(repeats)):
        names = [[n] for n in target_names] or [[]]
        if order == "random":
            rng.shuffle(names)
        for t, name in zip(times[b * each:], names):
            events.append(StimEvent(start_s=round(t, 6), targets=name, **pulse))
    return events


@dataclass
class PulseTable:
    """Expanded plan in board ticks, measured from the first camera trigger."""
    laser_on: np.ndarray  # (n,) start ticks, sorted
    laser_off: np.ndarray  # (n,) end ticks
    galvo_t: np.ndarray  # (m,) ticks where the galvo command changes, sorted
    galvo_v: np.ndarray  # (m, 2) volts from that tick on
    power_t: np.ndarray  # (k,) ticks where the laser power changes (analog control)
    power_mw: np.ndarray  # (k,)
    log: list  # one row per laser segment
    powers_used: list

    @classmethod
    def empty(cls) -> "PulseTable":
        z = np.zeros(0, dtype=np.int64)
        return cls(z, z.copy(), z.copy(), np.zeros((0, 2)), z.copy(), np.zeros(0), [], [])


def expand(plan: OptoPlan, calibration, rate_hz: float, galvo_cfg: dict, laser_cfg: dict,
           duration_s: float | None = None) -> tuple[PulseTable, list]:
    """Expand a plan. Returns (table, errors). Nothing is played if errors is not empty."""
    errors: list[str] = []
    if not plan.events:
        return PulseTable.empty(), errors
    if calibration is None:
        return PulseTable.empty(), ["No galvo calibration: run Calibration before planning stimulation."]
    settle = max(1, int(round(float(galvo_cfg["settle_us"]) * 1e-6 * rate_hz)))
    limit = float(galvo_cfg["limit_v"])
    park = tuple(float(v) for v in galvo_cfg["park_v"])
    max_mw = float(laser_cfg["max_power_mw"])
    try:
        min_pulse = max(1, int(round(shortest_pulse_us(laser_cfg) * 1e-6 * rate_hz)))
        fading = int(np.ceil(shutter_ms(laser_cfg)[1] * 1e-3 * rate_hz))  # light after the TTL has fallen: the mirrors wait
    except ValueError as error:
        return PulseTable.empty(), [str(error)]
    analog = laser_cfg.get("power_control", "usb") == "analog"
    try:
        steps = Steps.of(galvo_cfg, laser_cfg, rate_hz)
    except ValueError as error:
        return PulseTable.empty(), [str(error)]
    one_step = settle

    on, off, gt, gv, pt, pp, log = [], [], [], [], [], [], []
    powers = set()
    spans = []
    for k, ev in enumerate(plan.sorted_events()):
        tag = ev.label or f"event {k + 1}"
        if not ev.targets:
            errors.append(f"{tag}: no target.")
            continue
        pts_px = []
        for name in ev.targets:
            t = plan.target(name)
            if t is None:
                errors.append(f"{tag}: target {name!r} does not exist.")
                continue
            pts_px.extend((name, p) for p in t.points())
        if not pts_px:
            continue
        volts = calibration.pixels_to_volts([p for _, p in pts_px])
        if not np.all(np.abs(volts) <= limit):  # nor what is not a number
            errors.append(f"{tag}: a target point needs more than ±{limit} V on the galvos (outside the scan field).")
            continue
        if not 0 <= ev.power_mw <= max_mw:  # nor what is not a number
            errors.append(f"{tag}: power {ev.power_mw} mW is outside 0..{max_mw:g} mW. {laser_cfg.get('why') or '(max in config)'}")
            continue
        if not (0 < ev.freq_hz < np.inf and 0 < ev.pulse_ms < np.inf and ev.n_pulses >= 1):  # nor what is not a number
            errors.append(f"{tag}: frequency, length and number of pulses must be positive.")
            continue
        # from point to point, with the steps of the longest way between two of them
        settle = one_step * (steps.longest(volts, round_trip=True) if steps else 1)
        period = rate_hz / ev.freq_hz
        plen = int(round(ev.pulse_ms * 1e-3 * rate_hz))
        if plen < min_pulse:
            errors.append(f"{tag}: pulse {ev.pulse_ms} ms is shorter than the laser allows.")
            continue
        if ev.n_pulses > 1 and plen + fading + settle > period:
            errors.append(f"{tag}: pulse {ev.pulse_ms} ms does not fit a {ev.freq_hz} Hz train with galvo settle time"
                          f"{' and the closing of the shutter' if fading else ''}.")
            continue
        n = len(pts_px)
        if n > 1 and fading:
            errors.append(f"{tag}: the shutter of this laser is too slow to go dark between {n} points. Use one point for each event.")
            continue
        if n == 1:
            dwell = plen
        elif ev.dwell_us > 0:
            dwell = max(1, int(round(ev.dwell_us * 1e-6 * rate_hz)))
        else:
            dwell = (plen - n * settle) // n
        if dwell < 1:
            errors.append(f"{tag}: {n} points do not fit in a {ev.pulse_ms} ms pulse "
                          f"({settle / rate_hz * 1e6:g} µs settle per point). Use fewer points or longer pulses.")
            continue
        powers.add(ev.power_mw)
        # points that fit in one pulse; with a fixed dwell that is too long for all of them, the next
        # pulse goes on with the next point, so every point is visited over the train
        per_pulse = n if n == 1 or ev.dwell_us <= 0 else max(1, min(n, plen // (settle + dwell)))
        if n > 1 and per_pulse < n and per_pulse * ev.n_pulses < n:
            errors.append(f"{tag}: {n} points with {ev.dwell_us:.0f} us dwell need more than "
                          f"{ev.n_pulses} pulses of {ev.pulse_ms} ms. Use more pulses, a shorter dwell or fewer points.")
            continue
        for r in range(max(1, ev.repeats)):
            t0 = ev.start_s + r * ev.repeat_interval_s
            first = int(round(t0 * rate_hz))
            last_end = first
            i = 0
            for p in range(ev.n_pulses):
                ps = first + int(round(p * period))
                pe = ps + plen
                if n == 1:
                    gt.append(ps - settle)
                    gv.append(volts[0])
                    on.append(ps)
                    off.append(pe)
                    log.append((ps, pe, tag, r, p, pts_px[0][0], *pts_px[0][1], *volts[0], ev.power_mw))
                else:
                    # hop through the points; laser blanked while moving. Every point gets the same
                    # time: no extra, shorter visit to the first points at the end of the pulse.
                    t = ps - settle
                    stop_at = i + per_pulse
                    while t + settle < pe and i < stop_at:
                        seg_on = t + settle
                        seg_off = min(seg_on + dwell, pe)
                        gt.append(t)
                        gv.append(volts[i % n])
                        on.append(seg_on)
                        off.append(seg_off)
                        log.append((seg_on, seg_off, tag, r, p, pts_px[i % n][0], *pts_px[i % n][1],
                                    *volts[i % n], ev.power_mw))
                        t = seg_off
                        i += 1
                last_end = pe
            last_end += fading
            gt.append(last_end + 1)
            gv.append(park)
            spans.append((first - settle, last_end + 1, tag))
            if analog:
                pt.append(first - settle)
                pp.append(ev.power_mw)
                pt.append(last_end + 1)  # power command back to zero between events
                pp.append(0.0)
    if len(powers) > 1 and not analog:
        errors.append(f"Events use different powers ({sorted(powers)} mW) but the laser power is set over USB "
                      "once per recording. Use one power, or analog power control (laser.power_control: analog).")
    spans.sort()
    for (a0, a1, an), (b0, b1, bn) in zip(spans, spans[1:]):
        if b0 < a1:
            errors.append(f"{an} and {bn} overlap in time.")
    if spans and spans[0][0] < 0:
        errors.append(f"{spans[0][2]} starts too early: leave at least the galvo settle time after the first frame.")
    if duration_s is not None and spans and spans[-1][1] > duration_s * rate_hz:
        errors.append(f"{spans[-1][2]} ends after the recording ({duration_s:.1f} s).")

    order = np.argsort(np.asarray(on, dtype=np.int64), kind="stable")
    g_order = np.argsort(np.asarray(gt, dtype=np.int64), kind="stable")
    table = PulseTable(
        laser_on=np.asarray(on, dtype=np.int64)[order], laser_off=np.asarray(off, dtype=np.int64)[order],
        galvo_t=np.asarray(gt, dtype=np.int64)[g_order],
        galvo_v=np.asarray(gv, dtype=float).reshape(-1, 2)[g_order],
        power_t=np.asarray(pt, dtype=np.int64)[np.argsort(np.asarray(pt, dtype=np.int64), kind="stable")],
        power_mw=np.asarray(pp, dtype=float)[np.argsort(np.asarray(pt, dtype=np.int64), kind="stable")],
        log=[log[i] for i in order], powers_used=sorted(powers))
    if steps and not errors:
        try:
            table = divide(table, park, steps, rate_hz)
            if table.galvo_t[0] < 0:
                errors.append(f"{spans[0][2]} starts too early: the mirrors go there in several steps (largest step {steps.volts:g} V) after the first frame.")
        except ValueError as error:
            errors.append(str(error))
    return table, errors


LOG_HEADER = "on_tick,off_tick,on_s,off_s,event,repeat,pulse,target,x_px,y_px,galvo_x_v,galvo_y_v,power_mw"


def write_log(table: PulseTable, path, rate_hz: float, frame_of=None, frame_names=None) -> None:
    """One row per laser segment. frame_of(tick) -> list of frame numbers per channel (optional)."""
    def text(value) -> str:  # a name that somebody has typed
        return '"' + value.replace('"', '""') + '"' if any(c in value for c in ',"\r\n') else value

    with open(path, "w", encoding="utf-8") as f:
        names = frame_names or ["ch0", "ch1"]
        extra = "".join(f",frame_{n}" for n in names) if frame_of else ""
        f.write(LOG_HEADER + extra + "\n")
        for row in table.log:
            on, off, tag, r, p, name, x, y, vx, vy, mw = row
            line = (f"{on},{off},{on / rate_hz:.6f},{off / rate_hz:.6f},{text(tag)},{r},{p},{text(name)},{x:.2f},{y:.2f},"
                    f"{vx:.5f},{vy:.5f},{mw}")
            if frame_of:
                line += "," + ",".join(str(v) for v in frame_of(on))
            f.write(line + "\n")
