"""PMTs with a gate: a digital line that makes them blind for a moment, so that the light of a stimulation does not reach them (detectors[k].gate_line).

The board of the scanner closes the gates, on the same clock as the pulses: gate_before_us before the light of a pulse until gate_after_us after it. With two
galvos to the pixel, with a resonant mirror in whole lines. In between, and between the scans, they are open. Pulses that are only in the turn-round of the lines
do not close them, because the images go on during these.

How fast a gate is, at which level it is closed, and for how long it may stay closed are in the data sheet of the PMT. Two examples: Hamamatsu's H11706 is open
without a signal, its sheet gives a gate width of 1 µs to 10 ms; the H11526 comes as an open and as a closed type.
"""

from __future__ import annotations

import numpy as np


def gated(cfg: dict) -> list[tuple[int, str, bool]]:
    """(number of the detector, line, level at which it is closed) of each PMT with a gate. ValueError if the level is not known."""
    out = []
    for k, d in enumerate(cfg["detectors"][:len(cfg["channels"])]):
        if d.get("gate_line"):
            if d.get("gate_closed") not in ("high", "low"):
                raise ValueError(f"{d['name']}: enter at which level its gate is closed, high or low (detectors, gate_closed).")
            out.append((k, str(d["gate_line"]), d["gate_closed"] == "high"))
    return out


def spans(cfg: dict, pulses, per_line: int = 1) -> tuple[np.ndarray, np.ndarray]:
    """(first, end) of the samples in which the gates are closed; per_line samples in a line of the scanner."""
    none = np.zeros(0, np.int64)
    if pulses is None or pulses.turn_us is not None or not len(pulses.on):
        return none, none
    d, rate = cfg["detector"], pulses.line_rate_hz * per_line
    if pulses.visit is not None and per_line == pulses.visit.per_line:
        on, off = pulses.visit.on, pulses.visit.off
    else:
        on, off = pulses.on * per_line, pulses.off * per_line
    before, after = (int(np.ceil(float(d[k]) * 1e-6 * rate)) for k in ("gate_before_us", "gate_after_us"))
    first, end = np.maximum(on - before, 0), np.maximum.accumulate(off + after)
    new = np.concatenate([[True], first[1:] > end[:-1]])  # not opened between two that touch each other
    return first[new], end[np.append(np.flatnonzero(new)[1:] - 1, len(end) - 1)]


def closed(first: np.ndarray, end: np.ndarray, a: int, b: int) -> np.ndarray:
    """For each of the samples a to b."""
    i = np.arange(a, b)
    k = np.searchsorted(first, i, side="right") - 1
    return (k >= 0) & (i < end[np.maximum(k, 0)]) if len(first) else np.zeros(len(i), bool)


def problems(cfg: dict, pulses, per_line: int = 1) -> tuple[list[str], list[str]]:
    """(errors, warnings) of these pulses for the gates."""
    try:
        lines = gated(cfg)
    except ValueError as error:
        return [str(error)], []
    if pulses is None or not lines:
        return [], []
    if pulses.turn_us is not None:
        return [], ["The PMT gates stay open: the light is only in the turn-round of the lines"]
    first, end = spans(cfg, pulses, per_line)
    longest, most = float((end - first).max()) / per_line / pulses.line_rate_hz * 1000, cfg["detector"]["gate_longest_ms"]
    if most is not None and longest > float(most):
        return [f"a PMT gate would be closed for {longest:.3g} ms, and {float(most):g} ms are allowed (Settings, Detectors). Use shorter pulses."], []
    return [], []
