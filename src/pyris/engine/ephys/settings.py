"""Defaults of a setup with the ephys engine, each with its explanation, and what makes settings unusable."""

from __future__ import annotations

import copy
import ipaddress
import math
import re

from .. import manipulator
from . import amplifier
from ..auxrec.settings import LONGEST_S
from ..endings import raw_ending
from ..person.settings import PERSON_STIMULI
from ..person.settings import check as check_stimuli
from ..triggers.share import SHARE
from .around import AROUND

LATENCY_MS, LOWEST_MS = 1.0, 0.5  # acceptable delay of the closed loop: usual, lowest
LATE_MS = 10.0  # no board needs so long to begin: something else kept the computer busy
BLOCKS = 4  # so many blocks fit into it
TOO_QUICK = ("An acceptable delay of {:g} ms is not possible. pyRIS does not support less than " + f"{LOWEST_MS:g} ms, because every sample "
             "goes through the computer first. A quicker answer has to come from the board itself, without the computer.")

EPHYS: dict = {
    "save_folder": "data",
    "save_folders": {},  # of a kind of source (patch, eeg, lfp, tetrode) with a folder of its own, see files.raw_folder
    "file_prefix": "S1-T",
    "raw_ending": "",  # of the names of the raw files, for example raw. Empty: the usual one, .dat. See engine/endings.py
    "nwb": False,  # after each recording all its files in one .nwb file too, see engine/nwb.py. Setups made in the start window have it
    "records_folder": "data/records",  # events, spikes and all settings of a recording; the save folder gets the raw data
    "min_free_disk_gb": 5,  # less is an error message; the recording is made all the same
    # trigger: another program starts the recordings (two-photon, widefield): "pyRIS start trigger in" and its stack ID.
    # here: the Record button of this program, which then takes the stack ID and tells it to the auxiliary recorder.
    "started_by": "trigger",
    "stack_id_folder": "",  # on the NAS, only for started_by: here
    "test_stack_id_folder": "data/stackid_test",  # simulated devices take their numbers here
    "stack_id_first": 350000,
    "traces": dict(SHARE),  # what other computers may take for triggers: engine/triggers/share.py
    "current_stack_id_file": "",  # read with started_by: trigger, written with started_by: here
    "rig": {},  # title, engine, computers, ready: see pyris/rigs.py
    "hardware": {"patch": "simulated",  # ni | simulated
                 "amplifier": "none",  # one that tells its settings: none | simulated | multiclamp-700b. none: they are entered by hand
                 "manipulator": "none"},  # of the pipette or the electrodes: none | simulated | a device of this kind, as mini-25-sm5
    "file_ending": "patch",  # S1-T350012_patch.dat
    "patch": {
        "device": "Dev1",
        "sample_rate_hz": 20000.0,  # per channel
        "range_v": 10.0,  # -10 to 10 V
        "terminal": "DIFF",  # DIFF | RSE | NRSE | DEFAULT, for all inputs
        "block_ms": 5.0,  # read at once. While the closed loop is on: less, see closed_loop.latency_ms
        "buffer_s": 20.0,  # memory of the driver: the program may stand still that long
        "vm": "Vm",  # name of the channel with the membrane potential
        "im": "Im",  # and of the one with the current
        "readback": "Command",  # and of the one that records the command. Protocols and closed loop are timed by it
        "start_line": "",  # "pyRIS start trigger out", for example port0/line0. Only for started_by: here
    },
    "amplifier": amplifier.AMPLIFIER,
    # In the order in which they are in the file. per_volt: units for 1 V at the input, divided by gain, which is what is set at
    # the amplifier. null: not known yet, the board is then not used. An amplifier that tells its settings enters them for the two channels of the
    # cell itself, as well as mode, pa_per_v and mv_per_v of the command.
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
        "late_ms": LATE_MS,  # a protocol or a train of current that begins later than this after its time is told with the recording
    },
    # A recording that is started here goes on in a new file with a new stack ID, without a gap. If another program starts, its files decide
    "storage": {"limit_file": True, "max_file_min": 5.0},
    # The input of the amplifier for an external command. per_volt null: not known yet, no command is given.
    "command": {
        "output": "ao0",
        # Steps of a waveform in us. null: one for each sample of the inputs. Shorter, for example 10.0: from a clock of its own on the same board, and
        # the inputs need not be faster for it
        "step_us": None,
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
    "stim": {"use": ["patch"]},  # modules of the page Stim that the experiment uses: stim.py
    "stim_lines": {},  # the lines of ECT, TMS and so on belong to other programs
    # What looks at the signals while they come in: detectors.py
    "event_detectors": [
        {"name": "Action potential", "kind": "crossing", "channel": "Vm", "on": True, "direction": "rising", "threshold": 0.0,
         "unit": "signal", "stay_ms": 0.0, "timeout_ms": 1.0},
        {"name": "Perturbation starts", "kind": "crossing", "channel": "Perturbation", "on": True, "direction": "rising",
         "threshold": 0.5, "unit": "signal", "stay_ms": 1.0, "timeout_ms": 100.0},
    ],
    # What happens when a detector has found something: loop.py
    "closed_loop": {
        "latency_ms": LATENCY_MS,  # longest acceptable delay from the event to the start of the answer. What is read at once follows it, and so does
        # what the window draws during a recording
        "on": False,
        "rules": [
            {"name": "Light at the perturbation", "on": True, "detector": "Perturbation starts", "spike_unit": 0, "output": "Opto",
             "delay_ms": 0.0, "width_ms": 10.0, "pulses": 10, "frequency_hz": 20.0, "amplitude": 0.0,
             "probability": 1.0, "wait_s": 1.0, "most": 0, "gate": "", "gate_above": 0.0, "recording_only": True},
        ],
    },
    "manipulator": manipulator.MANIPULATOR,
    "session_info": {},
    "display": {"page_names": False, "page_order": [], "seconds": 5.0, "windows": [],
                "signals_keep_percent": 1,  # share of the samples that is drawn: lowest and highest value of each stretch
                "stim_trace": True,  # the pulses below the signals
                "over_on": False, "over_signal": "",  # another signal, for example the injected current, over the potential of the cell
                "around": AROUND},  # mean of a signal around an event
    "simulation": {"first_s": 3.0, "high_s": 20.0, "period_s": 30.0, "speed": 1.0, "seed": 1,
                   "follows_s": None},  # started_by here: an imaging that listens begins so much later. null: none does
}


