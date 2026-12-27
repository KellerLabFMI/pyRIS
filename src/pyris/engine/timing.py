"""Frame timing for cameras and TTL LEDs.

A recording has one or more channels; a channel is one camera and one LED and becomes one
.wid file. Channel set-ups (acquisition.channel_mode):
  separate   one channel per camera (two or more cameras, each with its own LED and filter)
  single     one camera, one LED
  multiplexed  one camera, LEDs alternating frame by frame (the channels share the
             camera's emission filter, which must pass all emissions)

Everything is computed in ticks of the board sample clock (default 100 kHz = 10 us),
because the board produces every camera trigger, LED TTL, laser TTL and galvo sample
from that one clock. A schedule describes one cycle; the cycle repeats for every frame.

Rolling shutter (pco.edge 4.2): row k starts exposing k * line_time after the trigger
(both sensor halves are read in parallel, from the outer rows towards the middle, so k counts
rows of the ROI from its top and bottom edge inwards; pco.edge manual 6.1).
  readout time  t_read = rows_per_half * line_time  (the larger half if the ROI is not
                symmetric about the sensor middle)
  every row is exposing at the same time only in [t_read, exposure]  ("global window")
  a camera accepts a new trigger after max(exposure, t_read) + overhead

Imaging modes (one frame per channel per cycle; fps is the rate of each channel):

  simultaneous       all cameras are triggered together; all LEDs on together
                     (continuously, or only in the global window).
  minimal_crosstalk  cameras alternate, and a guard time separates one LED switching off
                     from the next camera starting. No row of either camera ever sees the
                     wrong LED, and every row gets the same light.
  sequential         cameras alternate and the LEDs take over from each other without a dark
                     gap: an LED switches on, its camera starts one guard time later, and the
                     LED switches off when that camera's last row has finished; at that moment
                     the next LED switches on, and so on. The camera exposure is the exposure
                     setting. While the LEDs change, no row of any camera is exposing.
                     Cycle = n * (guard + exposure + t_read + one line). The guard is at least
                     led_limits.settle_us, so that the LED is steady when the first row starts.

The exposure setting (acquisition.exposure_ms) is the time every row integrates LED light. The
camera's own exposure time follows from it:
  minimal_crosstalk  The LED is on for exactly the exposure setting, while all rows expose
          ("global" illumination): sample lit 9 ms, every row integrates those 9 ms. The camera
          exposure is set longer so that such a window exists: exposure + t_read + one line.
          Cycle = n * (exposure + t_read + one line + guard).
  sequential  The camera exposure is the exposure setting, and the LED is on for all rows from
          first to last ("full" illumination), so the sample is lit longer than a row integrates.
Simultaneous with "LEDs only while all rows expose" derives the camera exposure as minimal_crosstalk does.

LED edges and image artifacts. A row integrates whatever light falls in its own exposure. With
global illumination the whole LED pulse, rising and falling edge included, lies inside every
row's exposure, so every row integrates the identical pulse whatever its shape: like a flash on
a global shutter (pco manual 6.1 recommends exactly this). In sequential (and
simultaneous continuous) rows start at different times while the LED is on, so each row integrates a
different stretch of it: the LED is switched on at least led_limits.settle_us before the first row
starts and off after the last row ends, so no row contains an edge. The light must then be
steady while it is on (an LED whose output droops over milliseconds would give a smooth
top-to-middle gradient; global illumination is immune to that).

The camera starts a frame on its line clock, so the exposure starts up to one line time
after the trigger (pco manual: 50-150 ns delay plus at most one line of jitter). The LED
edges allow for that: "one line" above.

Two other shutters (sensor.shutter), where a camera has them:
  global   all rows start and end together, and are read out afterwards. The light can be on for the whole exposure
           (less the delay of the start), and the light of the next channel cannot reach this frame during its readout.
           Such cameras expose for at least one readout (sensor.min_exposure_rows).
  reset    all rows start together, but end one after the other while they are read out. Only light that is on while
           all rows expose is the same for every row, and the next channel has to wait for the end of the readout.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field

from . import focus
from .config import camera_timed, exposure_inputs, leds_apart, line_time_us
from .config import sensor as sensor_settings

MAX_LEDS = 2  # that a Listener can switch in turn (ledswitch.py)
MODES = ("simultaneous", "minimal_crosstalk", "sequential")
SHUTTERS = ("rolling", "global", "reset")


def channels_from_config(cfg: dict) -> list[dict]:
    """The recording channels for the configured channel mode: [{camera, led, suffix}]."""
    a = cfg["acquisition"]
    cams = cfg["cameras"]
    leds = cfg["leds"]
    mode = a.get("channel_mode", "separate")

    def led_suffix(j):
        return leds[j].get("suffix") or f"led{j}"

    if mode == "single":
        sc = a.get("single", {})
        c, j = int(sc.get("camera", 0)), int(sc.get("led", cams[int(sc.get("camera", 0))]["led"]))
        # with one camera for several LEDs the light tells the channels apart, also one that the user switches by hand; with several cameras the
        # filter in front of each
        one = sum(bool(x.get("installed", True)) for x in cams) == 1 and j != int(cams[c]["led"])
        by_light = one or leds[j].get("do_line") == ""
        return [{"camera": c, "led": j, "suffix": led_suffix(j) if by_light else cams[c]["suffix"]}]
    if mode == "multiplexed":
        mc = a.get("multiplexed", {})
        c = int(mc.get("camera", 0))
        return [{"camera": c, "led": int(j), "suffix": led_suffix(int(j))} for j in mc.get("leds", [0, 1])]
    enabled = a.get("cameras_enabled", [True] * len(cams))
    return [{"camera": i, "led": int(c["led"]), "suffix": c["suffix"]} for i, c in enumerate(cams)
            if c.get("installed", True) and (i >= len(enabled) or enabled[i])]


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
    readout_overlap: bool = True  # False: the next exposure starts only when the last row has been read out
    shutter: str = "rolling"
    start_delay_rows: float = 1  # the first row exposes so many rows after the trigger, at most
    min_exposure_rows: float | None = None  # the exposure is at least the readout and so many rows
    max_exposure_s: float | None = None
    raw_columns: int | None = None  # more than so many the camera gives only compressed, with loss

    @classmethod
    def from_config(cls, cfg: dict, line_time_s: float | None = None) -> "SensorModel":
        s = sensor_settings(cfg)
        if s.get("shutter", "rolling") not in SHUTTERS:
            raise ValueError(f"sensor.shutter is one of {', '.join(SHUTTERS)}, not {s['shutter']}.")
        line = float(line_time_s if line_time_s else line_time_us(cfg) * 1e-6)
        return cls(
            width=int(s["width"]), height=int(s["height"]), line_time_s=line,
            dual_half_readout=bool(s["dual_half_readout"]),
            roi_x_step=int(s["roi_x_step"]), roi_y_step=int(s["roi_y_step"]),
            roi_symmetric_vertical=bool(s["roi_symmetric_vertical"]),
            frame_overhead_s=float(s["frame_overhead_us"]) * 1e-6 + float(s.get("frame_overhead_rows") or 0) * line,
            trigger_delay_s=float(s["trigger_delay_us"]) * 1e-6,
            readout_overlap=bool(s.get("readout_overlap", True)), shutter=s.get("shutter", "rolling"),
            start_delay_rows=float(s.get("start_delay_rows") or 1), min_exposure_rows=s.get("min_exposure_rows"),
            max_exposure_s=float(s["max_exposure_ms"]) * 1e-3 if s.get("max_exposure_ms") else None, raw_columns=s.get("raw_columns"),
        )

    def readout_s(self, roi_rows: int, y0: int | None = None) -> float:
        """Readout time for a ROI height given in sensor rows (binning does not shorten it).
        y0: first row of the ROI; if the ROI is not symmetric about the sensor middle, the half
        with more rows sets the readout time."""
        if not self.dual_half_readout:
            return roi_rows * self.line_time_s
        rows = math.ceil(roi_rows / 2)
        if y0 is not None:
            mid = self.height / 2
            rows = max(rows, math.ceil(min(roi_rows, max(mid - y0, y0 + roi_rows - mid))))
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


def move_roi(roi: Roi, x0: float, y0: float, sensor: SensorModel, binning: int) -> Roi:
    """The same region at the nearest place that the camera accepts; its size stays."""
    def place(v, step, size, whole):
        return int(min(max(0, round(v / step) * step), (whole - size) // step * step))
    b = int(binning)
    y = roi.y0 if sensor.roi_symmetric_vertical else place(y0, sensor.roi_y_step * b, roi.height, sensor.height)
    return Roi(place(x0, sensor.roi_x_step * b, roi.width, sensor.width), y, roi.width, roi.height)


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
    channels: tuple = ()  # ((camera, led), ...); empty = one channel per enabled camera
    sample_rate_hz: float = 100000.0
    trigger_pulse_s: float = 100e-6
    led_max_rate_hz: float = 1000.0
    led_min_on_s: float = 100e-6
    led_min_off_s: float = 100e-6
    led_settle_s: float = 100e-6  # LED switched on this long before the first row (sequential)
    camera_timed: bool = False  # the camera runs at its own rate and the board follows it
    exposure_wired: tuple = ()  # cameras whose exposure output comes to the board
    leds_apart: bool = False  # a Listener's board switches the LEDs, and has the exposure output
    focus_settle_s: float = 0.0  # volumes: after the last row of a cycle the focus moves, and the next frame waits so long (focus.py)
    board_clock: bool = True  # False: the board sets its digital lines by software only (engine.plan)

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
            channels=tuple((ch["camera"], ch["led"]) for ch in channels_from_config(cfg)),
            sample_rate_hz=float(cfg["board"]["sample_rate_hz"]),
            trigger_pulse_s=float(cfg["board"]["trigger_pulse_us"]) * 1e-6,
            led_max_rate_hz=float(cfg["led_limits"]["max_rate_hz"]),
            led_min_on_s=float(cfg["led_limits"]["min_on_us"]) * 1e-6,
            led_min_off_s=float(cfg["led_limits"]["min_off_us"]) * 1e-6,
            led_settle_s=float(cfg["led_limits"].get("settle_us", 100)) * 1e-6,
            camera_timed=camera_timed(cfg), leds_apart=leds_apart(cfg), focus_settle_s=focus.settle_s(cfg),
            exposure_wired=tuple(i for i, term in enumerate(exposure_inputs(cfg)) if term),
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
    cameras: list = field(default_factory=list)  # one per channel: [{'channel': k, 'camera': i, 'trigger': tick, 'led': j}]
    led_windows: dict = field(default_factory=dict)  # led index -> [(on, off)] within [0, cycle]
    lit_ticks: dict = field(default_factory=dict)  # channel index -> ticks of its LED while all rows expose
    first_ticks: int | None = None  # from the start of the first row to that of the last one. None: the readout, as in older files
    last_ticks: int | None = None  # from the end of the first row's exposure to that of the last one
    crosstalk_fraction: float = 0.0
    illumination: str = ""  # "global" (minimal_crosstalk) or "full" (sequential)
    led_lead_ticks: int = 0  # sequential: the LED is on this long before the trigger
    focus_ticks: int = 0  # volumes: when the last row of the last camera has ended, and the focus moves
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    def __post_init__(self):
        self.first_ticks = self.readout_ticks if self.first_ticks is None else self.first_ticks
        self.last_ticks = self.readout_ticks if self.last_ticks is None else self.last_ticks

    @property
    def exposing_ticks(self) -> int:
        """From the start of a frame's exposure until its last row has ended."""
        return self.exposure_ticks + self.last_ticks

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def fps(self) -> float:
        return self.sample_rate_hz / self.cycle_ticks

    @property
    def dark_ticks(self) -> int:
        """Ticks of a cycle in which every LED is off."""
        wins = _normalize([w for ws in self.led_windows.values() for w in ws], self.cycle_ticks)
        return self.cycle_ticks - sum(b - a for a, b in wins)

    @property
    def exposure_s(self) -> float:
        return self.exposure_ticks / self.sample_rate_hz

    @property
    def light_s(self) -> float:
        """LED light every row integrates per frame (the exposure setting)."""
        return (min(self.lit_ticks.values()) if self.lit_ticks else self.exposure_ticks) / self.sample_rate_hz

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
            f"exposure (LED light per row) {self.light_s * 1e3:.3f} ms, camera exposure "
            f"{self.exposure_ticks / r:.3f} ms, readout {self.readout_ticks / r:.3f} ms",
        ]
        for ch, lit in self.lit_ticks.items():
            c = next((x for x in self.cameras if x.get("channel", x["camera"]) == ch), None)
            where = f" (camera {c['camera']}, LED {c['led']})" if c else ""
            lines.append(f"channel {ch}{where}: LED light on all rows {lit / r:.3f} ms per frame")
        if self.mode == "sequential":
            lines.append(f"LED on {self.led_lead_ticks / r:.3f} ms before its camera starts, off after the last row; "
                         "then the next LED switches on")
        elif self.illumination:
            lines.append("LED on only while all rows expose: sample lit for the exposure")
        if self.crosstalk_fraction > 0:
            lines.append(f"rows that may see the other LED: {100 * self.crosstalk_fraction:.0f}%")
        return "\n".join(lines)


