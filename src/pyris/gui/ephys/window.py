"""The window of a setup for electrophysiology: patch clamp, or electrodes (EEG, LFP). Its page ephys has what is given to the cell or what is at
the electrodes, and what is looked for, on the left; the signals on the right.

It listens as soon as the board is there. Recordings are started by the start trigger of another program, the main one, or with Record if this is the
main one, as chosen below the tabs (starter.py).
"""

from __future__ import annotations

import threading
import time

from PySide6 import QtCore, QtWidgets

from labstyle import SIZE, icon, set_kind

from ...drivers import choices, devices
from ...engine.auxrec.settings import LONGEST_S, START_IN
from ...engine.config import START_OUT
from ...engine.ephys.engine import ARMED
from ...engine.ephys.host import called
from ...engine.ephys.settings import BLACKROCK, LOWEST_MS, ONIX_HEADSTAGES, ONIX_RANGES, ONIX_VOLTS, RECORDED, check, kind, of_person
from ...engine.files import SOURCES, SPACE, FolderWatch
from ...engine.manipulator import FLATTEST_DEG, INWARD, LONGEST_PIECE_S, NAMES
from .. import pages_part, shared_part, theme
from ..base_window import BaseWindow
from ..borders import SIDE, UP, Borders
from ..detach import seen
from ..live_view import NoView
from ..manipulator_panel import ManipulatorPanel
from ..recording_list import RecordingsPanel
from ..settings_page import RESTART, SettingsPage, _Field as F, file_limit, nwb_file, own_ending
from ..stim_page import StimPage
from ..triggers import share
from .cell_panel import CellPanel
from .channels_page import ChannelsPage
from .devices_page import DevicesPage
from .drive_panel import DrivePanel
from .electrode_panel import ElectrodePanel
from .fields import Fields, Item
from .lists import ACCEPTABLE, DetectorList, RuleList
from .protocol_view import ProtocolView
from .sites_view import SitesView
from .starter import MAIN, ask_to_end, roles
from .traces import Traces
from .views import CellAnswers, ElectrodeAnswers, Signals

PAGES = {"Ephys": "ephys", "VR": "virtual-reality", "Stim": "lightning", "Channels": "bnc", "Devices": "plug", "Settings": "gear"}  # name: icon

BY_HAND = "From the manual of the amplifier. Not used if the amplifier tells it"


def sections(cfg: dict, imaging: bool = False) -> list[tuple]:
    """imaging: as a page of an imaging program, whose own page Settings has what counts for all its recordings."""
    return [
        ("General", ("file_prefix", "raw_ending", "nwb", "records_folder", "stack_id_folder", "min_free_disk_gb"), RESTART, [
            F(("stack_id_folder",), "Folder with the stack IDs", tip="Only needed if this is the main program, the one that starts the recordings"),
            F(("records_folder",), "Folder for events and settings of the recordings", tip="The save folder gets only the raw data"),
            F(("file_prefix",), "File name prefix"),
            *own_ending(cfg, ".dat"),
            *([] if imaging else nwb_file(cfg)),
            F(("min_free_disk_gb",), "Tell when less is free on disk", "float", lo=0, hi=100000, decimals=0, suffix=" GB")]),
        ("Storage", (), "The limit for the length of a file is set for all recordings of this program together, on its own page Settings (Storage, Limit the "
         "length of a file).", []) if imaging else
        ("Storage", ("storage",), "For recordings that are started here, from the next one on. As a listener, this program begins a new file with each file "
         "of the main program.",
         file_limit("No limit: a recording is one file, however long it is. A computer with less memory than that may not be able to open it. "
                    "The free disk space is checked as before.")),
        *(_patch_sections() if kind(cfg) == "patch" else _electrode_sections(cfg)),
        ("Closed loop", ("closed_loop",), "The same field is on the page Electrophysiology, beside the rules.", [
            F(("closed_loop", "latency_ms"), "Acceptable delay", "float", lo=0.01, hi=1000, decimals=2, suffix=" ms",
              tip=f"{ACCEPTABLE}. The shortest possible is {LOWEST_MS:g} ms")]),
        _manipulator_section(cfg),
        *([("Pulse outputs", ("pulse_outputs",), RESTART, [
            F(("pulse_outputs", k, key), words, tip=tip) for k in range(len(cfg["pulse_outputs"])) for key, words, tip in (
                ("name", "Name", "Of the output in the rules of the closed loop"), ("counter", "Counter of the board", "For example ctr0"),
                ("terminal", "Terminal", "Where the pulses come out, for example PFI12"))])] if cfg["pulse_outputs"] else []),
    ]


def _patch_sections() -> list[tuple]:
    return [
        ("Board", ("hardware", "patch"), RESTART, [
            F(("hardware", "patch"), "Board", "choice", choices("patch")),
            F(("patch", "device"), "Name in NI MAX"),
            F(("patch", "sample_rate_hz"), "Sampling rate per channel", "float", lo=100, hi=500000, decimals=0, suffix=" Hz"),
            F(("patch", "range_v"), "Input range (plus and minus)", "float", lo=0.1, hi=10, suffix=" V"),
            F(("patch", "terminal"), "Wiring of the inputs", "choice",
              [("DIFF", "Differential"), ("RSE", "Against ground (RSE)"), ("NRSE", "Against AI SENSE (NRSE)"), ("DEFAULT", "Default of the board")]),
            F(("patch", "block_ms"), "Read at once", "float", lo=0.5, hi=1000, decimals=1, suffix=" ms",
              tip="While the closed loop is on, less is read at once: see its acceptable delay"),
            F(("patch", "buffer_s"), "Memory of the driver", "float", lo=1, hi=600, decimals=0, suffix=" s"),
            F(("patch", "start_line"), START_OUT, tip="For example port0/line0. High while a recording runs that was started here. Empty: none")]),
        ("Amplifier", ("hardware", "amplifier", "command"), RESTART, [
            F(("hardware", "amplifier"), "Tells its mode and gains", "choice", [(k, "No, they are entered by hand") if k == "none" else (k, words)
                                                                            for k, words in choices("amplifier")]),
            F(("amplifier", "primary"), "Input for its primary output", tip="Only if it tells its settings. It is the input of Vm or of Im"),
            F(("amplifier", "secondary"), "Input for its secondary output", tip="Only if it tells its settings. It is the other one of Vm and Im"),
            F(("amplifier", "channel"), "Channel of the amplifier", "choice", [(k, str(k)) for k in (1, 2)]),
            F(("amplifier", "serial"), "Serial number", tip="Only if several amplifiers are connected to this computer"),
            F(("command", "output"), "Output for the command"),
            F(("command", "pa_per_v"), "Command in current clamp, pA for 1 V", "number", tip=BY_HAND),
            F(("command", "mv_per_v"), "Command in voltage clamp, mV for 1 V", "number", tip=BY_HAND),
            F(("command", "limit_pa"), "Highest current (plus and minus)", "float", lo=0, hi=1e5, decimals=0, suffix=" pA", tip="More is refused"),
            F(("command", "limit_mv"), "Highest potential (plus and minus)", "float", lo=0, hi=1000, decimals=0, suffix=" mV", tip="More is refused")]),
    ]


