"""Defaults of a setup with the virtual reality, each with its explanation, and what makes settings unusable."""

from __future__ import annotations

import math

from ...drivers import is_simulated
from ..triggers.share import SHARE

STIMULI = ("tunnel", "tunnel_2d", "lfm", "gratings", "patches", "wall_patches", "sparse_noise", "stripes", "screen_gratings")
FOLLOWS = ("tunnel", "tunnel_2d", "lfm", "stripes")  # they move with the visual flow; the others come one after the other, with a marker
ON_RING = ("tunnel_2d", "lfm", "wall_patches", "sparse_noise")  # only for the toroidal screen
ON_DISPLAYS = ("stripes", "screen_gratings")  # drawn on the glass of two flat displays, whatever the place of the eye
CALIBRATION = "calibration"  # the calibration image: shown like a stimulus, but never chosen as one, so that no recording or profile begins with it
LONGEST_S = 3600.0
LEAST, MOST = 5, 60  # size of a dot of the sparse noise


def _directions() -> list[dict]:
    """The eight of movgrating_VR.py and of movgratings_main.py (VR_HAS), with their voltages."""
    volts = {0: 3.5, 45: 4.0, 90: 4.5, 135: 5.0, 180: 1.5, 225: 2.0, 270: 2.5, 315: 3.0}
    return [{"direction_deg": d, "volts": v} for d, v in volts.items()]


