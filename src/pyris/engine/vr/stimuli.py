"""What is on the screen at a time: the position in the tunnel from the voltage, and the sequence of gratings.

Everything here is computed, nothing is drawn. picture() gives the values that the shader (scene.py) takes.
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np

from .settings import FLAT, flat_of, radians, volts_of

RANGE_V = 20.0  # the voltage is a position that goes from +10 V on to -10 V
EYE = 4.0  # height of the eye above the floor of the endless tunnel, as in scene.py
GREY, TUNNEL, GRATINGS, PATCH, STRIPES, SCREEN_GRATINGS, TUNNEL_2D, LFM_TUNNEL, WALL_PATCHES, NOISE, CALIBRATED = range(11)  # scene of the shader


class Position:
    """The way along the tunnel, from the visual flow signal of the VR controller."""

    NOISE_S = 5.0

    def __init__(self):
        self.last = None
        self.units = 0.0
        self._recent: deque = deque()  # (time, volts) of the last NOISE_S

    def spread(self, now: float, volts: float) -> float:
        """Highest minus lowest voltage of the last seconds: the noise of the input while the animal stands still."""
        r = self._recent
        r.append((now, volts))
        while r[0][0] < now - self.NOISE_S:
            r.popleft()
        values = [v for _, v in r]
        return max(values) - min(values)

    def __call__(self, volts: float, cfg: dict) -> float:
        """A change below the dead band is kept until it has become larger, so that slow running is not lost, or is dropped at once."""
        if self.last is None:
            self.last = volts
        step = (volts - self.last + RANGE_V / 2) % RANGE_V - RANGE_V / 2
        if abs(step) >= float(cfg["dead_band_v"]):
            self.last = volts
            self.units += step * float(cfg["units_per_volt"])
        elif not cfg["keep_small_changes"]:
            self.last = volts
        return self.units


class Sequence:
    """Gratings, patches or patches on the walls, one after the other, with a gap before each. Call it with the time of every picture.

    common: (seed, time of its start), the same for several setups. Then it depends on the clock only, not on the pictures, so that all of them
    show the same at the same time, also one that begins later. The clock is time.perf_counter, one for all processes of the computer."""

    def __init__(self, kind: str, cfg: dict, rng=None, common=None):
        self.kind, self.cfg = kind, cfg
        seed, self._start = common or (None, None)
        self.rng = rng or np.random.default_rng(seed)
        self.shown = 0  # stimuli so far
        self.on = False
        self._left: list[int] = []
        self._ends = None
        self.index = self._next()
        self._last: int | None = None  # what was shown before the gap

    def _next(self) -> int:
        n = len(self.cfg["conditions"])
        if self.cfg["order"] == "random":
            return int(self.rng.integers(n))
        if not self._left:
            self._left = [int(i) for i in self.rng.permutation(n)]
        return self._left.pop()

    @property
    def ends(self) -> float:
        """When the next stimulus or gap begins."""
        return self._ends

    @property
    def condition(self) -> dict:
        """The present one, or the next one during the gap."""
        return {**self.cfg, **self.cfg["conditions"][self.index]}

    def __call__(self, now: float) -> bool:
        """True when a stimulus or a gap begins with this picture."""
        new = self._ends is None
        if new:  # it begins with a gap
            self._begin(now if self._start is None else self._start, "gap_s")
        if self._start is None:
            if not new and now >= self._ends:
                self._step(now)
                new = True
            return new
        while now >= self._ends:
            self._step(self._ends)
            new = True
        return new

    def _step(self, at):
        if self.on:
            self._last, self.index = self.index, self._next()
        else:
            self.shown += 1
        self.on = not self.on
        self._begin(at, "stimulus_s" if self.on else "gap_s")

    def _begin(self, now, duration):
        self.since = now
        self._ends = now + float(self.rng.uniform(*map(float, self.cfg[duration])))

    def volts(self, lines: int) -> list[float]:
        return volts_of(self.condition, lines) if self.on else [0.0] * lines

    def picture(self, now: float) -> dict:
        c = self.condition
        if self.kind == "wall_patches":
            return self._on_walls(c, now)
        if not self.on and not c["standing_between"]:
            return {"scene": GREY, "blank": float(c["blank"]) / 255}
        phase = 2 * math.pi * float(c["temporal_frequency_hz"]) * (now - self.since) if self.on else 0.0
        out = {"grating": (radians(c["direction_deg"]), float(c["spatial_frequency"]), phase % (2 * math.pi), 1.0)}
        if self.kind == "gratings":
            return {"scene": GRATINGS, **out}
        if self.kind == "screen_gratings":
            return {"scene": SCREEN_GRATINGS, "same_over_height": bool(c["same_over_height"]), **out}
        return {"scene": PATCH, **out, "patch_at": (radians(c["right_deg"]), radians(c["up_deg"]), float(c["radius"]))}


    def _on_walls(self, c: dict, now: float) -> dict:
        """Between two, the places of the patches are grey: those of both walls together after a patch on both, otherwise all the others."""
        grating = self.on or c["standing_between"]
        at = self.condition if grating or self._last is None else {**self.cfg, **self.cfg["conditions"][self._last]}
        everywhere = at["wall"] == "both" and (grating or self._last is not None)
        places = [{**self.cfg, **x} for x in self.cfg["conditions"]]
        places = [x for x in places if (x["wall"] == "both") == everywhere] or places
        phase = 2 * math.pi * float(c["temporal_frequency_hz"]) * (now - self.since) if self.on else 0.0
        return {"scene": WALL_PATCHES, "blank": float(c["blank"]) / 255, "tunnel": (3.5, 4.0, 1.0, 2.0),
                "course": tuple(f(float(x[key]) for x in places) for key, f in (("near", min), ("far", max), ("low", min), ("high", max))),
                "patch_wall": ({"left": -1.0, "right": 1.0, "both": 2.0}[c["wall"]] if grating else 0.0, float(c["low"]), float(c["high"]), 0.0),
                "patch_along": (float(c["near"]), float(c["far"]), 0.0),
                "grating": (float(c["over_height"]), float(c["spatial_frequency"]), phase % (2 * math.pi), 1.0)}


def tunnel_picture(cfg: dict, position: float) -> dict:
    period = float(cfg["period"])  # the position within one period: a long way must not cost precision
    return {"scene": TUNNEL, "position": position % period,
            "tunnel": (float(cfg["half_width"]), float(cfg["height"]), period, EYE)}


def stripes_picture(cfg: dict, position: float) -> dict:
    """position: way on the glass in cm."""
    period = float(cfg["period_cm"])
    return {"scene": STRIPES, "position": position % period, "tunnel": (1.0, 1.0, period, 0.0)}


def orientation(screen: dict) -> tuple:
    """The matrix from a place on the turned and mirrored picture to that on the usual one, column by column."""
    a, across = radians(screen["rotate_deg"]), -1.0 if screen["mirrored"] else 1.0
    c, s = round(math.cos(a)), round(math.sin(a))
    return (float(across * c), float(s), float(-across * s), float(c))


def screen_picture(cfg: dict) -> dict:
    """Where the picture goes: the ring, or two flat displays."""
    if cfg["screen"]["shape"] == "ring":
        return ring_picture(cfg["screen"])
    try:
        f = {k: 1.0 if v is None else v for k, v in flat_of(cfg).items()}  # None: the stimulus does not need it
    except ValueError:  # then nothing but one grey is shown (settings.check), for which their place does not matter
        f = dict.fromkeys(FLAT, 1.0)
    return {"shape": 1, "centre": (0.0, 0.0), "turn": 0.0, "oriented": orientation(cfg["screen"]), "background": float(cfg["screen"]["background"]) / 255,
            "display": (f["width_cm"], f["height_cm"], f["eye_height_cm"], f["gap_cm"] / 2),
            "vee": (f["distance_cm"], radians(f["angle_deg"]) / 2)}


def ring_picture(cfg: dict) -> dict:
    """What the settings `screen` give."""
    return {"shape": 0, "oriented": orientation(cfg), "centre": (float(cfg["centre_x"]), float(cfg["centre_y"])), "background": float(cfg["background"]) / 255,
            "ring": (float(cfg["inner_radius"]), float(cfg["outer_radius"])), "turn": radians(cfg["turn_deg"])}
