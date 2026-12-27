"""The order and the times of all trials, made before the first one, and what is on the screen at a time.

Nothing is decided while it runs: the same plan goes to the screen of this computer, to the headset and into the files, and each shows by its own clock what the plan says for that time."""

from __future__ import annotations

import math
import secrets
from dataclasses import dataclass, field

import numpy as np

from .settings import BLOCKS, CHECKERBOARD, CONDITION, DOTS, GRATING, LISTED, NOTHING, ODDBALL, SHAPES, STILL

PATTERN = {NOTHING: 0, GRATING: 1, CHECKERBOARD: 2}
SHAPE = {name: k for k, name in enumerate(SHAPES)}


@dataclass(frozen=True)
class Plan:
    settings: dict
    seed: int
    conditions: list
    which: np.ndarray  # of the conditions, for each trial
    begins: np.ndarray  # s from the start
    ends: np.ndarray
    over: np.ndarray  # 1, or -1: black and white have changed places
    turns: np.ndarray  # phase of a grating at the beginning, in cycles; it goes on over the gaps in which the picture stands still
    lasts: float = field(default=0.0)

    def __len__(self) -> int:
        return len(self.which)

    def at(self, t: float) -> tuple[int, bool]:
        """(number of the newest trial, -1 before the first; is it shown now?) at t seconds from the start."""
        k = int(np.searchsorted(self.begins, t, side="right")) - 1
        return k, k >= 0 and t < self.ends[k]

    def name(self, k: int) -> str:
        return self.conditions[self.which[k]]["name"]

    def picture(self, t: float) -> dict:
        """Values for the shader (field.py)."""
        k, on = self.at(t)
        return picture_of(self, k, on, t)

    def as_json(self) -> dict:
        """For the headset."""
        return {"conditions": [values_of(c) for c in self.conditions], "tones": [[c["tone_hz"], c["tone_ms"]] for c in self.conditions], "which": self.which.tolist(), "begins": np.round(self.begins, 6).tolist(),
                "ends": np.round(self.ends, 6).tolist(), "over": self.over.tolist(), "turns": np.round(self.turns, 6).tolist(), "still": self.settings["between"] == STILL, "lasts": self.lasts}


