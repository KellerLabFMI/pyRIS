"""Defaults of a setup with the auxiliary recorder, each with its explanation, and what makes settings unusable."""

from __future__ import annotations

# Name of the trigger channel in the window. In the .ach file the channel keeps its own name ("shutter"): the analysis programs
# of the lab look for that name.
START_IN = "pyRIS start trigger in"

AUXREC: dict = {
    "save_folder": "data",
    "file_prefix": "S1-T",
    "min_free_disk_gb": 5,  # less is an error message; the recording is made all the same
    # Written by the leader (the computer that starts the recordings) before the shutter signal rises: see
    # engine/stackid.py, write_current. Usually on the NAS. Its path does not belong into the repository.
    "current_stack_id_file": "",
    "vr_controller_file": "",  # written by the VR controller on this computer (vrcontrol/status.py). Empty: there is none
    "test_stack_id_folder": "data/stackid_test",  # simulated devices take their numbers here
    "rig": {},  # title, engine, computers, ready: see pyris/rigs.py
    "hardware": {"analog_in": "simulated"},  # ni | simulated
    "analog_in": {
        "device": "Dev1",
        "sample_rate_hz": 1000.0,  # per channel
        "range_v": 10.0,  # -10 to 10 V
        "terminal": "RSE",  # RSE | NRSE | DIFF | DEFAULT. RSE is what AuxRec used
        "block_ms": 50.0,  # read at once
        "buffer_s": 60.0,  # memory of the driver: the program may stand still that long
    },
    # In the order in which they are in the file. values, key and description only go into the .ach file. show: False, not drawn in the
    # window; save: False, sampled but not in the files (the trigger channel is always saved). Neither has to be there.
    "channels": [
        {"name": "shutter", "input": "ai0", "values": "[0 1]", "key": "[closed,open]",
         "description": "Digital shutter signal, triggers 2P and aux recording"},
        {"name": "Running", "input": "ai1", "values": "[-10:0.1:10]", "key": "analog",
         "description": "Running speed encoded as a virtual position - diff to get speed"},
    ],
    # Names that are not in devices/signal-*.yaml and were entered in the window: they stay in its list of names.
    "own_signals": [],  # {name, values, key, description}
    "trigger": {
        "channel": "shutter",  # name in the file of the channel whose signal starts and ends a recording
        "threshold_v": 2.0,  # above: high
    },
    "recorder": {
        "pre_s": 1.0,  # recorded before the signal rises
        "post_s": 1.0,  # recorded after it has fallen
    },
    "session_info": {},
    "display": {"page_names": False, "seconds": 10.0, "windows": [], "borders": []},
    "simulation": {"first_s": 3.0, "high_s": 6.0, "period_s": 14.0, "speed": 1.0},
}

LONGEST_S = 60.0  # before and after the signal
ABOUT = ("values", "key", "description")  # what a channel says about its signal


def always_saved(cfg: dict) -> set:
    """Names of the channels that are in the files whatever is ticked: the trigger, because the analysis programs look for it, and with
    fibre photometry (../photometry/settings.py) the detector and the copies of the lights, because the traces are made from the file."""
    names = {cfg["trigger"]["channel"]}
    if "photometry" in cfg:
        names |= {cfg["photometry"]["detector"], *(light["channel"] for light in cfg["lights"])}
    return names


def saves(cfg: dict, channel: dict) -> bool:
    """Is this channel in the files?"""
    return bool(channel.get("save", True)) or channel["name"] in always_saved(cfg)


def known_signals(cfg: dict) -> dict:
    """Name -> what is known about it (ABOUT, and "what" for the lab's), sorted: signals of the lab and names entered by the user."""
    from ...drivers import devices
    out = {}
    for d in devices("signal").values():
        for entry in d.entry.values():
            out[entry["name"]] = {**{k: entry.get(k) or "" for k in ABOUT}, "what": d.what}
    for own in cfg["own_signals"]:
        out.setdefault(own["name"], {k: own.get(k) or "" for k in ABOUT})
    return dict(sorted(out.items(), key=lambda s: s[0].lower()))


def with_new_names(cfg: dict, channels: list) -> list:
    """own_signals with the channels whose names the lab's list does not have, so that they can be chosen again later."""
    own = {s["name"]: s for s in cfg["own_signals"]}
    lab = known_signals({"own_signals": []})
    for c in channels:
        if c["name"] not in lab:
            own[c["name"]] = {"name": c["name"], **{k: c.get(k) or "" for k in ABOUT}}
    return list(own.values())


def check(cfg: dict, simulated: bool = False) -> None:
    """ValueError with the reason when these settings cannot be used. simulated: an input that nobody has entered yet does not matter."""
    channels, trigger, r, a = cfg["channels"], cfg["trigger"], cfg["recorder"], cfg["analog_in"]
    if not channels:
        raise ValueError("There is no channel.")
    for what in ("name", "input"):
        seen = set()
        for c in channels:
            value = str(c.get(what) or "").strip()
            if not value and what == "input" and simulated:
                continue
            if not value:
                raise ValueError(f"A channel has no {what}.")
            if value.lower() in seen:
                raise ValueError(f"Two channels have the same {what}: {value}.")
            seen.add(value.lower())
    for c in channels:
        if any(ch in str(v) for v in c.values() for ch in '"\r\n'):
            raise ValueError(f"Channel {c['name']}: quotation marks and line breaks cannot be written to the .ach file.")
    if trigger["channel"] not in [c["name"] for c in channels]:
        raise ValueError(f"The trigger channel {trigger['channel']} is not one of the channels.")
    for key, words in (("pre_s", "before"), ("post_s", "after")):
        if not 0 <= float(r[key]) <= LONGEST_S:
            raise ValueError(f"The time {words} the signal has to be between 0 and {LONGEST_S:g} s.")
    if not abs(float(trigger["threshold_v"])) < float(a["range_v"]):
        raise ValueError("The threshold is outside the input range.")
    if float(a["sample_rate_hz"]) <= 0:
        raise ValueError("The sampling rate has to be above 0.")