VR: dict = {
    "traces": dict(SHARE),  # what other computers may take for triggers: engine/triggers/share.py
    "rig": {},  # title, engine, computers, ready: see pyris/rigs.py
    "hardware": {"vr_screen": "simulated", "vr_position": "simulated", "vr_marker": "simulated"},
    # The picture on the projector. The ring in it is what the spherical mirror throws onto the toroidal screen.
    "screen": {
        "shape": "ring",  # ring | flat: two flat displays that meet in a V ahead of the animal
        "monitor": 0,  # number of the projector among the screens of the PC, 1 is the first; 0: not entered
        "inner_radius": 0.245,  # of the ring, in halves of the picture's height. These two as in VR_core.py
        "outer_radius": 0.98,
        "centre_x": 0.0,  # of the ring, from the middle of the picture, in halves of its height; right and up are positive
        "centre_y": 0.0,
        "turn_deg": 0.0,  # counterclockwise
        # The whole picture, as its image needs it: turned about the middle of the ring, or each of two flat displays about its own middle
        "rotate_deg": 0,  # 0 | 90 | 180 | 270, clockwise. After it was mirrored
        "mirrored": False,  # left and right exchanged
        # Two flat displays. All in cm and measured at the setup; empty: not entered, and nothing is shown on real displays
        "left_monitor": None,  # their numbers among the screens of the PC, left and right as the animal sees them
        "right_monitor": None,  # empty if the graphics card gives both as one wide screen
        "flat": {"width_cm": None,  # of the visible part of one display
                 "height_cm": None,
                 "angle_deg": None,  # between the two; 180: one flat wall
                 "distance_cm": None,  # from the eye straight ahead to the edge where they meet
                 "eye_height_cm": None,  # above the lower edge of the visible part
                 "gap_cm": None},  # not visible where they meet: the two frames
        "background": 105,  # grey value (0..255) where a stimulus has nothing, for example behind the animal
        "margin_ms": 5.0,  # the position is read this long before the projector takes the next picture
    },
    "position": {
        "input": "",  # visual flow from the VR controller, for example Dev1/ai0
        "terminal": "RSE",
        "units_per_volt": 0.4,  # the tunnel is 12 units wide, its stripes repeat every 5
        "dead_band_v": 0.05,  # a smaller change from picture to picture is noise of the input
        "keep_small_changes": True,  # they count once they have added up to it, so that slow running is seen. False: they are dropped
    },
    "marker": {"lines": []},  # analog outputs that tell the auxiliary recorder which stimulus is shown, for example [Dev1/ao0]
    "stimulus": "tunnel",  # tunnel | tunnel_2d | lfm | gratings | patches | wall_patches | sparse_noise, and for two flat displays also stripes | screen_gratings
    # For the auxiliary recorder on this computer, which makes the .vrd file beside a recording from it: see runs.py
    "stimulus_file": "data/vr_stimulus.json",
    "tunnel": {"half_width": 6.0, "height": 12.0, "period": 5.0},
    # The tunnel with an end, in which the mouse also turns: automated_tunnel_2d.py. 8 units wide; the mouse can go 2 to each side of the middle
    "tunnel_2d": {
        "length": 20.0,  # from the start to the target, at least 3. While the tunnel is on the screen the value follows `training`
        # The tunnel becomes longer when the mouse gets its rewards faster than this, as RewardController.vi made it: see tunnels.Training
        "training": {"on": True, "interval_s": 26.0,  # from one reward to the next, wanted
                     "every": 4,  # rewards; their mean interval counts
                     "longest": 100.0},
        "units_per_volt": -0.2,  # of the visual flow: here the old program has the other sign than in the endless tunnel
        "right_deg_per_volt": 0.1,  # of the turning; negative: to the left
        "turn_input": "",  # turning from the VR controller, for example Dev1/ai1; on the board of position.input
        "pause_s": 2.0,  # grey after the target was reached, then the next run begins
        "reward_line": "",  # digital output, on for one picture when the target is reached, for example Dev1/port0/line0
        # The view turns at once by so many degrees, to the left or right at random, once in a run
        "perturbation": {"on": False, "degrees": 30.0, "from": 0.2, "to": 0.8,  # where: parts of the length
                         "probability": 1.0},  # in how many of the runs. The old settings say 0.8, but it came in every run
        # Analog outputs for the auxiliary recorder, all 0 to 5 V, or empty. heading: 2.5 V is straight ahead, 5 V 180 degrees to the left. along: 5 V at the target.
        # across: 2.5 V in the middle, 1.25 V per unit to the right. perturbation: 2.5 V, for one picture 0 V when turned to the left, 5 V to the right
        "outputs": {"heading": "", "along": "", "across": "", "perturbation": ""},
    },
    # Local feedback mismatch: lfmVR.py. Walls 6 units apart and 4 high with a random pattern. A voltage makes a patch of a wall stand still for the mouse
    "lfm": {
        "units_per_volt": 0.45,
        "trigger_input": "",  # which patch, and for how long: from the VR controller, for example Dev1/ai2; on the board of position.input
        "ready_line": "",  # digital output, on while the next patch can come, for example Dev1/port0/line0
        "near": -1.0,  # a patch reaches from here to there, ahead of the mouse
        "far": 14.0,
        "next_after": 36.0,  # units from the beginning of one patch until the next can come: the wall is whole again behind the mouse
        # volts: of trigger_input. wall: left | right | none (the VR controller stops the whole visual flow). low, high: above the floor, the eye is at 2.
        # The sizes of lfmVR_Size_RJ.py are entered in the same way
        "conditions": [{"volts": 1.0, "wall": "none", "low": 0.0, "high": 4.0},
                       {"volts": 2.0, "wall": "left", "low": 2.0, "high": 4.0}, {"volts": 3.0, "wall": "left", "low": 0.0, "high": 2.0},
                       {"volts": 4.0, "wall": "right", "low": 2.0, "high": 4.0}, {"volts": 5.0, "wall": "right", "low": 0.0, "high": 2.0}],
    },
    # Gratings on the wall of a cylinder around the animal, 270 degrees; patches: round pieces of a plane.
    # conditions: one is shown each time. Any of the values above it can be different in a condition. volts: one number, or one per marker line
    "gratings": {
        "spatial_frequency": 15.0,  # stripes along the 270 degrees when they are upright
        "temporal_frequency_hz": 2.23,
        "blank": 157,  # grey value between two gratings
        "standing_between": False,  # the next grating stands still between two, instead of the grey
        "stimulus_s": [4.0, 8.0],  # drawn between these two
        "gap_s": [3.0, 6.0],
        "order": "random",  # random | blocks: each condition once before any comes again
        "conditions": _directions(),
    },
    "patches": {
        "spatial_frequency": 2.0,  # stripes per unit; the plane is 3 units away
        "temporal_frequency_hz": 5.0,
        "right_deg": -45.0,  # where the patch is; left is negative
        "up_deg": 0.0,
        "radius": 1.0,  # in units: 1 is 18 degrees
        "blank": 105,
        "standing_between": False,
        "stimulus_s": [2.0, 3.0],
        "gap_s": [2.0, 3.0],
        "order": "blocks",
        "conditions": [{"direction_deg": d, "volts": v} for d, v in ((0, 1.0), (90, 2.0), (180, 3.0), (270, 4.0))],
    },
    # Gratings on the walls beside the animal, 3.5 units away: movpatch_VR.py. The places of the patches are grey between two, all else is black.
    # near, far: ahead of the animal; low, high: above the floor, the eye is at 2. Any of them can be different in a condition. wall: left | right | both
    "wall_patches": {
        "near": -1.0, "far": 14.0, "low": 0.0, "high": 4.0,
        "spatial_frequency": 8.904,  # stripes over the length of a patch
        "over_height": -0.4365,  # and over its height: they lean a little
        "temporal_frequency_hz": 1.273,  # towards the animal
        "blank": 157,
        "standing_between": False,
        "stimulus_s": [5.0, 7.0],
        "gap_s": [3.0, 5.0],
        "order": "random",
        "conditions": [{"volts": 1.0, "wall": "both", "near": -2.0, "far": 28.0},
                       {"volts": 2.0, "wall": "right", "low": 2.0}, {"volts": 3.0, "wall": "right", "high": 2.0},
                       {"volts": 4.0, "wall": "left", "low": 2.0}, {"volts": 5.0, "wall": "left", "high": 2.0}],
    },
    # Black and white dots on grey, all around: noise_VR.py. The marker outputs have 2 V for the first picture of each frame, + 1 V if the first dot of its
    # line in the .vrd file is white, + 0.5 V if the second is
    "sparse_noise": {
        "frame_s": 0.25,  # then come other dots
        "total_s": 590.0,  # then the screen is grey
        "size": 10,  # of a dot: 256 is the whole wall around the animal (270 degrees)
        "blank": 128,
    },
    # Two stimuli on the glass of flat displays, as VR_HAS draws them on rig1-wf-1c-4x: evenly spaced for a ruler, not for the eye. The values are
    # those of VR_HAS, measured on the pictures that it draws.
    # stripes: upright, over the whole height; they move away from the edge where the displays meet when the animal runs forward
    "stripes": {"period_cm": 5.4,  # from one stripe to the next: 4 over a display 21.6 cm wide
                "cm_per_volt": 0.754},  # way on the glass for each volt of the visual flow; negative: backwards
    # one grating over both displays. direction_deg: 0 moves down, 90 to the left, 180 up, 270 to the right
    "screen_gratings": {
        "spatial_frequency": 4.0,  # stripes over the width of one display when they are upright
        "same_over_height": True,  # as many over its height when they lie, so oblique ones are at 45 degrees only on a square display.
                                   # False: the same distance in all directions
        "temporal_frequency_hz": 3.73,
        "blank": 128,
        "standing_between": False,
        "stimulus_s": [4.0, 8.0],
        "gap_s": [3.0, 6.0],
        "order": "random",
        "conditions": _directions(),
    },
    "own_gratings": False,  # several setups in one window: each has its own order and settings of gratings and patches. False: all show the same at once
    "session_info": {},
    "display": {"page_names": False},
    "simulation": {"refresh_hz": 60.0,
                   # for what is not entered, only with simulated displays: not those of any setup
                   "flat": {"width_cm": 50.0, "height_cm": 30.0, "angle_deg": 90.0, "distance_cm": 25.0, "eye_height_cm": 15.0, "gap_cm": 1.0}},
}

