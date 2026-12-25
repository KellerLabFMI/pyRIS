"""What is given to the cell, and what the seal test tells: computed only, without devices.

A waveform is an array of volts for the command input of the amplifier: one value for each sample of the inputs, or more if shorter steps are set
(command.step_us). `rate` is then the number of these values per second. Everything is checked against the limits here, before a device
sees it: a value beyond them is refused, never cut off.
"""

from __future__ import annotations

import math

import numpy as np

from .settings import MODES, SHAPES, number

LONGEST_S, MOST = 600.0, 30_000_000  # of one waveform: its time, and its values, for the memory. 5 minutes in steps of 10 us
SIMULATED_PER_V = {"pa": 400.0, "mv": 20.0}  # a simulated amplifier does not need to be known


def command_scale(cfg: dict) -> tuple[str, float, float, float]:
    """(units, units per volt, limit, holding value) in the present mode of the amplifier."""
    c = cfg["command"]
    units, end = MODES[c["mode"]]
    per_volt = c[f"{end}_per_v"]
    if per_volt is None and cfg.get("_simulated"):
        per_volt = SIMULATED_PER_V[end]
    if per_volt is None:
        raise ValueError(f"The sensitivity of the command input is not entered (command.{end}_per_v).")
    if number(per_volt, f"The sensitivity of the command input in {units} per V") == 0:
        raise ValueError("The input for the command is off at the amplifier.")
    return units, float(per_volt), number(c[f"limit_{end}"], "The limit of the command", 0), \
        number(c[f"holding_{end}"], "The holding value")


def to_volts(cfg: dict, values: np.ndarray, range_v: float = 10.0) -> np.ndarray:
    """values in pA or mV, without the holding value, which is added here."""
    units, per_volt, limit, holding = command_scale(cfg)
    total = np.asarray(values, dtype=float) + holding
    if len(total) and not np.isfinite(total).all():
        raise ValueError("The command is not a number.")
    most = float(np.abs(total).max()) if len(total) else 0.0
    if most > limit * (1 + 1e-9):
        raise ValueError(f"The command would reach {most:g} {units}, the limit is {limit:g} {units}.")
    volts = total / per_volt
    if len(volts) and np.abs(volts).max() > range_v:
        raise ValueError(f"The command would need {np.abs(volts).max():.1f} V, the board gives {range_v:g} V.")
    return volts


def holding_volts(cfg: dict) -> float:
    """What the command is while nothing else is given."""
    return float(to_volts(cfg, np.zeros(1))[0])


def command_hz(cfg: dict, rate: float) -> float:
    """Values of a waveform per second, for inputs with this sampling rate: the same, or more where command.step_us asks for shorter steps."""
    us = cfg["command"].get("step_us")
    return 1e6 / float(us) if us and 1e6 / float(us) > 1.001 * rate else rate


def _check_length(n: int, rate: float, what: str) -> None:
    if n > min(LONGEST_S * rate, MOST):
        raise ValueError(f"{what} would last longer than {min(LONGEST_S, MOST / rate):g} s"
                         + (f", which is the most in steps of {1e6 / rate:g} \u00b5s." if LONGEST_S * rate > MOST else "."))


def seen(volts: np.ndarray, per: float, first: int = 0, n: int | None = None) -> np.ndarray:
    """A waveform as the inputs see it, which take a sample for every `per` of its values: the mean during each of n samples, from the sample number
    `first` after its start on. n None: all of it. After its end the last value stays."""
    n = math.ceil(len(volts) / per - 1e-9) if n is None else n
    if per == 1:
        return volts[np.clip(np.arange(first, first + n), 0, len(volts) - 1)]
    at = np.clip(np.arange(first, first + n + 1) * per, 0, len(volts))
    a, b = int(at[0]), math.ceil(at[-1])
    area = np.interp(at - a, np.arange(b - a + 1), np.concatenate([[0.0], np.cumsum(volts[a:b])]))
    return np.diff(area) / per + (1 - np.diff(at) / per) * volts[-1]


def samples(ms: float, rate: float) -> int:
    return round(float(ms) * rate / 1000)