def _order(s: dict, conditions: list, rng) -> np.ndarray:
    n, many = int(s["trials"]), len(conditions)
    if s["order"] == LISTED:
        return np.arange(n) % many
    if s["order"] == BLOCKS:
        return np.concatenate([rng.permutation(many) for _ in range(math.ceil(n / many))])[:n]
    shares = np.array([float(c["share"]) for c in conditions])
    if s["order"] != ODDBALL:
        return rng.choice(many, n, p=shares / shares.sum())
    # the rare ones: their number is fixed, their places are drawn so that there are always enough standards before each
    least, rare = int(s["standards_between"]), round(n * float(s["rare"]))
    rare = min(rare, n // (least + 1))
    out = np.zeros(n, int)
    if rare:
        free = n - rare * (least + 1)
        places = np.sort(rng.integers(0, free + 1, rare)) + least + np.arange(rare) * (least + 1)
        own = shares[1:] / shares[1:].sum() if shares[1:].sum() else np.full(many - 1, 1 / (many - 1))
        exact = own * rare
        counts = np.floor(exact).astype(int)
        counts[np.argsort(counts - exact)[:rare - counts.sum()]] += 1
        out[places] = rng.permutation(np.repeat(np.arange(1, many), counts))
    return out


def make(settings: dict, least_before_s: float = 0.0) -> Plan:
    """settings: checked. least_before_s: the first trial does not come earlier, whatever is entered."""
    seed = int(settings["seed"]) or secrets.randbelow(10 ** 9 - 1) + 1
    rng = np.random.default_rng(seed)
    conditions = [{**CONDITION, **c, "name": str(c["name"]).strip()} for c in settings["conditions"]]
    which = _order(settings, conditions, rng)
    n = len(which)
    long, gaps = rng.uniform(*map(float, settings["trial_s"]), n), rng.uniform(*map(float, settings["gap_s"]), n)
    if block := int(settings["block"]):
        gaps[block - 1:n - 1:block] += float(settings["break_s"])
    begins = max(least_before_s, float(settings["first_after_s"])) + np.concatenate([[0.0], np.cumsum(long + gaps)[:-1]])
    over = np.where(np.arange(n) % 2, -1, 1) if settings["turn_over"] else np.ones(n, int)
    drift = np.array([c["drift_hz"] for c in conditions])[which]
    turns = np.concatenate([[0.0], np.cumsum(long * drift)[:-1]]) % 1.0 if settings["between"] == STILL else np.zeros(n)
    return Plan(settings, seed, conditions, which, begins, begins + long, over, turns, float(begins[-1] + long[-1]))


def values_of(c: dict) -> dict:
    """Of a condition, for the shader."""
    return {"pattern": PATTERN[c["pattern"]], "shape": SHAPE[c["shape"]], "contrast": float(c["contrast"]), "place": [float(c["right_deg"]), float(c["up_deg"])],
            "extent": [float(c["inner_deg"]) / 2, float(c["size_deg"]) / 2], "stripes": [float(c["cycles_per_deg"]), math.radians(float(c["direction_deg"])), float(c["check_deg"])],
            "drift_hz": float(c["drift_hz"]), "reversal_hz": float(c["reversal_hz"])}


def picture_of(plan: Plan, k: int, on: bool, t: float) -> dict:
    """The same is worked out in the headset (headset.html, pictureOf). Both are compared in the tests."""
    out = {"grey": float(plan.settings["grey"]), "sensor_on": float(on), **EMPTY}
    if k < 0 or not on and plan.settings["between"] != STILL:
        return out
    c = values_of(plan.conditions[plan.which[k]])
    since = min(t, float(plan.ends[k])) - float(plan.begins[k])
    phase = float(plan.turns[k]) + c.pop("drift_hz") * since
    sign = float(plan.over[k]) * (-1 if math.floor(c.pop("reversal_hz") * since + 1e-9) % 2 else 1)
    return {**out, **{key: tuple(v) if isinstance(v, list) else v for key, v in c.items()}, "phase": phase % 1.0, "over": sign}


EMPTY = {"pattern": 0, "shape": 0, "contrast": 0.0, "place": (0.0, 0.0), "extent": (0.0, 0.0), "stripes": (0.0, 0.0, 1.0), "phase": 0.0, "over": 1.0}


def dot_of(settings: dict) -> dict:
    """The fixation dot, for the shader."""
    color = DOTS[settings["dot"]]
    return {"fixation": (*(color or (0.0, 0.0, 0.0)), float(settings["dot_deg"]) / 2 if color else 0.0)}


def screen_values(screen: dict) -> dict:
    """The flat screen, for the shader. screen: settings.screen_of."""
    corner = str(screen["sensor"])
    size = float(screen["sensor_cm"]) if corner != "none" else 0.0
    return {"view": 0, "flat_screen": (float(screen["width_cm"]), float(screen["height_cm"]), float(screen["distance_cm"])), "eye": (float(screen["eye_right_cm"]), float(screen["eye_up_cm"]), 0.0),
            "sensor": (1.0 if "right" in corner else -1.0, 1.0 if "upper" in corner else -1.0, size), "gamma": float(screen["gamma"])}


def look(picture: dict, size: tuple[int, int]) -> np.ndarray:
    """uint8 [height, width, 3], first row on top: the picture on a flat screen, small, as numpy works it out. For the window, and to check the shader (field.py) with. One place for each pixel."""
    w, h = size
    x, y = np.meshgrid((np.arange(w) + 0.5) / w - 0.5, 0.5 - (np.arange(h) + 0.5) / h)
    width, height, distance = picture["flat_screen"]
    dx, dz = x * width - picture["eye"][0], y * height - picture["eye"][1]
    right, up = np.degrees(np.arctan2(dx, distance)), np.degrees(np.arctan2(dz, np.hypot(dx, distance)))
    p, q = right - picture["place"][0], up - picture["place"][1]
    away = (np.hypot(p, q), np.maximum(abs(p), abs(q)), np.zeros_like(p))[picture["shape"]]
    inside = (away <= picture["extent"][1]) & (away >= picture["extent"][0]) | (picture["shape"] == 2)
    per_deg, turned, side = picture["stripes"]
    pattern = np.zeros_like(p)
    if picture["pattern"] == 1:
        pattern = np.sin(2 * np.pi * (per_deg * (np.cos(turned) * p + np.sin(turned) * q) - picture["phase"]))
    elif picture["pattern"] == 2:
        pattern = np.where((np.floor(p / side) + np.floor(q / side)) % 2 < 1, 1.0, -1.0)
    light = np.repeat((picture["grey"] * (1 + picture["contrast"] * picture["over"] * pattern * inside))[..., None], 3, axis=2)
    *color, radius = picture["fixation"]
    light[np.hypot(right, up) <= radius] = color
    sx, sy, sensor = picture["sensor"]
    if sensor:
        light[((0.5 - sx * x) * width <= sensor) & ((0.5 - sy * y) * height <= sensor)] = picture["sensor_on"]
    return np.rint(255 * np.clip(light, 0, 1) ** (1 / picture["gamma"])).astype(np.uint8)
