"""Settings of the stimuli for a participant (section person_stimuli of a setup for electrodes), the usual protocols, and what makes settings unusable. No Qt in here.

Sizes and places are in degrees of the visual field, seen from the entered viewing distance. Contrast is that of Michelson around the grey: the brightest and the darkest place
are grey x (1 + contrast) and grey x (1 - contrast). Levels of sounds are in dB SPL, and need a calibration of the headphones or the speaker."""

from __future__ import annotations

import copy
import math

from . import world as world_
from .world import WORLD

NOTHING, GRATING, CHECKERBOARD = "none", "grating", "checkerboard"
PATTERNS = {CHECKERBOARD: "Checkerboard", GRATING: "Grating", NOTHING: "Only the grey"}
CIRCLE, SQUARE, FULL = "circle", "square", "full"
SHAPES = {CIRCLE: "Circle", SQUARE: "Square", FULL: "Whole screen"}
RANDOM, BLOCKS, ODDBALL, LISTED = "random", "blocks", "oddball", "listed"
ORDERS = {BLOCKS: "Each once, shuffled, then again", RANDOM: "Random, by their shares", ODDBALL: "Oddball: the first one is the standard", LISTED: "As in the list"}
GREY, STILL = "grey", "still"
BETWEEN = {GREY: "Grey", STILL: "The picture stands still"}
HEAD, ROOM = "head", "room"
FIXED = {ROOM: "In the room: it stays when the head turns", HEAD: "To the head: it turns along"}
EYES = {"both": "Both", "left": "Left only", "right": "Right only"}
DOTS = {"red": (1.0, 0.0, 0.0), "black": (0.0, 0.0, 0.0), "white": (1.0, 1.0, 1.0), "none": None}
CORNERS = {"none": "None", "lower left": "Lower left", "lower right": "Lower right", "upper left": "Upper left", "upper right": "Upper right"}
PULSES = {"none": "None: both channels have the sound", "right": "Right channel: a pulse with each event, no sound"}
TRIALS, WORLD_ = "trials", "world"
SHOWN = {TRIALS: "Pictures and sounds in trials", WORLD_: "Virtual reality, as for the mice"}
MOST_TRIALS = 20000
LOUDEST_DB = 100.0  # nobody can set the limit higher
FLASHES_HZ = (3.0, 60.0)  # can start a seizure in people with photosensitive epilepsy

CONDITION: dict = {
    "name": "", "pattern": CHECKERBOARD,
    "contrast": 1.0,  # 0 to 1
    "check_deg": 1.0,  # side of a check
    "cycles_per_deg": 1.0, "direction_deg": 0.0,  # of a grating: 0 moves to the right, 90 up
    "drift_hz": 0.0, "reversal_hz": 0.0,  # reversals per second: black and white change places
    "shape": CIRCLE, "size_deg": 10.0, "inner_deg": 0.0,  # diameter or side; that of a hole in the middle
    "right_deg": 0.0, "up_deg": 0.0,  # of its middle, from the fixation dot
    "tone_hz": 0.0, "tone_ms": 50.0, "level_db": 65.0,  # a sound at its start. 0 Hz: none
    "share": 1.0}  # how often it comes, with the random order and among the rare ones of an oddball