# ------------------------------------------------------------------ electrodes: a board with headstages instead of a cell
# Of the inputs of such a board: an electrode, the same one unfiltered, the LFP band that some probes give beside it, an analog input. Only of a SpikeGadgets
# unit: a digital line that is recorded as a channel, and the motion sensors of its headstage
UNITS = {"amp": "uV", "dc": "mV", "lfp": "uV", "adc": "V", "line": "0/1", "acc": "g", "gyro": "deg/s", "mag": "steps", "eeg": "uV", "aux": None}  # None: any
OF_PERSON = ("eeg", "aux")  # inputs of an amplifier for the EEG of people: an electrode on the scalp, and whatever else it sends


def _electrode_channels(headstage: str, count: int) -> list[dict]:
    return [{"name": f"CH{k}", "input": f"{headstage}-{k}", "units": UNITS["amp"]} for k in range(1, count + 1)]


ANALOG_INPUTS = [{"name": f"ADC{k}", "input": f"ADC{k}", "units": UNITS["adc"]} for k in range(1, 9)]
SAME = ("save_folder", "save_folders", "file_prefix", "raw_ending", "nwb", "records_folder", "min_free_disk_gb", "started_by", "stack_id_folder", "test_stack_id_folder",
        "stack_id_first", "current_stack_id_file", "traces", "rig", "recorder", "storage", "manipulator", "session_info", "simulation")
BLACKROCK = {"NSP": "Gemini NSP", "LEGACY_NSP": "Cerebus or NeuroPort (NSP)", "HUB1": "Gemini Hub 1", "HUB2": "Gemini Hub 2", "HUB3": "Gemini Hub 3",
             "NPLAY": "nPlay (a file that is played)"}
ONIX_HEADSTAGES = {"headstage-64": 2}  # number that its hub says
ONIX_VOLTS = 3.3, 10.8  # at the port: what the search of the maker can come to
ONIX_RANGES = {10.0: 0, 5.0: 2, 2.5: 1}  # of the analog inputs, V: their number