def _ticks(seconds: float, rate: float, up: bool = True) -> int:
    x = seconds * rate
    return int(math.ceil(x - 1e-9)) if up else int(math.floor(x + 1e-9))


def _channels(params: AcqParams) -> list:
    """[(camera, led)] in trigger order."""
    if params.channels:
        return [(int(c), int(j)) for c, j in params.channels]
    return [(i, int(params.camera_leds[i])) for i, on in enumerate(params.cameras_enabled) if on]


def _multiplexed(params: AcqParams) -> bool:
    ch = _channels(params)
    return len({c for c, _ in ch}) < len(ch)


def _alternating(params: AcqParams) -> bool:
    return params.mode in ("minimal_crosstalk", "sequential") and len(_channels(params)) >= 2


def _line_ticks(params: AcqParams, sensor: SensorModel) -> int:
    """Allowance for the exposure starting up to one line time after the trigger (or as many as the camera needs)."""
    return max(1, _ticks(sensor.start_delay_rows * sensor.line_time_s, params.sample_rate_hz))


def _first_ticks(params: AcqParams, sensor: SensorModel) -> int:
    """From the start of the first row to that of the last one."""
    return _readout_ticks(params, sensor) if sensor.shutter == "rolling" else 0


def _last_ticks(params: AcqParams, sensor: SensorModel) -> int:
    """From the end of the first row's exposure to that of the last one."""
    return 0 if sensor.shutter == "global" else _readout_ticks(params, sensor)