PERSON_STIMULI: dict = {
    "show": TRIALS,  # or the virtual reality of the mice for a participant: `world`, engine/person/world.py
    "world": copy.deepcopy(WORLD),
    "protocol": "Checkerboard",  # its name in the files
    "conditions": [{**CONDITION, "name": "reversal", "size_deg": 53.0, "check_deg": 3.0}],
    "trial_s": [2.0, 4.0],  # drawn between these two, for each trial
    "gap_s": [0.0, 0.0],
    "turn_over": True,  # black and white change places with each trial. Without a gap this is a reversing checkerboard
    "between": GREY,  # or still: the picture of the trial before stands still
    "trials": 200,
    "order": BLOCKS,
    "standards_between": 5,  # at least so many before the next rare one
    "rare": 0.1,  # share of the rare ones
    "block": 0, "break_s": 20.0,  # after so many trials there is a break. 0: none
    "first_after_s": 5.0,
    "seed": 0,  # 0: another order each time; it is in the files
    "grey": 0.5,  # luminance between two, as a part of the brightest
    "dot": "red", "dot_deg": 0.3,  # to look at
    "with_recording": True,  # starts with a recording
    "ends_recording": True,  # and ends it after the last trial
    "stream": "",  # name of a marker stream of the Lab Streaming Layer that pyRIS gives for other programs. Empty: none
    "screen": {
        "monitor": 0,  # number of the screen of the PC, 1 is the first. 0: not entered
        "width_cm": None, "height_cm": None,  # of the picture, measured
        "distance_cm": None,  # from the eyes to the screen
        "eye_right_cm": 0.0, "eye_up_cm": 0.0,  # of the place straight ahead of the eyes, from the middle of the picture
        "gamma": 2.2,  # luminance = value ^ gamma. 1: the screen is linear by itself
        "brightest_cd_m2": 0.0,  # as measured; only for the files. 0: not measured
        "sensor": "none", "sensor_cm": 2.0},  # a field for a light sensor: white from the start of each trial, black from its end
    "headset": {
        "fixed": ROOM, "eyes": "both",
        "distance_m": 2.0,  # how far away the picture seems. 0: without end
        "gamma": 2.2},
    "sound": {
        "device": "",  # part of its name. Empty: the usual one of the PC
        "full_scale_db": None,  # what a tone at the largest value has at the ear, measured
        "limit_db": 85.0,  # nothing louder is played
        "ramp_ms": 5.0,
        "pulse": "none", "pulse_ms": 10.0},  # for an input of the amplifier
}
SIMULATED_SCREEN = {"width_cm": 53.0, "height_cm": 30.0, "distance_cm": 60.0}


def _tone(name: str, hz: float, **more) -> dict:
    return {**CONDITION, "name": name, "pattern": NOTHING, "tone_hz": hz, **more}


# What is usual. Each one replaces the conditions and the times, not the screen
PROTOCOLS: dict = {
    "Checkerboard": {k: PERSON_STIMULI[k] for k in ("conditions", "trial_s", "gap_s", "turn_over", "between", "trials", "order")},
    "Checkerboard, twice a second": {"conditions": [{**CONDITION, "name": "large checks", "size_deg": 15.0, "check_deg": 1.0}], "trial_s": [0.5, 0.5], "gap_s": [0.0, 0.0], "turn_over": True, "between": GREY,
                                     "trials": 200, "order": BLOCKS},
    "Left and right half": {"conditions": [{**CONDITION, "name": n, "shape": CIRCLE, "size_deg": 8.0, "right_deg": x} for n, x in (("left", -7.0), ("right", 7.0))], "trial_s": [0.5, 0.5],
                            "gap_s": [0.8, 1.2], "turn_over": False, "between": GREY, "trials": 200, "order": BLOCKS},
    "Gratings, contrast": {"conditions": [{**CONDITION, "name": f"{c:.0%}", "pattern": GRATING, "contrast": c, "cycles_per_deg": 2.0, "drift_hz": 2.0} for c in (0.05, 0.1, 0.2, 0.4, 0.8)],
                           "trial_s": [0.5, 0.5], "gap_s": [1.0, 1.5], "turn_over": False, "between": GREY, "trials": 250, "order": BLOCKS},
    "Movement with halts": {"conditions": [{**CONDITION, "name": "moves", "pattern": GRATING, "shape": FULL, "cycles_per_deg": 0.1, "drift_hz": 1.0}], "trial_s": [10.0, 15.0], "gap_s": [0.5, 0.5],
                            "turn_over": False, "between": STILL, "trials": 60, "order": BLOCKS},
    "Sound oddball": {"conditions": [_tone("standard", 1000.0), _tone("deviant", 1200.0)], "trial_s": [0.05, 0.05], "gap_s": [0.45, 0.55], "turn_over": False, "between": GREY, "trials": 1000,
                      "order": ODDBALL, "standards_between": 5, "rare": 0.1},
    "Visual oddball": {"conditions": [{**CONDITION, "name": "standard", "pattern": GRATING, "direction_deg": 0.0}, {**CONDITION, "name": "target", "pattern": GRATING, "direction_deg": 90.0}],
                       "trial_s": [0.2, 0.2], "gap_s": [0.9, 1.3], "turn_over": False, "between": GREY, "trials": 400, "order": ODDBALL, "standards_between": 2, "rare": 0.2},
}


def with_protocol(settings: dict, name: str) -> dict:
    """The settings with one of PROTOCOLS."""
    return {**copy.deepcopy(settings), "protocol": name, **copy.deepcopy(PROTOCOLS[name])}


