"""The virtual reality of the mice for a participant: which of its stimuli, how large, and what moves them. Settings and what makes them unusable. No Qt in here.

The scenes, their patterns and their options are those of engine/vr/, seen from the eyes of the person: straight through a flat screen at the viewing distance, or by each eye in a headset. So every wall,
stripe and dot has the same angles in the visual field as for a mouse in the middle of its screen. Lengths are in the units of the old programs, as there. A unit is so long that the floor is at the
feet of the person, or as entered. In the place of the ball and the VR controller comes the person: the headset knows where the head is and where it looks (walk.py)."""

from __future__ import annotations

import copy
import math

from ..vr import settings as vr_settings
from ..vr.settings import FOLLOWS, IN_CONDITION, ON_DISPLAYS, VR
from ..vr.tunnels import LFMTunnel, Tunnel2D

WORDS = {"tunnel": "Tunnel", "tunnel_2d": "2D tunnel", "lfm": "LFM tunnel", "gratings": "Gratings all around", "patches": "Grating patches", "wall_patches": "Patches on the walls",
         "sparse_noise": "Sparse noise", "stripes": "Stripes on a screen", "screen_gratings": "Gratings on a screen"}
WALK, LEAN, STICK, STEADY, REPLAY = "walk", "lean", "stick", "steady", "replay"
MOVED_BY = {WALK: "The participant walks", LEAN: "The participant leans", STICK: "The participant moves the thumbstick", STEADY: "By itself, steadily", REPLAY: "As recorded before (open loop)"}
NEEDS_HEADSET = (WALK, LEAN, STICK)
EYE = {"tunnel": 4.0, "tunnel_2d": Tunnel2D.EYE, "lfm": LFMTunnel.EYE, "wall_patches": 2.0}  # units above the floor
LONGEST_MIN = 180.0


def _of_mouse() -> dict:
    """The options of each stimulus, without the voltages with which a mouse setup says what happens."""
    out = copy.deepcopy({k: VR[k] for k in vr_settings.STIMULI})
    for key in ("units_per_volt", "right_deg_per_volt", "turn_input", "reward_line", "outputs"):
        del out["tunnel_2d"][key]
    for key in ("units_per_volt", "trigger_input", "ready_line"):
        del out["lfm"][key]
    for kind in ("lfm", *IN_CONDITION):
        for c in out[kind]["conditions"]:
            del c["volts"]
    del out["stripes"]["cm_per_volt"]
    out["stripes"]["cm_per_m"] = 25.0  # way on the glass for each metre; negative: backwards
    return out


WORLD: dict = {
    "stimulus": "tunnel",
    "minutes": 5.0,  # then it ends. The sparse noise has a duration of its own
    "by": WALK,
    "gain": 1.0,  # visual flow for the way of the person; 1: as in a real room
    "speed_m_s": 1.0,  # steadily, or the fastest with leaning and the thumbstick
    "lean_rest_cm": 4.0, "lean_full_cm": 15.0,  # the head so far from where it was at the start: nothing moves yet; the fastest
    "replay": "",  # file ..._walk.csv of a recording
    "eye_height_m": 1.6,  # of the person, for the size of the world
    "unit_m": 0.0,  # length of a unit. 0: so that the floor is at the feet
    "look_deg": 0.0,  # flat screen: it shows what is so far to the right of straight ahead
    "room_m": 2.0,  # farther from the start the world is replaced by grey
    "background": 105,  # grey value, 0 to 255, where a stimulus has nothing
    "panel_width_m": 2.4, "panel_height_m": 1.35,  # of the screen that hangs in the headset for stripes and screen_gratings
    "mismatch": {  # the visual flow stops although the person moves. In the LFM tunnel its patches come at these times
        "on": False,
        "mean_interval_s": 15.0, "range_s": 10.0,  # from the end of one to the next: drawn between mean - range and mean + range
        "durations_s": [1.0],  # one of them is drawn each time
        "flow_left": 0.0,  # 0 stops the flow, 0.5 halves it
        "turning": False,  # turning the head moves nothing either
        "only_moving": True, "moving_m_s": 0.2},  # one that is due waits until the person moves so fast
    "flow_gain": {"on": False, "factors": [0.5, 1.0, 2.0], "mean_interval_s": 60.0, "range_s": 20.0},  # times `gain`, in random order, each once before the first comes again
    "reward": {"tone_hz": 0.0, "tone_ms": 200.0, "level_db": 65.0},  # a sound when the target of the 2D tunnel is reached. 0 Hz: none
    **_of_mouse(),
}


def follows(w: dict) -> bool:
    """Does it move with the person?"""
    return w["stimulus"] in FOLLOWS


def unit_m(w: dict) -> float:
    if float(w["unit_m"]):
        return float(w["unit_m"])
    return float(w["eye_height_m"]) / EYE.get(w["stimulus"], EYE["tunnel"])


def _number(value, words: str, low: float, high: float) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{words} has to be between {low:g} and {high:g}.")
    return float(value)


def _as_mouse(w: dict) -> dict:
    """The same as settings of a VR setup for mice, for its check."""
    cfg = copy.deepcopy(VR)
    for kind in vr_settings.STIMULI:
        cfg[kind].update({k: copy.deepcopy(v) for k, v in w[kind].items() if k != "cm_per_m"})
    cfg["screen"].update(shape="flat" if w["stimulus"] in ON_DISPLAYS else "ring", background=w["background"])
    cfg["stimulus"] = w["stimulus"]
    return cfg