def _manipulator_section(cfg: dict) -> tuple:
    def limit(key, words, suffix, tip=""):
        return F(("manipulator", key), words, "float", lo=1, hi=20000, decimals=0, suffix=suffix, tip=tip)
    name = cfg["hardware"].get("manipulator")
    driver = devices("manipulator")[name].driver if name in devices("manipulator") else name
    in_network = driver == "ump"
    axes = {"ump": SENSAPEX_AXES, "scientifica": SCIENTIFICA_AXES}.get(driver)
    number = "Number of {} in the control box" if axes is None else "{} is the axis"
    units = axes or [(None, "Not used"), *((n, str(n)) for n in range(1, 10))]
    ways = [(None, "Not known"), (1, "Up"), (-1, "Down")]
    return ("Micromanipulator", ("hardware", "manipulator"), RESTART, [
        F(("hardware", "manipulator"), "Micromanipulator", "choice", choices("manipulator")),
        *(_sensapex_fields(name in devices("manipulator")) if in_network else [F(("manipulator", "com_port"), "COM port", tip="Of the control box, for example COM3")]),
        *(F(("manipulator", "axes", a, "unit"), number.format(words), "choice",
             units if a == "approach" or driver != "scientifica" else units[:-1]) for a, words in NAMES.items()),
        *([F(("manipulator", "approach_deg"), "Angle of the pipette above the horizontal (°)", "number", tip=f"{FLATTEST_DEG} to {90 - FLATTEST_DEG}. For the way "
             "along the pipette"),
           F(("manipulator", "approach_x"), "Along the pipette, the count of X goes", "choice", [(None, "Not known"), (1, "As that of Z"), (-1, "Against that of Z")],
             tip="Without a pipette, look at the positions while the approach switch of the hand control is on")] if driver == "scientifica" else []),
        *(F(("manipulator", "axes", a, "deeper"), f"The count of {NAMES[a]} goes, on the way into the brain", "choice", ways,
            tip="Try it without a pipette. Until it is known, only single steps are possible") for a in INWARD),
        F(("manipulator", "goes_in_with"), "Into the brain goes", "choice", [(a, NAMES[a]) for a in INWARD]),
        limit("fastest_in_um_s", "Fastest inwards", " µm/s", "More is refused"),
        limit("fastest_um_s", "Fastest otherwise", " µm/s", "More is refused"),
        limit("deepest_um", "Deepest below the surface of the brain", " µm", "More is refused"),
        limit("longest_um", "Longest way while no surface is set", " µm", "More is refused"),
        limit("out_um", "Take out ends above the brain at", " µm", "Where the button Take out stops, counted from the surface of the brain")])


SENSAPEX_AXES = [(None, "Not used"), (1, "X"), (2, "Y"), (3, "Z"), (4, "D")]
SCIENTIFICA_AXES = [(None, "Not used"), (1, "X"), (2, "Y"), (3, "Z"), (4, "X and Z together, along the pipette")]


def _sensapex_fields(defined: bool) -> list:
    """Of a manipulator in a network. What its maker's library lets one choose; the calibrations drive every axis to its end and stay with the control unit.
    defined: its file in devices/ says how far it goes."""
    as_there = [(None, "As at the control unit"), (True, "On"), (False, "Off")]
    return [
        F(("manipulator", "device_number"), "Number of the manipulator", "choice", [(None, "Not entered"), *((n, str(n)) for n in range(1, 20))],
          tip="As in the settings of its control unit"),
        F(("manipulator", "group"), "Group", "choice", [(n, "ABCDEFGHIJ"[n]) for n in range(10)], tip="As in the settings of its control unit"),
        F(("manipulator", "address"), "Address of its network", tip="Empty: the maker's, 169.254.255.255"),
        *([] if defined else [F(("manipulator", "travel_um"), "Travel of each axis, µm", "number", tip="From 0 to here. More is refused")]),
        F(("manipulator", "piece_s"), "A way is gone in pieces of, s", "number", empty="0.25", tip="Longer pieces are smoother. If the computer or the cable fails, the tip goes on "
          f"to the end of a piece. Stop works at any time. At most {LONGEST_PIECE_S:g} s"),
        F(("manipulator", "arrived_um"), "It has arrived when it is so near, µm", "number", empty="0.5", tip="Until it is, its order is sent again, five times at most"),
        F(("manipulator", "max_acceleration_um_s2"), "Highest acceleration", "int", lo=0, hi=1_000_000, suffix=" µm/s²", tip="0: its own"),
        F(("manipulator", "soft_start"), "Soft start", "choice", as_there, tip="It starts and turns gently. The maker advises against it with the slowest speed of the wheel"),
        F(("manipulator", "own_slow_speed"), "Slow speed of its own", "choice", as_there, tip="The maker's custom slow speed, for the wheel")]