def pulse_train(rate: float, delay_ms: float, width_ms: float, count: int, frequency_hz: float) -> np.ndarray:
    """1 during the pulses, 0 between them; ends with the last pulse."""
    width, period = samples(width_ms, rate), round(rate / float(frequency_hz)) if count > 1 else 0
    if width < 1:
        raise ValueError(f"A pulse has to last at least one step ({1000 / rate:g} ms).")
    if count > 1 and period <= width:
        raise ValueError(f"Pulses of {width_ms:g} ms do not fit a frequency of {frequency_hz:g} Hz.")
    start = samples(delay_ms, rate)
    n = start + (count - 1) * period + width
    _check_length(n, rate, "The pulses")
    out = np.zeros(n)
    for k in range(count):
        out[start + k * period:start + k * period + width] = 1
    return out


def _read(p: dict, rate: float) -> dict:
    """The settings of a protocol, times in values of the waveform. ValueError if they make no sense."""
    if p["shape"] not in SHAPES:
        raise ValueError(f"The shape of a protocol is {', '.join(SHAPES)}, not {p['shape']}.")
    n, repeats = int(number(p["sweeps"], "The number of sweeps", 1, 1000)), int(number(p["repeats"], "The number of repeats", 1, 1000))
    before, on, after = (samples(number(p[k], "A time of the protocol in ms", 0), rate) for k in ("before_ms", "on_ms", "after_ms"))
    if on < 1:
        raise ValueError(f"A sweep has to last at least one step ({1000 / rate:g} ms).")
    first, step = number(p["first"], "The first value"), number(p["increment"], "The increment")
    out = {"values": [first + k * step for k in range(n)], "repeats": repeats, "before": before, "on": on, "after": after}
    if p["shape"] == "pulses":  # `on` is one pulse
        count, hz = int(number(p["pulses"], "The number of pulses", 1, 10000)), number(p["frequency_hz"], "The frequency in Hz", 0, above=True)
        out["train"] = pulse_train(rate, 0, p["on_ms"], count, hz)
        out["on"] = len(out["train"])
    _check_length((before + out["on"] + after) * n * repeats, rate, "The protocol")
    return out


def sweeps(p: dict, rate: float) -> list[np.ndarray]:
    """The sweeps of a protocol in pA or mV, without the holding value."""
    r = _read(p, rate)
    shape = r["train"] if p["shape"] == "pulses" else np.ones(r["on"]) if p["shape"] == "steps" else np.linspace(0, 1, r["on"])
    return [np.concatenate([np.zeros(r["before"]), shape * v, np.zeros(r["after"])]) for _ in range(r["repeats"]) for v in r["values"]]


