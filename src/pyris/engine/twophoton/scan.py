"""Mirrors, imaging region, layers and timing of the scan. Pixels and lines are those of the full field.

One frame is `height` lines, in both directions. In the first flyback_lines of them the y galvo returns, so they show no useful image; they
are recorded all the same, as in the lab's present files. scan.mirrors says what draws the lines:

  resonant_galvo  a resonant mirror. It gives the rate of the lines, so a lower region is faster, a narrower one only makes smaller files
  galvo_galvo     a second galvo. A line takes scan.pixel_us for each pixel and scan.turn_us to turn round: a narrower region is faster, too. The image can
                  reach into the turns (scan.turn_recorded_percent): the outer pixels then come from the time in which the mirror slows down (pixel_at)
  mems            one small mirror for both axes, in the head of a miniscope: mems.py. As with a resonant mirror, only a lower region is faster

scan.mirror_types are those that a setup can have.

With averaging (averages()) the scanner makes more than what is shown and saved: each line of the image is scanned line_average times in turn,
in both directions, and frame_average frames of a layer become one. "Swept" lines and the "scan" rate count what the scanner does, all else what is saved.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace

import numpy as np

from . import lens, mems
from .settings import check_channels

MAX_ZOOM = 20.0
RESONANT, GALVOS, MEMS = "resonant_galvo", "galvo_galvo", "mems"
MIRRORS = {RESONANT: "Resonant x, galvo y", GALVOS: "Two galvos", MEMS: "MEMS mirror"}
MOST_TURN_PERCENT = 80  # of the turn that can be recorded: at its end the mirror is a fifth as fast, and a pixel there gets five times the light
MOST_LINES, MOST_FRAMES = 32, 200  # that are averaged
STEADY, STEPS = "steady", "steps"  # acquisition.piezo_movement: how the piezo goes through the layers
BOARD, LASER = "board", "laser"  # digitizer.clock: what says when the inputs are read
CLOCK_LEAST_US = 0.02  # LASER: shortest delay that a counter of the board can make
CLOCK_REST_US = 0.1  # and the time that it needs after the delay, before the next pulse of the laser: it would miss that one


@dataclass(frozen=True)
class ScanPlan:
    full: tuple  # pixels, lines
    roi: tuple  # x0, y0, width, height
    line_rate_hz: float
    flyback_lines: int
    layers: int = 1
    piezo_v: tuple = (0.0,)  # of each layer; if the piezo moves steadily, where it is in the middle of the layer's frame
    layer_um: float = 0.0  # distance of the layers, 0: not known
    channels: int = 2
    zoom: float = 1.0  # the same pixels and lines on a field that is smaller by this factor, around the same middle
    mirrors: str = RESONANT
    pixel_us: float = 0.0  # two galvos: time for a pixel. MEMS: that of a pixel in the middle of a line, the shortest one
    turn_px: int = 0  # two galvos: the turn at the end of each line takes as long as so many pixels. Without edge_px on both sides of it
    edge_px: int = 0  # two galvos: for so long before and after each turn the image is recorded while the mirror slows down and gets faster again
    piezo_movement: str = STEADY
    piezo_offset_v: float = 0.0  # where the movement begins; without layers and after a stop the piezo stands there
    piezo_amplitude_v: float = 0.0  # as far as the steady movement would get in one whole round of layers
    line_average: int = 1
    frame_average: int = 1
    line_samples: int = 0  # MEMS: samples of the inputs in one line, with those of the turn
    fill: float = 0.0  # MEMS: share of the way of the mirror that the full field takes
    planes_um: tuple = ()  # with a focus lens: each layer from the focus. The piezo has no part in it
    lasers: int = 1  # that take turns, frame by frame (beam.py). Two: layers counts each depth twice, first with the imaging laser

    @property
    def depths(self) -> int:
        return self.layers // self.lasers

    @property
    def shape(self) -> tuple[int, int]:
        return self.roi[3], self.roi[2]

    @property
    def shown(self) -> tuple[int, int, int, int]:
        """The region without the lines in which the galvo flies back. They are in the .bin file and nowhere else."""
        x, y, w, h = self.roi
        return x, y + self.flyback_lines, w, h - self.flyback_lines

    @property
    def aspect(self) -> float:
        """Width / height of a pixel on the screen. The scanned field, with the lines of the flyback, is a square; without them
        the image is lower than wide by their share."""
        return self.full[1] / self.full[0]

    @property
    def sweep_px(self) -> int:
        """Two galvos: how long a line is recorded, in times of a pixel in its middle."""
        return self.roi[2] if not self.edge_px else _straight(self.roi[2], self.turn_px + 2 * self.edge_px, self.edge_px) + 2 * self.edge_px

    @property
    def line_px(self) -> int:
        """Two galvos: from the begin of a line to that of the next one."""
        return self.sweep_px + self.turn_px

    @property
    def swept_lines(self) -> int:
        """Lines that the scanner makes for one frame, before frames are averaged."""
        return self.roi[3] * self.line_average

    @property
    def scan_rate_hz(self) -> float:
        """Frames per second as they are scanned, all layers together, before frames are averaged."""
        return self.line_rate_hz / self.swept_lines

    @property
    def look_rate_hz(self) -> float:
        """The same for one layer."""
        return self.scan_rate_hz / self.layers

    @property
    def frame_rate_hz(self) -> float:
        """Frames per second as they are shown and saved, all layers together."""
        return self.scan_rate_hz / self.frame_average

    def place_of(self, line):
        """(frame as in the file, line of it) of swept lines that are counted from the start."""
        scanned, line = np.divmod(line, self.swept_lines)
        turn, layer = np.divmod(scanned, self.layers)
        return turn // self.frame_average * self.layers + layer, line // self.line_average

    @property
    def rate_hz(self) -> float:
        """How often each layer is seen."""
        return self.frame_rate_hz / self.layers

    @property
    def frame_bytes(self) -> int:
        return 2 * self.roi[2] * self.roi[3]

    @property
    def is_full(self) -> bool:
        return self.roi == (0, 0, *self.full)

    def to_dict(self) -> dict:
        out = {**asdict(self), "frame_rate_hz": self.frame_rate_hz, "rate_per_layer_hz": self.rate_hz}
        nothing = [k for k in ("line_average", "frame_average") if out[k] == 1] + ["mirrors", "pixel_us", "turn_px"] * (self.mirrors == RESONANT)
        nothing += ["line_samples", "fill"] * (self.mirrors != MEMS) + ["planes_um"] * (not self.planes_um) + ["lasers"] * (self.lasers == 1)
        nothing += ["edge_px"] * (not self.edge_px)
        return {k: v for k, v in out.items() if k not in nothing}


def why_not(cfg: dict, mirrors: str) -> str:
    """Why this setup cannot scan with these mirrors, or an empty text."""
    if mirrors not in MIRRORS:
        return f"scan.mirrors: {mirrors!r} is not one of {', '.join(MIRRORS)}."
    if mirrors not in cfg["scan"]["mirror_types"]:
        return f"{MIRRORS[mirrors]}: the scan head of this setup does not have them (scan.mirror_types)."
    return ""


def by_laser(cfg: dict) -> bool:
    """The inputs are read once for each pulse of the laser, and the mirrors move on the same clock (digitizer.clock)."""
    return cfg["digitizer"].get("clock") == LASER


def input_mhz(cfg: dict) -> float:
    """Samples of each input per µs. 0: nobody has entered how many pulses the laser gives."""
    return float((cfg["imaging_laser"]["pulse_mhz"] or 0) if by_laser(cfg) else cfg["digitizer"]["input_rate_mhz"])


def clock_wrong(cfg: dict) -> str:
    """Why the laser cannot be the clock as the settings say, or an empty text."""
    d = cfg["digitizer"]
    if d.get("clock", BOARD) not in (BOARD, LASER):
        return f"digitizer.clock: {d['clock']!r} is not {BOARD} or {LASER}."
    if not by_laser(cfg):
        return ""
    if cfg["scan"]["mirrors"] != GALVOS:
        return "The detectors can be read with the pulses of the laser only with two galvos: other mirrors have a clock of their own (digitizer.clock)."
    if cfg["second_laser"]["present"] and int(cfg["acquisition"].get("lasers") or 1) == 2:
        return "Two lasers in turn are not possible while the detectors are read with the pulses of one of them (digitizer.clock)."
    mhz, delay = input_mhz(cfg), float(d["clock_delay_us"])
    if not mhz > 0:
        return "Enter how many pulses per second the laser gives (imaging_laser.pulse_mhz): the detectors are read with them (digitizer.clock)."
    if not cfg["power"]["max_pulse_nj"]:
        return "Enter the highest energy of a pulse at the sample (power.max_pulse_nj): with few pulses each one is strong, also at little power."
    most = 1 / mhz - CLOCK_REST_US
    if most < CLOCK_LEAST_US:
        return f"{mhz:g} MHz are too many pulses to read the detectors with each of them: at most {1 / (CLOCK_REST_US + CLOCK_LEAST_US):.3g} MHz (digitizer.clock)."
    if not CLOCK_LEAST_US <= delay <= most + 1e-9:
        return f"From a pulse of the laser to the sample {CLOCK_LEAST_US:g} to {most:.3g} µs are possible, not {delay:g} µs (digitizer.clock_delay_us)."
    return ""


def pixel_time(cfg: dict) -> float:
    """Two galvos: dwell time of a pixel in µs, as chosen for the acquisition, else that of the setup. With the pulses of the laser as clock it is the
    time of the nearest whole number of pulses, at least one."""
    chosen = cfg["acquisition"]["pixel_us"]
    chosen = float(cfg["scan"]["pixel_us"] if chosen is None else chosen)
    mhz = input_mhz(cfg) if by_laser(cfg) else 0
    return max(1, round(chosen * mhz)) / mhz if mhz > 0 and chosen > 0 else chosen


def line_rate(cfg: dict) -> float:
    """Lines per second at the present settings, without a check of them."""
    if cfg["scan"]["mirrors"] == GALVOS:
        width = (cfg["acquisition"]["roi"] or (0, 0, int(cfg["scan"]["pixels"]), 0))[2]
        edge, turn = turn_parts(cfg, width), turn_pixels(cfg)
        return 1e6 / (pixel_time(cfg) * ((_straight(width, turn, edge) if edge else width) + turn))
    return _mems(cfg)[0][0] if cfg["scan"]["mirrors"] == MEMS else 2 * float(cfg["scan"]["resonance_hz"])


def averages(cfg: dict) -> tuple[int, int]:
    """(times that each line is scanned, frames of which the mean is one frame). 1 where it is switched off (Settings, Averaging). Lines only
    with a resonant mirror: two galvos have the dwell time."""
    a, on = cfg["acquisition"], cfg["averaging"]
    lines = int(a["line_average"]) if on["lines"] and cfg["scan"]["mirrors"] == RESONANT else 1
    frames = int(a["frame_average"]) if on["frames"] else 1
    if not 1 <= lines <= MOST_LINES or not 1 <= frames <= MOST_FRAMES:
        raise ValueError(f"Averaging: 1 to {MOST_LINES} lines and 1 to {MOST_FRAMES} frames are possible.")
    return lines, frames


def turn_pixels(cfg: dict) -> int:
    """The whole turn, also the parts of it that are recorded."""
    return round(float(cfg["scan"]["turn_us"]) / pixel_time(cfg))


def turn_parts(cfg: dict, width: int) -> int:
    """For how many pixel times the image reaches into the turn, on each side of it. In a narrow region less than what is wanted: at least half of the image comes
    from the time in which the mirror moves evenly."""
    share, turn = float(cfg["scan"]["turn_recorded_percent"]) / 100, turn_pixels(cfg)
    if share <= 0 or turn < 4:
        return 0
    edge = share * turn / 2
    if width < turn:  # the way of half a turn is a quarter of its time
        edge = min(edge, turn / 2 * (1 - np.sqrt(1 - width / turn)))
    return int(min(edge, turn / 2 - 1))


def dark_turn_us(cfg: dict) -> float:
    """Two galvos: how long nothing is recorded at the end of a line."""
    width = (chosen_roi(cfg) or (0, 0, int(cfg["scan"]["pixels"]), 0))[2]
    return (turn_pixels(cfg) - 2 * turn_parts(cfg, width)) * pixel_time(cfg)


def _way(edge: float, turn: float) -> float:
    """Pixels that the mirror gets on in the first `edge` pixel times of a turn. In the middle of it, it stands still."""
    return edge - edge ** 2 / turn


def _straight(width: int, turn: int, edge: int) -> int:
    """Pixel times of a line in which the mirror moves evenly: as many as are left for the pixels, rounded up, so that none is without a sample."""
    return int(np.ceil(width - 2 * _way(edge, turn) - 1e-9))


def pixel_at(plan: ScanPlan, t: np.ndarray) -> np.ndarray:
    """Two galvos: where the mirror is t pixel times after the begin of a line that goes there. 0: left edge of the first pixel, width: right edge of the last one.
    It moves evenly and turns with an even acceleration, so its speed never jumps."""
    width, turn = plan.roi[2], plan.turn_px + 2 * plan.edge_px
    straight = plan.sweep_px - 2 * plan.edge_px
    from_middle = np.asarray(t, float) - plan.sweep_px / 2
    into = np.maximum(np.abs(from_middle) - straight / 2, 0)
    way = np.minimum(np.abs(from_middle), straight / 2) + _way(into, turn)
    return width / 2 + np.sign(from_middle) * way * width / (straight + 2 * _way(plan.edge_px, turn))


def edges(plan: ScanPlan, per_pixel: int) -> np.ndarray:
    """With edge_px: for each pixel of a line its first sample, and at the end the first one that is not used any more. per_pixel: samples in a pixel time."""
    at = pixel_at(plan, (np.arange(plan.sweep_px * per_pixel) + 0.5) / per_pixel)
    return np.searchsorted(at, np.arange(plan.roi[2] + 1) - 1e-6)


def set_timing(cfg: dict) -> None:
    """With two galvos the timing of the digitizer follows from the time for a pixel. Its "samples" are then those of the analog inputs, and
    the start delay is the time by which the mirrors follow their voltage late. With a MEMS mirror it follows from its
    frequency, with a resonant one nothing is changed."""
    scan, d = cfg["scan"], cfg["digitizer"]
    if scan["mirrors"] == MEMS:
        mems.set_timing(cfg)
    if scan["mirrors"] == GALVOS and pixel_time(cfg) > 0:
        per_pixel = max(1, round(pixel_time(cfg) * input_mhz(cfg)))
        rate = per_pixel / pixel_time(cfg)
        d.update(samples_per_pixel=per_pixel, sample_rate_mhz=rate, start_delay=round(float(scan["mirror_lag_us"]) * rate))


def _check_galvos(cfg: dict) -> None:
    pixel, rate = pixel_time(cfg), input_mhz(cfg)
    if pixel <= 0 or rate <= 0:
        raise ValueError("The time for a pixel and the rate of the inputs have to be more than 0 (acquisition.pixel_us, digitizer.input_rate_mhz).")
    if pixel * rate < 1 - 1e-9 or abs(pixel * rate - round(pixel * rate)) > 1e-6:
        raise ValueError(f"{pixel:g} µs for a pixel are {pixel * rate:g} samples of the inputs at {rate:g} MS/s: it has to be a whole number.")
    if turn_pixels(cfg) < 2:
        raise ValueError("The galvos need time to turn round at the end of each line: at least that of 2 pixels (scan.turn_us). "
                         f"The dwell time of a pixel can be {float(cfg['scan']['turn_us']) / 2:g} µs at most.")
    if not 0 <= float(cfg["scan"]["turn_recorded_percent"]) <= MOST_TURN_PERCENT:
        raise ValueError(f"0 to {MOST_TURN_PERCENT} % of the turn can be recorded (scan.turn_recorded_percent): the mirror stands still in the middle of it.")
    if float(cfg["scan"]["mirror_lag_us"]) < 0:
        raise ValueError("The mirrors cannot be ahead of their voltage (scan.mirror_lag_us).")


def snap_roi(roi, scan: dict) -> tuple[int, int, int, int]:
    """The region as the scanner can do it: inside the field, whole steps, not too small."""
    w_full, h_full, step = int(scan["pixels"]), int(scan["lines"]), int(scan["roi_step"])
    out = []
    for lo, size, full, least in ((roi[0], roi[2], w_full, scan["min_pixels"]), (roi[1], roi[3], h_full, scan["min_lines"])):
        start = int(np.floor(lo / step + 1e-9)) * step
        size = min(full, max(int(least), int(np.ceil((lo + size) / step - 1e-9)) * step - start))  # to the end of what was drawn
        lo = int(np.clip(start, 0, full - size))
        out.append((lo, size))
    return out[0][0], out[1][0], out[0][1], out[1][1]


def chosen_roi(cfg: dict):
    """The region of the settings; None for the full field, also if this setup images nothing else (scan.regions)."""
    return (cfg["acquisition"].get("roi") or None) if cfg["scan"]["regions"] else None


def zoomed_plan(cfg: dict, zoom: float) -> ScanPlan:
    """The full field with one layer, zoomed and not averaged: for beads (psf.py)."""
    if not 1 < zoom <= MAX_ZOOM:
        raise ValueError(f"A zoom of {zoom:g} is not possible: more than 1, up to {MAX_ZOOM:g}.")
    return replace(plain_plan(cfg), zoom=float(zoom))


def layer_names(layers: int, lasers: int = 1, wavelengths=()) -> list[str]:
    """For the choice of the images that are shown. wavelengths: nm of each laser, if they take turns."""
    if lasers == 1:
        return [f"{k + 1} of {layers}" for k in range(layers)]
    names = [f"{float(nm):.0f} nm" if nm else f"laser {k + 1}" for k, nm in enumerate((*wavelengths, None, None)[:lasers])]
    depths = layers // lasers
    return [(f"{k // lasers + 1} of {depths}, " if depths > 1 else "") + names[k % lasers] for k in range(layers)]


def plain_plan(cfg: dict) -> ScanPlan:
    """The full field with one layer, nothing averaged."""
    return make_plan({**cfg, "acquisition": {**cfg["acquisition"], "roi": None, "layers": 1, "line_average": 1, "frame_average": 1, "lasers": 1}})


def make_plan(cfg: dict) -> ScanPlan:
    from . import beam  # it needs this module itself
    check_channels(cfg)
    wrong = why_not(cfg, cfg["scan"]["mirrors"]) or beam.why_not(cfg) or clock_wrong(cfg)
    if wrong:
        raise ValueError(wrong)
    scan, a, piezo = cfg["scan"], cfg["acquisition"], cfg["piezo"]
    full = (int(scan["pixels"]), int(scan["lines"]))
    roi = chosen_roi(cfg)
    roi = snap_roi(roi, scan) if roi else (0, 0, *full)
    layers = int(a["layers"])
    if not 1 <= layers <= int(piezo["max_layers"]):
        raise ValueError(f"{layers} piezo layers: 1 to {piezo['max_layers']} are possible.")
    if lens.present(cfg):
        return _with_lens(cfg, full, roi, layers)
    if layers > 1:
        if roi[3] * averages(cfg)[0] <= int(piezo["retrace_lines"]):
            raise ValueError(f"With piezo layers the region needs more than {piezo['retrace_lines']} lines: the piezo "
                             "moves during these.")
    offset, amplitude, movement = float(a["piezo_offset_v"]), float(a["piezo_amplitude_v"]), a["piezo_movement"]
    levels = piezo_levels(layers, amplitude, offset, movement)
    lasers = beam.lasers(cfg)
    if lasers > 1 and layers > 1 and movement == STEADY:
        raise ValueError("With two lasers in turn the piezo has to move in steps: otherwise the two images of a layer are at different depths (Piezo movement).")
    levels = tuple(v for v in levels for _ in range(lasers))
    apart = amplitude / layers * float(piezo["um_per_v"]) if layers > 1 and piezo.get("um_per_v") else 0.0
    moves = {"piezo_movement": movement, "piezo_offset_v": offset, "piezo_amplitude_v": amplitude if layers > 1 else 0.0}
    moves.update(zip(("line_average", "frame_average"), averages(cfg)), lasers=lasers)
    rest = (int(scan["flyback_lines"]), layers * lasers, levels, round(apart, 3), len(cfg["channels"]))
    if scan["mirrors"] == GALVOS:
        _check_galvos(cfg)
        pixel, edge = pixel_time(cfg), turn_parts(cfg, roi[2])
        plan = ScanPlan(full, roi, 1.0, *rest, mirrors=GALVOS, pixel_us=pixel, turn_px=turn_pixels(cfg) - 2 * edge, edge_px=edge, **moves)
        plan = replace(plan, line_rate_hz=1e6 / (pixel * plan.line_px))
    elif scan["mirrors"] == MEMS:
        rate, more = _mems(cfg)
        plan = ScanPlan(full, roi, *rate, *rest, **more, **moves)
    else:
        plan = ScanPlan(full, roi, 2 * float(scan["resonance_hz"]), *rest, **moves)
    _check_piezo(plan, piezo)
    return plan


def _mems(cfg: dict) -> tuple[tuple, dict]:
    """What the MEMS mirror gives to a plan: (line rate,), and the rest by name."""
    mems.check(cfg)
    samples, rate, fill = mems.line_samples(cfg), mems.rate_hz(cfg), float(cfg["mems"]["fill"])
    middle = mems.middle_samples(int(cfg["scan"]["pixels"]), samples, fill) / rate * 1e6
    return (rate / samples,), {"mirrors": MEMS, "pixel_us": round(middle, 4), "line_samples": samples, "fill": fill}


def _with_lens(cfg: dict, full, roi, layers: int) -> ScanPlan:
    """The layers are planes of the focus lens. It is played together with the samples of a MEMS mirror, so it needs one."""
    if cfg["scan"]["mirrors"] != MEMS:
        raise ValueError("The focus lens (lens.present) belongs to a miniscope with a MEMS mirror: choose that one (scan.mirrors).")
    rate, more = _mems(cfg)
    planes = lens.planes(cfg, layers)
    lens.volts(cfg, [lens.reach(cfg)[0] + v - min(planes) for v in planes])  # they fit at some focus
    average = dict(zip(("line_average", "frame_average"), averages(cfg)))
    return ScanPlan(full, roi, *rate, int(cfg["scan"]["flyback_lines"]), layers, (0.0,) * layers, abs(planes[-1]) / max(1, layers - 1),
                    len(cfg["channels"]), piezo_movement=STEPS, planes_um=planes, **more, **average)


def piezo_levels(layers: int, amplitude_v: float, offset_v: float, movement: str) -> tuple:
    """Volts of each layer: evenly apart by amplitude / layers. The same for both movements, so that they can be compared at the same depths:
    where the piezo stands (steps), or where it is in the middle of each frame (steady)."""
    if movement not in (STEADY, STEPS):
        raise ValueError(f"acquisition.piezo_movement: {movement!r} is not {STEADY} or {STEPS}.")
    if layers == 1:
        return (offset_v,)
    if amplitude_v <= 0:
        raise ValueError("With piezo layers the piezo amplitude has to be more than 0 V.")
    return tuple(round(offset_v + amplitude_v * (k + 0.5) / layers, 6) for k in range(layers))


def _check_piezo(plan: ScanPlan, piezo: dict) -> None:
    v = piezo_lines(plan, piezo) if plan.depths > 1 else np.array(plan.piezo_v)
    lo, hi = (float(v) for v in piezo["limit_v"])
    # the piezo stands at the offset before and after the layers
    least, most = min(v.min(), plan.piezo_offset_v), max(v.max(), plan.piezo_offset_v)
    if not (lo <= least and most <= hi):  # nor what is not a number
        what = "Piezo offset + amplitude reach" if plan.depths > 1 else "The piezo offset is"
        raise ValueError(f"{what} {round(most if most > hi else least, 3):g} V; {lo:g} to {hi:g} V are allowed (piezo.limit_v).")


def _ease(n: int) -> np.ndarray:
    """0 to 1 without a jump of the speed, n steps, not yet there at the first and there at the last."""
    return 0.5 - 0.5 * np.cos(np.pi * np.arange(1, n + 1) / n)


def waveforms_of(cfg: dict, plan: ScanPlan) -> dict:
    """Those of whatever mirrors this setup has, without the focus lens, which moves meanwhile."""
    return waveforms(plan, cfg["scanner"], cfg["piezo"], mems.known(cfg) if plan.mirrors == MEMS else None, int(cfg["digitizer"]["start_delay"]))


def waveforms(plan: ScanPlan, scanner: dict, piezo: dict, mirror: dict | None = None, phase: int = 0) -> dict:
    """Volts for every swept line of one round of all layers: {"galvo_y": ..., "piezo": ... (only with layers)}. Two galvos: pixel_waveforms.
    MEMS: mems.waveforms, of mirror (mems.known) and phase."""
    if plan.mirrors == MEMS:
        out = mems.waveforms(plan, mirror, phase)
        if plan.layers > 1 and not plan.planes_um:
            out["piezo"] = _finer(piezo_lines(plan, piezo), plan.line_samples // mems.PER_OUTPUT, 1 + plan.swept_lines * plan.layers % 2)
        return out
    if plan.mirrors == GALVOS:
        return pixel_waveforms(plan, scanner, piezo)
    _, y0, _, h = plan.roi
    first, last = (float(v) for v in scanner["galvo_v"])
    y = y0 + np.arange(h, dtype=float)
    y, n = np.repeat(y, plan.line_average), plan.flyback_lines * plan.line_average
    y[:n] = y[-1] + (y[n] - y[-1]) * _ease(n)
    galvo = (first + last) / 2 + (last - first) * (y / (plan.full[1] - 1) - 0.5) / plan.zoom
    if not np.abs(galvo).max() <= float(scanner["galvo_limit_v"]):  # nor what is not a number
        raise ValueError("The y galvo would leave its limit (scanner.galvo_limit_v).")
    delay = int(scanner["galvo_delay_lines"])
    if not 0 <= delay <= n:
        raise ValueError(f"scanner.galvo_delay_lines has to be 0 to {n}, the lines of the flyback.")
    out = {"galvo_y": np.roll(np.tile(galvo, plan.layers), -delay)}
    if plan.depths > 1:
        out["piezo"] = piezo_lines(plan, piezo)
    return out


def piezo_lines(plan: ScanPlan, piezo: dict) -> np.ndarray:
    """Volts for every swept line of one round of all layers. Steady: at one speed through all layers, and back in the last piezo.retrace_lines lines
    of the last one, as the lab's LabVIEW program does it. Steps: it moves in the first retrace_lines lines of each layer, then it stands."""
    h, r = plan.swept_lines, int(piezo["retrace_lines"])
    n = h * plan.layers
    if plan.piezo_movement == STEADY:
        v = plan.piezo_offset_v + plan.piezo_amplitude_v * np.arange(n) / n
        v[n - r:] = v[n - r - 1] + (v[0] - v[n - r - 1]) * _ease(r + 1)[:-1]  # it is back at the first line of the next round
        return v
    level = np.array(plan.piezo_v)
    v = np.repeat(level, h)
    for k in range(plan.layers):
        v[k * h:k * h + r] = level[k - 1] + (level[k] - level[k - 1]) * _ease(r)
    return v


