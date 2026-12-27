"""Defaults of a setup with the VR controller, each with its explanation, and what makes settings unusable."""

from __future__ import annotations

import math

from ..triggers.share import SHARE
from .signals import LIMIT_V, STARTED_BY, TIMER

VRCONTROL: dict = {
    "traces": dict(SHARE),  # what other computers may take for triggers: engine/triggers/share.py
    "rig": {},  # title, engine, computers, ready: see pyris/rigs.py
    "hardware": {"ball": "simulated", "analog_out": "simulated",  # visa_mouse | rotary_encoder | quadrature_encoder | simulated; ni | simulated
                 "led_switch": "none"},  # ni | simulated | none: see led_switch
    # LEDs of the Main that this computer's board switches with the exposures of the Main's camera (engine/ledswitch.py; there: board.leds_by: listener).
    # exposure_in and leds (name of the LED as in the Main's rig file: output) are PFI terminals; watch: lines of port0 with copies of the same signals
    "led_switch": {"device": "", "exposure_in": "", "leds": {}, "watch": {"exposure": "", "leds": {}}},
    "ball": {
        "resource": "",  # VISA name of the sensor, USB::...::RAW, as in NI MAX
        "forward_byte": 2,  # which byte of its report has which direction (rms.mouse_x_channel, rms.mouse_y_channel)
        "rotation_byte": 4,
        "input": "",  # rotary_encoder: analog input with the speed, for example Dev3/ai0
        "terminal": "RSE",
        "sample_rate_hz": 1000,
        "dead_band_v": 0.02,  # rotary_encoder: up to this voltage the ball is at rest. CHECK on the setup
        "encoder": {  # quadrature_encoder: signals A and B at a counter of an NI board
            "counter": "",  # for example Dev1/ctr0
            "a_terminal": "",  # for example /Dev1/PFI8. Empty: the usual input of the counter
            "b_terminal": "",
            "decoding": "X4",  # X1 | X2 | X4: edges counted for one pulse; two_pulses: A pulses forward, B backward
            "reversed": False,  # the running animal would count backward
            "filter_us": 0.0,  # shorter pulses at the inputs are taken for noise. 0: no filter
        },
        "diameter_cm": 20.0,  # of the ball, only for its calibration. 20 cm is that of the lab's papers
        "calibration_file": "config/ball_calibration.yaml",  # a rig file without this line keeps it in its own folder
    },
    # Lines as NI names them, for example Dev2/ao1. Empty: not wired.
    "outputs": {
        "running": "",
        "visual_flow": "",
        "rotation": "",
        "perturbation": "",
        "running_playback": "",  # running of the recording that is played
        "playback_trigger": "",  # its rising edge starts the playback, for example /Dev2/PFI0
        "gate": "",  # digital input: perturbations only while it is high
        "start": "",  # digital input: its rising edge starts a perturbation (perturbation.started_by). High for 50 ms or longer
        "gain": "",  # analog output: the present factor of flow_gain in volts, 1 V for the usual gain, 0 V without feedback
        "light_playback": "",  # analog output: light of the recording that is played, as it was recorded
    },
    "feedback": {
        "speed_gain": 2.5,  # volts per 256 counts of the sensor, for running and visual flow
        "rotation_gain": 3.0,
        "restrict_rotation": False,  # rotation stays 0
        "running_threshold": 1.0,  # mean counts per report above which the window says that the animal runs
        "running_threshold_cm_s": 1.0,  # the same with a calibrated ball
    },
    "perturbation": {
        "on": False,
        "started_by": TIMER,  # timer: at random intervals | input: by the signal at outputs.start | both
        "mean_interval_s": 15.0,  # from the end of one to the start of the next
        "range_s": 10.0,  # the interval is drawn between mean - range and mean + range
        "duration_s": 1.0,
        "random_duration": False,  # True: one of durations_s each time
        "durations_s": [1.0],
        "numbers": [1],  # one is drawn each time and given out in volts. 1 stops the visual flow, others do not. Not 0
        "flow_left": 0.0,  # what number 1 leaves of visual flow and rotation: 0 stops them, 0.5 halves them
        "external_gate": False,
    },
    "flow_gain": {  # the gain of the visual flow changes during feedback; running and rotation keep theirs
        "on": False,
        "factors": [0.5, 1.0, 2.0],  # x speed_gain. In random order, each once before the first comes again
        "mean_interval_s": 60.0,  # from one change to the next
        "range_s": 20.0,  # drawn between mean - range and mean + range
    },
    "playback": {
        "file": "",
        # their names in the .ach file of the recording
        "channels": {"shutter": "shutter", "perturbation": "Perturbation", "visual_flow": "VisualFlow",
                     "running_playback": "Running", "light_playback": "Opto"},  # the last one only if its output is entered
    },
    "current_stack_id_file": "",  # of the Main, only for led_switch
    "vr_controller_file": "data/vr_controller.json",  # for the auxiliary recorder: see status.py
    "session_info": {},
    "display": {"page_names": False, "page_order": [], "seconds": 10.0},
    "simulation": {"trigger_after_s": 2.0},
}