def _lead_ticks(params: AcqParams) -> int:
    """Sequential: how long an LED is on before the first row starts."""
    return _ticks(max(params.guard_s, params.led_settle_s), params.sample_rate_hz)


def _global_window(params: AcqParams, sensor: SensorModel) -> bool:
    """The LED is on only while all rows expose: the camera exposure is then longer than the light."""
    return params.mode == "minimal_crosstalk" or (params.mode == "simultaneous"
                                                  and params.simultaneous_led != "continuous")


REST_S = 100e-6  # camera-timed: from the end of a frame's LED pattern to the next exposure, at least


def rest_ticks(rate: float, period_ticks: int) -> int:
    """Camera-timed: ticks at the end of a frame period in which the lines only hold their state. The camera's clock
    is not the board's, and the counter that plays the pattern must be ready again at the next exposure."""
    return max(_ticks(REST_S, rate), period_ticks // 100)


def _leds_switched(params: AcqParams) -> bool:
    """The LEDs go on and off with the frames. False: one LED is on during the whole run."""
    return params.mode != "simultaneous" or params.simultaneous_led != "continuous"


def _camera_timed_errors(params: AcqParams) -> list:
    """Why the board cannot follow a camera that runs at its own rate."""
    active = _channels(params)
    cams = sorted({c for c, _ in active})
    out = []
    if len(cams) > 1:
        out.append("The cameras run at their own rate, and the LEDs can follow only one of them: record with one camera.")
    if params.mode == "sequential":
        out.append("Sequential needs the LED on before the exposure starts, which cannot be known when the camera runs at "
                   "its own rate: use minimal crosstalk.")
    if params.leds_apart:
        return out + ([f"The Listener can switch {MAX_LEDS} LEDs in turn, not {len(active)}."] if len(active) > MAX_LEDS else [])
    if _leds_switched(params) and not params.board_clock:
        out.append("This board has no clock for its digital lines, so it cannot switch an LED with the frames. One LED that stays on is possible: "
                   "Channels, Single channel; Mode, Simultaneous, LEDs on continuously.")
    elif _leds_switched(params) and any(c not in params.exposure_wired for c in cams):
        out.append("The camera runs at its own rate, so its exposure output must switch the LED: wire it to a PFI input of "
                   "the board and enter it (Settings, Board). Without it only one LED that stays on is possible: "
                   "simultaneous, LED continuous.")
    return out


def camera_exposure_ticks(params: AcqParams, sensor: SensorModel, light_ticks: int) -> int:
    """Camera exposure time that gives every row light_ticks of LED light."""
    if _global_window(params, sensor):
        return int(light_ticks) + _first_ticks(params, sensor) + _line_ticks(params, sensor)
    return int(light_ticks)


def _readout_ticks(params: AcqParams, sensor: SensorModel) -> int:
    roi = params.roi or full_roi(sensor)
    return _ticks(sensor.readout_s(roi.height, roi.y0), params.sample_rate_hz)


def _ended_ticks(params: AcqParams, sensor: SensorModel, exposure_ticks: int) -> int:
    """From a trigger until the last row has ended its exposure, at the latest."""
    return _ticks(max(0.0, sensor.trigger_delay_s), params.sample_rate_hz) + exposure_ticks + _readout_ticks(params, sensor) + _line_ticks(params, sensor)


def min_cycle_ticks(params: AcqParams, sensor: SensorModel, exposure_ticks: int) -> tuple[int, list]:
    """Shortest cycle for a given exposure, and the reasons it cannot be shorter."""
    rate = params.sample_rate_hz
    read = _readout_ticks(params, sensor)
    ovh = _ticks(sensor.frame_overhead_s, rate)
    trig = max(1, _ticks(params.trigger_pulse_s, rate))
    min_off = _ticks(params.led_min_off_s, rate)
    guard = _ticks(params.guard_s, rate)
    led_period = _ticks(1.0 / params.led_max_rate_hz, rate)
    camera = (max(exposure_ticks, read) if sensor.readout_overlap else exposure_ticks + read) + ovh
    n_ch = max(1, len(_channels(params)))
    line, first, last = _line_ticks(params, sensor), _first_ticks(params, sensor), _last_ticks(params, sensor)
    sequential = params.mode == "sequential"
    # sequential: LED on before the first row starts .. last row finished; then the next LED at once
    span = _lead_ticks(params) + exposure_ticks + last + line
    if _multiplexed(params):
        # one camera takes n_ch frames per cycle, spaced cycle / n_ch apart
        limits = [("one camera, several frames per cycle", n_ch * max(camera, 2 * trig))]
    else:
        limits = [("camera exposure + readout", max(camera, 2 * trig))]
    leds_pulse = True
    if params.mode == "simultaneous" or not _alternating(params):
        if params.mode == "simultaneous" and params.simultaneous_led == "continuous":
            leds_pulse = False
        elif sequential:
            limits.append(("LED off time", span + min_off))
        else:
            lit = exposure_ticks - first - line
            limits.append(("LED off time", lit + min_off))
    elif sequential:
        limits.append((f"{n_ch} x (exposure + readout + guard)", n_ch * span))
    else:
        # the next LED comes on when its own last row has started, and by then the last row of this frame has ended
        limits.append((f"{n_ch} exposures + guard", n_ch * (exposure_ticks + max(0, last - first) + max(guard, min_off))))
    if leds_pulse:
        limits.append(("LED max rate", led_period))
        if params.camera_timed:
            limits.append(("time for the board to get ready for the next exposure",
                           n_ch * (exposure_ticks + rest_ticks(rate, 0))))
    if params.focus_settle_s:  # the frames of one cycle are spaced equally, so each of them waits
        frames = n_ch if _multiplexed(params) or _alternating(params) else 1
        limits.append(("time for the focus to settle", frames * (_ended_ticks(params, sensor, exposure_ticks) + _ticks(params.focus_settle_s, rate))))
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
    """Fill in the value that is not enforced (its maximum) and build the schedule.
    params.exposure_s is the LED light every row integrates; the camera exposure follows from it."""
    rate = params.sample_rate_hz
    extra = camera_exposure_ticks(params, sensor, 0)  # camera exposure beyond the light
    if params.enforce == "fps":
        cycle = max(1, int(round(rate / params.fps)))
        exp = max_exposure_ticks(params, sensor, cycle)
        if exp - extra <= 0:
            sched = build_schedule(params, sensor, max(1, extra + 1), cycle)
            sched.errors.insert(0, f"No exposure fits {params.fps:.2f} Hz in this mode and ROI "
                                   f"(readout alone is {1e3 * _readout_ticks(params, sensor) / rate:.2f} ms).")
            return sched
    else:
        exp = camera_exposure_ticks(params, sensor, max(1, int(round(params.exposure_s * rate))))
        cycle, _ = min_cycle_ticks(params, sensor, exp)
    if params.camera_timed:  # the camera has one frame period, so every frame of a cycle gets the same number of ticks
        n = max(1, len(_channels(params)))
        cycle = -(-cycle // n) * n
    return build_schedule(params, sensor, exp, cycle)


def build_schedule(params: AcqParams, sensor: SensorModel, exposure_ticks: int, cycle_ticks: int) -> Schedule:
    rate = params.sample_rate_hz
    read = _readout_ticks(params, sensor)
    delay = int(round(sensor.trigger_delay_s * rate))
    trig = max(1, _ticks(params.trigger_pulse_s, rate))
    line, first, last = _line_ticks(params, sensor), _first_ticks(params, sensor), _last_ticks(params, sensor)
    sched = Schedule(params.mode, rate, int(cycle_ticks), int(exposure_ticks), read, trig, first_ticks=first, last_ticks=last)
    if params.mode not in MODES:
        sched.errors.append(f"Unknown mode {params.mode!r}.")
        return sched
    active = _channels(params)
    if not active:
        sched.errors.append("No channel is selected.")
        return sched
    multiplexed = _multiplexed(params)
    if multiplexed and params.mode == "simultaneous":
        sched.errors.append("One camera cannot record two LED channels at once: use minimal crosstalk "
                            "or sequential for multiplexed recording.")
        return sched

    if params.camera_timed:
        sched.errors += _camera_timed_errors(params)
        if sched.errors:
            return sched
    if sensor.shutter == "reset" and params.mode == "sequential":
        sched.errors.append("Sequential needs every row to be exposed for the same time, which a global reset does not give: use minimal crosstalk.")
    _check_exposure(sched, sensor, read)
    columns = (params.roi or full_roi(sensor)).width // max(1, params.binning)
    if sensor.raw_columns and columns > sensor.raw_columns:
        sched.errors.append(f"In this mode the camera sends more than {sensor.raw_columns} columns only compressed, with loss, not {columns} as raw data. "
                            "Use a narrower region, or another mode of the camera (Settings, Cameras).")
    need, reasons = min_cycle_ticks(params, sensor, exposure_ticks)
    if cycle_ticks < need:
        sched.errors.append(
            f"{params.mode}: {rate / cycle_ticks:.2f} Hz is too fast for {exposure_ticks / rate * 1e3:.3f} ms exposure; "
            f"max {rate / need:.2f} Hz (limited by {', '.join(reasons)}).")

    n_ch = len(active)
    sequential = params.mode == "sequential"
    lead = _lead_ticks(params) if sequential else 0
    if params.mode != "simultaneous":
        sched.illumination = "full" if sequential else "global"
        sched.led_lead_ticks = int(lead)
    alternating = _alternating(params)
    windows: dict[int, list] = {}
    for n, (cam, led) in enumerate(active):
        start = (n * cycle_ticks) // n_ch if alternating else 0
        sched.cameras.append({"channel": n, "camera": cam, "trigger": start, "led": led})
        if params.mode == "simultaneous":
            if params.simultaneous_led == "continuous":
                win = (0, cycle_ticks)
                lit = exposure_ticks  # every row sees the LED for its whole exposure
            else:
                win = (start + delay + first + line, start + delay + exposure_ticks)
                lit = exposure_ticks - first - line
        elif sequential:  # before the first row starts to after the last row ends
            win = (start + delay - lead, start + delay + exposure_ticks + last + line)
            lit = exposure_ticks
        else:  # minimal_crosstalk, global window
            win = (start + delay + first + line, start + delay + exposure_ticks)
            lit = exposure_ticks - first - line
        sched.lit_ticks[n] = int(max(0, lit))
        if win[1] - win[0] <= 0:
            sched.errors.append(
                f"Channel {n} (camera {cam}): the LED would never light all rows (exposure {exposure_ticks / rate * 1e3:.3f} ms "
                f"is not longer than the readout {read / rate * 1e3:.3f} ms). Use a longer exposure or a smaller ROI height." if first else
                f"Channel {n} (camera {cam}): the exposure of {exposure_ticks / rate * 1e3:.3f} ms is too short for the LED. Use a longer one.")
            continue
        windows.setdefault(led, []).append(win)

    if params.focus_settle_s:
        sched.focus_ticks = max(c["trigger"] for c in sched.cameras) + _ended_ticks(params, sensor, exposure_ticks)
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

    # Check the LED windows against the row timing itself: row r of a frame exposes
    # [trigger + delay + r, + exposure] for r from 0 (first row) to readout + one line (last row, latest start).
    # Global shutter: r only to one line. Global reset: the same, and the end comes up to a readout later
    if params.mode != "simultaneous" and sched.ok:
        for c in sched.cameras:
            own, other = row_light(sched, c["channel"], delay, first + line, max(0, last - first))
            edges = led_edges_inside_rows(sched, c["channel"], delay, first + line) if sequential else 0
            if own.max() - own.min() > 0 or own.min() != sched.lit_ticks[c["channel"]] or other.max() > 0 or edges:
                sched.errors.append(
                    f"Timing check failed for channel {c['channel']}: rows get {own.min() / rate * 1e3:.3f} to "
                    f"{own.max() / rate * 1e3:.3f} ms of their LED and up to {other.max() / rate * 1e3:.3f} ms "
                    f"of another LED ({edges} LED edges inside a row's exposure). Nothing is played; please report this.")

    if alternating and len({j for _, j in active}) < 2:
        sched.warnings.append("All channels use the same LED; alternating gives no crosstalk benefit.")
    if multiplexed:
        if len({j for _, j in active}) < n_ch:
            sched.errors.append("Multiplexed recording needs a different LED for every channel.")
        sched.warnings.append(
            "Multiplexed on one camera: every channel goes through the same emission filter, so it must pass "
            "each fluorophore's emission (a multi-band filter), and each channel also collects whatever its LED "
            "excites in the other fluorophore. Check the set-up in the Optics tab.")
    if sensor.shutter == "reset" and params.mode == "simultaneous" and params.simultaneous_led == "continuous":
        sched.warnings.append(f"Global reset with a light that stays on: the last row gets {read / rate * 1e3:.2f} ms more light than the first one. "
                              "With LEDs only while all rows expose, every row gets the same.")
    if params.mode == "simultaneous" and len(active) >= 2:
        sched.warnings.append("Simultaneous mode: every LED lights all cameras; spectral crosstalk depends only on the filters.")
    return sched


def _check_exposure(sched: Schedule, sensor: SensorModel, read: int) -> None:
    """The exposures that the camera can do in this mode."""
    ms = 1e3 / sched.sample_rate_hz
    if sensor.min_exposure_rows is not None:
        least = read + _ticks(float(sensor.min_exposure_rows) * sensor.line_time_s, sched.sample_rate_hz)
        if sched.exposure_ticks < least:
            sched.errors.append(f"With this shutter the camera exposes for at least {least * ms:.2f} ms with this region, not {sched.exposure_ticks * ms:.2f} ms. "
                                "Use a longer exposure or a smaller ROI height.")
    if sensor.max_exposure_s and sched.exposure_ticks > sensor.max_exposure_s * sched.sample_rate_hz:
        sched.errors.append(f"In this mode the camera exposes for at most {sensor.max_exposure_s * 1e3:g} ms, not {sched.exposure_ticks * ms:.2f} ms.")


def row_light(sched: Schedule, channel: int, delay_ticks: int, last_row_ticks: int, longer_ticks: int = 0):
    """Ticks of light each row of one channel's frame gets: (own LED, all other LEDs), one value per
    row start time 0..last_row_ticks after the exposure start of the first row. Uses the LED windows
    exactly as the board plays them (periodic with the cycle).
    longer_ticks: the rows expose up to so much longer (global reset); then one value per start and length."""
    import numpy as np
    cam = next(c for c in sched.cameras if c["channel"] == channel)
    r, longer = (a.ravel() for a in np.meshgrid(np.arange(0, int(last_row_ticks) + 1, dtype=np.int64),
                                                np.arange(0, int(longer_ticks) + 1, dtype=np.int64)))
    t0 = cam["trigger"] + int(delay_ticks) + r
    t1 = t0 + sched.exposure_ticks + longer
    span = sched.exposure_ticks + int(last_row_ticks) + int(longer_ticks) + abs(int(delay_ticks))
    reps = range(-1, span // sched.cycle_ticks + 3)
    own = np.zeros(len(r), dtype=np.int64)
    other = np.zeros(len(r), dtype=np.int64)
    for led, wins in sched.led_windows.items():
        tot = np.zeros(len(r), dtype=np.int64)
        for n in reps:
            for a, b in wins:
                a2, b2 = a + n * sched.cycle_ticks, b + n * sched.cycle_ticks
                tot += np.clip(np.minimum(t1, b2) - np.maximum(t0, a2), 0, None)
        if led == cam["led"]:
            own += tot
        else:
            other += tot
    return own, other


def led_edges_inside_rows(sched: Schedule, channel: int, delay_ticks: int, last_row_ticks: int) -> int:
    """Sequential: number of LED edges (own LED) that fall inside the time any row of this
    channel's frame is exposing. Must be 0, or the rows would integrate different parts of an edge."""
    cam = next(c for c in sched.cameras if c["channel"] == channel)
    t0 = cam["trigger"] + int(delay_ticks)
    t1 = t0 + int(last_row_ticks) + sched.exposure_ticks
    wins = sched.led_windows.get(cam["led"], [])
    if sum(b - a for a, b in wins) >= sched.cycle_ticks:
        return 0
    n = 0
    for k in range(-2, (t1 - t0) // sched.cycle_ticks + 3):
        for a, b in wins:
            for e in (a, b):
                # edges of pieces that only meet at the cycle boundary are not real edges
                if (e == 0 and any(w[1] == sched.cycle_ticks for w in wins)) or \
                        (e == sched.cycle_ticks and any(w[0] == 0 for w in wins)):
                    continue
                if t0 < e + k * sched.cycle_ticks < t1:
                    n += 1
    return n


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
    lead = sched.led_lead_ticks  # the first LED is on this long before the first trigger
    out = {"cycle_ms": sched.cycle_ticks / rate, "lead_ms": lead / rate, "cameras": [], "leds": {}}
    for cam in sched.cameras:
        spans = []
        for k in range(n_cycles + 1):
            t0 = k * sched.cycle_ticks + cam["trigger"]
            spans.append((t0 / rate, (t0 + sched.first_ticks) / rate,
                          (t0 + sched.exposure_ticks) / rate,
                          (t0 + sched.exposing_ticks) / rate))
        out["cameras"].append({"channel": cam.get("channel", cam["camera"]), "camera": cam["camera"],
                               "led": cam["led"], "spans": spans})
    for led, wins in sched.led_windows.items():
        spans = [(-lead / rate, 0.0)] if lead and any(b == sched.cycle_ticks for _, b in wins) else []
        for k in range(n_cycles + 1):
            for a, b in wins:
                spans.append(((k * sched.cycle_ticks + a) / rate, (k * sched.cycle_ticks + b) / rate))
        out["leds"][led] = spans
    return out