def _number(value, words: str, low: float, high: float) -> float:
    ok = type(value) in (int, float) and math.isfinite(value) and low <= value <= high
    if not ok:
        raise ValueError(f"{words} has to be between {low:g} and {high:g}.")
    return float(value)


def _of(value, all_, words: str) -> None:
    if value not in all_:
        raise ValueError(f"{words}: there is no {value!r}.")


def _range(value, words: str, least: float) -> None:
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f"{words} needs a shortest and a longest value.")
    _number(value[1], f"{words}, longest,", _number(value[0], f"{words}, shortest,", least, 3600), 3600)


def check(s: dict) -> None:
    """ValueError with the reason when these settings cannot be used."""
    _of(s["show"], SHOWN, "What is shown")
    if s["show"] == WORLD_:
        world_.check(s["world"])
        if s["world"]["reward"]["tone_hz"] and s["world"]["reward"]["level_db"] > s["sound"]["limit_db"]:
            raise ValueError(f"The tone at the target is above the limit of {s['sound']['limit_db']:g} dB (Sound, Not louder than).")
    _range(s["trial_s"], "The duration of a trial", 0.02)
    _range(s["gap_s"], "The time between two trials", 0.0)
    for key, all_, words in (("order", ORDERS, "Order"), ("between", BETWEEN, "Between two trials"), ("dot", DOTS, "Fixation dot")):
        _of(s[key], all_, words)
    for key, low, high, words in (("trials", 1, MOST_TRIALS, "The number of trials"), ("standards_between", 0, 100, "The number of standards before a rare one"), ("block", 0, MOST_TRIALS, "The trials until a break"),
                                  ("seed", 0, 10 ** 9, "The number for the order")):
        if type(s[key]) is not int:
            raise ValueError(f"{words} has to be a whole number.")
        _number(s[key], words, low, high)
    for key, low, high, words in (("rare", 0.0, 0.5, "The share of the rare ones"), ("break_s", 0, 3600, "The break"), ("first_after_s", 0, 3600, "The time before the first trial"),
                                  ("grey", 0.0, 1.0, "The grey"), ("dot_deg", 0.02, 10, "The size of the fixation dot")):
        _number(s[key], words, low, high)
    if not isinstance(s["conditions"], list) or not s["conditions"]:
        raise ValueError("There is no condition.")
    names = [str(c.get("name", "")).strip() for c in s["conditions"]]
    if not all(names) or len(set(names)) < len(names):
        raise ValueError("Each condition needs a name of its own: it is written into the files with each trial.")
    for c, name in zip(s["conditions"], names):
        _condition({**CONDITION, **c}, name, s)
    if s["order"] == ODDBALL:
        if len(names) < 2:
            raise ValueError("An oddball needs two conditions: the first one is the standard, the others are rare.")
        if s["rare"] * (s["standards_between"] + 1) > 1:
            raise ValueError(f"With {s['standards_between']} standards before each rare one, at most {1 / (s['standards_between'] + 1):.0%} of the trials can be rare.")
    if s["order"] == RANDOM and not sum(float(c.get("share", 1.0)) for c in s["conditions"]):
        raise ValueError("All shares are 0.")
    sc, h, so = s["screen"], s["headset"], s["sound"]
    for key, words, low, high in (("width_cm", "The width of the picture", 1, 2000), ("height_cm", "The height of the picture", 1, 2000), ("distance_cm", "The viewing distance", 5, 5000)):
        if sc[key] is not None:
            _number(sc[key], words, low, high)
    _number(sc["eye_right_cm"], "The place of the eyes", -1000, 1000)
    _number(sc["eye_up_cm"], "The height of the eyes", -1000, 1000)
    _number(sc["brightest_cd_m2"], "The brightest luminance", 0, 100000)
    _number(sc["sensor_cm"], "The field for the light sensor", 0.1, 50)
    _of(sc["sensor"], CORNERS, "Field for the light sensor")
    for part, words in ((sc, "screen"), (h, "headset")):
        _number(part["gamma"], f"The gamma of the {words}", 0.5, 4)
    _of(h["fixed"], FIXED, "Headset")
    _of(h["eyes"], EYES, "Headset")
    _number(h["distance_m"], "The distance of the picture in the headset", 0, 100)
    _of(so["pulse"], PULSES, "Pulse in the sound")
    _number(so["pulse_ms"], "The pulse in the sound", 1, 1000)
    _number(so["ramp_ms"], "Rise and fall of a sound", 0, 1000)
    _number(so["limit_db"], "The limit for the level of sounds", 0, LOUDEST_DB)
    if so["full_scale_db"] is not None:
        _number(so["full_scale_db"], "The level at the largest value", 20, 160)