ELECTRODES: dict = {
    **{k: copy.deepcopy(EPHYS[k]) for k in SAME},
    "display": {**EPHYS["display"], "windows": [], "spacing_uv": 400.0, "spectrum_hz": 100.0,
                "hidden": [],  # names of the channels that are not drawn. They are in the file all the same
                "band_hz": [0.0, 0.0],  # the electrodes are drawn from and to this frequency. 0: no limit
                "impedance_limit_kohm": 0,  # the names of the electrodes with a lower impedance are green in the table of the impedances. 0: no limit
                "negative_up": False},
    "hardware": {"electrodes": "simulated",  # openephys | xdaq | neuropixels_pxi | neuropixels_onebox | neuropixels_xdaq | spikegadgets | spikegadgets_usb |
                 # intan_rhx | blackrock | onix | brain_flow | lsl | brainvision_rda | simulated
                 "lines": "none",  # none | ni | simulated; only opened if one of the lines below is entered
                 "manipulator": "none",
                 "person_screen": "none", "person_sound": "none"},  # stimuli for a person: engine/person/
    "file_ending": "LFP",  # S1-T350012_LFP.dat, see RECORDED
    "electrodes": {
        "sample_rate_hz": 30000.0,
        "block_ms": 5.0,  # read at once. While the closed loop is on: less, see closed_loop.latency_ms
        "low_hz": 0.1,  # band of the amplifiers in the headstage. The board takes the nearest that it can
        "high_hz": 7500.0,
        "dsp_hz": 0.6,  # the headstage takes out what is slower than this, after the numbers are made. 0: nothing is taken out
        "library": "",  # folder with the maker's libraries. Empty: where their own program puts them
        "impedance_hz": 1000.0,
    },
    # Only for a Neuropixels probe: drivers/neuropixels.py
    "neuropixels": {
        "basestation": None,  # which one, if there are several: slot in the PXIe chassis, or serial number of the OneBox or XDAQ. null: the only one with a probe
        "port": None,
        "dock": None,
        "electrodes": "",  # counted from 0 at the tip: 384-767, or with the shank 1:0-95, 2:0-95. Empty: the 384 nearest to the tip of the first shank
        "reference": "external",  # external | tip | ground; tip 2 to tip 4: that of another shank
        "ap_gain": 500,  # of a probe 1.0 or Opto, for the spike band and the LFP band: 50, 125, 250, 500, 1000, 1500, 2000 or 3000
        "lfp_gain": 250,
        "ap_from_300_hz": True,  # the same probes: the spike band begins at 300 Hz. false: at 0.5 Hz
        "calibration": "",  # folder with the files from imec for this probe. Empty: where Open Ephys has them
        "without_calibration": False,  # only for trying: the size of the signals is then not right
        "blue_site": 0,  # Opto: the site from 1 to 14 at which the light of this colour comes out. 0: none
        "red_site": 0,
    },
    # Only for a Main Control Unit of SpikeGadgets: drivers/electrodes/spikegadgets.py
    "spikegadgets": {
        "address": "192.168.0.254",  # of the unit in the network, as it is delivered
        "adc_bit_v": None,  # volts for 1 at the analog inputs of the Environmental Control Unit. null: not measured yet, they are then not recorded
        "stimulate": False,  # may the headstage give current? Nobody has tried it with pyRIS: first into a resistor, on an oscilloscope
    },
    # Only for a controller of Intan: drivers/electrodes/intan_rhx.py. As they are shown in RHX, under Network, Remote TCP Control
    "intan": {"address": "127.0.0.1", "command_port": 5000, "data_port": 5001},
    # Only for an instrument of Blackrock: drivers/electrodes/blackrock.py
    "blackrock": {
        "device": "NSP",  # LEGACY_NSP (Cerebus, NeuroPort) | NSP (Gemini) | HUB1 | HUB2 | HUB3 | NPLAY
        "filtered": False,  # at 30 kHz: the signal behind the filter that is set in the instrument, instead of the raw one
    },
    # Only for ONIX of Open Ephys: drivers/electrodes/onix.py
    "onix": {
        "port": "A",
        "headstage": "",  # headstage-64. Empty: not entered, the port then gets no voltage, because the wrong one breaks a headstage
        "volts": None,  # at the port. null: pyRIS finds what this cable needs, as the maker's software does
        "analog_range_v": 10.0,  # of the analog inputs, from - to +: 10, 5 or 2.5
    },
    # Only for an amplifier for the EEG of people: which electrodes the board measures against. Only written into the files. Empty: not entered
    "person_stimuli": copy.deepcopy(PERSON_STIMULI),  # what a person sees and hears: engine/person/settings.py
    "person": {
        "reference": "",  # for example A1, or linked earlobes
        "ground": "",
        "markers": "",  # name of a marker stream of the Lab Streaming Layer that is recorded too, * for all that there are when listening starts. Empty: none
    },
    # Only for an amplifier that is reached with BrainFlow: drivers/electrodes/brain_flow.py
    "brainflow": {
        "board": "",  # its name in BrainFlow, for example CYTON_BOARD
        "serial_port": "",  # COM3
        "mac_address": "",  # of a Bluetooth amplifier. Empty: the first one that is found
        "ip_address": "",
        "ip_port": 0,  # 0: not used
        "serial_number": "",
        "other_info": "",
        "rate_hz": 0,  # samples per second, if a command has changed it. 0: what BrainFlow says
        "timeout_s": 15,  # it is looked for so long
        "commands": "",  # sent before it starts, with spaces between them, as the maker describes them: /2 lets a Cyton send its analog inputs
    },
    # Only for a stream of the Lab Streaming Layer: drivers/electrodes/lsl.py
    "lsl": {
        "stream": "",  # its name. Empty: the only one of type EEG
        "source_id": "",  # only needed if several have the same name
        "unit": "",  # of the electrodes, if the stream does not say it: uV | mV | V. Empty: uV
    },
    # Only for BrainVision Recorder: drivers/electrodes/brainvision_rda.py
    "brainvision": {"address": "127.0.0.1", "port": 51244},
    # Taken off the electrodes for the detectors and the display, never in the file. Empty: nothing, they are as the headstage gives them, against its
    # own reference input; all: the mean of all electrodes; or the mean of some, names with commas between them
    "reference": "",
    # In the order in which they are in the file. input: headstage, dash, number of the electrode (A1-7), with dc at its end for the
    # unfiltered signal of a headstage for stimulation (1-7dc), or ADC1 to ADC8 (some boards: ADC16) for the analog inputs of the board. P1-7 is channel 7 of a Neuropixels
    # probe, P1-7lfp its LFP band. H1-7 is electrode 7 at a SpikeGadgets unit, DIN9 to DIN32 are digital inputs of its Environmental Control Unit, and ACCX, GYROX,
    # MAGX (Y, Z) the motion sensors of its headstage.
    "channels": [*_electrode_channels("A1", 32), *ANALOG_INPUTS],
    "trigger": {"channel": "TTL1",  # name of a channel; TTL1 to TTL16: digital input of the board; empty: lines.start_in
                "threshold": 2.0},
    # Digital lines of an NI board, with its name: Dev2/port0/line0. Empty: not used
    "lines": {
        "start_in": "",  # "pyRIS start trigger in"
        "start_line": "",  # "pyRIS start trigger out", only for started_by: here
        "sync": "",  # random pulses, recorded by this board and by the auxiliary recorder, to align the two afterwards
        "device": "",  # board of the pulse outputs
    },
    "sync": {"shortest_s": 0.5, "longest_s": 1.0},  # the line stays high, and low, for a random time between these, while listening
    "pulse_outputs": [],
    # Current through electrodes, with a headstage that can do that: electrical.py
    "stimulator": {
        # Of one electrode. null: not entered yet, a real headstage then gives no current. More is refused, never cut off
        "limit_ua": None,
        "limit_nc": None,  # charge of one phase: its current times its length
        # After the last pulse of a run the electrode is connected to the ground through a small current source, for what the two phases left. 0: not
        "recovery_ms": 1.0,
    },
    "stim": {"added": ["dbs"], "use": [], "dbs": {"sites": []}, "transcranial": {"sites": []}},  # modules of the page Stimulation: shown, used by the
    # experiment, their sites
    "stim_lines": {},  # these modules have none
    # Tetrodes that somebody moves by turning screws by hand: drive.py. How far each was turned is kept for each mouse
    "tetrode_drive": {"on": False,
                      "tetrodes": None,  # how many, and the way of one turn: offered when the log of a mouse begins. null: not known
                      "um_per_turn": None},
    "mouse_folder": "",  # on the server, with the log of each mouse. Empty: that of the program around this page, or only on this computer
    "mouse_folder_local": "data/mice_ephys",  # written first, then copied to mouse_folder
    "mouse_folder_keep_days": 30,  # what was not used for so long is deleted here, if it is in mouse_folder
    "test_mouse_folder": "data/mice_test_ephys",  # simulated devices
    "event_detectors": [],
    "closed_loop": {"on": False, "latency_ms": LATENCY_MS, "rules": []},
}

