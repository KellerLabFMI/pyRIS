"""Settings: one YAML file, merged over built-in defaults.

Everything that differs between rigs (line names, COM ports, camera serials, limits)
lives in rigs/<setup>/rig.yaml; what belongs to a device itself in devices/ (see drivers/). What must not be public
(network folders, computer names) is in a second rig.yaml, in the lab's private repository (LAB_REPO). The defaults below
make the program run fully simulated.
"""

from __future__ import annotations

import copy
import json
import os
import pickle
import re
import time
from pathlib import Path

import yaml

from . import enforced, labformats, lightpath
from .confocal.settings import DISK, LASER, POWER
from .focus import FOCUS
from .savefile import replace, write_text
from .splitter import SPLITTER
from .stim.settings import stim_defaults
from .triggers.share import SHARE

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG_PATH = REPO_ROOT / "rigs" / "rig1-wf-2c" / "rig.yaml"

DEFAULTS: dict = {
    "traces": dict(SHARE),  # what other computers may take for triggers: engine/triggers/share.py
    "save_folder": "data",
    "camera_folders": ["", ""],  # movies of camera 0, 1 in their own folders ("" = save_folder)
    # The folder on the NAS that all setups share, one file per number: see engine/stackid.py. Empty: not in production,
    # test numbers of this computer from 1 on. Simulated devices always get test numbers.
    "stack_id_folder": "",
    "test_stack_id_folder": "data/stackid_test",
    "stack_id_first": 350000,  # where an empty folder starts
    # For an auxiliary program that records along. Only for a settings file outside rigs/: setups have it in the shared folder of the Main (shared.py)
    "current_stack_id_file": "data/current_stackid.json",
    # Everything about a recording that is not the movie or its .wii / .ini: frame lists, stimulation, ROIs, snapshots (files.py).
    "records_folder": "data/records",
    # The first day of every mouse: its image with the points on the brain (brainmap.py). A folder with one folder per user, and in it one per mouse; the same
    # for all setups. Empty: it stays on this computer. Simulated devices always use the test folder.
    "mouse_folder": "",
    "mouse_folder_local": "data/mice",  # written first, then copied to mouse_folder
    "mouse_folder_keep_days": 30,  # what was not used for so long is deleted here, if it is in mouse_folder
    "test_mouse_folder": "data/mice_test",
    # Setups for electrophysiology that belong to this one, and whose computer has their board, imaging or aux: {rig4-ephys: aux}. See ephys/host.py
    "ephys": {},
    "auxrec": {},  # the same for the setup of the auxiliary recorder: {rig4-2p-aux: aux}. See streams.py
    "vr": {},  # and for the virtual reality and the VR controller: {rig4-2p-aux: aux}
    "behaviour": {},  # and for the behaviour camera: {behaviour-camera: aux}
    "started_by": "",  # who starts a recording: empty the imaging, or the name of one of these setups. See gui/ephys/starter.py
    "follows": {},  # setup of a page: which imaging it records along with, if there are several kinds: either, or the name of one. See gui/mixed_window.py
    "ephys_folders": "",  # for the data viewer: where ephys, auxiliary recorder, photometry and behaviour camera of other computers save, with ; in between
    "lost_frames_folder": "data/lost_frames",  # while a recording runs: which frames were lost (engine/lostframes.py)
    "file_prefix": "S1-T",
    "raw_ending": "",  # of the names of the raw files, for example raw. Empty: the usual one, .wid. See engine/endings.py
    "nwb": False,  # after each recording all its files in one .nwb file too, see engine/nwb.py. Setups made in the start window have it
    "min_free_disk_gb": 20,
    "rig": {},  # title, engine, computers, ready: see pyris/rigs.py
    "optics_file": "config/optics.yaml",  # a rig file without this line keeps it in its own folder
    "hardware": {  # auto | simulated | name of a file in devices/ | name of a driver: see drivers/__init__.py
        "camera": "simulated",
        "board": "simulated",
        "laser": "simulated",
        "usual_camera": "",  # with camera: auto, the file in devices/ that is tried first, and simulated
        "opto": True,  # False: no laser and no galvos on this rig; the board's analog outputs are not used
        # Where the stimulation line of the laser is. imaging: on the board that runs the imaging, played by pyRIS. aux: on the
        # board of the auxiliary computer; pyRIS then leaves laser and galvos alone, and the Stim page says so.
        "opto_from": "imaging",
        # Only of setups with a spinning disk or a pulsed laser in front of a camera (engine/confocal/)
        "disk": "none",
        "imaging_laser": "none",
        "power": "none",
    },
    "disk": DISK,
    "imaging_laser": LASER,
    "power": POWER,
    "focus": FOCUS,
    "splitter": SPLITTER,
    # Two cameras; a rig file can have any number, all of one model. 'suffix' becomes the file name suffix (S1-T123_ch525.wid).
    # 'led' is the index of the LED that excites the fluorophore this camera records.
    # 'fan_speed', 'temperature_c': cooling, set on the Devices page as far as the camera has it; empty: left as it is.
    # 'installed': False = this rig does not have the camera; the others keep their numbers.
    "cameras": [
        {"suffix": "ch525", "serial": 0, "interface": "Camera Link ME4", "led": 0, "installed": True},
        {"suffix": "ch610", "serial": 0, "interface": "Camera Link ME4", "led": 1, "installed": True},
    ],
    # pco.edge 4.2 CL sensor model. The line time is read from the camera when it opens;
    # the value here is used by the simulator and for planning without a camera.
    "sensor": {
        "pixel_um": None,  # size of a pixel, from the file of the camera in devices/; only for the ray diagram
        "width": 2048,
        "height": 2048,
        "line_time_us": 9.76,  # fast scan (272 MHz), about 100 Hz full frame
        "dual_half_readout": True,  # edge 4.2 reads the two sensor halves in parallel, outer rows first
        "roi_x_step": 4,  # pco.edge horizontal ROI step (sensor pixels)
        "roi_y_step": 2,
        "roi_symmetric_vertical": True,  # CL dual readout needs a ROI symmetric about the sensor middle
        "pixel_rate_hz": 272250000,  # 0: the camera's own default
        "timestamp": "binary",  # pco BCD time stamp in the first 14 pixels, as in the existing .wid files
        "readout_overlap": True,  # False: the camera cannot expose the next frame while it reads out this one
        "frame_overhead_us": 20,  # extra time per frame on top of max(exposure, readout)
        "trigger_delay_us": 0,  # measured camera trigger delay, shifts LED windows
        "fifo_frames": 2000,  # frames buffered in the driver
        "bits": 16,  # how many bits of a pixel the camera uses, from its file in devices/. In the files every pixel has 16
        "speed": None,  # readout speed as the driver calls it; None: the fastest
        # rolling: the rows start one after the other. global: all start and end together. reset: all start together and end one after the other
        "shutter": "rolling",
        "start_delay_rows": 1,  # from the trigger until the first row exposes, at most, in rows
        "min_exposure_rows": None,  # the exposure is at least the readout and so many rows; None: no such limit
        "max_exposure_ms": None,
        "raw_columns": None,  # with more of them (after binning) the camera compresses the pixels with loss; None: never
        "frame_overhead_rows": 0,  # as frame_overhead_us, for what takes the camera a number of rows
        # from the file of the camera in devices/: what its maker lets one choose, {Shutter: {Rolling: {}, Global: {shutter: global}}}. What stands behind
        # a choice takes the place of the values here (sensor()). The first of each is used if nothing is chosen. Or a number:
        # {Gain: {number: gain_db, lo: 0, hi: 36, unit: dB}}, where lo is used if nothing is entered
        "modes": {},
        "chosen": {},  # {Shutter: Global} (Settings, Cameras)
    },
    "leds": [
        # 'suffix' names the file of this LED's channel in multiplexed (one camera) recordings;
        # 'center_nm' / 'fwhm_nm' are used for the spectra in the Optics tab.
        # 'driver' (a file in drivers/led/): the program sets the LED's current source over USB to its TTL mode, at
        # 'current_percent' of the highest current; 'driver_serial' only if there are several. Empty: set by hand.
        {"name": "LED 470", "do_line": "port0/line2", "suffix": "ch525", "center_nm": 470, "fwhm_nm": 25},
        {"name": "LED 565", "do_line": "port0/line3", "suffix": "ch610", "center_nm": 565, "fwhm_nm": 30},
    ],
    "led_limits": {
        "max_rate_hz": 1000,
        "min_on_us": 100,
        "min_off_us": 100,
        # when an LED stays on while the rows start one after the other (sequential),
        # it is switched on this long before the first row starts, so no row contains its rising edge
        "settle_us": 100,
    },
    "board": {
        "device": "Dev1",
        "sample_rate_hz": 100000,  # 10 us resolution for every TTL and galvo sample
        # board: a trigger from the board starts every frame. camera: the camera has no trigger and runs at its own
        # rate; its exposure output (camera_exposure_in) then plays the LED pattern of each frame
        "frames_started_by": "board",
        # board: this one. listener: the board of a Listener, for LEDs in turn if this board has no clock for its lines (ledswitch.py). The
        # LEDs and the camera's exposure output are then wired there, and leds.do_line is not used. Only with frames_started_by: camera
        "leds_by": "board",
        "camera_trigger_lines": ["port0/line0", "port0/line1"],
        "trigger_pulse_us": 100,
        "laser_line": "port0/line4",
        "frame_marker_line": "",  # optional copy of 'any camera exposing' for aux recorders
        # High from the first camera trigger until the last frame has been read out, low otherwise
        # (also low after Stop, an error or closing the program). Empty = not used.
        "acquisition_active_line": "port0/line5",
        "acquisition_active_in_live": False,  # also high during Live view
        # START_OUT, "pyRIS start trigger out" in the window.
        # For an auxiliary program that records along: high from the first camera trigger of a recording to its
        # end. Between two files of one recording it is low for the last gap_ms of the old file and rises with
        # the first trigger of the new one: one rising edge per stack ID. Only in recordings. Empty = not used.
        "recording_trigger_line": "port0/line6",
        "recording_trigger_gap_ms": 10,
        "galvo_x": "ao0",
        "galvo_y": "ao1",
        # Exposure output of each camera (pco "Status Expos" on the camera's status output), wired to a
        # counter input (PFI) of the board, one per camera; '' = not wired. With it every frame is matched
        # to the trigger that started it: ignored triggers and lost frames get a blank frame, so frames
        # stay at their time and in the right channel when multiplexed.
        "camera_exposure_in": ["", ""],
        "exposure_counters": ["ctr0", "ctr1"],
        "exposure_match_us": 500,  # an exposure edge must follow its trigger within this (+ trigger delay)
        "buffer_s": 2.0,
        "chunk_s": 0.1,
    },
    "galvo": {
        "limit_v": 10.0,
        "park_v": [8.0, 8.0],  # outside the field of view
        "settle_us": 300,  # small step settle time; laser is blanked during moves
        "max_step_v": 20.0,  # a longer way is made in several steps, in the dark (engine/galvo_steps.py); twice limit_v: no limit
    },
    **stim_defaults(),  # stim_lines, stim: the modules of the Stim page (engine/stim/settings.py)
    # Optional shutters on board DO lines (high = open). mode auto: open during live view, recording and
    # calibration (the first trigger waits open_ms), closed otherwise; manual: opened and closed by the user,
    # also during a run. covers: what the shutter blocks (led:<index> or laser).
    "shutters": [],
    "laser": {
        "name": "OBIS 594",
        "com_port": "",
        "wavelength_nm": 0,  # 0: from its name
        "max_power_mw": 50.0,
        "min_pulse_us": 20,
        "switched_by": "modulation",  # what its TTL line does: modulation | shutter (in the beam, see engine/laser.py)
        "input": "digital",  # of the laser, where that line is plugged in: digital | enable, each also with _analog (drivers/serial_laser.py)
        "power_control": "usb",  # usb: set in the laser before a recording | analog: a voltage of the board, also from pulse to pulse
        "analog_line": "",  # its output
        "analog_v_per_mw": 0.0,  # 0: 5 V at max_power_mw
        "shutter_open_ms": 0.0,  # from the edge of the TTL until the light is full; 0: not measured
        "shutter_close_ms": 0.0,  # until it is gone
    },
    "acquisition": {
        # separate: one channel per camera | single: one camera + one LED |
        # multiplexed: one camera, LEDs alternating frame by frame
        "channel_mode": "separate",
        "single": {"camera": 0, "led": 0},
        "multiplexed": {"camera": 0, "leds": [0, 1]},
        "mode": "minimal_crosstalk",  # simultaneous | minimal_crosstalk | sequential
        "enforce": "exposure",  # exposure | fps
        "exposure_ms": 9.0,
        "fps": 50.0,
        "guard_ms": 1.0,
        "binning": 1,
        "roi": None,  # [x0, y0, width, height] in sensor pixels, None = full sensor
        "simultaneous_led": "continuous",  # continuous | global
        # exposure_ms is the LED light every row integrates; in minimal crosstalk the camera exposure is
        # exposure_ms + readout, so that the LED can be on while all rows expose
        "duration_s": 60.0,
        "cameras_enabled": [True, True],
        "blank_laser_during_led": False,
    },
    "storage": {
        "save_details": False,  # an _acq.json with all details beside each recording
        "record_nwb": False,  # the images go straight into one .nwb file per channel that has its settings in it, instead of .wid and .wii (nwbmovie.py)
        "frame_details": False,  # times, camera counter and stimulation for each frame: engine/framelog.py. New setups have it on (newrig.py)
        "online_compression": False,  # of the .wid: compress in a background process that follows the raw file
        "codec": "zstd",  # zstd (Blosc2) | gzip (readable by plain MATLAB h5read)
        "level": 1,  # higher levels gained 0-3 % on real recordings and are much slower
        "delete_raw_after_verify": False,
        "limit_file": True,  # off: a recording is one file, however long it is
        "max_file_min": 5.0,  # longer recordings continue in a new file with a new stack ID, without a gap
        "disk_mb_per_s": 1000,  # what one drive can write for minutes on end; a faster recording is warned about
        "max_lost_percent": 1.0,  # a finished file with more lost frames, or any error, ends the recording
    },
    "calibration": {
        "file": "config/galvo_calibration.yaml",
        "camera": 0,
        "center_v": [0.0, 0.0],
        "half_range_v": 2.0,
        "grid_points": 7,
        "laser_power_mw": 1.0,
        "exposure_ms": 10.0,
        "min_snr": 8.0,
        "model": "poly2",  # affine | poly2
    },
    # Recordings page, if display.session_details is on: saved into every recording's _acq.json
    "session_info": {"subject_id": "", "experimenter": "", "experimenters": [], "project": "", "experiment": "",
                     "state": "awake", "notes": ""},
    # The window Brain areas (brainmap.py). second: which point is marked beside lambda, bregma or icv. mirrored: whether the camera sees a mirror image of the
    # brain; None: nobody has said it yet
    "brain": {"second": "bregma", "mirrored": None, "regions": "14 regions", "region_mm": 0.2},
    "display": {
        "channel_colors": {"ch525": "green", "ch610": "red"},  # or blue, cyan, magenta, yellow, grey, magma, "#rrggbb"
        "live_during_recording": True,  # update the images while recording (display copies only)
        "playback_after_recording": False,  # show the new recording in the data viewer when it has ended
        "stim_trace": True,  # the stimulation in line with the traces (gui/stim_trace.py)
        "event_trace": True,  # data viewer: digital inputs, events and spikes in line with the traces
        "signals_keep_percent": 1,  # data viewer: share of the samples of EEG, LFP and so on that is drawn, lowest and highest value of each stretch
        "ephys_traces": {},  # data viewer: which signals are shown, and where (gui/ephys_traces.py)
        "responses": {},  # data viewer: the mean around each trigger, its baseline and times (engine/responses.py)
        "flips": {},  # data viewer: {setup/channel: [left to right, top to bottom]} of the images on screen, of further cameras compared with the first
        "spikes": {},  # data viewer: for each channel its indicator and decay time, for the estimated spikes (gui/spikes.py)
        "linked_computers": True,  # data viewer: also what Main and Listeners have saved on their own computers (engine/linked.py)
        "page_names": False,  # page list on the left: names next to the icons, or icons only
        "page_order": [],  # as the user has put the pages. Empty: the usual order
        "session_details": False,  # the form on the Recordings page and the note of a recording. Off: the user profile is the experimenter
        "windows": [],  # parts in windows of their own, and where (gui/detach.py)
        "borders": [],  # borders between panels that were dragged (gui/borders.py)
        "live_rate_hz": 10,  # at most, per channel while recording; lowered when the recording is behind
        "register": False,  # Imaging: the movement of the animal is taken out of the images on screen (engine/registration.py)
    },
    "simulation": {
        "prerendered": False,  # hand out copies of a few drawn frames: keeps up with the full data rate
        "lose_frames": [],  # image numbers the simulated cameras do not deliver (tests)
        "fails_at": {},  # {camera: image number} with which the simulated camera gives up (tests)
        "not_connected": [],  # "camera 1", "board": a simulated device that cannot be opened (tests)
        "board_clock": True,  # False: the simulated board sets its lines by software only, like a USB-6009 (tests)
        "missed_triggers": {},  # {camera: [trigger numbers]} the simulated camera ignores (tests)
        "true_volts_to_px": [[180.0, 8.0, 1024.0], [-6.0, 175.0, 1024.0]],
        "spot_sigma_px": 6.0,
        "moves_px": 0,  # how far the animal moves (to try the registration of the live images)
    },
}


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (extra or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def installed_cameras(cfg: dict) -> list[int]:
    """Numbers of the cameras this rig has."""
    return [i for i, c in enumerate(cfg["cameras"]) if c.get("installed", True)]


def camera_modes(cfg: dict) -> dict:
    """The mode of the camera wherever its maker offers a choice: {Shutter: Rolling, Gain: 0.0}. What was chosen for another camera does not count."""
    s = cfg["sensor"]
    chosen = s.get("chosen") or {}
    return {what: chosen[what] if fits_mode(of, chosen.get(what)) else usual_mode(of) for what, of in (s.get("modes") or {}).items()}


def usual_mode(of: dict):
    """Of one choice in the camera's file: the first, or the lowest number."""
    return float(of["lo"]) if "number" in of else next(iter(of))


def fits_mode(of: dict, value) -> bool:
    if "number" in of:
        return isinstance(value, (int, float)) and of["lo"] <= value <= of["hi"]
    return value in of


def unusual_modes(cfg: dict) -> dict:
    """Those that are not the usual ones of this camera, as words: {Shutter: Global, Gain: 6 dB}."""
    of = cfg["sensor"].get("modes") or {}
    return {what: f"{mode:g} {of[what].get('unit', '')}".strip() if "number" in of[what] else mode
            for what, mode in camera_modes(cfg).items() if mode != usual_mode(of[what])}


def sensor(cfg: dict) -> dict:
    """The settings of the camera's sensor, as they are in the modes that are chosen."""
    s = dict(cfg["sensor"])
    for what, mode in camera_modes(cfg).items():
        of = cfg["sensor"]["modes"][what]
        s.update({of["number"]: mode} if "number" in of else of[mode] or {})
    return s


def pixel_bits(cfg: dict) -> int:
    """How many bits of a pixel the camera uses. In the files every pixel has 16."""
    return int(sensor(cfg).get("bits") or 16)


def top_count(cfg: dict) -> int:
    """The largest value of a pixel; one that has it is saturated."""
    return 2 ** pixel_bits(cfg) - 1


def line_time_us(cfg: dict) -> float:
    """Time in which the camera reads one row, in the modes that are chosen."""
    return float(sensor(cfg)["line_time_us"])


def light_places(cfg: dict) -> list[int]:
    """Where the state of each LED is in the array that board and cameras share (engine.static_state): two before the laser, any others after the
    places of the cameras."""
    return [j if j < 2 else 3 + 2 * len(cfg["cameras"]) + j for j in range(len(cfg["leds"]))]


def camera_timed(cfg: dict) -> bool:
    """The cameras have no trigger and run at their own rate; the board follows their exposure output."""
    by = cfg["board"].get("frames_started_by", "board")
    if by not in ("board", "camera"):
        raise ValueError(f"board.frames_started_by is board or camera, not {by}.")
    return by == "camera"


def leds_apart(cfg: dict) -> bool:
    """The LEDs are switched by the board of a Listener (ledswitch.py)."""
    by = cfg["board"].get("leds_by", "board")
    if by not in ("board", "listener"):
        raise ValueError(f"board.leds_by is board or listener, not {by}.")
    if by == "listener" and not camera_timed(cfg):
        raise ValueError("board.leds_by: listener needs a camera that runs at its own rate (board.frames_started_by: camera).")
    return by == "listener"


def stands_in(cfg: dict) -> bool:
    """A setup from the start window that runs simulated: a line that nobody has entered yet is taken as if it were there. Only while the
    program runs, never in the settings, so that it cannot get into a rig file or a profile and from there to real hardware."""
    return bool(cfg.get("_simulate")) and bool((cfg.get("rig") or {}).get("made_in_pyris"))


def board_simulated(cfg: dict) -> bool:
    return bool(cfg.get("_simulate")) or cfg["hardware"].get("board") == "simulated"


def exposure_inputs(cfg: dict) -> list[str]:
    """Counter input terminal of each camera's exposure output ('' = not wired)."""
    ins = list(cfg["board"].get("camera_exposure_in") or [])
    if camera_timed(cfg) and (stands_in(cfg) or leds_apart(cfg) and board_simulated(cfg)):
        ins = [ins[i] if i < len(ins) and ins[i] else "a simulated input" for i in range(len(cfg["cameras"]))]
    return [str(ins[i]).strip() if i < len(ins) and ins[i] else "" for i in range(len(cfg["cameras"]))]


def has_opto(cfg: dict) -> bool:
    """Laser and galvos are on this rig, whoever controls them."""
    return bool(cfg["hardware"].get("opto", True))


STIM_FROM = ("imaging", "aux")


def on_aux(cfg: dict, stim: str = "opto") -> bool:
    """This stimulation is on the setup, but its line is on the board of the auxiliary computer (hardware.<stim>_from)."""
    where = cfg["hardware"].get(f"{stim}_from", "imaging")
    if where not in STIM_FROM:
        raise ValueError(f"hardware.{stim}_from: {where!r} is not one of {', '.join(STIM_FROM)}.")
    return where == "aux" and bool(cfg["hardware"].get(stim, True))


def plays_opto(cfg: dict) -> bool:
    """pyRIS itself controls laser and galvos."""
    return has_opto(cfg) and not on_aux(cfg)


def own_outputs(cfg: dict) -> dict:
    """Outputs that the user has added on the page Channels: name in the settings -> {"name", "line"}. A removed one is None in the settings."""
    return {k: o for k, o in (cfg.get("extra_outputs") or {}).items() if o}


def defaults(engine: str) -> dict:
    """The defaults of this kind of engine. The widefield ones are above."""
    if engine == "twophoton":
        from .twophoton.settings import TWOPHOTON
        return TWOPHOTON
    if engine == "auxrec":
        from .auxrec.settings import AUXREC
        return AUXREC
    if engine == "vrcontrol":
        from .vrcontrol.settings import VRCONTROL
        return VRCONTROL
    if engine == "ephys":
        from .ephys.settings import EPHYS
        return EPHYS
    if engine == "electrodes":
        from .ephys.settings import ELECTRODES
        return ELECTRODES
    if engine == "vr":
        from .vr.settings import VR
        return VR
    if engine == "fiber":
        from .fiber.settings import FIBER
        return FIBER
    if engine == "miniscope":
        from .miniscope.settings import MINISCOPE
        return MINISCOPE
    if engine == "photometry":
        from .photometry.settings import PHOTOMETRY
        return PHOTOMETRY
    if engine == "behaviour":
        from .behaviour.settings import BEHAVIOUR
        return BEHAVIOUR
    return DEFAULTS


def complete(cfg: dict) -> dict:
    """Entries of the camera list replace the defaults as a whole: add what an older file does not say."""
    for c in cfg.get("cameras", []):  # a two-photon setup has none
        for key, value in {"installed": True, "serial": 0, "interface": "", "fan_speed": "", "temperature_c": ""}.items():
            c.setdefault(key, value)
    for led in cfg.get("leds", []):
        for key, value in {"driver": "", "driver_serial": "", "current_percent": 80}.items():
            led.setdefault(key, value)
    if "piezo" in cfg.get("hardware", {}) and "lens" in cfg:
        from .twophoton.settings import complete_piezo
        complete_piezo(cfg)
    return cfg


# folders in that of a setup: programs with settings of their own that belong to it (rigs.py). Those made in the start window are called like their engine
PARTS = ("vrcontrol", "vr", "eeg", "widefield", "twophoton", "fiber", "miniscope", "ephys", "electrodes", "auxrec", "photometry", "behaviour")
_PART = re.compile(rf"({'|'.join(PARTS)})(-[2-9])?")  # widefield-2: a second one of this kind in the same setup


def kind_of(name: str) -> str:
    """Which of PARTS this folder is, also for a second one of the same kind. Empty: none, so it is a unit."""
    found = _PART.fullmatch(name)
    return found[1] if found else ""


# The setups of the Keller lab come with pyRIS in a folder of their own, divided like the folder pyris of a lab-config: rigs, devices, brain-map. For the program they are in rigs/ all
# the same: rigs/<setup>/rig.yaml is their place in lab-config, profiles and messages, and what a computer saves of a setup is really there. A file in rigs/ comes in place of the one here.
OWN_SETUPS = "keller-lab-setups"


def _under(path: Path, folder: Path) -> Path | None:
    try:
        return path.relative_to(folder)
    except ValueError:
        return None


def shipped(path: Path) -> Path:
    """The file that is read for this place in rigs/: the one there, else the one in OWN_SETUPS."""
    if path.exists() or (place := _under(path if path.is_absolute() else Path.cwd() / path, REPO_ROOT / "rigs")) is None:
        return path
    own = REPO_ROOT / OWN_SETUPS / "rigs" / place
    return own if own.exists() else path


def in_rigs(path: Path) -> Path:
    """The place in rigs/ of a file that somebody has chosen in OWN_SETUPS."""
    place = _under(path.resolve(), (REPO_ROOT / OWN_SETUPS / "rigs").resolve())
    return path if place is None else REPO_ROOT / "rigs" / place


def rig_files(folder: Path, *patterns: str) -> list[Path]:
    """The rig files in this folder and those that belong there from OWN_SETUPS, with their places in rigs/, sorted. Read them with read_yaml."""
    found, patterns = set(), patterns or ("*/rig.yaml",)
    place = _under(folder, REPO_ROOT / "rigs")
    for pattern in patterns:
        found.update(folder.glob(pattern))
        if place is not None:
            own = REPO_ROOT / OWN_SETUPS / "rigs"
            found.update(REPO_ROOT / "rigs" / p.relative_to(own) for p in (own / place).glob(pattern))
    return sorted(found)


def part_files(folder: Path) -> list[Path]:
    """The rig files of the parts in the folder of a setup, in the order of PARTS."""
    files = [p for p in rig_files(folder) if kind_of(p.parent.name)]
    return sorted(files, key=lambda p: (PARTS.index(kind_of(p.parent.name)), p.parent.name))


def _above(path: Path) -> Path | None:
    above = path.parent.parent / "rig.yaml"
    return above if path.name == "rig.yaml" and shipped(above).exists() else None


def whole_setup(path: Path) -> Path | None:
    """The rig file above this one, if this is one unit of a setup that has several (rigs/<setup>/A/rig.yaml). None for a part: it does not have
    the settings of the setup that it is in."""
    return None if kind_of(path.parent.name) else _above(path)


def around_part(path: Path) -> Path | None:
    """The rig file of the setup that this part is in (rigs/<setup>/vrcontrol/rig.yaml)."""
    return _above(path) if kind_of(path.parent.name) else None


def beside(path: Path) -> Path | None:
    """The rig file of the setup, if this is a part that records by itself beside it: with stack IDs of its own (lightpath.py). None for all others."""
    setup = around_part(path)
    return setup if setup is not None and (read_yaml(path).get("rig") or {}).get("beside") else None


def own_numbers(path: Path) -> str:
    """What the name of the file with the running stack ID ends with, for an imaging program beside a setup on an optical path of its own. Both can record at
    once, and who listens to the one must not read the number of the other. Empty for all others: they share one file."""
    rig = read_yaml(path).get("rig") or {}
    apart = beside(path) is not None and lightpath.path_of(rig["beside"]) == lightpath.SEPARATE
    return f"-{path.parent.name}" if apart and rig.get("engine", "widefield") in ("widefield", "twophoton", "fiber", "miniscope") else ""


def setup_id(path: Path) -> str:
    """The name of a setup: that of its folder. "<setup> A" for a unit, "<setup> vrcontrol" for a part."""
    above = _above(path)
    return f"{setup_id(above)} {path.parent.name}" if above else path.parent.name


LAB_REPO = "lab-config"  # the lab's private repository on GitHub, and the folder of its clone. Also named in README.md
START_OUT = "pyRIS start trigger out"  # name of board.recording_trigger_line in the window


LAB_COPY = REPO_ROOT / "data" / "lab-config"  # of the common one on a file server (lab_shared.py), and in shared.json where that is
_shared: str | None = None  # None: not read yet


def shared_lab(again: bool = False) -> str:
    """The folder of the lab-config that all computers of the lab share, if one was chosen in the start window and LAB_CONFIG names no other one.
    Where the administrator of the computer has fixed the folder (FIXED), it is that one, unless it is the one beside pyRIS."""
    global _shared
    if fixed := os.environ.get(FIXED):
        return "" if Path(fixed) == (REPO_ROOT.parent / LAB_REPO).resolve() else fixed
    if os.environ.get("LAB_CONFIG"):
        return ""
    if _shared is None or again:
        try:
            _shared = str(json.loads((LAB_COPY / "shared.json").read_text(encoding="utf-8"))["folder"])
        except (OSError, ValueError, KeyError, TypeError):
            _shared = ""
    return _shared


SIGNED = "PYRIS_LAB_SIGNED"  # environment variable, set by lab_shared.start for this program and all that it starts: the folder pyris of the signed version in use
FIXED = "PYRIS_LAB_FOLDER"  # the same for the only folder of lab-config that this computer uses, if its administrator has fixed one (lab_trust.py)


def private_folder() -> Path:
    """Where the private settings are read. Of a common lab-config it is the copy on this computer; where signatures are checked, the last signed version."""
    if signed := os.environ.get(SIGNED):
        return Path(signed)
    return LAB_COPY / "pyris" if shared_lab() else private_source()


def private_source() -> Path:
    """The folder pyris in which somebody enters something: that on the server if one was chosen."""
    if folder := os.environ.get(FIXED) or shared_lab():
        return Path(folder) / "pyris"
    return Path(os.environ.get("LAB_CONFIG") or REPO_ROOT.parent / LAB_REPO) / "pyris"


def private_file(path: Path) -> Path | None:
    """The private file that belongs to this rig file: pyris/rigs/<setup>/rig.yaml in LAB_REPO, which is chosen in the start
    window, beside the pyRIS folder or where LAB_CONFIG says. None for a settings file outside rigs/."""
    folder = private_folder()
    own = path.resolve()
    if not own.is_relative_to(REPO_ROOT / "rigs"):
        return None
    return folder / own.relative_to(REPO_ROOT)


def on_computer_of(path: Path) -> Path:
    """The rig file whose private file also speaks for this one, because both run on the same computer: that of the setup around a unit or a part, or that of
    the setup in `rig.computers_of`. The path itself if this is the setup that the computer opens."""
    top = path
    while True:
        named, above = (read_yaml(top).get("rig") or {}).get("computers_of"), _above(top)
        if named or above is None:
            break
        top = above
    if not named:
        return top
    while (above := _above(top)) is not None:
        top = above
    host = top.parent.parent / str(named) / "rig.yaml"
    return host if shipped(host).exists() else path


def place_in(path: Path, host: Path) -> str:
    """What this rig file is called under `parts` in the private file of its computer: vrcontrol, A or vrcontrol/A in the folder of the setup itself,
    otherwise its whole place in rigs/, such as rig2-wf-1c/eeg."""
    folder = path.parent
    return folder.relative_to(host.parent if folder.is_relative_to(host.parent) else host.parent.parent).as_posix()


def read_private(path: Path) -> dict:
    """The private settings of this rig file. A computer has one private file, that of the setup it opens, with the name of the computer once and a section
    under `parts` for whatever else runs there:

        rig: {computers: [PC-NAME]}
        parts:
          vrcontrol: {ball: {resource: ...}}"""
    return {k: v for k, v in _said(path).items() if k != enforced.KEY}


def _said(path: Path) -> dict:
    """The same with what is enforced there, see enforced.py."""
    file, host = private_file(path), on_computer_of(path)
    if file is None:
        return {}
    if host == path:
        return {k: v for k, v in read_yaml(file).items() if k != "parts"}
    section = private_parts(host).get(place_in(path, host)) or {}
    if not isinstance(section, dict):
        raise ValueError(f"{private_file(host)} cannot be read: {place_in(path, host)} under parts has no settings in it.")
    return section


def private_parts(path: Path) -> dict:
    """The sections under `parts` in the private file of the setup that a computer opens."""
    parts = read_yaml(private_file(path)).get("parts") or {}
    if not isinstance(parts, dict):
        raise ValueError(f"{private_file(path)} cannot be read: parts has no sections in it.")
    return parts


def unknown_parts(path: Path) -> list[str]:
    """Sections there that belong to nothing which runs on this computer, for example because of a typing mistake. They would be ignored in silence."""
    def known(name: str) -> bool:
        for folder in (path.parent, path.parent.parent):
            file = folder / name / "rig.yaml"
            if shipped(file).exists() and file != path and on_computer_of(file) == path and place_in(file, path) == name:
                return True
        return False
    return [str(name) for name in private_parts(path) if not known(str(name))]


def private_missing(path: Path) -> str:
    """What to do if the private settings of this setup are not on this computer, or an empty text."""
    whole = whole_setup(path) or path
    file, folder = private_file(whole), private_folder()
    if file is None:
        return ""
    empty = file.is_file() and bool((read_yaml(file).get("rig") or {}).get("template"))  # from lab_config.py, and nobody has filled it in
    if file.is_file() and not empty:
        return ""
    if (host := on_computer_of(whole)) != whole:  # what is said about the computer holds for all that runs on it
        return private_missing(host)
    file = private_source() / file.relative_to(folder)  # name the one in which something can be entered
    if empty:
        return (f"The private settings of this setup are still a template: {file}\nEnter what is private about it and delete the line "
                "template: true. Until then no hardware is used.")
    return (f"The private settings of this setup are missing: {file}\nChoose the lab-config of your lab in the start window, or make "
            f"one there. Or clone KellerLabFMI/{LAB_REPO} beside the pyRIS folder, or name its folder in the environment variable LAB_CONFIG. "
            "Without them no hardware is used.")


PREFIX = re.compile(r"(?=[A-Za-z0-9])[A-Za-z0-9-]{0,29}[A-Za-z-]")


def prefix_problem(prefix) -> str:
    """Why the files of recordings cannot begin with this, or an empty text. Behind the prefix comes the stack ID, and behind that _ or . with what the file is:
    the names are taken apart at these places again, whatever the prefix (files.stack_id_of, playback, listing, recorded)."""
    if PREFIX.fullmatch(str(prefix)):
        return ""
    return (f"File name prefix {str(prefix)!r}: use letters, digits and - (at most 30), beginning with a letter or digit and not ending with a digit, "
            "because the stack ID follows. For example S1-T or Mouse-.")


def lab_file(path: Path) -> Path | None:
    """pyris/rigs/lab.yaml in LAB_REPO, which holds for all setups. None for a settings file outside rigs/."""
    return private_file(REPO_ROOT / "rigs" / "lab.yaml") if private_file(path) is not None else None


def lab_wide(path: Path) -> dict:
    """What lab_file says about the settings of this rig file: how the files of all recordings of the lab begin. Its file formats are looked at too, but
    entered only in apply_lab, because a saved setting must not hide them."""
    file = lab_file(path)
    lab = read_yaml(file)
    try:
        labformats.settings(lab)
        if (prefix := lab.get("file_prefix")) is None:
            return {}
        if problem := prefix_problem(prefix):
            raise ValueError(problem)
    except ValueError as error:
        raise ValueError(f"{file} cannot be used: {error}") from None
    return {"file_prefix": str(prefix)}


LAB_KEYS = ("stack_id_folder", "current_stack_id_file", "mouse_folder", "file_prefix")  # not the user's choice once the private settings have them


def apply_lab(cfg: dict, path: Path) -> dict:
    """What the private settings say about LAB_KEYS comes before saved settings and profiles, which may hold an older value. The file with the running stack ID
    is never a user's choice: it is in the shared folder of the Main."""
    from . import shared
    files = [read_private(p) for p in (whole_setup(path) or beside(path), path) if p is not None]
    cfg["_lab_formats"] = labformats.apply(cfg, read_yaml(lab_file(path)), files)
    rig = read_rig(path)
    if "file_prefix" in rig:
        files.append(lab_wide(path))
    cfg["_lab"] = [k for k in LAB_KEYS if any(k in f for f in files)]
    cfg.update({k: rig[k] for k in cfg["_lab"]})
    _enforce(cfg, path)
    if "current_stack_id_file" in rig and (file := shared.stack_id_file(path)) is not None:
        cfg["current_stack_id_file"] = file
    return cfg


def said_enforced(path: Path) -> list[tuple[Path, dict]]:
    """(file, what it says) for each file of the lab-config that enforces something for this rig file, the one that counts most last."""
    setup, whole = beside(path), whole_setup(path)
    out = [(lab_file(path), read_yaml(lab_file(path)))]
    if setup is not None and isinstance(own := _said(setup).get(enforced.KEY), dict):  # the files of a part go where those of its setup go
        out.append((private_file(setup), {enforced.KEY: {k: v for k, v in own.items() if k in ("save_folder", "records_folder", "stack_id_first")}}))
    out += [(private_file(on_computer_of(p)), _said(p)) for p in (whole, path) if p is not None]
    return [(file, said) for file, said in out if file is not None and said.get(enforced.KEY)]


def _enforce(cfg: dict, path: Path) -> None:
    files = said_enforced(path)
    if not files:
        return
    complete(cfg)
    try:
        enforced.apply(cfg, [said for _, said in files])
    except ValueError as error:
        raise ValueError(f"{' or '.join(str(file) for file, _ in files)} cannot be used: {error}") from None


# safe_load, written in C: ten times faster
YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
_known: dict[str, tuple] = {}  # of each file that was read: how the disk described it then, and what is in it
SURE_S = 3  # a file that is younger is read again: the next change could have the same time and size


def read_yaml(path: Path | None) -> dict:
    """Empty if there is no such file. The files of all setups are asked for some hundred times when a window opens: one that has not changed is not
    read again. Everybody gets a copy of their own."""
    if path is None or not (path := shipped(path)).exists():
        return {}
    s = path.stat()
    now = s.st_mtime_ns, s.st_ctime_ns, s.st_size, s.st_ino, s.st_dev
    then, kept = _known.get(str(path), (None, b""))
    if then == now:
        return pickle.loads(kept)
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=YAML_LOADER) or {}
    except (UnicodeDecodeError, yaml.YAMLError) as error:
        raise ValueError(f"{path} cannot be read: {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"{path} cannot be read: it has no settings in it.")
    if time.time() - max(s.st_mtime, s.st_ctime) > SURE_S:
        _known[str(path)] = now, pickle.dumps(data)
    return data


def read_rig(path: Path) -> dict:
    """Defaults and rig file. Files of a setup are in its own folder unless the rig file says otherwise.
    A unit of a larger setup has what the rig file above says, and over it what its own file says.
    Over each of them come its private settings, and what they do not say is taken from the ones for the whole lab (lab_wide)."""
    data, setup, lab = {}, beside(path), lab_wide(path)
    if setup is not None:  # its numbers and mice are those of the setup, and its files go where those of the setup go
        own = read_private(setup)
        whole = _merge(read_yaml(setup), own)
        lab = {k: v for k, v in lab.items() if k not in own}
        data = {k: whole[k] for k in (*LAB_KEYS, "save_folder", "records_folder") if k in whole}
    for p in (whole_setup(path), path):
        if p is not None:
            own = read_private(p)
            data = _merge(_merge(data, read_yaml(p)), own)
            lab = {k: v for k, v in lab.items() if k not in own}
    rig = data.get("rig") or {}
    base = defaults(rig.get("engine", "widefield"))
    data.update({k: v for k, v in lab.items() if k in base})  # not for a program that saves nothing, such as the virtual reality
    if rig.get("made_in_pyris"):  # newrig.py: a line that nobody has entered is empty, also one that a later version of the program adds
        from ..drivers.catalogue import blank
        base = complete(copy.deepcopy(base))
        blank(base)
    cfg = _merge(base, data)
    if rig.get("made_in_pyris") and rig.get("engine") == "twophoton":
        from .twophoton.settings import ask_for_piezo
        ask_for_piezo(cfg, data)
    if "current_stack_id_file" in cfg and (end := own_numbers(path)):
        file = Path(cfg["current_stack_id_file"])
        cfg["current_stack_id_file"] = file.with_name(f"{file.stem}{end}{file.suffix}").as_posix()
    if path.name == "rig.yaml":
        if "optics_file" not in data:
            cfg["optics_file"] = _short(path.with_name("optics.yaml"))
        if "calibration" in cfg and "file" not in (data.get("calibration") or {}):
            cfg["calibration"]["file"] = _short(path.with_name("galvo_calibration.yaml"))
        if "calibration_file" in cfg.get("ball", {}) and "calibration_file" not in (data.get("ball") or {}):
            cfg["ball"]["calibration_file"] = _short(path.with_name("ball_calibration.yaml"))
    return cfg


def _short(p: Path) -> str:
    p = p.resolve()
    return p.relative_to(REPO_ROOT).as_posix() if p.is_relative_to(REPO_ROOT) else str(p)


def rig_name(cfg: dict) -> str:
    """The name of the setup (setup_id), or an empty text for a settings file outside rigs/."""
    p = Path(cfg.get("_path") or "")
    return setup_id(p) if p.name == "rig.yaml" else ""


def load_config(path: str | Path | None = None, session: bool = True) -> dict:
    """The settings of a setup. session: with those that were used last without a profile."""
    path = in_rigs(Path(path)) if path else DEFAULT_CONFIG_PATH
    cfg = _merge(read_rig(path), read_yaml(path.with_name("settings.yaml")))  # written by the Settings page; limits are in it, so it is never left out
    if session:
        cfg = _merge(cfg, _last_used(path.with_name("session.yaml"), cfg))
    cfg["_path"] = str(path)
    return complete(apply_lab(cfg, path))


def _last_used(file: Path, cfg: dict) -> dict:
    """The last values used in the app, written on close. A damaged file is put aside: only what was last entered is missing then."""
    try:
        data = read_yaml(file)
        if wrong := [k for k, v in data.items() if isinstance(cfg.get(k), (dict, list)) and not isinstance(v, type(cfg[k]))]:
            raise ValueError(f"{file} cannot be read: '{wrong[0]}' has the wrong form.")
        return data
    except ValueError as error:
        from . import journal
        aside = file.with_name(f"{file.stem}_damaged{file.suffix}")
        journal.write("WARN", f"{error} The values that were used last are not known; the file is kept as {aside.name}.")
        try:
            replace(file, aside)
        except OSError:
            pass
        return {}


SESSION_KEYS = ("save_folder", "camera_folders", "acquisition", "zseries", "storage", "display", "session_info", "psf", "recorder",
                "feedback", "perturbation", "playback", "stim", "seal", "protocol", "command", "event_detectors", "closed_loop",
                "fiber", "miniscope", "photometry", "tracking", "training", "save", "exposure_ms",
                "brain", "save_folders",  # of the sources with a folder of their own, see files.raw_folder
                "lick_training", "behaviour_events",
                "file_ending")  # what a board for electrodes records


def save_overrides(cfg: dict, sections: dict) -> Path:
    """Settings page: keep edited sections in settings.yaml beside the rig file, merged over it at start.
    The rig file (with its comments) is not touched. sections: top-level key -> new value.
    With a user profile open they go to the profile instead. ValueError if the lab-config enforces one of them: nothing is saved then."""
    enforced.allow(cfg, sections)
    if cfg.get("_profile"):
        from .profiles import update
        return update(cfg, sections)
    path = Path(cfg.get("_path") or DEFAULT_CONFIG_PATH).with_name("settings.yaml")
    data = read_yaml(path)
    data.update(copy.deepcopy(sections))
    return write_text(path, yaml.safe_dump(data, sort_keys=False))


def save_session(cfg: dict) -> None:
    """Keep the app's last settings in session.yaml beside the rig file; the rig file (with its comments) is not touched.
    With a user profile open only the session details are kept, in the profile; the rest when it is updated."""
    if cfg.get("_profile"):
        from .profiles import update
        update(cfg, {"session_info": cfg["session_info"]})
        return
    path = Path(cfg.get("_path") or DEFAULT_CONFIG_PATH).with_name("session.yaml")
    write_text(path, yaml.safe_dump({k: cfg[k] for k in SESSION_KEYS if k in cfg}, sort_keys=False))


def check_save_folder(cfg: dict) -> None:
    if not str(cfg["save_folder"]).strip():  # it would be the folder of the program
        raise ValueError("Enter a save folder.")


def resolve_path(cfg: dict, value: str) -> Path:
    """Relative paths in the config are taken from the repository root."""
    p = Path(value)
    return p if p.is_absolute() else REPO_ROOT / p
