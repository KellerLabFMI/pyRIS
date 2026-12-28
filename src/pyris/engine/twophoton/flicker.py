"""Monitor flicker: the monitor in front of the animal is dark while pixels are recorded and lit while the resonant scanner turns
round, so that its light does not reach the images. The successor of the plugin MonitorFlickerer of Iris.

One period of the resonant scanner has two lines, so there are two dark times in it. It is described as in Iris, in µs after the
pulse that the scanner gives once per period:

    lit | dark | lit | dark | lit until the next pulse

The scanner's board plays this by itself, started anew by each pulse. Without pulses the monitor stays lit.
"""

from __future__ import annotations

import math

import numpy as np

from .scan import RESONANT

MODES = ("off", "flicker", "dark")  # off: lit all the time
PARTS = ("lit_1", "dark_1", "lit_2", "dark_2")
SPARE_US = 2.0  # the board has to be ready again before the next pulse


def possible(cfg: dict) -> bool:
    """The pattern follows the pulses of a resonant mirror. The turns of a galvo are too rare: such a monitor would be seen to flicker."""
    return cfg["scan"]["mirrors"] == RESONANT


def period_us(cfg: dict) -> float:
    return 1e6 / float(cfg["scan"]["resonance_hz"])


def calculated(cfg: dict) -> list[int]:
    """The four times from the timing of the digitizer: dark from the first to the last pixel of each line, and a margin on both
    sides. It takes for granted that the pulse of the period comes together with the one of its first line, or alazar.delay_us before it."""
    d, half = cfg["digitizer"], period_us(cfg) / 2
    per_us, margin = float(d["sample_rate_mhz"]), float(cfg["flicker"]["margin_us"])
    first = (float(d["start_delay"]) + float(cfg["acquisition"]["line_offset"])) / per_us + float(cfg["alazar"]["delay_us"])
    image = int(cfg["scan"]["pixels"]) * int(d["samples_per_pixel"]) / per_us
    edges = [0]
    for begin in (first, first + half):
        edges += [math.floor(begin - margin), math.ceil(begin + image + margin)]
    times = [b - a for a, b in zip(edges, edges[1:])]
    if min(times) < 0 or problem(times, cfg):
        raise ValueError("The times cannot be calculated from the start delay of this setup: enter them by hand.")
    return times


def times_of(cfg: dict) -> list[int]:
    """Those of the setup, or calculated ones while none were entered."""
    times = cfg["flicker"]["timing_us"]
    return [int(t) for t in times] if times else calculated(cfg)


def problem(times, cfg: dict) -> str:
    """Why the board cannot play these times, or nothing."""
    if len(times) != len(PARTS) or any(t != int(t) or t < 0 for t in times):
        return "The monitor flicker needs four times in whole µs, none below 0."
    most = math.floor(period_us(cfg) - SPARE_US)
    if sum(times) + 1 > most:  # one more step, in which it is lit again
        return (f"The times of the monitor flicker add up to {sum(times)} µs. One period of the scanner is {period_us(cfg):.1f} µs, "
                f"so at most {most - 1} µs are possible.")
    return ""


def pattern(times) -> np.ndarray:
    """Lit or dark in each µs after the pulse. The last one is lit and holds until the next pulse."""
    lit_1, dark_1, lit_2, dark_2 = (int(t) for t in times)
    return np.repeat([True, False, True, False, True], [lit_1, dark_1, lit_2, dark_2, 1])


def is_timed(mode: str, cfg: dict) -> bool:
    """The board plays the pattern: for the monitor, or while it is dark for the second line alone."""
    return possible(cfg) and (mode == "flicker" or (mode == "dark" and bool(cfg["flicker"]["second_line"])))


def lit_share(times, cfg: dict) -> float:
    """Of the time: how bright the monitor looks, compared with one that is always lit."""
    return 1 - (times[1] + times[3]) / period_us(cfg)