LSL_UNITS = {"": 1.0, "uV": 1.0, "mV": 1e3, "V": 1e6}  # microvolts for 1

RECORDED = ("EEG", "LFP", "tetrode")  # file_ending of electrodes, as the window offers it. Only names and folders differ, never the samples

INPUT = re.compile(r"(?:(?P<headstage>[A-Za-z]?\d+)-(?P<number>\d+)(?P<band>dc|lfp)?|ADC(?P<adc>1[0-6]|[1-9])|"
                   r"DIN(?P<line>9|[12]\d|3[0-2])|(?P<sensor>ACC|GYRO|MAG)(?P<axis>[XYZ])|(?P<person>EEG|AUX)(?P<of>[1-9]\d{0,3}))", re.IGNORECASE)
TTL = re.compile(r"TTL([1-9]|1[0-6])")
LINE = re.compile(r"[\w ]+/port\d+/line\d+", re.IGNORECASE)


def kind(cfg: dict) -> str:
    """What is recorded from: patch (a cell, analog inputs) or electrodes (headstages). Also the name of the section and of the drivers."""
    return "electrodes" if "electrodes" in cfg["hardware"] else "patch"


def board(cfg: dict) -> dict:
    """The settings of the board."""
    return cfg[kind(cfg)]


def input_of(channel: dict) -> tuple[str, str, int]:
    """(what it is, as in UNITS; headstage; number from 1)"""
    m = INPUT.fullmatch(str(channel.get("input") or "").strip())
    if m is None:
        raise ValueError(f"Channel {channel.get('name')}: {channel.get('input')!r} is no input. For example A1-7 for electrode 7 of headstage A1, "
                         "or ADC1.")
    if m["adc"]:
        return "adc", "", int(m["adc"])
    if m["line"]:
        return "line", "", int(m["line"])
    if m["person"]:
        return m["person"].lower(), "", int(m["of"])
    if m["sensor"]:
        return m["sensor"].lower(), "", "XYZ".index(m["axis"].upper()) + 1
    if int(m["number"]) < 1:
        raise ValueError(f"Channel {channel.get('name')}: electrodes are counted from 1.")
    return (m["band"] or "amp").lower(), m["headstage"].upper(), int(m["number"])