def outline(cfg: dict, rate: float) -> tuple[list[tuple[np.ndarray, np.ndarray]], float]:
    """What the protocol will give, to be drawn: ([(ms, pA or mV) at the corners of each sweep], length of the whole protocol in s). The
    holding value is in it. ValueError as when it is started."""
    p, r = cfg["protocol"], _read(cfg["protocol"], rate)
    holding = command_scale(cfg)[3]
    to_volts(cfg, np.array([0.0, *r["values"]]))  # nothing goes beyond these
    end = r["before"] + r["on"] + r["after"]
    if p["shape"] == "pulses":
        change = np.flatnonzero(np.diff(r["train"], prepend=0, append=0)) + r["before"]
        t, high = np.repeat(change, 2), np.tile([0.0, 1.0, 1.0, 0.0], len(change) // 2)
    else:
        a, b = r["before"], r["before"] + r["on"]
        t, high = np.array([a, a, b, b]), np.array([0.0, 1.0, 1.0, 0.0] if p["shape"] == "steps" else [0.0, 0.0, 1.0, 0.0])
    t, high = np.concatenate([[0], t, [end]]) / rate * 1000, np.concatenate([[0.0], high, [0.0]])
    return [(t, holding + high * v) for v in r["values"]], end * len(r["values"]) * r["repeats"] / rate


def pulses(p: dict, rate: float) -> list[tuple[int, int, float]]:
    """(first value, first value after it, pA or mV without the holding value) of each pulse, step or ramp. Those of 0 are left out."""
    r = _read(p, rate)
    edges = np.flatnonzero(np.diff(r["train"], prepend=0, append=0)).reshape(-1, 2).tolist() if p["shape"] == "pulses" else [(0, r["on"])]
    length, out = r["before"] + r["on"] + r["after"], []
    for k, v in enumerate(r["values"] * r["repeats"]):
        if v:
            out += [(k * length + r["before"] + a, k * length + r["before"] + b, v) for a, b in edges]
    return out


def about(cfg: dict) -> str:
    """The protocol in a few words."""
    p, units = cfg["protocol"], MODES[cfg["command"]["mode"]][0]
    last = float(p["first"]) + (int(p["sweeps"]) - 1) * float(p["increment"])
    what = {"steps": "steps of {on:g} ms", "ramp": "ramps of {on:g} ms", "pulses": "{pulses} pulses of {on:g} ms at {hz:g} Hz"}[p["shape"]]
    values = f"{float(p['first']):g} {units}" if p["sweeps"] == 1 else f"{float(p['first']):g} to {last:g} {units}"
    return f"{p['sweeps']} sweep{'s' if p['sweeps'] != 1 else ''}: " + what.format(on=float(p["on_ms"]), pulses=p["pulses"], hz=float(p["frequency_hz"])) \
        + f", {values}" + (f", {p['repeats']} times" if p["repeats"] != 1 else "")


def protocol_volts(cfg: dict, rate: float) -> np.ndarray:
    """The whole protocol for the board. It ends with the holding value."""
    return to_volts(cfg, np.concatenate([*sweeps(cfg["protocol"], rate), [0.0]]))


def locate(expected: np.ndarray, recorded: np.ndarray, reach: int) -> int | None:
    """Where in `recorded` the waveform begins, for a start between 0 and 2 * reach. None: it has no step to look for, or is not there.
    The program knows the start of a waveform only to some milliseconds; the recorded command tells it to the sample."""
    from scipy.signal import correlate
    n = min(len(expected), len(recorded) - 2 * reach)
    if n < 2 or np.ptp(expected[:n]) < 1e-3:
        return None
    x, y = expected[:n].astype(float), recorded[:n + 2 * reach].astype(float)
    x, y = x - x.mean(), y - y.mean()
    energy = np.cumsum(np.concatenate([[0], y ** 2]))
    error = energy[n:] - energy[:-n] - 2 * correlate(y, x, mode="valid", method="fft")
    best = int(np.argmin(error))
    return best if error[best] + (x ** 2).sum() < 0.5 * (x ** 2).sum() else None


def seal_volts(cfg: dict, rate: float) -> np.ndarray:
    """One period of the seal test."""
    s, end = cfg["seal"], MODES[cfg["command"]["mode"]][1]
    on = samples(number(s[f"{end}_ms"], "The pulse of the seal test in ms", 0.5, 1000), rate)
    period = round(2.5 * on)
    height = number(s[end], "The height of the seal test")
    if height == 0:
        raise ValueError("The seal test needs a pulse that is not 0.")
    out = np.zeros(period)
    out[(period - on) // 2:(period - on) // 2 + on] = height
    return to_volts(cfg, out)


def seal_result(mode: str, command: np.ndarray, vm: np.ndarray, im: np.ndarray, rate: float) -> dict:
    """What one averaged period of the seal test tells. command in V as recorded, vm in mV, im in pA, all of the same length, with the pulse
    somewhere in the middle. Resistances in MOhm, None where they cannot be told.

    Voltage clamp: total resistance from the last quarter of the pulse, series resistance from the peak right after its start (the
    filter of the amplifier makes the peak smaller, so the real one is lower). Current clamp: resistance of the cell from the last quarter."""
    middle = (command.max() + command.min()) / 2
    away = np.abs(command - np.median(command[:max(1, len(command) // 10)])) > np.ptp(command) / 2
    edges = np.flatnonzero(np.diff(away.astype(int)))
    if np.ptp(command) < 1e-4 or len(edges) != 2:
        raise ValueError("The pulse of the seal test is not in the recorded command.")
    on, off = int(edges[0]) + 1, int(edges[1]) + 1
    quarter = max(1, (off - on) // 4)
    base, late = slice(max(0, on - 2 * quarter), on), slice(off - quarter, off)
    out = {"middle": float(middle), "on": on, "off": off, "resistance": None, "series": None,
           "vm": float(np.mean(vm[base])), "im": float(np.mean(im[base]))}
    dv, di = float(np.mean(vm[late]) - np.mean(vm[base])), float(np.mean(im[late]) - np.mean(im[base]))
    noise = float(np.std(im[base]) / np.sqrt(quarter))
    if abs(di) > max(3 * noise, 1e-6):
        out["resistance"] = 1000 * dv / di  # mV / pA = GOhm
    if mode == "voltage":
        early = im[on:on + max(2, (off - on) // 4)] - np.mean(im[base])
        peak = float(early[np.argmax(np.abs(early))])
        if abs(peak) > max(5 * float(np.std(im[base])), 1e-6) and abs(peak) > 1.2 * abs(di):
            out["series"] = 1000 * dv / peak
    return out
