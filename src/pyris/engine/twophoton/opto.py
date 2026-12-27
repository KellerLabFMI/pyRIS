"""Pulses of the opto laser during a time series.

The plan is the one of the widefield setups (engine/opto.py): events with a start time, pulse width, frequency, number of
pulses, and repeats. Two kinds of setup:

  no scan head     (now) the laser lights the whole field. Events have no targets; one that has is refused.
  with scan head   (hardware.opto_scan_head) events have targets in pixels of the full two-photon field, and a galvo
                   calibration says which volts reach them. The expansion is the one of the widefield setups.

  imaging beam     (laser.beam: imaging) the imaging laser itself goes to the targets, with two galvos and a timed modulator. No calibration; the
                   lines during which it is away from the image are dark (beam.py).
  hologram         (hardware.slm) a light modulator splits the opto laser into one spot for each target of an event, all at the same time (slm.py).

Times are counted in lines of the scanner from the first line of the recording, so every pulse is at a known line of a known
frame. The scanner driver plays them on the line clock; nothing is timed by the computer.

Light only in the turn-round: in every line of a pulse the laser is on only between the last pixel and the first pixel of the next
line, where no image is recorded. The PMTs then see almost nothing of it, and a pulse has only that share of the power.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from ..calibration import GalvoCalibration
from ..laser import shortest_pulse_us, shutter_ms
from ..opto import OptoPlan, expand
from . import beam, gate, slm
from .devices import check_pulse, lit_share
from .scan import GALVOS, MEMS, ScanPlan, pixel_time, turn_pixels

LEAD_S = 0.001  # a modulator is at its level so long before the gate opens
MIN_TURN_US = 1.0  # less light per line than this is no stimulation


@dataclass(frozen=True)
class Pulses:
    """What the scanner plays. A pulse is on from line on[k] to before line off[k]."""
    on: np.ndarray
    off: np.ndarray
    event: np.ndarray  # number in names
    repeat: np.ndarray
    pulse: np.ndarray
    names: tuple
    line_rate_hz: float
    power_mw: float  # the highest one
    turn_us: tuple | None = None  # (start after the line pulse, length): light only there. None: during the whole pulse
    # only with a scan head: for each pulse (several points in one pulse: for each of them) the target, x, y in pixels, volts
    spots: tuple = ()
    galvo_t: np.ndarray | None = None  # line from which the head is at galvo_v
    galvo_v: np.ndarray | None = None
    mw: np.ndarray | None = None  # power of each pulse, with a modulator (laser.power_control: analog). None: power_mw for all
    visit: beam.Visit | None = None  # with the imaging beam: its exact times and ways. on and off are then the lines that the light touches
    patterns: tuple = ()  # holograms (slm.Pattern)
    which: np.ndarray | None = None  # for each pulse the number of its pattern
    show_from: int = 0  # number of the first pattern in this run, as the scan asks for it
    marks: bool = False  # bleached into a slide to calibrate the scan head (head.py)

    @property
    def lines(self) -> int:
        """After these the laser stays dark."""
        return int(self.off[-1])

    @property
    def share(self) -> float:
        """Of a pulse in which there is light."""
        return 1.0 if self.turn_us is None else self.turn_us[1] * 1e-6 * self.line_rate_hz

    @property
    def mean_mw(self) -> float:
        """During a pulse."""
        return self.power_mw * self.share

    def mw_of(self, k: int) -> float:
        return self.power_mw if self.mw is None else float(self.mw[k])

    def level(self, lines, only_in_pulses: bool) -> np.ndarray:
        """mW that a modulator is set to at these lines. Not only in pulses: with the gate on a line of its own the level is there before the gate opens, for
        LEAD_S at most, so that the light which such a gate lets through stays off between the trains."""
        lines = np.asarray(lines)
        k = np.searchsorted(self.off, lines, side="right")  # the pulse that is on or comes next
        there = k < len(self.on)
        k = np.minimum(k, len(self.on) - 1)
        lead = 0 if only_in_pulses else max(1, round(LEAD_S * self.line_rate_hz))
        mw = np.full(len(self.on), self.power_mw) if self.mw is None else self.mw
        return np.where(there & (lines >= self.on[k] - lead), mw[k], 0.0)

    def later(self, lines: int) -> "Pulses":
        """The same pulses, so many lines later."""
        return replace(self, on=self.on + lines, off=self.off + lines, galvo_t=None if self.galvo_t is None else self.galvo_t + lines,
                       visit=None if self.visit is None else self.visit.later(lines))

    def gate(self, first: int, end: int) -> np.ndarray:
        """For each of these lines: does it belong to a pulse?"""
        lines = np.arange(first, end)
        k = np.searchsorted(self.on, lines, side="right") - 1
        return (k >= 0) & (lines < self.off[np.maximum(k, 0)])


def turn_round(cfg: dict, line_rate_hz: float) -> tuple[float, float]:
    """(start, length) in µs after the pulse of a line, in which nothing is recorded: from the last pixel of the line to the
    first one of the next, less a margin on both sides. It follows from the timing of the digitizer."""
    d = cfg["digitizer"]
    line, per_us, margin = 1e6 / line_rate_hz, float(d["sample_rate_mhz"]), float(cfg["scanner"]["turn_margin_us"])
    first = (float(d["start_delay"]) + float(cfg["acquisition"]["line_offset"])) / per_us
    if cfg["scan"]["mirrors"] == GALVOS:  # here a narrower region has shorter lines
        image = line - turn_pixels(cfg) * pixel_time(cfg)
    else:
        image = int(cfg["scan"]["pixels"]) * int(d["samples_per_pixel"]) / per_us
    length = line - image - 2 * margin
    if length < MIN_TURN_US:
        raise ValueError(f"The image takes {image:.1f} of the {line:.1f} µs of a line: no time is left for light in the turn-round.")
    return (first + image + margin) % line, length


def make_pulses(plan: OptoPlan, cfg: dict, line_rate_hz: float, duration_s: float | None = None,
                calibration: GalvoCalibration | None = None, nm: float | None = None, curves: dict | None = None) -> tuple[Pulses | None, list, list]:
    """(pulses, errors, warnings). With an error nothing may be played. nm, curves: wavelength of the imaging laser and its measured powers, for stimulation with
    its beam."""
    pulses, errors, warnings = (_imaging_beam(plan, cfg, line_rate_hz, duration_s, nm, curves) if beam.same_beam(cfg)
                                else _own_laser(plan, cfg, line_rate_hz, duration_s, calibration))
    if pulses is not None:
        per_line = 1 if cfg["scan"]["mirrors"] != GALVOS else round(beam.pixel_rate_hz(cfg) / line_rate_hz)
        wrong, more = gate.problems(cfg, pulses, per_line)
        errors, warnings = errors + wrong, warnings + more
        if wrong:
            pulses = None
    return pulses, errors, warnings


def _imaging_beam(plan, cfg, line_rate_hz, duration_s, nm, curves) -> tuple[Pulses | None, list, list]:
    if not plan.events:
        return None, [], []
    wrong = beam.why_not(cfg)
    errors = [wrong] if wrong else _wrong(plan, cfg, line_rate_hz, True)
    if errors:
        return None, errors, []
    rate, scanner = beam.pixel_rate_hz(cfg), cfg["scanner"]
    per_line, lag = round(rate / line_rate_hz), beam.lag_pixels(cfg)
    galvo = {"settle_us": cfg["galvo"]["settle_us"], "limit_v": scanner["galvo_limit_v"], "park_v": (0.0, 0.0)}
    laser = {**cfg["laser"], "power_control": "analog", "switched_by": "modulation"}  # each event can have its power, and the modulator has no shutter
    table, errors = expand(plan, beam.Field(cfg), rate, galvo, laser, duration_s)
    if errors:
        return None, errors, []
    names = tuple(dict.fromkeys(row[2] for row in table.log))
    rows = sorted(table.log, key=lambda r: r[0])
    on, off, event, repeat, pulse = (np.array(c) for c in zip(*((r[0], r[1], names.index(r[2]), r[3], r[4]) for r in rows)))
    mw = np.array([r[10] for r in rows], float)
    try:
        visit = beam.visit(on, off, [r[8:10] for r in rows], beam.percent_for(cfg["power"], mw, nm or 0, curves, lit_share(cfg)),
                           max(1, round(float(galvo["settle_us"]) * 1e-6 * rate)), lag, per_line)
        check_pulse(cfg, float(visit.percent.max()), nm or 0)
    except ValueError as error:
        return None, [str(error)[0].upper() + str(error)[1:]], []
    dark = float((visit.back - visit.leave).sum()) / rate
    return Pulses(on // per_line, -(-off // per_line), event, repeat, pulse, names, line_rate_hz, float(mw.max()), None, tuple(r[5:10] for r in rows), mw=mw,
                  visit=visit), [], [f"The imaging beam leaves the image for the stimulation: {dark:.3g} s in all are dark in the images. Their times are saved."]


def _own_laser(plan, cfg, line_rate_hz, duration_s, calibration) -> tuple[Pulses | None, list, list]:
    if cfg["scan"]["mirrors"] == MEMS and plan.events:
        return None, ["pulses of the opto laser are not possible yet with a MEMS mirror."], []
    head = beam.aims(cfg)
    errors, warnings, turn = _wrong(plan, cfg, line_rate_hz, head), [], None
    analog = cfg["laser"].get("power_control") == "analog"
    if analog and cfg["laser"]["gate"] == "modulator":  # it cannot be switched twice in a line
        if plan.events:
            warnings.append("The modulator makes the pulses, in whole lines: the light is also on while lines are recorded, so expect bright stripes in the images.")
    elif cfg["acquisition"]["opto_turn_round"]:
        try:
            turn = turn_round(cfg, line_rate_hz)
        except ValueError as error:
            errors.append(str(error))
    elif plan.events:
        warnings.append("The opto laser is also on while lines are recorded: expect bright stripes in the images during the pulses.")
    if head and calibration is None and plan.events:
        errors.append(f"the {'hologram' if slm.present(cfg) else 'scan head'} is not calibrated to the two-photon field yet.")
    if errors or not plan.events:
        return None, errors, warnings
    if slm.present(cfg):
        pulses, errors, more = _holograms(plan, cfg, line_rate_hz, duration_s, calibration, turn, analog)
        return pulses, errors, warnings + more
    if head:
        table, errors = expand(plan, calibration, line_rate_hz, cfg["galvo"], cfg["laser"], duration_s)
        if errors:
            return None, errors, warnings
        names = tuple(dict.fromkeys(row[2] for row in table.log))
        on, off, event, repeat, pulse = (np.array(c) for c in zip(*((r[0], r[1], names.index(r[2]), r[3], r[4]) for r in table.log)))
        return Pulses(on, off, event, repeat, pulse, names, line_rate_hz, float(max(table.powers_used)), turn,
                      tuple(r[5:10] for r in table.log), table.galvo_t, table.galvo_v, np.array([r[10] for r in table.log], float) if analog else None), [], warnings

    columns, names, errors = _pulses_of(plan, line_rate_hz, duration_s)
    if errors:
        return None, errors, warnings
    each = np.array([float(ev.power_mw) for ev in plan.sorted_events()])
    return Pulses(*columns, names, line_rate_hz, float(each.max()), turn, mw=each[columns[2]] if analog else None), [], warnings


def _pulses_of(plan, line_rate_hz, duration_s) -> tuple[list, tuple, list]:
    """([on, off, event, repeat, pulse], names of the events, errors), if no pulse is divided over several points."""
    spans, parts, names, errors = [], [], [], []
    for k, ev in enumerate(plan.sorted_events()):
        names.append(_name(ev, k))
        length, n = max(1, round(ev.pulse_ms / 1000 * line_rate_hz)), np.arange(ev.n_pulses)
        for r in range(ev.repeats):
            on = np.rint((ev.start_s + r * ev.repeat_interval_s + n / ev.freq_hz) * line_rate_hz).astype(np.int64)
            parts.append((on, on + length, np.full(len(n), k), np.full(len(n), r), n))
            spans.append((int(on[0]), int(on[-1]) + length, names[-1]))
    spans.sort()
    for a, b in zip(spans, spans[1:]):
        if b[0] <= a[1]:
            errors.append(f"{a[2]} and {b[2]} overlap in time.")
    late = max(spans, key=lambda s: s[1])
    if duration_s is not None and late[1] > round(duration_s * line_rate_hz):
        errors.append(f"{late[2]} ends at {late[1] / line_rate_hz:.2f} s, after the recording ({duration_s:g} s).")
    return [np.concatenate(c) for c in zip(*sorted(parts, key=lambda p: p[0][0]))], tuple(names), list(dict.fromkeys(errors))


def _holograms(plan, cfg, line_rate_hz, duration_s, calibration, turn, analog) -> tuple[Pulses | None, list, list]:
    """All targets of an event at the same time, each with its power."""
    columns, names, errors = _pulses_of(plan, line_rate_hz, duration_s)
    patterns, number, events = [], {}, plan.sorted_events()
    for k, ev in enumerate(events):
        found = [plan.target(n) for n in ev.targets]
        if not found or None in found:
            errors.append(f"{_name(ev, k)}: " + ("it has no targets." if not found else "one of its targets does not exist."))
            continue
        if len(set(ev.targets)) < len(found):
            errors.append(f"{_name(ev, k)}: a target is in it twice.")
            continue
        try:
            px = [(t.x, t.y) for t in found]
            pattern = slm.make_pattern(cfg, [t.name for t in found], px, calibration.pixels_to_volts(px), [float(t.z_um) for t in found], float(ev.power_mw))
        except ValueError as error:
            errors.append(f"{_name(ev, k)}: {error}")
            continue
        if pattern not in patterns:
            patterns.append(pattern)
        number[k] = patterns.index(pattern)
    if errors:
        return None, errors, []
    which = np.array([number[int(k)] for k in columns[2]])
    pulses = hologram_pulses(cfg, columns, names, line_rate_hz, turn, tuple(patterns), which, analog)
    if isinstance(pulses, str):
        return None, [pulses], []
    weak = [f"{p.names[i]} gets {p.got[i]:.3g} of {p.mw[i]:.3g} mW" for p in patterns for i in range(len(p.names)) if p.got[i] < slm.UNEVEN * p.mw[i]]
    return pulses, [], [f"The hologram is uneven: {', '.join(weak[:4])}{' and others' if len(weak) > 4 else ''}."] if weak else []


def hologram_pulses(cfg, columns, names, line_rate_hz, turn, patterns, which, analog, marks=False) -> Pulses | str:
    """The pulses, or in words why they are not possible."""
    on, off = columns[:2]
    power, most = np.array([p.laser_mw for p in patterns]), float(cfg["laser"]["max_power_mw"])
    if analog and cfg["laser"]["mw_at_full"] is not None:
        most = min(most, float(cfg["laser"]["mw_at_full"]))
    if power.max() > most:
        p = patterns[int(power.argmax())]
        return f"{len(p.names)} targets with {p.mw[0]:g} mW each need {power.max():.3g} mW of the laser, more than {most:g} mW."
    if not analog and power.max() > 1.01 * power.min():
        return (f"The events need different powers of the laser ({power.min():.3g} to {power.max():.3g} mW), because their targets differ in number or place. That takes a "
                "modulator (laser.power_control); without one the power is set once for a recording.")
    change = np.flatnonzero(np.diff(which)) + 1
    gap, needed = (on[change] - off[change - 1]) / line_rate_hz, slm.change_s(cfg)
    if len(gap) and gap.min() < needed:
        return (f"The light modulator needs {needed:.2f} s in the dark from one group of targets to the next, and here there are only {max(0.0, gap.min()):.2f} s "
                "(Settings, Light modulator).")
    galvo_t = galvo_v = None
    if cfg["hardware"].get("opto_scan_head"):
        got = _spiral(cfg, on, off, line_rate_hz)
        if isinstance(got, str):
            return got
        galvo_t, galvo_v = got
    return Pulses(*columns, names, line_rate_hz, float(power.max()), turn, galvo_t=galvo_t, galvo_v=galvo_v, mw=power[which] if analog else None,
                  patterns=patterns, which=which, marks=marks)


def _spiral(cfg, on, off, line_rate_hz):
    """(lines, volts) of the scan head: from the middle outwards during each pulse, at the middle between them. Or in words why not."""
    g, radius, n_turns = cfg["galvo"], float(cfg["slm"]["spiral_v"]), float(cfg["slm"]["spiral_turns"])
    middle, settle = np.array(g["center_v"], float), math.ceil(float(g["settle_us"]) * 1e-6 * line_rate_hz)
    if not (radius >= 0 and n_turns > 0 and np.all(np.abs(middle) + radius <= float(g["limit_v"]))):
        return f"The spiral needs more than ±{float(g['limit_v']):g} V on the galvos of the scan head, or its settings are not possible (slm.spiral_v)."
    if on[0] < settle:
        return "The first pulse comes before the scan head is at its place."
    if not radius:
        return np.array([0]), middle[None]
    if len(on) > 1 and (on[1:] - off[:-1]).min() < settle:
        return f"Between two pulses the scan head needs {float(g['settle_us']):g} µs to go back to the middle of the spiral (galvo.settle_us)."
    if (off - on).min() < 8 * n_turns:
        return f"A pulse is too short for a spiral with {n_turns:g} turns: it needs {8 * n_turns / line_rate_hz * 1000:.2g} ms or more."
    t, v = [np.array([0])], [middle[None]]
    for a, b in zip(on, off):
        part = np.arange(b - a) / (b - a)
        angle = 2 * np.pi * n_turns * np.sqrt(part)  # the same time for each area
        t += [np.arange(a, b), np.array([b])]
        v += [middle + radius * np.sqrt(part)[:, None] * np.column_stack([np.cos(angle), np.sin(angle)]), middle[None]]
    return np.concatenate(t), np.vstack(v)


def _name(ev, k: int) -> str:
    return ev.label or f"event {k + 1}"


def _wrong(plan: OptoPlan, cfg: dict, line_rate_hz: float, head: bool) -> list[str]:
    """What is wrong with the events themselves."""
    out = []
    limit, line_ms = float(cfg["laser"]["max_power_mw"]), 1000 / line_rate_hz
    if slm.present(cfg):  # what the events say is for each target
        limit = min(limit, float(cfg["slm"]["max_mw_per_target"]))
    analog = cfg["laser"].get("power_control") == "analog"
    if analog and not beam.same_beam(cfg) and cfg["laser"]["mw_at_full"] is not None:
        limit = min(limit, float(cfg["laser"]["mw_at_full"]))
    try:
        if beam.same_beam(cfg):  # to the pixel, not to the line
            line_ms = 1000 / beam.pixel_rate_hz(cfg)
            analog, shortest, fading = True, max(line_ms, float(cfg["laser"]["min_pulse_us"]) / 1000), 0.0
        else:
            shortest, fading = max(line_ms, shortest_pulse_us(cfg["laser"]) / 1000), shutter_ms(cfg["laser"])[1]
    except ValueError as error:
        return [str(error)]
    for k, ev in enumerate(plan.sorted_events()):
        name = _name(ev, k)
        if not all(math.isfinite(v) for v in (ev.start_s, ev.pulse_ms, ev.freq_hz, ev.power_mw, ev.repeat_interval_s, ev.dwell_us)):
            out.append(f"{name}: something in it is not a number.")
        elif ev.targets and not head:
            out.append(f"{name}: it has targets, but this setup has no scan head for the opto laser. The whole field is lit.")
        elif not 0 <= ev.power_mw <= limit:
            out.append(f"{name}: {ev.power_mw:g} mW is outside 0 to {limit:g} mW.")
        elif ev.freq_hz <= 0 or ev.n_pulses < 1 or ev.repeats < 1:
            out.append(f"{name}: frequency, number of pulses and repeats have to be larger than 0.")
        elif ev.start_s < 0:
            out.append(f"{name}: it starts before the recording.")
        elif ev.pulse_ms < shortest:
            out.append(f"{name}: a pulse has to be at least {shortest:.3f} ms, " + ("one line of the scanner." if shortest == line_ms and not beam.same_beam(cfg)
                       else "the shortest one of this laser."))
        elif ev.n_pulses > 1 and ev.pulse_ms + fading >= 1000 / ev.freq_hz:
            out.append(f"{name}: pulses of {ev.pulse_ms:g} ms do not fit {ev.freq_hz:g} Hz ({1000 / ev.freq_hz:g} ms from one to the next).")
        elif ev.repeats > 1 and ev.repeat_interval_s <= ev.train_s():
            out.append(f"{name}: it is repeated every {ev.repeat_interval_s:g} s, but takes {ev.train_s():g} s.")
    powers = sorted({float(ev.power_mw) for ev in plan.events})
    if len(powers) > 1 and not analog and not slm.present(cfg):
        out.append(f"use one power for all events: it is set over USB before the recording ({', '.join(f'{p:g}' for p in powers)} mW).")
    return out


def write_stim(path, pulses: Pulses, scan: ScanPlan, first_frame: int, frames: int, dark=()) -> int:
    """Every pulse that began in one file of the recording. Times count from the first line of that file; frames from 0, as they
    are in the .bin file (piezo layers in turn); lines from 0, with those of the flyback. With the imaging beam also when the image is dark (dark_from_s to dark_to_s). With holograms one row for each target of a pulse; dark: numbers of the pulses that got no light
    (light 0). Returns how many."""
    first = first_frame * scan.frame_average * scan.swept_lines
    (on_frame, on_line), (off_frame, off_line) = scan.place_of(pulses.on), scan.place_of(pulses.off)
    p, exact = pulses.visit, (pulses.on, pulses.off)
    if p is not None:
        away = np.searchsorted(p.leave, p.on, side="right") - 1
        exact = p.on / p.per_line, p.off / p.per_line
    own = np.flatnonzero((pulses.on >= first) & (on_frame < first_frame + frames))
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("on_s,off_s,on_frame,on_line,off_frame,off_line,event,repeat,pulse,power_mw,mean_power_mw"
                + (",target,x_px,y_px,galvo_x_v,galvo_y_v" if pulses.spots else "")
                + (",target,x_px,y_px,z_um,light" if pulses.patterns else "")
                + (",dark_from_s,dark_to_s" if p is not None else "") + "\n")
        for k in own:
            if pulses.patterns:
                f.write("".join(_rows_of(pulses, k, first, on_frame[k] - first_frame, on_line[k], off_frame[k] - first_frame, off_line[k], k not in dark)))
                continue
            mw = pulses.mw_of(k)
            a, b = float(exact[0][k]) - first, float(exact[1][k]) - first
            name = pulses.names[pulses.event[k]].replace('"', "'")
            f.write(f"{a / pulses.line_rate_hz:.6f},{b / pulses.line_rate_hz:.6f},{on_frame[k] - first_frame},{on_line[k]},"
                    f"{off_frame[k] - first_frame},{off_line[k]},\"{name}\",{pulses.repeat[k] + 1},{pulses.pulse[k] + 1},"
                    f"{mw:g},{mw * pulses.share:.4g}")
            if pulses.spots:
                target, x, y, vx, vy = pulses.spots[k]
                f.write(f",{target},{x:.2f},{y:.2f},{vx:.5f},{vy:.5f}")
            if p is not None:
                f.write("".join(f",{(v[away[k]] / p.per_line - first) / pulses.line_rate_hz:.6f}" for v in (p.leave, p.back)))
            f.write("\n")
    return len(own)


def _rows_of(pulses, k, first, on_frame, on_line, off_frame, off_line, light):
    p, name = pulses.patterns[pulses.which[k]], pulses.names[pulses.event[k]].replace('"', "'")
    for target, (x, y), z, mw in zip(p.names, p.px, p.z_um, p.got):
        yield (f"{(pulses.on[k] - first) / pulses.line_rate_hz:.6f},{(pulses.off[k] - first) / pulses.line_rate_hz:.6f},{on_frame},{on_line},{off_frame},{off_line},"
               f"\"{name}\",{pulses.repeat[k] + 1},{pulses.pulse[k] + 1},{mw:.4g},{mw * pulses.share:.4g},{target},{x:.2f},{y:.2f},{z:g},{int(light)}\n")