def of_person(cfg: dict) -> bool:
    """Is this the EEG of a person? Its samples are then floating point numbers, as such an amplifier gives them, and it says events in words."""
    return kind(cfg) == "electrodes" and any(input_of(c)[0] in OF_PERSON for c in cfg["channels"])


def sample_type(cfg: dict) -> str:
    """Of the raw data. Amplifiers for people measure with 24 bits, which 16 would cut."""
    return "float32" if of_person(cfg) else "int16"


def uses_lines(cfg: dict) -> bool:
    """Does this setup need the NI board beside the electrodes?"""
    return kind(cfg) == "electrodes" and bool(cfg["pulse_outputs"] or any(cfg["lines"][k] for k in ("start_in", "start_line", "sync")))


def electrodes(cfg: dict) -> list[str]:
    """Names of the channels that are electrodes."""
    return [c["name"] for c in cfg["channels"] if input_of(c)[0] in ("amp", "eeg")] if kind(cfg) == "electrodes" else []


MOST_TETRODES = 128


def tetrodes(cfg: dict) -> list[list[str]]:
    """The electrodes by fours, in the order of the channels."""
    names = electrodes(cfg)
    return [names[i:i + 4] for i in range(0, len(names) - 3, 4)]


REFERENCES = {"": "Headstage reference (as recorded)", "all": "Mean of all electrodes", "some": "Mean of these"}  # to choose from, live and later