IN_CONDITION = {"gratings": ("direction_deg", "volts", "spatial_frequency", "temporal_frequency_hz"),
                "screen_gratings": ("direction_deg", "volts", "spatial_frequency", "temporal_frequency_hz"),
                "patches": ("direction_deg", "volts", "spatial_frequency", "temporal_frequency_hz", "right_deg", "up_deg", "radius"),
                "wall_patches": ("wall", "volts", "near", "far", "low", "high", "spatial_frequency", "over_height", "temporal_frequency_hz")}


def volts_of(condition: dict, lines: int) -> list[float]:
    """For each marker line."""
    v = condition.get("volts", 0.0)
    return [float(x) for x in v] if isinstance(v, list) else [float(v)] * lines


def inputs(cfg: dict) -> dict:
    """name: line of the analog inputs that are entered; position is always there."""
    more = {"turn": cfg["tunnel_2d"]["turn_input"], "trigger": cfg["lfm"]["trigger_input"]}
    return {"position": str(cfg["position"]["input"]), **{k: str(v) for k, v in more.items() if v}}


def analog_lines(cfg: dict) -> list[str]:
    """Outputs of all stimuli, each once. Only one stimulus is shown at a time, so they can share a line."""
    lines = [*cfg["marker"]["lines"], *cfg["tunnel_2d"]["outputs"].values()]
    return list({key_of(x): str(x) for x in reversed(lines) if x}.values())[::-1]