def pixel_waveforms(plan: ScanPlan, scanner: dict, piezo: dict) -> dict:
    """Two galvos: volts for every pixel, with the turn at the end of each line, of one round of all layers; of two rounds if one has an odd
    number of lines, because every second line goes back. {"galvo_x", "galvo_y", "piezo" (only with layers)}.

    x moves evenly while pixels are recorded and turns round with an even acceleration, so its speed never jumps. With edge_px the first and last pixels are
    recorded in the turn (pixel_at). y moves to the next line while nothing is recorded. The voltages are not given earlier: that the mirrors follow late is corrected when the pixels are read (set_timing)."""
    x0, y0, w, h = plan.roi
    turn, n, a_line = plan.turn_px, plan.flyback_lines, plan.line_px
    j = np.arange(1, turn + 1)
    there = (pixel_at(plan, np.arange(a_line) + 0.5) - 0.5 if plan.edge_px else
             np.concatenate([np.arange(w, dtype=float), w - 1 + j * (turn + 1 - j) / (turn + 1)]))
    lines = h * plan.layers
    rounds = 1 + lines % 2
    x = x0 + np.resize(np.concatenate([there, w - 1 - there]), a_line * lines * rounds)
    y = np.repeat(y0 + np.arange(h, dtype=float), a_line).reshape(h, a_line)
    y[:-1, plan.sweep_px:] += _ease(turn)
    y = y.ravel()
    y[:n * a_line] = y0 + h - 1 + (n - h + 1) * _ease(n * a_line)
    out = {"galvo_x": _volts(x, scanner["galvo_x_v"], plan.full[0], plan.zoom),
           "galvo_y": np.tile(_volts(y, scanner["galvo_v"], plan.full[1], plan.zoom), plan.layers * rounds)}
    for name, v in out.items():
        if not np.abs(v).max() <= float(scanner["galvo_limit_v"]):  # nor what is not a number
            raise ValueError(f"The {name[-1]} galvo would leave its limit (scanner.galvo_limit_v).")
    if plan.depths > 1:
        out["piezo"] = _finer(piezo_lines(plan, piezo), a_line, rounds)
    return out