def check(w: dict) -> None:
    """ValueError with the reason when these settings cannot be used."""
    if w["stimulus"] not in WORDS:
        raise ValueError(f"There is no stimulus {w['stimulus']!r}.")
    if w["by"] not in MOVED_BY:
        raise ValueError(f"What moves the world: there is no {w['by']!r}.")
    for key, words, low, high in (("minutes", "The duration", 0.05, LONGEST_MIN), ("gain", "The gain of the visual flow", -20, 20), ("speed_m_s", "The speed", 0, 10), ("lean_rest_cm", "Leaning without movement", 0, 50),
                                  ("lean_full_cm", "Leaning for the fastest movement", 1, 100), ("eye_height_m", "The height of the eyes", 0.3, 2.5), ("unit_m", "The length of a unit", 0, 100),
                                  ("look_deg", "The direction of the screen", -180, 180), ("room_m", "The free space around the start", 0.2, 50), ("background", "The grey of the background", 0, 255),
                                  ("panel_width_m", "The width of the screen in the headset", 0.05, 50), ("panel_height_m", "The height of the screen in the headset", 0.05, 50)):
        _number(w[key], words, low, high)
    if w["lean_full_cm"] <= w["lean_rest_cm"]:
        raise ValueError("Leaning: the fastest movement needs a longer way than none.")
    _number(w["stripes"]["cm_per_m"], "The way of the stripes per metre", -1000, 1000)
    m, g, r = w["mismatch"], w["flow_gain"], w["reward"]
    for part, words in ((m, "a mismatch"), (g, "a change of the gain")):
        _number(part["range_s"], f"The spread of the time until {words}", 0, _number(part["mean_interval_s"], f"The mean time until {words}", 0.5, 3600))
    for values, words, low, high in ((m["durations_s"], "The duration of a mismatch", 0.02, 3600), (g["factors"], "A factor of the visual flow", 0, 10)):
        if not isinstance(values, list) or not values:
            raise ValueError(f"{words} is missing.")
        for value in values:
            _number(value, words, low, high)
    _number(m["flow_left"], "What a mismatch leaves of the visual flow", 0, 10)
    _number(m["moving_m_s"], "The speed from which the participant moves", 0.01, 5)
    if r["tone_hz"]:
        _number(r["tone_hz"], "The tone at the target", 20, 20000)
        _number(r["tone_ms"], "The tone at the target, its length", 10, 5000)
        _number(r["level_db"], "The tone at the target, its level", -20, 160)
    cfg, patches = _as_mouse(w), w["lfm"]["conditions"]
    if cfg["screen"]["shape"] == "flat":
        cfg["screen"]["flat"] = dict(VR["simulation"]["flat"])
    if not isinstance(patches, list) or not patches:
        raise ValueError("LFM tunnel: there is no patch.")
    for c in patches:  # one by one: there they need different voltages
        vr_settings.check({**cfg, "lfm": {**cfg["lfm"], "conditions": [{**c, "volts": 1.0}]}})


def refused(w: dict, knows_where: bool) -> str:
    """Why this screen cannot show it. knows_where: a headset, or a simulated person."""
    if follows(w) and w["by"] in NEEDS_HEADSET and not knows_where:
        return "A flat screen does not know where the participant is. Use a headset, or let the world move by itself or as recorded before."
    return ""


def cautions(w: dict) -> list[str]:
    """What somebody has to know before a person sees it."""
    out, kind = [], w["stimulus"]
    if kind in IN_CONDITION and any(3 <= abs(float(c.get("temporal_frequency_hz", w[kind]["temporal_frequency_hz"]))) <= 60 for c in w[kind]["conditions"]) or kind == "sparse_noise" and w[kind]["frame_s"] <= 1 / 3:
        out.append("It flickers between 3 and 60 Hz. That can start a seizure in anybody with photosensitive epilepsy: ask before.")
    if w["by"] == WALK and kind in ("tunnel_2d", "lfm"):
        units = 2 * w["room_m"] * abs(w["gain"]) / unit_m(w)  # from one end of the free space to the other
        if kind == "tunnel_2d" and units < w[kind]["length"] - Tunnel2D.NEAR:
            out.append(f"The target is {(w[kind]['length'] - Tunnel2D.NEAR) * unit_m(w) / abs(w['gain'] or 1):.1f} m away, more than the free space allows: enter a shorter tunnel, a higher gain or shorter units.")
        elif kind == "lfm" and w["mismatch"]["on"] and units < max(w[kind]["next_after"], w[kind]["far"] + LFMTunnel.HALF_WIDTH) and any(c["wall"] != "none" for c in w[kind]["conditions"]):
            out.append("In this free space the participant cannot walk far enough for the wall to be whole again: after the first patch no other mismatch comes. Leaning or the thumbstick has no such limit.")
    if follows(w):
        out.append("What moves around a participant can make them dizzy or fall, above all when it stops or does not fit their own movement: stay beside them, or let them sit.")
    return out


def condition_name(kind: str, c: dict) -> str:
    """In the events of the recording."""
    from ..vr.tunnels import words
    if kind == "lfm":
        return "mismatch" if c["wall"] == "none" else f"mismatch {words(c)}"
    first = f"{c['wall']} wall{'s' if c['wall'] == 'both' else ''}" if kind == "wall_patches" else f"{c['direction_deg']:g}°"
    return ", ".join([first, *(f"{k.removesuffix('_hz').removesuffix('_deg').replace('_', ' ')} {v:g}" for k, v in c.items() if k not in ("wall", "direction_deg"))])