def digital_lines(cfg: dict) -> list[str]:
    return list({key_of(x): str(x) for x in (cfg["tunnel_2d"]["reward_line"], cfg["lfm"]["ready_line"]) if x}.values())


def key_of(line) -> str:
    """The same for every way to write a line."""
    return str(line).strip("/").lower()


def _number(value, what: str, low: float, high: float) -> None:
    try:
        ok = low <= float(value) <= high
    except (TypeError, ValueError):
        ok = False
    if not ok:
        raise ValueError(f"{what} has to be between {low:g} and {high:g}.")


def _grating(c: dict, words: str) -> None:
    _number(c["spatial_frequency"], f"{words}: the spatial frequency", 0, 200)
    _number(c["temporal_frequency_hz"], f"{words}: the temporal frequency", -100, 100)
    if "radius" in c:
        _number(c["radius"], f"{words}: the radius", 0.01, 100)
        _number(c["right_deg"], f"{words}: the place to the right", -180, 180)
        _number(c["up_deg"], f"{words}: the place upwards", -90, 90)


FLAT = {  # words, least, most
    "width_cm": ("the width of a display", 1, 500), "height_cm": ("the height of a display", 1, 500),
    "angle_deg": ("the angle between the displays", 10, 180), "distance_cm": ("the distance to the edge where they meet", 1, 500),
    "eye_height_cm": ("the height of the eye", 0, 500), "gap_cm": ("the gap where they meet", 0, 100)}


def measures_for(cfg: dict) -> tuple:
    """What has to be known of the flat displays for the chosen stimulus. On the glass the place of the eye does not matter."""
    if cfg["stimulus"] == "stripes":
        return ("width_cm",)
    if cfg["stimulus"] == "screen_gratings":
        return ("width_cm", "gap_cm") if cfg["screen_gratings"]["same_over_height"] else ("width_cm", "height_cm", "gap_cm")
    return tuple(FLAT)


def turned(screen: dict, how: str) -> dict:
    """rotate_deg and mirrored after the picture, as it is now, was turned "left" or "right" by 90 degrees or flipped: "across" exchanges left and
    right, "over" exchanges top and bottom."""
    deg, mirrored = int(screen["rotate_deg"]), bool(screen["mirrored"])
    if how in ("left", "right"):
        return {"rotate_deg": (deg + (90 if how == "right" else -90)) % 360, "mirrored": mirrored}
    return {"rotate_deg": ({"across": 0, "over": 180}[how] - deg) % 360, "mirrored": not mirrored}


def sees(cfg: dict) -> bool:
    """Is enough known of the screen to work out what the animal sees?"""
    if cfg["screen"]["shape"] == "ring":
        return True
    try:
        return None not in {k: v for k, v in flat_of(cfg).items() if k != "gap_cm"}.values()
    except ValueError:
        return False


def flat_of(cfg: dict) -> dict:
    """The place of the flat displays, None for what is not entered and not needed. ValueError if something is missing or cannot be."""
    given = dict(cfg["screen"]["flat"])
    if is_simulated(cfg, "vr_screen"):
        given = {k: cfg["simulation"]["flat"][k] if v is None else v for k, v in given.items()}
    if missing := [FLAT[k][0] for k in measures_for(cfg) if given[k] is None]:
        raise ValueError(f"Not entered yet: {', '.join(missing)}. Measure it at the setup.")
    given = {k: v for k, v in given.items() if v is not None}
    for key, value in given.items():
        words, low, high = FLAT[key]
        _number(value, words[0].upper() + words[1:], low, high)
    return {k: float(given[k]) if k in given else None for k in FLAT}