def named(text, all_: list[str]) -> list[str]:
    """The electrodes that a reference is made of. text: as "reference" in the settings, all_: names of all electrodes."""
    text = str(text or "").strip()
    return list(all_) if text.lower() == "all" else [n for n in (x.strip() for x in text.split(",")) if n]


def reference(cfg: dict) -> list[str]:
    """Names of the channels whose mean is taken off the electrodes."""
    return named(cfg.get("reference"), electrodes(cfg))


STARTED_BY = ("trigger", "here")
MODES = {"current": ("pA", "pa"), "voltage": ("mV", "mv")}  # units of the command, and the ending of its settings
SHAPES = ("steps", "ramp", "pulses")


def latency_ms(cfg: dict) -> float:
    return float(cfg["closed_loop"].get("latency_ms", LATENCY_MS))


def late_ms(cfg: dict) -> float:
    return float(cfg["recorder"].get("late_ms", LATE_MS))


def block_of(cfg: dict, rate: float, quick: bool = False) -> int:
    """How many samples are read at once. quick: as the closed loop needs it. An event waits for the end of its block, then come the detectors and
    the start of the answer; both have to fit several times into the acceptable delay, because now and then something else holds them up."""
    ms = float(board(cfg)["block_ms"])
    return max(1, round(rate * min(ms, latency_ms(cfg) / BLOCKS) / 1000 if quick else rate * ms / 1000))


def at_once(cfg: dict, rate: float, waits: bool = False) -> int:
    """How many samples a board is to send at once, where that has to be set before it starts: few if there is a rule, which may be switched on, or if
    something waits for the start trigger."""
    return block_of(cfg, rate, waits or bool(cfg["closed_loop"]["rules"]))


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
    from .electrical import at_events
    from .loop import check_rule, command_volts
    from .protocol import command_hz
    p, r, cell = board(cfg), cfg["recorder"], kind(cfg) == "patch"
    if cfg["started_by"] not in STARTED_BY:
        raise ValueError(f"started_by is {' or '.join(STARTED_BY)}, not {cfg['started_by']}.")
    if not cfg["channels"]:
        raise ValueError("There is no channel.")
    names = _names(cfg["channels"], "A channel")
    inputs = [str(ch.get("input") or "").strip().lower() for ch in cfg["channels"]]
    for ch, name in zip(cfg["channels"], names):
        if not str(ch.get("input") or "").strip():
            if cell:
                continue  # not entered yet: a real board is then not opened (device.missing)
            raise ValueError(f"Channel {name} has no input.")
        if inputs.count(str(ch["input"]).strip().lower()) > 1:
            raise ValueError(f"Two channels have the same input: {ch['input']}.")
        if cell:
            number(ch.get("gain"), f"The gain of channel {name}", 0, above=True)
            if ch.get("per_volt") is not None and number(ch["per_volt"], f"Units per volt of channel {name}") == 0:
                raise ValueError(f"Units per volt of channel {name} cannot be 0.")
        elif (units := UNITS[input_of(ch)[0]]) is None:
            if not str(ch.get("units") or "").strip():
                raise ValueError(f"Channel {name}: enter its units, for example uV or V.")
        elif ch.get("units") != units:
            raise ValueError(f"Channel {name}: the units of the input {ch['input']} are {units}.")
    trigger = cfg["trigger"]["channel"]
    if cfg["started_by"] == "trigger" and trigger not in names and (cell or trigger and not TTL.fullmatch(trigger)):
        raise ValueError(f"The trigger channel {trigger} is not one of the channels.")
    number(cfg["trigger"]["threshold"], "The threshold of the start trigger")
    for key, words in (("pre_s", "before"), ("post_s", "after")):
        number(r[key], f"The time {words} the signal in s", 0, LONGEST_S)
    number(r["longest_s"], "The longest recording in s", 0)
    number(r.get("late_ms", LATE_MS), "The time in ms after which a start is late", 0)
    number(cfg["storage"]["max_file_min"], "The longest file in min", 0)
    if not re.fullmatch(r"\w+", str(cfg["file_ending"])):
        raise ValueError("The ending of the files can only have letters and digits.")
    raw_ending(cfg, ".dat")
    number(p["sample_rate_hz"], "The sampling rate in Hz", 100, 500000)
    number(p["block_ms"], "The time of a block in ms", 0.5, 1000)
    (_check_command if cell else _check_electrodes)(cfg, names)
    manipulator.check(cfg)
    outputs = _names(cfg["pulse_outputs"], "A pulse output")
    others = [COMMAND] if cell else at_events(cfg)
    if taken := {*others} & {*outputs}:
        raise ValueError(f"A pulse output cannot be called {min(taken)}.")
    detectors = _names(cfg["event_detectors"], "A detector")
    for d in cfg["event_detectors"]:
        check_detector(d, names, float(p["sample_rate_hz"]))
    if number(cfg["closed_loop"].get("latency_ms", LATENCY_MS), "The acceptable delay of the closed loop in ms", 0, 1000) < LOWEST_MS:
        raise ValueError(TOO_QUICK.format(latency_ms(cfg)))
    _names(cfg["closed_loop"]["rules"], "A rule")
    used = {}
    for rule in cfg["closed_loop"]["rules"]:
        check_rule(rule, detectors, [*outputs, *others], names)
        if rule["on"]:
            other = used.setdefault(rule["output"], rule["name"])
            if other != rule["name"]:  # what it does is prepared beforehand
                raise ValueError(f"The rules {other} and {rule['name']} both use the output {rule['output']}. Only one of them can be on.")
            c = cfg["command"] if cell else {}
            if rule["output"] == COMMAND and c[f"{MODES[c['mode']][1]}_per_v"] != 0:  # 0: off at the amplifier for now
                command_volts(cfg, rule, command_hz(cfg, float(p["sample_rate_hz"])))