def _finer(lines: np.ndarray, per_line: int, rounds: int) -> np.ndarray:
    """Volts of each line made into those of each sample."""
    v = np.tile(lines, rounds)
    return np.interp(np.arange(1, len(v) * per_line + 1) / per_line, np.arange(len(v) + 1), np.append(v[-1], v))


def _volts(pixel: np.ndarray, ends, size: int, zoom: float) -> np.ndarray:
    first, last = (float(v) for v in ends)
    return (first + last) / 2 + (last - first) * (pixel / (size - 1) - 0.5) / zoom


def _mean_along(lines: np.ndarray, n: int) -> np.ndarray:
    """Each pixel as the mean of the n around it on its line; n is odd."""
    sums = np.pad(lines, ((0, 0), (n // 2 + 1, n // 2)), mode="edge").cumsum(axis=1)
    return (sums[:, n:] - sums[:, :-n]) / n


def line_shift(image: np.ndarray, first_line: int = 0, most: int = 24) -> tuple[float, float]:
    """By how many pixels the lines of the second scan direction are off, and the correlation there: every second line is
    compared with the mean of its two neighbours. odd(x) looks like even(x + shift). first_line: which line of the frame the image begins with.
    image: or several [image, line, pixel], for which one shift is found. Only what has about the size of cells and their edges counts: brightness that
    changes slowly along the lines looks alike at any shift, and if one direction is a little brighter there, the shift would come out wrong."""
    a = np.asarray(image, float)[..., first_line % 2:, :]
    a = a[..., :a.shape[-2] // 2 * 2, :]
    w = a.shape[-1]
    even, odd = ((a[..., :-2:2, :] + a[..., 2::2, :]) / 2).reshape(-1, w), a[..., 1:-1:2, :].reshape(-1, w)
    broad = min(51, (w - 1) // 2 * 2 + 1)
    even, odd = (_mean_along(a, 5) - _mean_along(a, broad) for a in (even, odd))
    most = min(most, w // 4)
    shifts, scores = np.arange(-most, most + 1), []
    middle = odd[:, most:w - most]
    middle = middle - middle.mean(axis=1, keepdims=True)
    for s in shifts:
        other = even[:, most + s:w - most + s]
        other = other - other.mean(axis=1, keepdims=True)
        scores.append((middle * other).sum() / max(np.sqrt((middle ** 2).sum() * (other ** 2).sum()), 1e-9))
    k = int(np.argmax(scores))
    if k in (0, len(shifts) - 1):
        return float(shifts[k]), 0.0
    left, top, right = scores[k - 1:k + 2]
    bend = left - 2 * top + right
    return float(shifts[k] + (0.5 * (left - right) / bend if bend < 0 else 0.0)), float(top)