def _electrode_sections(cfg: dict) -> list[tuple]:
    line = "With the name of the NI board, for example Dev2/port0/line0. Empty: not used"
    if of_person(cfg):
        return [
            ("Amplifier", ("hardware", "electrodes"), RESTART, [
                F(("hardware", "electrodes"), "Amplifier", "choice", choices("electrodes")),
                F(("electrodes", "block_ms"), "Read at once", "float", lo=0.5, hi=1000, decimals=1, suffix=" ms",
                  tip="While the closed loop is on, less is read at once: see its acceptable delay")]),
            *_other_makers(cfg),
            ("Person", ("person",), RESTART, [
                F(("person", "reference"), "Reference electrode", tip="Its place, for example A1. pyRIS only writes it into the files"),
                F(("person", "ground"), "Ground electrode", tip="Its place, for example Fpz. pyRIS only writes it into the files"),
                F(("person", "markers"), "Marker stream", tip="Of the Lab Streaming Layer, from PsychoPy or another program for stimuli: its name, or * for all. Empty: none")]),
            ("Stimuli for a person", ("hardware", "person_stimuli"), "What is shown, and when, is set on the page Sensory stimuli. " + RESTART, [
                F(("hardware", "person_screen"), "Screen, projector or VR headset", "choice", choices("person_screen")),
                F(("person_stimuli", "screen", "monitor"), "Number of the screen", "int", lo=0, hi=16, tip="Of the screens of this computer, 1 is the first. The stimuli fill it, "
                  "so not that of pyRIS. 0: not entered. A VR headset needs none"),
                F(("hardware", "person_sound"), "Sound card", "choice", choices("person_sound"), tip="A VR headset has its own sound"),
                F(("person_stimuli", "sound", "device"), "Its name", tip="A part of it is enough, as Windows lists it. Empty: the usual one of the computer")]),
            _lines_section(cfg, line)]
    return [
        ("Board", ("hardware", "electrodes"), RESTART, [
            F(("hardware", "electrodes"), "Board", "choice", choices("electrodes")),
            F(("electrodes", "sample_rate_hz"), "Sampling rate per channel", "float", lo=1000, hi=30000, decimals=0, suffix=" Hz"),
            F(("electrodes", "low_hz"), "Band of the amplifiers from", "float", lo=0.09, hi=500, decimals=4, suffix=" Hz"),
            F(("electrodes", "high_hz"), "to", "float", lo=100, hi=20000, decimals=1, suffix=" Hz"),
            F(("electrodes", "dsp_hz"), "Offset filter of the headstage", "float", lo=0, hi=10000, decimals=4, suffix=" Hz",
              tip="It takes out what is slower than this. 0: off. All three get the nearest value that the headstage can"),
            F(("electrodes", "block_ms"), "Read at once", "float", lo=0.5, hi=1000, decimals=1, suffix=" ms",
              tip="While the closed loop is on, less is read at once: see its acceptable delay"),
            F(("electrodes", "impedance_hz"), "Impedances are measured at", "float", lo=20, hi=5000, decimals=0, suffix=" Hz"),
            F(("electrodes", "library"), "Folder with the maker's libraries", tip="Open Ephys board, ONIX, and Neuropixels with imec's library. Empty: where Open Ephys has put them")]),
        *_probe_section(cfg), *_spikegadgets_section(cfg), *_other_makers(cfg),
        ("Movable tetrodes", ("tetrode_drive",), "For tetrodes that are moved by turning screws by hand. pyRIS then has a tab Depth, where each turn is "
         "entered, and saves their depths with every recording.", [
            F(("tetrode_drive", "on"), "Log how far each tetrode is turned", "bool"),
            F(("tetrode_drive", "tetrodes"), "Tetrodes that can be moved", "number", tip="Offered when the log of a mouse begins"),
            F(("tetrode_drive", "um_per_turn"), "One turn moves a tetrode by, µm", "number", tip="The pitch of the screws. Offered when the log of a mouse "
              "begins; a log that has begun keeps its own")]),
        ("Mouse folder", ("mouse_folder", "mouse_folder_local", "mouse_folder_keep_days"), RESTART, [
            F(("mouse_folder",), "Folder of the mice on the server", tip="With the logs of the tetrodes. Empty: that of the imaging program around this page, "
              "or none"),
            F(("mouse_folder_local",), "Folder on this computer", tip="Everything is written here first and then copied to the server"),
            F(("mouse_folder_keep_days",), "Delete on this computer when not used for", "int", lo=1, hi=3650, suffix=" days")]),
        ("Stimulator", ("stimulator",), RESTART, [
            F(("stimulator", "limit_ua"), "Highest current of an electrode, µA", "number", tip="For the electrodes that are used. More is refused. Empty: not "
              "known, then a real headstage gives no current"),
            F(("stimulator", "limit_nc"), "Highest charge of a phase, nC", "number", tip="The current times the length of a phase: 100 µA for 100 µs are "
              "10 nC. It follows from the area and the material of the electrode. More is refused"),
            F(("stimulator", "recovery_ms"), "After the pulses the electrode is grounded for", "float", lo=0, hi=100, decimals=1, suffix=" ms",
              tip="Through a small current source, for the charge that the two phases left. 0: not")]),
        _lines_section(cfg, line),
    ]


def _lines_section(cfg: dict, line: str) -> tuple:
    return ("NI board beside it", ("hardware", "lines", "sync"), RESTART, [
            F(("hardware", "lines"), "Digital lines", "choice", choices("lines")),
            F(("lines", "sync"), "Sync pulse", tip="Goes to an input of this board and to the auxiliary recorder. " + line),
            F(("sync", "shortest_s"), "It stays high, and low, for at least", "float", lo=0.05, hi=60, decimals=2, suffix=" s"),
            F(("sync", "longest_s"), "and at most", "float", lo=0.05, hi=60, decimals=2, suffix=" s"),
            F(("lines", "start_in"), START_IN, tip="Only if it does not come in at the board for the electrodes. " + line),
            F(("lines", "start_line"), START_OUT, tip="High while a recording runs that was started here. " + line),
            *([F(("lines", "device"), "Board of the pulse outputs", tip="Name in NI MAX")] if cfg["pulse_outputs"] else [])])


def _driver_of(cfg: dict) -> str:
    name = cfg["hardware"]["electrodes"]
    return devices("electrodes")[name].driver if name in devices("electrodes") else name


def _spikegadgets_section(cfg: dict) -> list[tuple]:
    if _driver_of(cfg) not in ("spikegadgets", "spikegadgets_usb"):
        return []
    ethernet = [] if _driver_of(cfg) == "spikegadgets_usb" else [
        F(("spikegadgets", "address"), "Address of the Main Control Unit", tip="In the network. 192.168.0.254 unless somebody has changed it in Trodes"),
        F(("spikegadgets", "stimulate"), "The headstage may give current", "bool", tip="Needs the maker's Stimulation Headstage Combiner Unit. Nobody has tried it with "
          "pyRIS: before an animal, look at the current with a resistor on an oscilloscope")]
    return [("SpikeGadgets", ("spikegadgets",), RESTART, [
        *ethernet,
        F(("spikegadgets", "adc_bit_v"), "Volts for 1 at the analog inputs", "number", tip="Of the Environmental Control Unit. The maker does not publish it: "
          "measure a known voltage. Empty: not known, the analog inputs are then not recorded")])]