def _check_command(cfg: dict, names: list[str]) -> None:
    c = cfg["command"]
    amplifier.check(cfg)
    number(cfg["patch"]["buffer_s"], "The memory of the driver in s", 1, 600)
    if c.get("step_us") is not None:
        number(c["step_us"], "The steps of the command in \u00b5s", 1, 10000)
    if c["mode"] not in MODES:
        raise ValueError(f"The mode of the amplifier is {' or '.join(MODES)}, not {c['mode']}.")
    for units, end in MODES.values():
        limit = number(c[f"limit_{end}"], "The limit of the command", 0)
        if abs(number(c[f"holding_{end}"], "The holding value")) > limit:
            raise ValueError(f"The holding value is {c[f'holding_{end}']:g} {units}, the limit is {limit:g} {units}.")


def _check_onix(o: dict) -> None:
    if o["port"] not in ("A", "B"):
        raise ValueError(f"The port of ONIX is A or B, not {o['port']}.")
    if o["headstage"] not in ("", *ONIX_HEADSTAGES):
        raise ValueError(f"The headstage at ONIX is {' or '.join(ONIX_HEADSTAGES)}, not {o['headstage']}. pyRIS does not know which voltage another one needs.")
    if o["volts"] is not None:
        number(o["volts"], "The voltage at the port of ONIX", *ONIX_VOLTS)
    if o["analog_range_v"] not in ONIX_RANGES:
        raise ValueError(f"The range of the analog inputs of ONIX is {', '.join(f'{r:g}' for r in ONIX_RANGES)} V, not {o['analog_range_v']}.")


def _check_person(cfg: dict) -> None:
    if other := next((c for c in cfg["channels"] if input_of(c)[0] not in OF_PERSON), None):
        raise ValueError(f"Channel {other['name']}: an amplifier for people has the inputs EEG1, EEG2 and so on, and AUX1, AUX2 and so on, not {other['input']}.")
    if TTL.fullmatch(cfg["trigger"]["channel"]):
        raise ValueError(f"This amplifier has no input {cfg['trigger']['channel']}. Choose the channel that has the start trigger, or start the recordings here.")
    b, v = cfg["brainflow"], cfg["brainvision"]
    for value, words in ((b["ip_port"], "The port of the amplifier"), (v["port"], "The port of BrainVision Recorder")):
        if number(value, words, 0, 65535) % 1:
            raise ValueError(f"{words} has to be a whole number.")
    number(b["rate_hz"], "The sampling rate of the amplifier in Hz", 0, 20000)
    number(b["timeout_s"], "The time to look for the amplifier in s", 1, 600)
    if not str(v["address"]).strip():
        raise ValueError("The address of the computer with BrainVision Recorder is missing. 127.0.0.1 is this computer.")
    if cfg["lsl"]["unit"] not in LSL_UNITS:
        raise ValueError(f"The unit of the stream is uV, mV or V, not {cfg['lsl']['unit']}.")