def check(cfg: dict) -> None:
    """ValueError with the reason when these settings cannot be used."""
    s, p, t = cfg["screen"], cfg["position"], cfg["tunnel"]
    if s["shape"] not in ("ring", "flat"):
        raise ValueError(f"There is no screen of the shape {s['shape']!r}.")
    if s["shape"] == "flat":
        flat_of(cfg)
    _number(s["inner_radius"], "The inner radius of the ring", 0, 3)
    _number(s["outer_radius"], "The outer radius of the ring", float(s["inner_radius"]) + 0.01, 4)
    _number(s["background"], "The grey of the background", 0, 255)
    if s["rotate_deg"] not in (0, 90, 180, 270):
        raise ValueError("The picture can be rotated by 0, 90, 180 or 270 degrees.")
    _number(s["margin_ms"], "The time before the next picture", 1, 50)
    _number(p["units_per_volt"], "The distance per volt", -1000, 1000)
    _number(p["dead_band_v"], "The noise of the input", 0, 1)
    for key, words in (("half_width", "Half the width of the tunnel"), ("height", "The height of the tunnel"),
                       ("period", "The length of a stripe in the tunnel")):
        _number(t[key], words, 0.01, 10000)
    if cfg["stimulus"] not in STIMULI:
        raise ValueError(f"There is no stimulus {cfg['stimulus']!r}.")
    if cfg["stimulus"] in ON_DISPLAYS and s["shape"] != "flat":
        raise ValueError("This stimulus is for two flat displays only.")
    if cfg["stimulus"] in ON_RING and s["shape"] != "ring":
        raise ValueError("This stimulus is for the toroidal screen only.")
    _check_tunnels(cfg)
    _number(cfg["stripes"]["period_cm"], "The distance of the stripes", 0.01, 1000)
    _number(cfg["stripes"]["cm_per_volt"], "The way of the stripes per volt", -1000, 1000)
    lines = cfg["marker"]["lines"]
    if not isinstance(lines, list) or len({str(x).lower() for x in lines}) < len(lines):
        raise ValueError("The marker lines have to be a list, each line once.")
    for kind, words in (("gratings", "Gratings"), ("patches", "Patches"), ("wall_patches", "Patches on the walls"), ("screen_gratings", "Gratings on the displays")):
        g = cfg[kind]
        _grating(g, words)
        _number(g["blank"], f"{words}: the grey between two", 0, 255)
        if g["order"] not in ("random", "blocks"):
            raise ValueError(f"{words}: the order is random or blocks.")
        for key, what, least in (("stimulus_s", "the duration", 0.05), ("gap_s", "the time between two", 0.0)):
            if not isinstance(g[key], list) or len(g[key]) != 2:
                raise ValueError(f"{words}: {what} needs a shortest and a longest value.")
            _number(g[key][0], f"{words}: {what}", least, LONGEST_S)
            _number(g[key][1], f"{words}: {what}, longest", float(g[key][0]), LONGEST_S)
        if not isinstance(g["conditions"], list) or not g["conditions"]:
            raise ValueError(f"{words}: there is no condition.")
        for n, c in enumerate(g["conditions"], 1):
            unknown = set(c) - set(IN_CONDITION[kind])
            if unknown:
                raise ValueError(f"{words}, condition {n}: {', '.join(sorted(unknown))} is not known.")
            if kind == "wall_patches":
                _wall_patch({**g, **c}, f"{words}, condition {n}")
            else:
                _number(c.get("direction_deg"), f"{words}, condition {n}: the direction", -360, 360)
            _grating({**g, **c}, f"{words}, condition {n}")
            volts = volts_of(c, len(lines))
            if lines and len(volts) != len(lines):
                raise ValueError(f"{words}, condition {n}: it needs one voltage, or one for each of the {len(lines)} marker lines.")
            for v in volts:
                _number(v, f"{words}, condition {n}: the voltage", 0, 5)


def _wall_patch(c: dict, words: str) -> None:
    if c.get("wall") not in ("left", "right", "both"):
        raise ValueError(f"{words}: the wall is left, right or both.")
    _number(c["near"], f"{words}: its near end", -100, 1000)
    _number(c["far"], f"{words}: its far end", float(c["near"]) + 0.01, 1000)
    _number(c["low"], f"{words}: its lower edge", -20, 20)
    _number(c["high"], f"{words}: its upper edge", float(c["low"]) + 0.01, 20)
    _number(c["over_height"], f"{words}: the stripes over its height", -200, 200)