def _other_makers(cfg: dict) -> list[tuple]:
    """Only for a setup with one of these."""
    f = "brainflow"
    return {
        "brain_flow": [("BrainFlow", (f,), RESTART, [
            F((f, "board"), "Name in BrainFlow", tip="As in its list of boards, for example ANT_NEURO_EE_411_BOARD. That of a device in the list above is entered already"),
            F((f, "serial_port"), "COM port", tip="Of the dongle or the cable, for example COM3. Empty: the amplifier has none"),
            F((f, "mac_address"), "Bluetooth address", tip="Only if several are near. Empty: the first one that is found"),
            F((f, "ip_address"), "Address in the network", tip="Only for an amplifier in a network"),
            F((f, "ip_port"), "Port in the network", "int", lo=0, hi=65535, tip="0: none"),
            F((f, "serial_number"), "Serial number", tip="Only if several are connected"),
            F((f, "other_info"), "Further information", tip="What BrainFlow calls other_info, for some amplifiers"),
            F((f, "rate_hz"), "Sampling rate, if a command changes it", "float", lo=0, hi=20000, decimals=0, suffix=" Hz", tip="0: the usual one of this amplifier. A wrong one is noticed after 20 s"),
            F((f, "timeout_s"), "It is looked for", "int", lo=1, hi=600, suffix=" s", tip="So long pyRIS waits for the answer of the amplifier"),
            F((f, "commands"), "Commands before the start", tip="As the maker describes them, with spaces between them. /2 lets a Cyton send its analog inputs instead of the acceleration")])],
        "lsl": [("Lab Streaming Layer", ("lsl",), RESTART, [
            F(("lsl", "stream"), "Name of the stream", tip="As the program of the amplifier calls it. Empty: the only one of type EEG"),
            F(("lsl", "source_id"), "Its source", tip="Only if several streams have the same name"),
            F(("lsl", "unit"), "Unit of the electrodes", "choice", [("", "As the stream says, otherwise µV"), ("uV", "µV"), ("mV", "mV"), ("V", "V")], tip="Only if the stream names a wrong unit or none")])],
        "brainvision_rda": [("BrainVision Recorder", ("brainvision",), RESTART, [
            F(("brainvision", "address"), "Computer with Recorder", tip="127.0.0.1 is this one"),
            F(("brainvision", "port"), "Port", "int", lo=1, hi=65535, tip="51244: samples of 32 bits. pyRIS reads only these")])],
        "intan_rhx": [("Intan RHX", ("intan",), RESTART, [
            F(("intan", "address"), "Computer with RHX", tip="127.0.0.1 is this one. Another one only over a network of its own: the samples of all electrodes come through it"),
            F(("intan", "command_port"), "Port for commands", "int", lo=1, hi=65535, tip="As in RHX: Network, Remote TCP Control"),
            F(("intan", "data_port"), "Port for samples", "int", lo=1, hi=65535, tip="As in RHX: Network, Remote TCP Control, Data Output, Waveform")])],
        "blackrock": [("Blackrock", ("blackrock",), RESTART, [
            F(("blackrock", "device"), "Instrument", "choice", list(BLACKROCK.items()), tip="Which one is connected. With two Gemini Hubs: the one to record"),
            F(("blackrock", "filtered"), "Take the filtered signal", "bool", tip="Only at 30 kHz: behind the filter that is set in the instrument. Off: the raw signal. Lower "
              "rates are always filtered")])],
        "onix": [("ONIX", ("onix",), "The wrong voltage breaks a headstage. pyRIS switches a port on only if the headstage is entered here, and off again if another one is "
                  "there. " + RESTART, [
            F(("onix", "port"), "Port with the headstage", "choice", [("A", "A"), ("B", "B")], tip="At the breakout board. pyRIS gives voltage only to this one"),
            F(("onix", "headstage"), "Headstage", "choice", [("", "Not entered: no voltage"), *((h, h) for h in ONIX_HEADSTAGES)], tip="The one that is really at this port. Its voltage is on before pyRIS can ask who is there"),
            F(("onix", "volts"), "Voltage at the port", "number", tip=f"From {ONIX_VOLTS[0]:g} to {ONIX_VOLTS[1]:g} V. Empty: pyRIS finds what this cable needs, as the maker's "
              "software does. More than 5.5 V at the headstage itself can break it"),
            F(("onix", "analog_range_v"), "Range of the analog inputs", "choice", [(r, f"\u00b1{r:g} V") for r in ONIX_RANGES], tip="Of all 12. A smaller range has finer steps")])],
    }.get(_driver_of(cfg), [])


def _probe_section(cfg: dict) -> list[tuple]:
    """Only for a setup with a Neuropixels probe."""
    if not _driver_of(cfg).startswith("neuropixels"):
        return []
    from ...drivers.neuropixels import COLOURS, GAINS, REFERENCES, SITES

    def which(key, words, most):
        return F(("neuropixels", key), words, "choice", [(None, "The only one with a probe"), *((n, f"{n}") for n in range(1, most + 1))],
                 tip="Where the probe is plugged in. Only needed if several probes are connected")
    gains, sites = [(g, f"{g}") for g in GAINS], [(0, "None"), *((n, f"{n}") for n in range(1, SITES + 1))]
    ones = "Probes 1.0 and Opto only"
    return [("Neuropixels probe", ("neuropixels",), RESTART, [
        F(("neuropixels", "basestation"), "Basestation", tip="Slot in the PXIe chassis, or serial number of the OneBox or XDAQ. Empty: the only one with a probe"),
        which("port", "Port", 4), which("dock", "Dock at the headstage", 2),
        F(("neuropixels", "electrodes"), "Electrodes", tip="Counted from 0 at the tip: 384-767. For four shanks with the shank: 1:0-95, 2:0-95, 3:0-95, 4:0-95. "
          "Empty: the 384 nearest to the tip"),
        F(("neuropixels", "reference"), "Reference", "choice", [(r, r.capitalize()) for r in REFERENCES], tip="Tip 2 to 4: that of another shank. Ground: only "
          "newer probes 2.0"),
        F(("neuropixels", "ap_gain"), "Gain of the spike band", "choice", gains, tip=ones),
        F(("neuropixels", "lfp_gain"), "Gain of the LFP band", "choice", gains, tip=ones),
        F(("neuropixels", "ap_from_300_hz"), "Spike band only from 300 Hz", "bool", tip=ones),
        F(("neuropixels", "calibration"), "Folder with its calibration", tip="The files that imec sends for each probe. Empty: the folder CalibrationInfo of Open Ephys"),
        F(("neuropixels", "without_calibration"), "Use it without calibration", "bool", tip="Only for trying: the size of the signals is then not right"),
        *(F(("neuropixels", f"{c}_site"), f"Site for {c} light", "choice", sites, tip="Neuropixels Opto only. Counted from the tip. The lasers are switched on the "
            "page Stimulation") for c in COLOURS)])]