def _check_electrodes(cfg: dict, names: list[str]) -> None:
    e, lines = cfg["electrodes"], cfg["lines"]
    low = number(e["low_hz"], "The lower end of the band in Hz", 0.09, 500)
    number(e["high_hz"], "The upper end of the band in Hz", max(low, 100), 20000, above=True)
    number(e["dsp_hz"], "The frequency of the offset filter in Hz", 0, 10000)
    number(e["impedance_hz"], "The frequency for impedances in Hz", 20, 5000)
    for key, words in (("limit_ua", "The highest current in µA"), ("limit_nc", "The highest charge of a phase in nC")):
        if cfg["stimulator"][key] is not None:
            number(cfg["stimulator"][key], words, 0, above=True)
    number(cfg["stimulator"]["recovery_ms"], "The time for the charge that is left in ms", 0, 100)
    for key, words, high in (("tetrodes", "The number of movable tetrodes", MOST_TETRODES), ("um_per_turn", "The way of one turn in µm", 5000)):
        if cfg["tetrode_drive"][key] is not None:
            number(cfg["tetrode_drive"][key], words, 0, high, above=True)
    for key in ("blue_site", "red_site"):
        number(cfg["neuropixels"][key], "The site for light of the probe", 0, 14)
    if address := str(cfg["spikegadgets"]["address"]).strip():  # empty: as it is delivered
        try:
            ipaddress.IPv4Address(address)
        except ValueError:
            raise ValueError(f"The address of the SpikeGadgets unit has to be four numbers, such as 192.168.0.254, not {address}.") from None
    if not isinstance(cfg["spikegadgets"]["stimulate"], bool):
        raise ValueError("Current from a SpikeGadgets headstage is either allowed or not (true, false).")
    if cfg["spikegadgets"]["adc_bit_v"] is not None:
        number(cfg["spikegadgets"]["adc_bit_v"], "Volts for 1 at the analog inputs of SpikeGadgets", 0, 0.1, above=True)
    if not str(cfg["intan"]["address"]).strip():
        raise ValueError("The address of the computer with RHX is missing. 127.0.0.1 is this computer.")
    for key, words in (("command_port", "commands"), ("data_port", "samples")):
        if number(cfg["intan"][key], f"The port of RHX for {words}", 1, 65535) % 1:
            raise ValueError(f"The port of RHX for {words} has to be a whole number.")
    if cfg["blackrock"]["device"] not in BLACKROCK:
        raise ValueError(f"The Blackrock instrument is one of {', '.join(BLACKROCK)}, not {cfg['blackrock']['device']}.")
    if not isinstance(cfg["blackrock"]["filtered"], bool):
        raise ValueError("The signal of a Blackrock instrument is either filtered or not (true, false).")
    _check_onix(cfg["onix"])
    if of_person(cfg):
        _check_person(cfg)
        check_stimuli(cfg["person_stimuli"])
    if missing := [n for n in reference(cfg) if n not in electrodes(cfg)]:
        raise ValueError(f"The reference {missing[0]} is not one of the electrodes.")
    if cfg["started_by"] == "trigger" and not cfg["trigger"]["channel"] and not lines["start_in"]:
        raise ValueError("It is not entered where the start trigger comes in: a channel, a digital input (TTL1) or a line of an NI board.")
    for key in ("start_in", "start_line", "sync"):
        if lines[key] and not LINE.fullmatch(str(lines[key]).strip()):
            raise ValueError(f"{lines[key]} is not a line of an NI board. For example Dev2/port0/line0.")
    if uses_lines(cfg) and cfg["hardware"]["lines"] == "none":
        raise ValueError("A line of an NI board is entered, but no NI board is chosen for the digital lines.")
    used = [str(lines[k]).strip().lower() for k in ("start_in", "start_line", "sync") if lines[k]]
    if len(set(used)) < len(used):
        raise ValueError("Two signals have the same line of the NI board.")
    shortest = number(cfg["sync"]["shortest_s"], "The shortest time of the sync pulse in s", 0.05, 60)
    number(cfg["sync"]["longest_s"], "The longest time of the sync pulse in s", shortest, 60)


COMMAND = "Command"  # the analog output, among the outputs of the rules
