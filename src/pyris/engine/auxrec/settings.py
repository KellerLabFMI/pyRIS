"""Defaults of a setup with the auxiliary recorder, each with its explanation, and what makes settings unusable."""

from __future__ import annotations

from ..endings import raw_ending
from ..events.settings import BEHAVIOUR_EVENTS, OWN_EVENTS
from ..licks.harpboard import SETTINGS as HARP_BOARD
from ..licks.mcu import SETTINGS as MICROCONTROLLER
from ..licks.settings import LICK_TRAINING, VALVES
from ..stim.settings import stim_defaults
from ..triggers.share import SHARE

# Name of the trigger channel in the window. In the .ach file the channel keeps its own name ("shutter"): the analysis programs
# of the lab look for that name.
START_IN = "pyRIS start trigger in"

AUXREC: dict = {
    "save_folder": "data",
    # Setups for electrophysiology that belong to this one, and whose computer has their board, imaging or aux: {rig4-ephys: aux}. See ephys/host.py
    "ephys": {},
    "vr": {},  # the same for the virtual reality and the VR controller: {rig4-2p-aux: aux}
    "behaviour": {},  # and for the behaviour camera: {behaviour-camera: aux}
    "file_prefix": "S1-T",
    "raw_ending": "",  # of the names of the raw files, for example raw. Empty: the usual one, .lvd. See engine/endings.py
    "nwb": False,  # after each recording all its files in one .nwb file too, see engine/nwb.py. Setups made in the start window have it
    "min_free_disk_gb": 5,  # less is an error message; the recording is made all the same
    # Written by the main program (the computer that starts the recordings) before the shutter signal rises: see
    # engine/stackid.py, write_current. In the shared folder of the Main, worked out by shared.py.
    "current_stack_id_file": "",
    "vr_stimulus_file": "",  # written by the virtual reality on this computer (vr/runs.py): with it a recording of the 2D tunnel or of sparse noise gets a .vrd file
    "vr_controller_file": "",  # written by the VR controller on this computer (vrcontrol/status.py). Empty: there is none
    "test_stack_id_folder": "data/stackid_test",  # simulated devices take their numbers here
    "rig": {},  # title, engine, computers, ready: see pyris/rigs.py
    "hardware": {
        "analog_in": "simulated",  # ni | labjack | mcc | ced | simulated
        "pulse_out": "simulated",  # ni | simulated: the lines of the stimulation. Opened only when a module of the Stim page is armed
        "sound_out": "simulated",  # ni-pci-6738 | ni | simulated: the sound card. Opened only when sound is armed
        "valves": "simulated",  # ni | harp-behavior-outputs | microcontroller | labjack | mcc | bpod | simulated: water and air puffs of the training. Opened only when the training starts or a valve is tested
        "exchange": "none",  # bonsai | simulated | none: another program that gets and gives values and events, see bonsai
        "behaviour_board": "none",  # harp | microcontroller | simulated | none: a board with a clock of its own, whose inputs become traces, see harp and microcontroller
        "led_switch": "none",  # ni | simulated | none: see led_switch
        "opto": False,  # True: this computer has the line of the opto laser (stim_lines.opto)
        "opto_from": "aux",
    },
    # LEDs of the Main that this computer's board switches with the exposures of the Main's camera (engine/ledswitch.py; there: board.leds_by: listener).
    # exposure_in and leds (name of the LED as in the Main's rig file: output) are PFI terminals; watch: lines of port0 with copies of the same signals
    "led_switch": {"device": "", "exposure_in": "", "leds": {}, "watch": {"exposure": "", "leds": {}}},
    "pulse_out": {
        # Input that gets the same start trigger as the trigger channel, for example /Dev1/PFI0: its edge starts the pulses in the
        # board. All stimulation lines are on this board. Empty: not known, nothing can be armed
        "start_in": "",
        "sample_rate_hz": 100000.0,  # the pulses are timed in steps of 10 us. Chosen on the Stim page: 10000 for a board that cannot
    },
    "sound_out": {
        # Input of the sound card that gets the start trigger, for example /Dev4/PFI0. Empty: not known, sound cannot be armed
        "start_in": "",
        "sample_rate_hz": 200000.0,  # a whole multiple of pulse_out.sample_rate_hz, and more than twice the highest tone
        "highest_v": 3.0,  # more is refused. The calibration tables of the lab need up to 3 V. CHECK what the amplifier and speaker take
    },
    **stim_defaults(),
    "valves": VALVES,  # lines of the training for water and air puffs. Nothing is preset
    "lick_training": LICK_TRAINING,  # each setting with its explanation: engine/licks/settings.py
    "behaviour_events": BEHAVIOUR_EVENTS,  # air puffs, water and others that wait for a trigger: engine/events/settings.py
    "own_events": OWN_EVENTS,
    "analog_in": {
        "device": "Dev1",
        "sample_rate_hz": 1000.0,  # per channel
        "range_v": 10.0,  # -10 to 10 V
        "terminal": "RSE",  # RSE | NRSE | DIFF | DEFAULT. RSE is what AuxRec used
        "block_ms": 50.0,  # read at once
        "trigger_block_ms": 5.0,  # while something waits for a trigger in the traces (engine/triggers/): what it starts comes sooner. Written in blocks as before
        "buffer_s": 60.0,  # memory of the driver: the program may stand still that long
    },
    # What this program records for the triggers of other computers, and the other way round: engine/triggers/link.py
    "traces": {
        **SHARE,
        "from": "",  # names of the computers whose data can start something here, with ; between them. A name of a computer belongs into the private settings
    },
    # Messages to and from Bonsai (docs/bonsai.md). Names have ; between them
    "bonsai": {
        "from": "localhost",  # computers that may connect; no other one. A name of a computer belongs into the private settings
        "port": 46721,
        "sends": "",  # traces whose newest values Bonsai gets, by their names; all: every one. Start, stop and triggers are told in any case
        "every_ms": 10.0,  # at most so often
        "values": "",  # names of values and events that Bonsai will send, so that they can be chosen as a trigger before it is open. Others are added as they come
        "events": "",
    },
    # The Harp Behavior board: for its outputs (hardware.valves) and its inputs (hardware.behaviour_board)
    "harp": {**HARP_BOARD},
    # An Arduino, Teensy, Pico or ESP32 with the firmware of pyRIS, for outputs and inputs in the same way: docs/microcontrollers.md
    "microcontroller": {**MICROCONTROLLER},
    # Boards that are not from NI: docs/other-boards.md. Empty: the only one that is connected
    "labjack": {"device": ""},  # serial number, IP address or name
    "mcc": {"device": ""},  # serial number
    "ced": {
        "number": 0,  # of the 1401; 0: the first one that is found
        "input_range_v": 5.0,  # + and -, as set in the 1401 itself with the program Try1401. A wrong one gives wrong volts
        "inputs": None,  # how many it has; None: 16 of a Power1401, 4 of a Micro1401, without expansion
        "clock_mhz": None,  # of its clock "H"; needed only for a 1401 that pyRIS does not know
        "library": "",  # path of the library, if it is not where the software of CED puts it
    },
    "bpod": {"port": ""},  # COM6
    # In the order in which they are in the file. values, key and description only go into the .ach file. show: False, not drawn in the
    # window; save: False, sampled but not in the files (the trigger channel is always saved). Neither has to be there.
    "channels": [
        {"name": "shutter", "input": "ai0", "values": "[0 1]", "key": "[closed,open]",
         "description": "Digital shutter signal, triggers 2P and aux recording"},
        {"name": "Running", "input": "ai1", "values": "[-10:0.1:10]", "key": "analog",
         "description": "Running speed encoded as a virtual position - diff to get speed"},
    ],
    # Where events for light at certain moments are seen (Stim page, Photoconversion). channel: a name of the list above; empty: not known,
    # and light at these events is refused
    "events": {
        "running": {"channel": "", "gives": "position"},  # position (in volts, from 10 V on to -10 V) | speed
        # begins when the signal enters from_v to to_v
        "visual": {"channel": "", "from_v": 0.25, "to_v": 10.0},
        "mismatch": {"channel": "", "from_v": 0.5, "to_v": 1.5},  # 1 V: the perturbation that halts the visual flow
    },
    # Names that are not in keller-lab-setups/devices/signal-*.yaml and were entered in the window: they stay in its list of names.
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
    # live_traces: draw the signals while they come in. limits of the plots, only of the channels where somebody has chosen some: {name: {auto, low, high}}
    "display": {"page_names": False, "page_order": [], "seconds": 10.0, "live_traces": True, "limits": {}, "windows": [], "borders": []},
    "simulation": {"first_s": 3.0, "high_s": 6.0, "period_s": 14.0, "speed": 1.0},
}

AUXREC["stim"]["use"] = []  # here every module has to be armed, opto as well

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


OTHER_MODULE = "Other"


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


def module_of(cfg: dict, name: str) -> str:
    """The part of the setup that a signal comes from. Of a name that is not one of the lab's nothing is known."""
    from ...drivers import devices
    known = {str(e["name"]).lower(): d.module for d in devices("signal").values() for e in d.entry.values()}
    return known.get(name.strip().lower(), "") or OTHER_MODULE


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
    raw_ending(cfg, ".lvd")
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
    if "bonsai" in cfg and not 1 <= float(cfg["bonsai"]["every_ms"]) <= 60000:
        raise ValueError("Bonsai: the time between two values has to be between 1 and 60,000 ms.")
    if float(a["sample_rate_hz"]) <= 0:
        raise ValueError("The sampling rate has to be above 0.")