class EphysWindow(BaseWindow):
    DRAWN_S = 0.06

    host_state = None  # in the top bar of the window that this one is a page of
    partners = None  # among_boards
    ALONE_S = 2.0  # so long after the start of its recording the start trigger is missing for certain

    def __init__(self, engine, host=None):
        """host: the window with the page ephys (page.py) that shows this one. Its page Stim has the stimulation then."""
        self.PAGES = tuple(p for p in PAGES if (p != "Stim" or engine.stim.keys() and host is None) and (p != "VR" or engine.person))
        self.PAGE_ICONS = tuple(PAGES[p] for p in self.PAGES)
        super().__init__(engine, host)
        self.resize(1700, 1050)
        if not self.engine.cell:
            self.DRAWN_S = 0.1  # many lines
        self._auto = True  # listen as soon as the board is connected
        self._drawn = 0.0
        self._listed = 0
        self._tried = None  # save folder that was tried last while it listened
        self._alone_since = self._alone_told = None  # the recording of the window around it that this one misses
        self._followed = False  # it has recorded something while the window around it recorded
        self.ephys_page = None  # that this window is in, see as_page
        self.main_page = page = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        columns = Borders(SIDE, "columns")
        row.addWidget(columns)
        side = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(side)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.parts = QtWidgets.QTabBar()
        self.parts.setDrawBase(False)
        self.parts.setExpanding(False)
        lay.addWidget(self.parts)
        self.stack = QtWidgets.QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.source = CellPanel(engine, self._change, self._problem) if self.engine.cell else \
            ElectrodePanel(engine, self._change, self._problem, self._listen)
        self.detectors, self.rules = DetectorList(engine, self._change), RuleList(engine, self._change)
        self.drive = None if self.engine.cell else DrivePanel(engine, self._problem)
        done = RecordingsPanel(("name", "started", "duration", "status"), "Made since the program started, newest first", kind="Recordings since the start")
        self.table = done.table
        parts = {"Cell": self.source} if self.engine.cell else {"Electrodes": self.source, "Impedances": self.source.impedance_panel, "Depth": self.drive}
        parts.update({"Events": self.detectors, "Closed loop": self.rules, "Recordings": done})
        self.part_names = tuple(parts)
        for name, w in parts.items():
            area = QtWidgets.QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
            area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            area.setWidget(w)
            self.parts.addTab(name)
            self.stack.addWidget(area)
        if self.drive:
            self.parts.setTabVisible(self.part_names.index("Depth"), engine.drive.on)
        self.parts.currentChanged.connect(self._part)
        self.left = lay
        self._build_recording()
        columns.add(side, 480)
        right = columns.add(Borders(UP, "rows"), share=1)
        if self.engine.cell:
            self.signals, self.answers = Signals(engine), CellAnswers(engine, self._problem)
        else:
            self.signals, self.answers = Traces(engine), ElectrodeAnswers(engine, self._problem)
        right.add(self.signals, share=5)
        right.add(self.answers, share=3)
        self.live_view.cover = NoView(page, (self.signals, self.answers))
        self.devices, self.channels = DevicesPage(engine, self._connect_all), ChannelsPage(engine)
        self._tested_on = None  # the page of these two on which an output was switched on by hand
        self.stim_views, self.tip, self.stim = {}, None, None
        if engine.stim.keys():
            self._build_stim_views()
        if "Stim" in self.PAGES and "Stim" not in self.added:  # else a locked page: this board cannot stimulate
            self.stim = StimPage(engine, self.stim_views, [(self.tip, tuple(self.stim_views))])
            self.stim.parts_made.connect(self.detach.restore)
        self.person = None
        if engine.person:
            from .person_page import PersonPage  # with much that only this page needs
            self.person = PersonPage(engine, self._change, self._problem)
        for w in (page, *([self.person] if self.person else []), *([self.stim] if self.stim else []), self.channels, self.devices,
                  SettingsPage(engine, sections=[*sections(self.cfg, host is not None and engine.host.here == "imaging"),
                                                 *([shared_part.SECTION, share.section(), pages_part.SECTION] if host is None else [])],
                               check=check, parts={shared_part.NAME: shared_part.SharedPart(self.cfg), "Pages": pages_part.PagesPart(self),
                                                   "Triggers": share.State(self.link_state)} if host is None else None,
                               on_applied=self._applied)):
            self.pages.addWidget(w)
        self.page_list.opened.connect(self._page_changed)
        self.outer.addWidget(self._build_footer())
        self._start()

    # ------------------------------------------------------------------ parts of the window
    def _build_toolbar(self):
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SIZE["gap"])
        self.rec_btn = QtWidgets.QPushButton("Record")
        self.rec_btn.clicked.connect(self._record)
        self.listen_btn = QtWidgets.QPushButton("Listen")
        self.listen_btn.clicked.connect(self._listen)
        self.stop_btn = QtWidgets.QPushButton("Stop")
        self.stop_btn.setIcon(icon("stop"))
        self.stop_btn.setToolTip("Stop reading the board. " + ("The command goes to 0 V and the light off" if self.engine.cell else "All outputs go off"))
        self.stop_btn.clicked.connect(self._stop)
        for b in (self.rec_btn, self.listen_btn, self.stop_btn):
            lay.addWidget(b)
        self.state_label = theme.label("")
        lay.addWidget(self.state_label, 1)
        return w

    @property
    def here(self) -> bool:
        """The recordings are started with the button of this window."""
        return self.cfg["started_by"] == "here"

    def _show_who(self) -> None:
        """The buttons, for the main program or for a listener."""
        here = self.here
        self.rec_btn.setIcon(icon("record", "on_accent" if here else "text"))
        self.rec_btn.setToolTip(f"Take a stack ID, give {START_OUT} and save all channels" if here else
                                f"Only {called(self.cfg)}, with a stack ID of its own, until End recording is pressed or a recording of the imaging "
                                "starts. No images, and nobody else records along" + (". Live can go on" if self.host else ""))
        self.listen_btn.setIcon(icon("play", "text" if here else "on_accent"))
        self.listen_btn.setToolTip("Read the board, without saving" if here else f"Watch {START_IN} and record whenever it is high")
        set_kind(self.rec_btn, "primary" if here else "")
        set_kind(self.listen_btn, "" if here else "primary")
        self.trigger_state.setVisible(not here)

    def _who_changed(self, _) -> None:
        """The board has to be opened anew for it."""
        by, again = self.who.currentData(), self.engine.listening
        if by == self.cfg["started_by"]:
            return
        if self.engine.stim.armed:
            self._problem(ARMED)
        else:
            if again:
                self._do(self.engine.stop)
            if self._change({"started_by": by}):
                self._auto = again
        self.who.setCurrentIndex(self.who.findData(self.cfg["started_by"]))
        self._show_who()

    @property
    def connecting(self) -> bool:
        """It will listen in a moment. A recording that starts now would begin without it."""
        return self._auto or self.engine.starting

    def _who_names(self) -> list[tuple]:
        kind_ = called(self.cfg)
        if self.partners is None:
            return [(roles("Imaging", [kind_]), "trigger"), (roles(kind_, ["Imaging"]), "here")]
        first, *others = self.partners()
        if self.engine.main is not None:  # another board of this window is the main one
            return [(roles(first, [kind_]), "trigger"), (f"{kind_} by itself", "here")]
        return [(f"{kind_} waits for another computer", "trigger"), (roles(kind_, [first, *others]), "here")]

    def _recorder_changed(self, key: str, value) -> None:
        if key != "file_ending":
            self._change({"recorder": {**self.cfg["recorder"], key: value}})
            return
        others = self.ephys_page.guests if self.ephys_page else ()
        if same := next((g for g in others if g is not self and g.cfg["file_ending"].lower() == value.lower()), None):
            self._problem(f"{called(same.cfg)}: another board of this page records that already, and the files of both would have the same names.")
        elif self._change({"file_ending": value}):
            self._tried = None  # another kind can have a folder of its own
            self._show_folder()
            self._use_folder()
            if self.ephys_page:
                self.ephys_page.kind_changed()
            else:
                for i, (words, _) in enumerate(self._who_names()):
                    self.who.setItemText(i, words)
            self._show_who()
            self.detectors.show_kind()
        self.recorder.show_values({"file_ending": self.cfg["file_ending"]})

    def among_boards(self, partners) -> None:
        """partners(): what is recorded with this board, without imaging (mixed_window.py): on the first one all others, on these the first one."""
        self.partners = partners
        for i, (words, _) in enumerate(self._who_names()):
            self.who.setItemText(i, words)

    def show_starter(self, box) -> None:
        """In place of the choice of this window: that of the imaging program around it."""
        self.who.hide()
        self.who_place.addWidget(box)
        self.who = box

    def _build_recording(self):
        """Below the tabs, so that the save folder is seen whatever is set above."""
        g = self._group("Recording")
        self.who = QtWidgets.QComboBox()
        self.who.setAccessibleName("Main and listener")
        self.who.setToolTip(f"{MAIN} Two computers have to say the same")
        for words, by in self._who_names():
            self.who.addItem(words, by)
        self.who.setCurrentIndex(self.who.findData(self.cfg["started_by"]))
        self.who.activated.connect(self._who_changed)
        self.who_place = QtWidgets.QVBoxLayout()
        self.who_place.addWidget(self.who)
        g.body.addLayout(self.who_place)
        g.body.addWidget(theme.label("Main starts every recording, a listener waits for its start trigger.", wrap=True))
        self.trigger_state = theme.Status("idle", "")
        self.leader_state = theme.Status("idle", "")
        g.body.addWidget(self.trigger_state)
        self.limit_state = theme.Status()
        self.limit_state.setToolTip("Seen in the last 2 s. The input cannot measure more: the signal may be larger than the file says")
        self.limit_state.hide()
        g.body.addWidget(self.limit_state)
        g.body.addWidget(self.leader_state)
        items = [Item("pre_s", "Before the start", high=LONGEST_S, suffix=" s", tip="So much from before the start trigger is saved too"),
                 Item("post_s", "After the end", high=LONGEST_S, suffix=" s", tip="So long the recording goes on after the trigger has ended"),
                 Item("longest_s", "Ends by itself after", high=86400, suffix=" s", tip="If it was started in this window. 0: with End recording only")]
        if not self.engine.cell:
            endings = dict.fromkeys((*RECORDED, self.cfg["file_ending"]))
            items.append(Item("file_ending", "What is recorded", "choice", options=tuple((e, SOURCES.get(e.lower(), e)) for e in endings),
                              tip="For the names of the files and their save folder. The samples are the same for all: the whole band of the headstage, so "
                                  "a recording of tetrodes has the LFP too"))
        self.recorder = Fields(items)
        self.recorder.show_values({**self.cfg["recorder"], "file_ending": self.cfg["file_ending"]})
        self.recorder.changed.connect(self._recorder_changed)
        g.body.addWidget(self.recorder)
        self.folder_edit = theme.PathEdit(self._folder())
        self.folder_edit.editingFinished.connect(self._folder_changed)
        g.body.addWidget(theme.form_field("Save folder", theme.folder_row(self.folder_edit, self._choose_folder)))
        self.folder_watch, self.folder_free = FolderWatch(), theme.Status(short=True)
        g.body.addWidget(self.folder_free)
        self._show_who()

    def _build_stim_views(self):
        m = self.engine.manipulator
        self.stim_views = {k: ProtocolView(self.engine, self._change, self._problem) if k == "patch" else SitesView(self.engine, k)
                           for k in self.engine.stim.keys()}
        self.tip = ManipulatorPanel(m, self._problem) if m else None

    def as_page(self, page) -> None:
        """Into the page ephys of another window, which has the top bar and the list of pages."""
        from .page import tabs_of
        self.ephys_page = page
        self.setWindowFlags(QtCore.Qt.WindowType.Widget)
        self.resources.hide()
        self.header.hide()
        self.page_list.hide()
        self.body.setContentsMargins(0, 0, 0, SIZE["gap"])
        at = self.body.indexOf(self.toolbar)
        self.body.insertWidget(at, tabs_of(self, page))
        self.stop_btn.setText("Stop listening")  # the window around has a Stop of its own

    def _build_footer(self):
        f = QtWidgets.QFrame()
        set_kind(f, "bar")
        lay = QtWidgets.QHBoxLayout(f)
        lay.setSpacing(2 * SIZE["gap"])
        self.f_board, self.f_rate, self.f_behind, self.f_queue, self.f_disk = (theme.label("–", "numbers") for _ in range(5))
        self.f_behind.setToolTip("Samples that the board has taken and the program has not looked at yet")
        self.f_dropped = theme.label("0", "numbers")  # for the log file of the program: nothing is ever left out, reading ends instead
        for words, value in (("Board", self.f_board), ("Rate per channel", self.f_rate), ("Behind the board", self.f_behind),
                             ("Waits for the disk", self.f_queue), ("Disk free", self.f_disk)):
            lay.addWidget(theme.label(words))
            lay.addWidget(value)
        lay.addStretch(1)
        return f

    def _show_state(self, kind: str, words: str) -> None:
        super()._show_state(kind, words)
        if self.host_state is not None:
            self.host_state.set_status(kind, f"{called(self.cfg)}: {words[0].lower()}{words[1:]}")

    def _problem(self, message):
        """Also where the user is, if that is another page of the window around this one."""
        super()._problem(message)
        if self.host is not None and not seen(self.main_page):
            self.host._problem(f"Ephys: {message}")

    # ------------------------------------------------------------------ what the user does
    def _params(self):
        """Every input writes its setting at once."""

    def _part(self, i):
        self.stack.setCurrentIndex(i)

    def _change(self, sections: dict) -> bool:
        """New settings for the engine. What it refuses is told, and the settings stay as they were."""
        try:
            self.engine.apply(sections)
        except Exception as error:
            self._problem(error)
            return False
        if "event_detectors" in sections:
            self.signals.thresholds()
            self.rules.fill(max(0, self.rules.at))
        return True

    def _applied(self, changed: set) -> None:
        """On the page Settings, for something that needs no restart."""
        if "closed_loop" in changed:
            self._change({"closed_loop": self.cfg["closed_loop"]})
            self.rules.show_acceptable()

    def _own_folder(self) -> str:
        """The folder of this source alone, empty without one."""
        return str(self.cfg["save_folders"].get(self.engine.source) or "").strip()

    def _common_folder(self) -> str:
        """Where a source without a folder of its own saves: in the window of another program that is the folder of the program."""
        return self.engine.host.folder(self.engine.source) if self.host else str(self.cfg["save_folder"])

    def _folder(self) -> str:
        return self.engine.folder_text().strip()

    def _folder_changed(self):
        folder = self.folder_edit.text().strip()
        if folder == self._folder():
            return
        if self.host or self._own_folder():
            own = "" if folder == self._common_folder() else folder  # that of the program follows when it is changed there
            self.cfg["save_folders"] = {**self.cfg["save_folders"], self.engine.source: own}
            self._show_folder()
        else:
            self.cfg["save_folder"] = folder
        self._disk_t = 0.0  # and see _use_folder

    def _show_folder(self):
        """Also when that of the program around this window was changed. Not while somebody types."""
        if not self.folder_edit.hasFocus():
            if self.folder_edit.text() != self._folder():
                self.folder_edit.setText(self._folder())
            if self.host:
                self.folder_edit.setToolTip(self._folder() + "\n" + (
                    "Only for these recordings. Leave it empty to use the save folder of the program" if self._own_folder() else
                    "The save folder of the program. Enter another one to keep these recordings apart"))

    def _use_folder(self):
        """While the board is read already: the next recording goes to the folder that is shown. Tried in a thread, since a file server may hang."""
        folder = self.engine.folder()
        if folder == self._tried or not self.engine.listening or self.engine.state == "recording":
            return
        self._tried = folder

        def work():
            try:
                self.engine.use_folder()
            except Exception as error:
                self.engine._msg(f"{error} Recordings still go to the folder before.", "ERROR")
        threading.Thread(target=work, name="save folder", daemon=True).start()

    def _choose_folder(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, "Save folder", str(self.engine.folder()))
        if path:
            self.folder_edit.setText(path)
            self._folder_changed()

    def _listen(self):
        if self.engine.device_error:
            self._auto = True
            self.engine.connect()
            return
        self._do(self.engine.listen)

    def page_opened(self, i):
        if self.PAGES[i] == "Devices":
            self.devices.update_status()  # not a moment later: until then each device would be "Not connected", and then its lines need more room

    def _connect_all(self):
        """What is not connected is looked for again."""
        if self.engine.device_error:
            self._listen()
        if self.engine.person:
            self.engine.person.connect()
        if (m := self.engine.manipulator) and not m.connected and not m.starting:
            self._do(m.connect)

    def _record(self):
        self._do(self.engine.end_recording if self.engine.alone else self.engine.record)

    def _do(self, what):
        try:
            what()
        except Exception as error:
            self._problem(error)

    def _stop(self):
        self._auto = False
        if self.engine.state == "recording":
            if not ask_to_end(self, "A recording is running.", "The holding value and the light are switched off." if self.engine.cell else
                              "All outputs are switched off."):
                return
        self._do(self.engine.stop)

    # ------------------------------------------------------------------ display
    def frames_saved(self) -> int:
        return 0

    def _needs_the_cores(self) -> bool:
        return super()._needs_the_cores() or self.engine.listening and self.engine.cfg["closed_loop"]["on"]  # it answers without a recording too

    def _tick(self):
        e, now = self.engine, time.monotonic()
        state = e.state
        if self._auto and not e.starting and not (e.amplifier and e.amplifier.told is None and not e.device_error):
            self._auto = False
            if not e.device_error:
                self._listen()
        busy = state in ("live", "recording")
        e.drawing.look(state == "recording", e.now.get("loop", {}))
        self.listen_btn.setEnabled(state == "idle" and not e.measuring)
        self.listen_btn.setText("Connect" if e.device_error else "Listen")
        self.rec_btn.setEnabled(state == "live" or e.alone)
        self.rec_btn.setText("End recording" if e.alone else "Record" if self.here else "Record alone")
        if self.host is None or self.host.starter is None:
            self.who.setEnabled(state != "recording" and not e.starting and not e.measuring)
        self.stop_btn.setEnabled(busy)
        for w in (self.folder_edit, self.folder_edit.browse, *([self.recorder.inputs["file_ending"]] if not e.cell else [])):
            w.setEnabled(state != "recording")
        if self._new_log_entries():
            self.devices.log.refresh()
        if not e.testing:
            self._tested_on = None
        else:
            self._tested_on = self._tested_on or next((p for p in (self.devices, self.channels) if seen(p)), None)
            if self._tested_on is None or not seen(self._tested_on):
                self._do(e.tests_off)  # nothing stays on behind the user's back
        self._show_list()
        words = {"starting": ("busy", "Connecting"), "live": ("idle", "Listening, not saving"), "recording": ("active", "Recording")}
        if e.measuring:
            words["idle"] = ("busy", "Measuring the impedances")
        elif self._auto and e.amplifier and e.amplifier.told is None:
            words["idle"] = ("busy", "Waiting for the amplifier")
        self._show_state(*words.get(state, ("error", "Board not connected") if e.device_error else ("idle", "Not listening")))
        self._watch_host(state, now)
        last, total = e.recordings[-1] if e.recordings else None, e.now.get("total_s", 0.0)  # of all files of the recording
        if state == "recording":
            number, name = e.current_stack_id(), e.current_name()
            saved = f"{e.now.get('seconds', 0.0):.1f} s" + (f" (file {e.current_file})" if e.current_file > 1 else "")
        elif last:
            number, name, saved = last["stack_id"], f"Last: {last['base']}", f"{last['seconds']:.1f} s"
        else:
            number, name, saved = None, "", ""
        self.rec_name.set(name, () if number is None else (number,))
        self.counter.setText(saved)
        self._show_clock(total if state == "recording" else 0)
        longest = float(self.cfg["recorder"]["longest_s"]) if e.alone else 0
        around = self.host.done_share() if self.host and e.host.engine is self.host.engine else None
        self.live_view.instead(state == "recording", min(1.0, total / longest) if longest else around, saved)
        if now - self._drawn > self.DRAWN_S:
            self._drawn = now
            if self.person and seen(self.person):
                self.person.update_state()
            if self.stim and seen(self.stim):
                self.stim.update_state()
            if seen(self.devices):
                self.devices.update_status()
            if seen(self.channels) and self.live_view.due("channels"):
                self.channels.update_state()
            for w in (*self.stim_views.values(), *([self.tip] if self.tip else [])):
                if w.isVisible():
                    w.update_state()
            self._draw(busy)
        if now - self._disk_t > 2:
            self._disk_t = now
            self._show_slow()

    def _watch_host(self, state: str, now: float) -> None:
        """The window around this one records and the board does not: told while that recording can still be started again."""
        runs = self.host is not None and self.engine.host.running()
        self._followed = runs and (self._followed or state == "recording")
        if not runs or state == "recording" or self.here and self._followed:  # its recording may be the shorter one if it was started here
            self._alone_since = None
            return
        self._alone_since = self._alone_since or now
        if now - self._alone_since > self.ALONE_S:
            what = called(self.cfg)
            self.host_state.set_status("error", f"{what}: not recorded")
            if self._alone_since != self._alone_told:
                self._alone_told = self._alone_since
                self.host._problem(f"{what} is not recorded: " + ("it is not listening." if state != "live" else "it is set as main, but the imaging has "
                                   "started." if self.here else f"no start trigger came on {START_IN}."))

    def _draw(self, busy):
        for w in (self.source, self.detectors, self.rules):
            w.update_status()
        if self.drive:
            self._show_drive()
        if about := self.engine.about:  # of a board for electrodes
            self.parts.setTabVisible(self.part_names.index("Impedances"), bool(about["can_measure"]))
        now = self.engine.now
        self.f_behind.setText(f"{max(0.0, now['behind_ms']):.0f} ms" if "behind_ms" in now else "–")
        self.f_queue.setText(f"{now['waiting_mb']:.1f} MB" if "waiting_mb" in now else "–")
        high = now.get("images" if self.here else "trigger")  # that of the imaging, which starts, or follows. None: it has no wire
        self.trigger_state.setVisible(not self.here or high is not None)
        self.trigger_state.set("active" if busy and high else "idle", f"{START_IN}: {'not watched' if not busy else 'high' if high else 'low'}")
        ends = self.engine.at_the_limit() if busy else []
        self.limit_state.setVisible(bool(ends))
        if ends:
            self.limit_state.set("warning", f"At the end of the range: {', '.join(ends[:6])}{f' and {len(ends) - 6} more' if len(ends) > 6 else ''}")
        if not busy:
            return
        if seen(self.main_page) and self.live_view.due("signals"):
            self.signals.draw()
            self.answers.draw()

    def _show_drive(self) -> None:
        self.parts.setTabVisible(self.part_names.index("Depth"), self.engine.drive.on)
        if self.engine.drive.on or self.engine.drive.used:
            self.drive.update_status()

    def _show_list(self):
        done = self.engine.recordings
        if len(done) != self._listed:
            self._listed = len(done)
            self.table.set_recordings([{**r, "duration_s": r["seconds"]} for r in reversed(done)])

    def _show_slow(self):
        e = self.engine
        self.leader_state.set(*e.leader_state())
        self.f_board.setText(e.label or "–")
        self.f_rate.setText(f"{e.rate:,.0f} Hz")
        free = SPACE.of(e.folder())[1]
        self.f_disk.setText("–" if free is None else f"{free / 1e9:,.0f} GB")
        self._show_folder()
        self._use_folder()
        if e.folder_text().strip():
            self.folder_free.set(*self.folder_watch.state(e.folder(), float(self.cfg["min_free_disk_gb"])))
        else:
            self.folder_free.set("error", "Enter a save folder.")
        self._show_profile()
