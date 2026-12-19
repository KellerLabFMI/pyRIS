"""Frame timing for two rolling-shutter cameras and two LEDs.

Everything is computed in ticks of the board sample clock (default 100 kHz = 10 us),
because the board produces every camera trigger, LED TTL, laser TTL and galvo sample
from that one clock. A schedule describes one cycle; the cycle repeats for every frame.

Rolling shutter (pco.edge 4.2): row k starts exposing k * line_time after the trigger
(both sensor halves are read in parallel, so k counts rows from the middle outwards).
  readout time  t_read = rows_per_half * line_time
  every row is exposing at the same time only in [t_read, exposure]  ("global window")
  a camera accepts a new trigger after max(exposure, t_read) + overhead

Imaging modes (one frame per camera per cycle; fps is the rate of each channel):

  simultaneous       both cameras are triggered together; both LEDs on together
                     (continuously, or only in the global window).
  sequential         cameras alternate (camera B triggered half a cycle after A);
                     each LED is on from its camera's trigger until just before the
                     other camera's trigger. Fastest alternating mode and most light,
                     but rows read out late see a bit of the other LED.
  minimal_crosstalk  cameras alternate, each LED is on only in its camera's global
                     window, and a guard time separates one LED switching off from the
                     next camera starting. No row of either camera ever sees the wrong
                     LED, and every row gets the same light. Cycle = 2 * (exposure + guard),
                     e.g. 9 ms exposure + 1 ms guard -> 20 ms -> 50 Hz per channel.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

MODES = ("simultaneous", "sequential", "minimal_crosstalk")


@dataclass
class SensorModel:
    width: int = 2048
    height: int = 2048
    line_time_s: float = 9.76e-6
    dual_half_readout: bool = True
    roi_x_step: int = 4
    roi_y_step: int = 2
    roi_symmetric_vertical: bool = True
    frame_overhead_s: float = 20e-6
    trigger_delay_s: float = 0.0

    @classmethod
    def from_config(cls, cfg: dict, line_time_s: float | None = None) -> "SensorModel":
        s = cfg["sensor"]
        return cls(
            width=int(s["width"]), height=int(s["height"]),
            line_time_s=float(line_time_s if line_time_s else s["line_time_us"] * 1e-6),
            dual_half_readout=bool(s["dual_half_readout"]),
            roi_x_step=int(s["roi_x_step"]), roi_y_step=int(s["roi_y_step"]),
            roi_symmetric_vertical=bool(s["roi_symmetric_vertical"]),
            frame_overhead_s=float(s["frame_overhead_us"]) * 1e-6,
            trigger_delay_s=float(s["trigger_delay_us"]) * 1e-6,
        )

    def readout_s(self, roi_rows: int) -> float:
        """Readout time for a ROI height given in sensor rows (binning does not shorten it)."""
        rows = math.ceil(roi_rows / 2) if self.dual_half_readout else roi_rows
        return rows * self.line_time_s


@dataclass
class Roi:
    """Camera region in sensor pixels (0-based, unbinned)."""
    x0: int
    y0: int
    width: int
    height: int

    def as_list(self):
        return [self.x0, self.y0, self.width, self.height]


def snap_roi(x0: float, y0: float, width: float, height: float, sensor: SensorModel, binning: int) -> Roi:
    """Turn a drawn rectangle (sensor pixels) into a ROI the camera accepts.

    The result always contains the drawn rectangle. With a symmetric-vertical sensor the
    ROI grows to be symmetric about the sensor middle (needed for the dual readout).
    """
    b = int(binning)
    xs = sensor.roi_x_step * b
    ys = sensor.roi_y_step * b
    x1 = min(sensor.width, x0 + width)
    y1 = min(sensor.height, y0 + height)
    x0 = max(0, x0)
    y0 = max(0, y0)
    nx0 = int(math.floor(x0 / xs) * xs)
    nx1 = int(min(sensor.width, math.ceil(x1 / xs) * xs))
    if sensor.roi_symmetric_vertical:
        mid = sensor.height / 2
        half = max(mid - y0, y1 - mid, ys / 2)
        half = math.ceil(half / (ys / 2)) * (ys / 2)
        half = min(half, mid)
        ny0, ny1 = int(mid - half), int(mid + half)
    else:
        ny0 = int(math.floor(y0 / ys) * ys)
        ny1 = int(min(sensor.height, math.ceil(y1 / ys) * ys))
    w = max(xs, nx1 - nx0)
    h = max(ys, ny1 - ny0)
    return Roi(nx0, ny0, w, h)


def full_roi(sensor: SensorModel) -> Roi:
    return Roi(0, 0, sensor.width, sensor.height)


@dataclass
class AcqParams:
    mode: str = "minimal_crosstalk"
    enforce: str = "exposure"  # exposure | fps
    exposure_s: float = 9e-3
    fps: float = 50.0
    guard_s: float = 1e-3
    binning: int = 1
    roi: Roi | None = None
    simultaneous_led: str = "continuous"
    cameras_enabled: tuple = (True, True)
    camera_leds: tuple = (0, 1)
    sample_rate_hz: float = 100000.0
    trigger_pulse_s: float = 100e-6
    led_max_rate_hz: float = 1000.0
    led_min_on_s: float = 100e-6
    led_min_off_s: float = 100e-6

    @classmethod
    def from_config(cls, cfg: dict) -> "AcqParams":
        a = cfg["acquisition"]
        roi = Roi(*a["roi"]) if a.get("roi") else None
        return cls(
            mode=a["mode"], enforce=a["enforce"],
            exposure_s=float(a["exposure_ms"]) * 1e-3, fps=float(a["fps"]),
            guard_s=float(a["guard_ms"]) * 1e-3, binning=int(a["binning"]), roi=roi,
            simultaneous_led=a["simultaneous_led"],
            cameras_enabled=tuple(bool(x) for x in a["cameras_enabled"]),
            camera_leds=tuple(int(c["led"]) for c in cfg["cameras"]),
            sample_rate_hz=float(cfg["board"]["sample_rate_hz"]),
            trigger_pulse_s=float(cfg["board"]["trigger_pulse_us"]) * 1e-6,
            led_max_rate_hz=float(cfg["led_limits"]["max_rate_hz"]),
            led_min_on_s=float(cfg["led_limits"]["min_on_us"]) * 1e-6,
            led_min_off_s=float(cfg["led_limits"]["min_off_us"]) * 1e-6,
        )


@dataclass
class Schedule:
    """One cycle of the frame timing, in board ticks. Offsets are from the cycle start."""
    mode: str
    sample_rate_hz: float
    cycle_ticks: int
    exposure_ticks: int
    readout_ticks: int
    trigger_ticks: int
    cameras: list = field(default_factory=list)  # [{'camera': i, 'trigger': tick, 'led': j}]
    led_windows: dict = field(default_factory=dict)  # led index -> [(on, off)] within [0, cycle]
    lit_ticks: dict = field(default_factory=dict)  # camera index -> ticks of its LED while all rows expose
    crosstalk_fraction: float = 0.0
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def fps(self) -> float:
        return self.sample_rate_hz / self.cycle_ticks

    @property
    def exposure_s(self) -> float:
        return self.exposure_ticks / self.sample_rate_hz

    @property
    def readout_s(self) -> float:
        return self.readout_ticks / self.sample_rate_hz

    @property
    def cycle_s(self) -> float:
        return self.cycle_ticks / self.sample_rate_hz

    def to_dict(self) -> dict:
        d = asdict(self)
        d["led_windows"] = {str(k): v for k, v in self.led_windows.items()}
        d["lit_ticks"] = {str(k): v for k, v in self.lit_ticks.items()}
        d["fps"] = self.fps
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Schedule":
        d = dict(d)
        d.pop("fps", None)
        d["led_windows"] = {int(k): [tuple(w) for w in v] for k, v in d["led_windows"].items()}
        d["lit_ticks"] = {int(k): v for k, v in d["lit_ticks"].items()}
        return cls(**d)

    def describe(self) -> str:
        r = self.sample_rate_hz / 1000.0
        lines = [
            f"{self.mode}: {self.fps:.3f} Hz per channel, cycle {self.cycle_ticks / r:.3f} ms",
            f"exposure {self.exposure_ticks / r:.3f} ms, readout {self.readout_ticks / r:.3f} ms",
        ]
        for cam, lit in self.lit_ticks.items():
            lines.append(f"camera {cam}: LED light on all rows {lit / r:.3f} ms per frame")
        if self.crosstalk_fraction > 0:
            lines.append(f"rows that may see the other LED: {100 * self.crosstalk_fraction:.0f}%")
        return "\n".join(lines)


def _ticks(seconds: float, rate: float, up: bool = True) -> int:
    x = seconds * rate
    return int(math.ceil(x - 1e-9)) if up else int(math.floor(x + 1e-9))


def _active(params: AcqParams) -> list:
    return [i for i, on in enumerate(params.cameras_enabled) if on]


def _alternating(params: AcqParams) -> bool:
    return params.mode in ("sequential", "minimal_crosstalk") and len(_active(params)) == 2


def _roi_rows(params: AcqParams, sensor: SensorModel) -> int:
    return (params.roi or full_roi(sensor)).height


def min_cycle_ticks(params: AcqParams, sensor: SensorModel, exposure_ticks: int) -> tuple[int, list]:
    """Shortest cycle for a given exposure, and the reasons it cannot be shorter."""
    rate = params.sample_rate_hz
    read = _ticks(sensor.readout_s(_roi_rows(params, sensor)), rate)
    ovh = _ticks(sensor.frame_overhead_s, rate)
    trig = max(1, _ticks(params.trigger_pulse_s, rate))
    min_on = _ticks(params.led_min_on_s, rate)
    min_off = _ticks(params.led_min_off_s, rate)
    guard = _ticks(params.guard_s, rate)
    led_period = _ticks(1.0 / params.led_max_rate_hz, rate)
    camera = max(exposure_ticks, read) + ovh
    limits = [("camera exposure + readout", max(camera, 2 * trig))]
    leds_pulse = True
    if params.mode == "simultaneous" or not _alternating(params):
        if params.mode == "simultaneous" and params.simultaneous_led == "continuous":
            leds_pulse = False
        elif params.mode == "sequential" and not _alternating(params):
            limits.append(("LED off time", exposure_ticks + min_off))
        else:
            lit = exposure_ticks - read
            limits.append(("LED off time", lit + min_off))
    elif params.mode == "sequential":
        limits.append(("two exposures + LED switch", 2 * (exposure_ticks + min_off)))
    else:
        limits.append(("two exposures + guard", 2 * (exposure_ticks + max(guard, min_off))))
    if leds_pulse:
        limits.append(("LED max rate", led_period))
    best = max(v for _, v in limits)
    reasons = [name for name, v in limits if v == best]
    return best, reasons


def max_exposure_ticks(params: AcqParams, sensor: SensorModel, cycle_ticks: int) -> int:
    """Longest exposure that fits a given cycle (the exposure field when fps is enforced)."""
    lo, hi = 1, cycle_ticks
    best = 0
    while lo <= hi:
        mid = (lo + hi) // 2
        need, _ = min_cycle_ticks(params, sensor, mid)
        if need <= cycle_ticks:
            best, lo = mid, mid + 1
        else:
            hi = mid - 1
    return best


def solve(params: AcqParams, sensor: SensorModel) -> Schedule:
    """Fill in the value that is not enforced (its maximum) and build the schedule."""
    rate = params.sample_rate_hz
    if params.enforce == "fps":
        cycle = max(1, int(round(rate / params.fps)))
        exp = max_exposure_ticks(params, sensor, cycle)
        if exp <= 0:
            sched = build_schedule(params, sensor, 1, cycle)
            sched.errors.insert(0, f"No exposure fits {params.fps:.2f} Hz in this mode and ROI "
                                   f"(readout alone is {1e3 * sensor.readout_s(_roi_rows(params, sensor)):.2f} ms).")
            return sched
    else:
        exp = max(1, int(round(params.exposure_s * rate)))
        cycle, _ = min_cycle_ticks(params, sensor, exp)
    return build_schedule(params, sensor, exp, cycle)


def build_schedule(params: AcqParams, sensor: SensorModel, exposure_ticks: int, cycle_ticks: int) -> Schedule:
    rate = params.sample_rate_hz
    rows = _roi_rows(params, sensor)
    read = _ticks(sensor.readout_s(rows), rate)
    delay = int(round(sensor.trigger_delay_s * rate))
    trig = max(1, _ticks(params.trigger_pulse_s, rate))
    sched = Schedule(params.mode, rate, int(cycle_ticks), int(exposure_ticks), read, trig)
    if params.mode not in MODES:
        sched.errors.append(f"Unknown mode {params.mode!r}.")
        return sched
    active = _active(params)
    if not active:
        sched.errors.append("No camera is enabled.")
        return sched

    need, reasons = min_cycle_ticks(params, sensor, exposure_ticks)
    if cycle_ticks < need:
        sched.errors.append(
            f"{params.mode}: {rate / cycle_ticks:.2f} Hz is too fast for {exposure_ticks / rate * 1e3:.3f} ms exposure; "
            f"max {rate / need:.2f} Hz (limited by {', '.join(reasons)}).")

    half = cycle_ticks // 2
    alternating = _alternating(params)
    windows: dict[int, list] = {}
    for n, cam in enumerate(active):
        led = params.camera_leds[cam]
        start = half if (alternating and n == 1) else 0
        sched.cameras.append({"camera": cam, "trigger": start, "led": led})
        if params.mode == "simultaneous":
            if params.simultaneous_led == "continuous":
                win = (0, cycle_ticks)
                lit = exposure_ticks  # every row sees the LED for its whole exposure
            else:
                win = (start + delay + read, start + delay + exposure_ticks)
                lit = exposure_ticks - read
        elif params.mode == "sequential":
            min_off = _ticks(params.led_min_off_s, rate)
            if alternating:
                on = half - min_off  # on until just before the other camera starts
                lit = max(0, min(exposure_ticks, on - read))  # light that even the last row gets
            else:
                on = min(exposure_ticks + read, cycle_ticks - min_off)
                lit = max(0, min(exposure_ticks, on - read))
            win = (start + delay, start + delay + on)
        else:  # minimal_crosstalk
            win = (start + delay + read, start + delay + exposure_ticks)
            lit = exposure_ticks - read
        sched.lit_ticks[cam] = int(max(0, lit))
        if win[1] - win[0] <= 0:
            sched.errors.append(
                f"Camera {cam}: the LED would never light all rows (exposure {exposure_ticks / rate * 1e3:.3f} ms "
                f"is not longer than the readout {read / rate * 1e3:.3f} ms). Use a longer exposure or a smaller ROI height.")
            continue
        windows.setdefault(led, []).append(win)

    min_on = _ticks(params.led_min_on_s, rate)
    for led, wins in windows.items():
        merged = _normalize(wins, cycle_ticks)
        windows[led] = merged
        on_total = sum(b - a for a, b in merged)
        if on_total < cycle_ticks:
            for a, b in merged:
                if b - a < min_on:
                    sched.errors.append(f"LED {led}: pulse {1e3 * (b - a) / rate:.3f} ms is shorter than the LED allows.")
            pulses = len(merged) * rate / cycle_ticks
            if pulses > params.led_max_rate_hz + 1e-6:
                sched.errors.append(f"LED {led}: {pulses:.0f} pulses/s is above the LED limit "
                                    f"of {params.led_max_rate_hz:.0f} Hz.")
    sched.led_windows = windows

    if alternating and len(set(params.camera_leds[c] for c in active)) < 2:
        sched.warnings.append("Both cameras use the same LED; alternating gives no crosstalk benefit.")
    if params.mode == "sequential" and alternating and read > 0:
        gap = half - exposure_ticks
        sched.crosstalk_fraction = max(0.0, min(1.0, 1 - gap / read))
        if sched.crosstalk_fraction > 0:
            sched.warnings.append(
                f"Sequential mode: about {100 * sched.crosstalk_fraction:.0f}% of the rows (read out last) "
                f"also see the other LED, and light per row is not uniform. Use minimal crosstalk for quantitative work.")
    if params.mode == "simultaneous" and len(active) == 2:
        sched.warnings.append("Simultaneous mode: both LEDs light both cameras; spectral crosstalk depends only on the filters.")
    for cam, lit in sched.lit_ticks.items():
        if 0 < lit < 0.3 * exposure_ticks and params.mode != "sequential":
            sched.warnings.append(
                f"Camera {cam}: only {lit / rate * 1e3:.2f} of {exposure_ticks / rate * 1e3:.2f} ms is lit "
                f"(readout {read / rate * 1e3:.2f} ms). A smaller ROI height shortens the readout.")
    return sched


def _normalize(wins: list, cycle: int) -> list:
    """Wrap windows into [0, cycle), split at the cycle end, merge overlaps."""
    parts = []
    for a, b in wins:
        if b - a >= cycle:
            return [(0, cycle)]
        a0 = a % cycle
        b0 = a0 + (b - a)
        if b0 <= cycle:
            parts.append((a0, b0))
        else:
            parts.append((a0, cycle))
            parts.append((0, b0 - cycle))
    parts.sort()
    merged = []
    for a, b in parts:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return [(int(a), int(b)) for a, b in merged]


def diagram(sched: Schedule, n_cycles: int = 2) -> dict:
    """Step traces for drawing the timing (time in ms). Exposure traces show the
    window from the first row starting to the last row finishing."""
    rate = sched.sample_rate_hz / 1000.0
    out = {"cycle_ms": sched.cycle_ticks / rate, "cameras": [], "leds": {}}
    for cam in sched.cameras:
        spans = []
        for k in range(n_cycles + 1):
            t0 = k * sched.cycle_ticks + cam["trigger"]
            spans.append((t0 / rate, (t0 + sched.readout_ticks) / rate,
                          (t0 + sched.exposure_ticks) / rate,
                          (t0 + sched.exposure_ticks + sched.readout_ticks) / rate))
        out["cameras"].append({"camera": cam["camera"], "led": cam["led"], "spans": spans})
    for led, wins in sched.led_windows.items():
        spans = []
        for k in range(n_cycles + 1):
            for a, b in wins:
                spans.append(((k * sched.cycle_ticks + a) / rate, (k * sched.cycle_ticks + b) / rate))
        out["leds"][led] = spans
    return out
