"""Defaults of a setup with the ePhys engine, each with its explanation, and what makes settings unusable."""

from __future__ import annotations

import math

from ..auxrec.settings import LONGEST_S

EPHYS: dict = {
    "save_folder": "data",
    "file_prefix": "S1-T",
    "records_folder": "data/records",  # events, spikes and all settings of a recording; the save folder gets the raw data
    "min_free_disk_gb": 5,  # less is an error message; the recording is made all the same
    # trigger: another program starts the recordings (two-photon, widefield): "pyRIS start trigger in" and its stack ID.
    # here: the Record button of this program, which then takes the stack ID and tells it to the auxiliary recorder.
    "started_by": "trigger",
    "stack_id_folder": "",  # on the NAS, only for started_by: here
    "test_stack_id_folder": "data/stackid_test",  # simulated devices take their numbers here
    "stack_id_first": 350000,
    "current_stack_id_file": "",  # read with started_by: trigger, written with started_by: here
    "rig": {},  # title, engine, computers, ready: see pyris/rigs.py
    "hardware": {"patch": "simulated"},  # ni | simulated
    "patch": {
        "device": "Dev1",
        "sample_rate_hz": 20000.0,  # per channel
        "range_v": 10.0,  # -10 to 10 V
        "terminal": "DIFF",  # DIFF | RSE | NRSE | DEFAULT, for all inputs
        "block_ms": 5.0,  # read at once: the closed loop is late by at least this
        "buffer_s": 20.0,  # memory of the driver: the program may stand still that long
        "vm": "Vm",  # name of the channel with the membrane potential
        "im": "Im",  # and of the one with the current
        "readback": "Command",  # and of the one that records the command. Protocols and closed loop are timed by it
        "start_line": "",  # "pyRIS start trigger out", for example port0/line0. Only for started_by: here
    },
    # In the order in which they are in the file. per_volt: units for 1 V at the input, divided by gain, which is what is set at
    # the amplifier. null: not known yet, the board is then not used.
    "channels": [
        {"name": "Vm", "input": "ai0", "units": "mV", "per_volt": 100.0, "gain": 1.0},
        {"name": "Im", "input": "ai1", "units": "pA", "per_volt": 1000.0, "gain": 1.0},
        {"name": "Command", "input": "_ao0_vs_aognd", "units": "V", "per_volt": 1.0, "gain": 1.0},
        {"name": "start trigger", "input": "ai2", "units": "V", "per_volt": 1.0, "gain": 1.0},
        {"name": "Running", "input": "ai3", "units": "V", "per_volt": 1.0, "gain": 1.0},
        {"name": "VisualFlow", "input": "ai4", "units": "V", "per_volt": 1.0, "gain": 1.0},
        {"name": "Perturbation", "input": "ai5", "units": "V", "per_volt": 1.0, "gain": 1.0},
        {"name": "Opto", "input": "ai6", "units": "V", "per_volt": 1.0, "gain": 1.0},  # the pulses, as they really were
    ],
    "trigger": {"channel": "start trigger", "threshold": 2.0},  # in the units of the channel; above: high
    "recorder": {
        "pre_s": 1.0,  # recorded before the signal rises
        "post_s": 1.0,  # recorded after it has fallen
        "longest_s": 0.0,  # started_by: here: ends by itself after this. 0: with Stop only
    },
    # The input of the amplifier for an external command. per_volt null: not known yet, no command is given.
    "command": {
        "output": "ao0",
        "mode": "current",  # as set at the amplifier: current clamp (command in pA) or voltage clamp (in mV)
        "pa_per_v": 400.0,
        "mv_per_v": 20.0,
        "limit_pa": 1000.0,  # more is refused, plus and minus
        "limit_mv": 150.0,
        "holding_pa": 0.0,  # added to every protocol, and given between them
        "holding_mv": 0.0,
    },
    # Digital pulses, each from a counter of the board: opto laser, air puff, trigger input of a stimulator.
    "pulse_outputs": [
        {"name": "Opto", "counter": "ctr0", "terminal": "PFI12"},
    ],
    # Seal test: a pulse again and again. In current clamp it has to be longer than the membrane needs to charge
    "seal": {"mv": 5.0, "mv_ms": 10.0, "pa": -50.0, "pa_ms": 100.0, "average": 4},
    "protocol": {
        "shape": "steps",  # steps | ramp | pulses
        "first": -100.0,  # pA or mV, on top of the holding value
        "increment": 50.0,  # from one sweep to the next
        "sweeps": 9,
        "before_ms": 100.0,
        "on_ms": 500.0,
        "after_ms": 400.0,
        "pulses": 5,  # of a sweep, for the shape pulses
        "frequency_hz": 20.0,
        "repeats": 1,
        "start": "now",  # now | recording: start_after_s after the start trigger
        "start_after_s": 2.0,
    },
    # What looks at the signals while they come in: detectors.py
    "event_detectors": [
        {"name": "Action potential", "kind": "crossing", "channel": "Vm", "on": True, "direction": "rising", "threshold": 0.0,
         "unit": "signal", "stay_ms": 0.0, "timeout_ms": 1.0},
        {"name": "Perturbation starts", "kind": "crossing", "channel": "Perturbation", "on": True, "direction": "rising",
         "threshold": 0.5, "unit": "signal", "stay_ms": 1.0, "timeout_ms": 100.0},
    ],
    # What happens when a detector has found something: loop.py
    "closed_loop": {
        "on": False,
        "rules": [
            {"name": "Light at the perturbation", "on": True, "detector": "Perturbation starts", "spike_unit": 0, "output": "Opto",
             "delay_ms": 0.0, "width_ms": 10.0, "pulses": 10, "frequency_hz": 20.0, "amplitude": 0.0,
             "probability": 1.0, "wait_s": 1.0, "most": 0, "gate": "", "gate_above": 0.0, "recording_only": True},
        ],
    },
    "session_info": {},
    "display": {"page_names": False, "seconds": 5.0, "windows": []},
    "simulation": {"first_s": 3.0, "high_s": 20.0, "period_s": 30.0, "speed": 1.0, "seed": 1},
}