LONGEST_S = 3600.0
DECODINGS = ("X1", "X2", "X4", "two_pulses")
MOST_FACTOR = 10.0  # the output with the factor gives 10 V at most


def _number(value, what: str, low: float, high: float) -> None:
    try:
        ok = low <= float(value) <= high and math.isfinite(float(value))
    except (TypeError, ValueError):
        ok = False
    if not ok:
        raise ValueError(f"{what} has to be between {low:g} and {high:g}.")


def _numbers(values, what: str, low: float, high: float) -> None:
    if not isinstance(values, list) or not values:
        raise ValueError(f"{what} is missing.")
    for value in values:
        _number(value, what, low, high)


def check(cfg: dict) -> None:
    """ValueError with the reason when these settings cannot be used."""
    p, b, o, g = cfg["perturbation"], cfg["feedback"], cfg["outputs"], cfg["flow_gain"]
    _number(b["speed_gain"], "The speed gain", 0, 40)
    _number(b["rotation_gain"], "The rotation gain", 0, 40)
    _number(cfg["ball"]["diameter_cm"], "The diameter of the ball", 0.1, 1000)
    _number(cfg["ball"]["dead_band_v"], "The dead band of the encoder", 0, LIMIT_V)
    e = cfg["ball"]["encoder"]
    _number(e["filter_us"], "The filter of the encoder", 0, 10000)
    if e["decoding"] not in DECODINGS:
        raise ValueError(f"ball.encoder.decoding: {e['decoding']!r} is not one of {', '.join(DECODINGS)}.")
    _number(p["mean_interval_s"], "The mean interval", 0, LONGEST_S)
    _number(p["range_s"], "The range of the interval", 0, float(p["mean_interval_s"]))
    _number(p["duration_s"], "The duration of a perturbation", 0.001, LONGEST_S)
    for key, words, low, high in (("durations_s", "A duration of a perturbation", 0.001, LONGEST_S),
                                  ("numbers", "The number of a perturbation", -LIMIT_V, LIMIT_V)):
        _numbers(p[key], words, low, high)
    if any(abs(float(n)) < 0.001 for n in p["numbers"]):
        raise ValueError("The number of a perturbation cannot be 0: that means none.")
    if p["started_by"] not in STARTED_BY:
        raise ValueError(f"perturbation.started_by: {p['started_by']!r} is not one of {', '.join(STARTED_BY)}.")
    if p["on"] and p["started_by"] != TIMER and not o["start"]:
        raise ValueError("The signal that starts perturbations has no input line.")
    _number(p["flow_left"], "What a perturbation leaves of the visual flow", 0, MOST_FACTOR)
    _numbers(g["factors"], "A factor of the visual flow", 0, MOST_FACTOR)
    _number(g["mean_interval_s"], "The mean time between two gains", 0.1, LONGEST_S)
    _number(g["range_s"], "The range of the time between two gains", 0, float(g["mean_interval_s"]))
    if p["on"] and p["external_gate"] and not o["gate"]:
        raise ValueError("The external gate has no input line.")
    lines = [str(o[k]).lower() for k in ("running", "visual_flow", "rotation", "perturbation", "running_playback", "gain", "light_playback") if o[k]]
    if len(set(lines)) < len(lines):
        raise ValueError("Two signals have the same output.")


def shared_by_units(cfgs: dict) -> list[str]:
    """Why these VR controllers cannot run on one computer at the same time (name of the setup: settings). Two must not have
    the same board, even with different lines of it: they would stop each other's playback, or not open. Nor may the settings
    of one go into the recording of another."""
    from ...drivers import is_simulated
    used: dict = {}  # (what it is, its name): the setups
    for name, cfg in cfgs.items():
        mine = {("file with the settings for the recorder", str(cfg["vr_controller_file"])),
                ("calibration of the ball", str(cfg["ball"]["calibration_file"]))}
        lines = [] if is_simulated(cfg, "analog_out") else list(cfg["outputs"].values())
        if not is_simulated(cfg, "ball"):
            lines.append(cfg["ball"]["input"])
            if cfg["ball"]["resource"]:
                mine.add(("sensor", str(cfg["ball"]["resource"])))
        mine |= {("board", str(line).strip("/").split("/")[0]) for line in lines if line}
        for what, which in mine:
            used.setdefault((what, which.lower()), (which, []))[1].append(name)
    return [f"{' and '.join(names)} have the same {what} ({which})." for (what, _), (which, names) in sorted(used.items()) if len(names) > 1]