def _condition(c: dict, name: str, s: dict) -> None:
    if unknown := set(c) - set(CONDITION):
        raise ValueError(f"{name}: {', '.join(sorted(unknown))} is not known.")
    _of(c["pattern"], PATTERNS, name)
    _of(c["shape"], SHAPES, name)
    for key, words, low, high in (("contrast", "the contrast", 0, 1), ("check_deg", "the size of a check", 0.02, 90), ("cycles_per_deg", "the cycles per degree", 0, 60), ("direction_deg", "the direction", -360, 360),
                                  ("drift_hz", "the movement", -100, 100), ("reversal_hz", "the reversals", 0, 100), ("size_deg", "the size", 0.05, 180), ("inner_deg", "the hole", 0, 180),
                                  ("right_deg", "the place", -90, 90), ("up_deg", "the place", -90, 90), ("tone_ms", "the length of the sound", 1, 60000), ("share", "the share", 0, 1000)):
        _number(c[key], f"{name}: {words}", low, high)
    if c["pattern"] != NOTHING and s["grey"] * (1 + c["contrast"]) > 1 + 1e-9:
        raise ValueError(f"{name}: with this grey the contrast can be {1 / s['grey'] - 1:.0%} at most, because the screen cannot be brighter than its brightest.")
    if c["tone_hz"]:
        _number(c["tone_hz"], f"{name}: the tone", 20, 20000)
        if 2 * float(s["sound"]["ramp_ms"]) > float(c["tone_ms"]):
            raise ValueError(f"{name}: the sound is too short to rise and fall that slowly.")
        if float(c["tone_ms"]) / 1000 > float(s["trial_s"][0]) + float(s["gap_s"][0]):
            raise ValueError(f"{name}: the next trial can begin before the sound ends.")
        if _number(c["level_db"], f"{name}: the level of the sound", -20, 160) > s["sound"]["limit_db"]:
            raise ValueError(f"{name}: {c['level_db']:g} dB is above the limit of {s['sound']['limit_db']:g} dB (Sound, Not louder than).")


def screen_of(s: dict, simulated: bool) -> dict:
    """The measures of the screen. ValueError if one is missing: a size in degrees would be wrong without it."""
    out = dict(s["screen"])
    words = {"width_cm": "width of the picture", "height_cm": "height of the picture", "distance_cm": "viewing distance"}
    if missing := [w for k, w in words.items() if out[k] is None and not simulated]:
        raise ValueError(f"Not entered yet: {', '.join(missing)}. Measure it at the screen.")
    return {k: SIMULATED_SCREEN[k] if v is None and k in SIMULATED_SCREEN else v for k, v in out.items()}


def amplitude(c: dict, sound: dict, simulated: bool = False) -> float:
    """Of the tone of a condition, 0 to 1. ValueError if it cannot be given at that level."""
    full = 100.0 if sound["full_scale_db"] is None and simulated else sound["full_scale_db"]
    if full is None:
        raise ValueError("Not entered yet: the level of a tone at the largest value (Sound, Level at full scale). Measure it at the ear, beginning quietly.")
    a = 10 ** ((float(c["level_db"]) - float(full)) / 20)
    if a > 1 or float(c["level_db"]) > float(sound["limit_db"]):
        raise ValueError(f"{c['name']}: {c['level_db']:g} dB is more than can be given ({min(float(full), float(sound['limit_db'])):g} dB).")
    return a


def cautions(s: dict) -> list[str]:
    """What somebody has to know before a person sees it."""
    if s["show"] == WORLD_:
        return world_.cautions(s["world"])
    low, high = FLASHES_HZ
    longest = float(s["trial_s"][0]) + float(s["gap_s"][0])

    def flashes(c):
        rates = [c["reversal_hz"], abs(c["drift_hz"]), 1 / longest if s["turn_over"] or s["gap_s"][1] else 0.0]
        return c["pattern"] != NOTHING and c["contrast"] >= 0.1 and any(low <= r <= high for r in rates)
    if any(flashes({**CONDITION, **c}) for c in s["conditions"]):
        return [f"It flickers between {low:g} and {high:g} Hz. That can start a seizure in anybody with photosensitive epilepsy: ask before."]
    return []