STARTED_BY = ("trigger", "here")
MODES = {"current": ("pA", "pa"), "voltage": ("mV", "mv")}  # units of the command, and the ending of its settings
SHAPES = ("steps", "ramp", "pulses")


def number(value, what: str, low: float = -math.inf, high: float = math.inf, above: bool = False) -> float:
    """ValueError unless it is a number in this range (above: low itself is not allowed)."""
    try:
        v = float(value)
        ok = math.isfinite(v) and low <= v <= high and not (above and v == low)
    except (TypeError, ValueError):
        ok = False
    if not ok:
        words = f"above {low:g}" if above and high == math.inf else f"at least {low:g}" if high == math.inf else \
            f"between {low:g} and {high:g}"
        raise ValueError(f"{what} has to be a number{'' if low == -math.inf else ' ' + words}.")
    return v


def _names(entries: list, what: str) -> list[str]:
    names = [str(e.get("name") or "").strip() for e in entries]
    if "" in names:
        raise ValueError(f"{what} has no name.")
    twice = next((n for n in names if [m.lower() for m in names].count(n.lower()) > 1), None)
    if twice:
        raise ValueError(f"Two entries have the same name: {twice}.")
    return names


def check(cfg: dict) -> None:
    """ValueError with the reason when these settings cannot be used."""
    from .detectors import check_detector
    from .loop import check_rule, command_volts
    p, r, c = cfg["patch"], cfg["recorder"], cfg["command"]
    if cfg["started_by"] not in STARTED_BY:
        raise ValueError(f"started_by is {' or '.join(STARTED_BY)}, not {cfg['started_by']}.")
    if not cfg["channels"]:
        raise ValueError("There is no channel.")
    names = _names(cfg["channels"], "A channel")
    inputs = [str(ch.get("input") or "").strip().lower() for ch in cfg["channels"]]
    for ch, name in zip(cfg["channels"], names):
        if not str(ch.get("input") or "").strip():
            raise ValueError(f"Channel {name} has no input.")
        if inputs.count(str(ch["input"]).strip().lower()) > 1:
            raise ValueError(f"Two channels have the same input: {ch['input']}.")
        number(ch.get("gain"), f"The gain of channel {name}", 0, above=True)
        if ch.get("per_volt") is not None and number(ch["per_volt"], f"Units per volt of channel {name}") == 0:
            raise ValueError(f"Units per volt of channel {name} cannot be 0.")
    if cfg["trigger"]["channel"] not in names and cfg["started_by"] == "trigger":
        raise ValueError(f"The trigger channel {cfg['trigger']['channel']} is not one of the channels.")
    number(cfg["trigger"]["threshold"], "The threshold of the start trigger")
    for key, words in (("pre_s", "before"), ("post_s", "after")):
        number(r[key], f"The time {words} the signal in s", 0, LONGEST_S)
    number(r["longest_s"], "The longest recording in s", 0)
    number(p["sample_rate_hz"], "The sampling rate in Hz", 100, 500000)
    number(p["block_ms"], "The time of a block in ms", 0.5, 1000)
    number(p["buffer_s"], "The memory of the driver in s", 1, 600)
    if c["mode"] not in MODES:
        raise ValueError(f"The mode of the amplifier is {' or '.join(MODES)}, not {c['mode']}.")
    for units, end in MODES.values():
        limit = number(c[f"limit_{end}"], "The limit of the command", 0)
        if abs(number(c[f"holding_{end}"], "The holding value")) > limit:
            raise ValueError(f"The holding value is {c[f'holding_{end}']:g} {units}, the limit is {limit:g} {units}.")
    outputs = _names(cfg["pulse_outputs"], "A pulse output")
    if COMMAND in outputs:
        raise ValueError(f"A pulse output cannot be called {COMMAND}.")
    detectors = _names(cfg["event_detectors"], "A detector")
    for d in cfg["event_detectors"]:
        check_detector(d, names, float(p["sample_rate_hz"]))
    _names(cfg["closed_loop"]["rules"], "A rule")
    used = {}
    for rule in cfg["closed_loop"]["rules"]:
        check_rule(rule, detectors, [*outputs, COMMAND], names)
        if rule["on"]:
            other = used.setdefault(rule["output"], rule["name"])
            if other != rule["name"]:  # what it does is prepared beforehand
                raise ValueError(f"The rules {other} and {rule['name']} both use the output {rule['output']}. Only one of them can be on.")
            if rule["output"] == COMMAND:
                command_volts(cfg, rule, float(p["sample_rate_hz"]))


COMMAND = "Command"  # the analog output, among the outputs of the rules