def _check_tunnels(cfg: dict) -> None:
    n, r = cfg["sparse_noise"], cfg["tunnel_2d"]["training"]
    for value, words, low, high in (
            (n["frame_s"], "Sparse noise: the time of one picture", 0.05, LONGEST_S), (n["total_s"], "Sparse noise: the duration", n["frame_s"], 24 * LONGEST_S),
            (n["size"], "Sparse noise: the size of a dot", LEAST, MOST), (n["blank"], "Sparse noise: the grey", 0, 255),
            (r["interval_s"], "2D tunnel: the time between two rewards", 0.1, LONGEST_S), (r["every"], "2D tunnel: the rewards until the next change", 1, 1000),
            (r["longest"], "2D tunnel: the greatest length", 3, 1000)):
        _number(value, words, low, high)
    if int(n["size"]) != n["size"] or int(r["every"]) != r["every"]:
        raise ValueError("The size of a dot and the number of rewards have to be whole numbers.")
    t, p, m = cfg["tunnel_2d"], cfg["tunnel_2d"]["perturbation"], cfg["lfm"]
    for value, words, low, high in (
            (t["length"], "2D tunnel: the length", 3, 1000), (t["units_per_volt"], "2D tunnel: the distance per volt", -1000, 1000),
            (t["right_deg_per_volt"], "2D tunnel: the turning per volt", -1000, 1000), (t["pause_s"], "2D tunnel: the pause", 0, LONGEST_S),
            (p["degrees"], "2D tunnel: the perturbation", 0, 180), (p["probability"], "2D tunnel: the part of the runs with a perturbation", 0, 1),
            (p["from"], "2D tunnel: where the perturbation can come", 0, 1), (p["to"], "2D tunnel: where the perturbation can come, at the latest", p["from"], 1),
            (m["units_per_volt"], "LFM tunnel: the distance per volt", -1000, 1000), (m["near"], "LFM tunnel: the near end of a patch", -100, 1000),
            (m["far"], "LFM tunnel: the far end of a patch", float(m["near"]) + 0.01, 1000), (m["next_after"], "LFM tunnel: the way to the next patch", 0, 10000)):
        _number(value, words, low, high)
    outputs = [key_of(x) for x in t["outputs"].values() if x]
    if len(set(outputs)) < len(outputs):
        raise ValueError("2D tunnel: two outputs have the same line.")
    if not isinstance(m["conditions"], list) or not m["conditions"]:
        raise ValueError("LFM tunnel: there is no patch.")
    for n, c in enumerate(m["conditions"], 1):
        if set(c) != {"volts", "wall", "low", "high"} or c["wall"] not in ("left", "right", "none"):
            raise ValueError(f"LFM tunnel, patch {n}: it needs volts, wall (left, right or none), low and high.")
        _number(c["volts"], f"LFM tunnel, patch {n}: the voltage", 0.5, 10)
        _number(c["low"], f"LFM tunnel, patch {n}: its lower edge", 0, 4)
        _number(c["high"], f"LFM tunnel, patch {n}: its upper edge", float(c["low"]) + 0.01, 4)
    volts = sorted(float(c["volts"]) for c in m["conditions"])
    if any(b - a < 1 for a, b in zip(volts, volts[1:])):
        raise ValueError("LFM tunnel: the voltages of two patches have to be at least 1 V apart.")
    if is_simulated(cfg, "vr_position"):
        return
    entered = inputs(cfg)
    for stimulus, name, words in (("tunnel_2d", "turn", "the input for the turning (tunnel_2d.turn_input)"), ("lfm", "trigger", "the input that asks for a patch (lfm.trigger_input)")):
        if cfg["stimulus"] == stimulus and name not in entered:
            raise ValueError(f"Not entered yet: {words}.")
    if len({key_of(line).split("/")[0] for line in entered.values()}) > 1 and entered["position"]:
        raise ValueError("The inputs for the position, the turning and the patches have to be on one board.")
    if len({key_of(line) for line in entered.values()}) < len(entered):
        raise ValueError("The inputs for the position, the turning and the patches have to be different.")


def radians(degrees) -> float:
    return math.radians(float(degrees))


def shared_by_units(cfgs: dict) -> list[str]:
    """Why these cannot draw on one computer at the same time (name of the setup: settings)."""
    used: dict = {}
    for name, cfg in cfgs.items():
        s, mine = cfg["screen"], set()
        if not is_simulated(cfg, "vr_screen"):
            mine |= {("screen", str(n)) for n in ([s["left_monitor"], s["right_monitor"]] if s["shape"] == "flat" else [s["monitor"]]) if n}
        if not is_simulated(cfg, "vr_position"):  # several of one board: see inputs.py
            mine |= {("input for the position", key_of(line)) for line in inputs(cfg).values() if line}
        if not is_simulated(cfg, "vr_marker"):
            mine |= {("marker output", key_of(line)) for line in (*analog_lines(cfg), *digital_lines(cfg))}
        for what in mine:
            used.setdefault(what, []).append(name)
    return [f"{' and '.join(names)} have the same {what} ({which})." for (what, which), names in sorted(used.items()) if len(names) > 1]
