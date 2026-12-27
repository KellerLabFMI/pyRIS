"""The sections of the Settings page of a two-photon setup (settings_page.py)."""

from __future__ import annotations

from ...drivers import catalogue, choices, devices, drivers, kinds, load
from ...engine.twophoton.engine import NAMES
from ...engine.twophoton.scan import GALVOS, MEMS, MIRRORS, RESONANT, why_not
from ..ephys_traces import SETTING as EPHYS_FOLDERS
from ..image_panel import FLIP_NOTE
from ..settings_page import LIVE, RESTART, _Field as F, file_limit, nwb_file, own_ending

AXES = {"x": "x", "y": "y", "z_fine": "Fine z", "z_coarse": "Coarse z", "rotation": "Rotation"}


def _other_heads(cfg: dict, kind: str) -> dict:
    """Scanners and digitizers for mirrors that this setup does not have, and why they cannot be chosen."""
    if kind not in ("scanner", "digitizer"):
        return {}
    names = {**{d.id: d.driver for d in devices(kind).values()}, **{n: n for n in drivers(kind) if n != "simulated"}}
    why = {n: [why_not(cfg, m) for m in load(kind, driver).mirrors] for n, driver in names.items()}
    return {n: reasons[0] for n, reasons in why.items() if all(reasons)}


def _scanner(cfg: dict) -> list:
    """The fields that belong to these mirrors. After a change of them the others are there at the next start."""
    galvos, mems = cfg["scan"]["mirrors"] == GALVOS, cfg["scan"]["mirrors"] == MEMS
    first = [F(("scan", "mirrors"), "Mirrors", "choice", list(MIRRORS.items()), off={m: why for m in MIRRORS if (why := why_not(cfg, m))},
               tip="What draws the lines. A real scanner says it itself; this choice is for simulated devices.")]
    if galvos:
        first += [F(("scan", "turn_us"), "Turn at the end of each line", "float", lo=1, hi=10000, suffix=" µs",
                    tip="Nothing is recorded meanwhile. Shorter is faster, but the galvos have to follow: see their manual"),
                  F(("scan", "mirror_lag_us"), "The mirrors follow their voltage after", "float", lo=0, hi=10000, suffix=" µs",
                    tip="Brings the two scan directions in line, together with Line offset on the Acquire page")]
    elif mems:
        first += [F(("mems", "frequency_hz"), "MEMS mirror: frequency of the fast axis (Hz)", "number",
                    tip="Two lines per period. The board plays the next one that its clock can do."),
                  F(("mems", "min_hz"), "Lowest frequency (refused below, Hz)", "number",
                    tip="As the maker of the mirror or the authors of the microscope say. At its resonance a mirror can break."),
                  F(("mems", "max_hz"), "Highest frequency (refused above, Hz)", "number")]
    else:
        first += [F(("scan", "resonance_hz"), "Resonant scanner", "choice", [(8000, "8 kHz"), (12000, "12 kHz")],
                    tip="Lines are recorded in both directions: 16,000 or 24,000 lines per second")]
    middle = [F(("scan", "flyback_lines"), "Flyback of the slow axis" if mems else "Flyback of the y galvo", "int", lo=1, hi=200, suffix=" lines"),
              F(("scan", "pixels"), "Pixels of the full field", "int", lo=64, hi=4096),
              F(("scan", "lines"), "Lines of the full field", "int", lo=64, hi=4096),
              F(("scan", "um_per_px"), "Size of a pixel x, y (µm)", "pair"),
              F(("scanner", "device"), "Board")]
    if galvos:
        outputs = [F(("scanner", "galvo_x"), "X galvo output"), F(("scanner", "galvo_y"), "Y galvo output"),
                   F(("scanner", "galvo_x_v"), "X galvo at the first and last pixel (V)", "pair"),
                   F(("scanner", "galvo_v"), "Y galvo at the first and last line (V)", "pair")]
    elif mems:
        outputs = [F(("scanner", "galvo_x"), "Fast axis: output"), F(("scanner", "galvo_y"), "Slow axis: output"),
                   F(("mems", "fast_v"), "Fast axis: amplitude for the full field (V)", "number", tip="At the input of the amplifier of the mirror"),
                   F(("mems", "slow_first_v"), "Slow axis at the first line (V)", "number"), F(("mems", "slow_last_v"), "Slow axis at the last line (V)", "number"),
                   F(("mems", "fast_limit_v"), "Fast axis: highest voltage (refused above)", "number"),
                   F(("mems", "slow_limit_v"), "Slow axis: highest voltage (refused above)", "number"),
                   F(("mems", "phase_us"), "The fast axis follows its voltage after", "float", lo=0, hi=10000, suffix=" µs",
                     tip="Up to half a period near the resonance. Then Line offset on the Imaging page"),
                   F(("mems", "fill"), "Used share of each line", "float", lo=0.3, hi=1, decimals=2, tip="The mirror turns at its ends, where nothing is recorded"),
                   F(("mems", "ramp_ms"), "Slow start and stop", "float", lo=50, hi=10000, suffix=" ms", tip="The shutter is closed meanwhile"),
                   F(("mems", "enable_line"), "Amplifier: digital line that switches it on"),
                   F(("mems", "fast_filter"), "Amplifier: counter for the filter clock of the fast axis"),
                   F(("mems", "slow_filter"), "Amplifier: counter for the filter clock of the slow axis")]
    else:
        outputs = [F(("scanner", "galvo_y"), "Y galvo output"),
                   F(("scanner", "galvo_v"), "Y galvo at the first and last line (V)", "pair"),
                   F(("scanner", "line_clock_in"), "Line pulses from the FPGA", tip="Terminal of the board; it clocks galvo and piezo")]
    # last, because its on/off button follows them on the page
    last = [] if galvos or mems else [F(("scanner", "resonant_amplitude"), "Resonant amplitude output"),
                              F(("scanner", "resonant_amplitude_v"), "Resonant amplitude", "float", lo=0, hi=5, suffix=" V")]
    return [*first, *middle, *outputs,
            F(("scanner", "opto_line"), "Opto laser: digital line of the pulses"),
            F(("scanner", "shutter_line"), "Shutter line"),
            F(("scanner", "shutter_open_ms"), "Shutter opens in", "float", lo=0, hi=1000, suffix=" ms"),
            *(_lens(cfg) if cfg["lens"]["present"] else [
                F(("scanner", "piezo"), "Piezo output"), F(("piezo", "um_per_v"), "Piezo µm per volt", "number"),
                F(("piezo", "limit_v"), "Piezo lowest and highest voltage (refused outside)", "pair"),
                F(("piezo", "retrace_lines"), "Piezo goes back, or to the next layer, within", "int", lo=1, hi=1000, suffix=" lines")]),
            *last]


def _lens(cfg: dict) -> list:
    curve = F(("lens", "curve"), "Focus lens: V and µm of each measured point", "points",
              tip="Larger µm is deeper. Between the points it is calculated; depths beyond them are refused.")
    if not cfg["lens"]["played"]:
        return [F(("lens", "resource"), "Focus lens: name of its NI USB-845x"), curve,
                F(("lens", "slow_ms"), "Focus lens: has arrived after", "float", lo=0, hi=5000, suffix=" ms")]
    return [F(("scanner", "piezo"), "Focus lens output"),
            F(("lens", "curve"), "Focus lens: V and µm of each measured point", "points",
              tip="For example 0 240; 2.5 170; 5 105; 7.5 48; 10 0. Larger µm is deeper. Between the points it is calculated; depths beyond them are refused."),
            F(("lens", "lowest_v"), "Focus lens: lowest voltage (refused below)", "number"),
            F(("lens", "highest_v"), "Focus lens: highest voltage (refused above)", "number"),
            F(("lens", "settle_ms"), "Focus lens: is at the next plane after", "float", lo=0, hi=1000, decimals=2, suffix=" ms")]


def _digitizer(cfg: dict) -> list:
    if cfg["scan"]["mirrors"] != RESONANT:
        return [F(("digitizer", "inputs"), "Analog inputs of the detectors, in their order", "list", tip="On the board of the scanner, for example ai0, ai1"),
                F(("digitizer", "polarity"), "More light gives", "choice", [(None, "not known"), (1, "a higher voltage"), (-1, "a lower voltage")]),
                F(("digitizer", "input_range_v"), "Range of the inputs (±)", "float", lo=0.05, hi=10, suffix=" V"),
                F(("digitizer", "input_rate_mhz"), "Samples of each input", "float", lo=0.01, hi=100, decimals=3, suffix=" MS/s",
                  tip="A pixel has a whole number of them, which are averaged"),
                F(("digitizer", "buffer_s"), "Buffer", "float", lo=0.1, hi=60, suffix=" s")]
    known = devices("digitizer").get(cfg["hardware"]["digitizer"])
    if (known.driver if known else cfg["hardware"]["digitizer"]) == "alazar":
        return _alazar()
    return [F(("digitizer", "resource"), "FPGA card"), F(("digitizer", "bitfile"), "Bitfile"),
            F(("digitizer", "signature"), "Signature of the bitfile"),
            F(("digitizer", "start_delay"), "Start delay (brings both scan directions in line)", "int", lo=0, hi=100000,
              suffix=" samples"),
            F(("digitizer", "packing"), "Two channels in one FIFO word", "choice",
              [("", "not known"), ("interleaved", "one after the other"), ("two_int16", "two 16 bit halves")]),
            F(("digitizer", "buffer_s"), "Buffer", "float", lo=0.1, hi=60, suffix=" s")]


def _alazar() -> list:
    """A card of AlazarTech. What it cannot do, its library refuses."""
    return [F(("digitizer", "inputs"), "Inputs of the detectors, in their order", "list", tip="Letters of the card, for example A, B"),
            F(("digitizer", "polarity"), "More light gives", "choice", [(None, "not known"), (1, "a higher voltage"), (-1, "a lower voltage")]),
            F(("digitizer", "input_range_v"), "Range of the inputs (±)", "float", lo=0.04, hi=40, decimals=3, suffix=" V", tip="One that this card has"),
            F(("alazar", "coupling"), "Coupling of the inputs", "choice", [("DC", "DC"), ("AC", "AC")]),
            F(("alazar", "impedance_ohm"), "Impedance of the inputs", "choice", [(50, "50 Ω"), (1000000, "1 MΩ")]),
            F(("alazar", "bandwidth_limit"), "Limit the bandwidth of the inputs", "bool"),
            F(("alazar", "clock"), "Sample clock", "choice", [("internal", "of the card"), ("external", "from outside"), ("external slow", "from outside, slow (TTL)")],
              tip="From outside: for example the pulses of the laser"),
            F(("digitizer", "sample_rate_mhz"), "Samples of each input", "float", lo=1, hi=10000, decimals=3, suffix=" MS/s", tip="With a clock from outside: its frequency"),
            F(("digitizer", "samples_per_pixel"), "Samples of a pixel, which are averaged", "int", lo=1, hi=1000),
            F(("digitizer", "start_delay"), "Start delay (brings both scan directions in line)", "int", lo=0, hi=1000000, suffix=" samples"),
            F(("alazar", "rearm_samples"), "Ready for the next trigger after (samples)", "number", tip="Re-arm time in the data sheet of the card"),
            F(("alazar", "trigger_range"), "Range of the trigger input", "choice", [(k, k) for k in ("5 V", "2.5 V", "1 V", "TTL")]),
            F(("alazar", "trigger_level_v"), "Level of the trigger", "float", lo=-5, hi=5, decimals=2, suffix=" V"),
            F(("alazar", "sync_in"), "Pulse of the resonant scanner", tip="Terminal of the scanner's NI board, for example /Dev1/PFI0"),
            F(("alazar", "counter"), "Counter that makes the line clock", tip="Of the scanner's NI board, for example ctr0. A cable takes its output to the trigger input of the card."),
            F(("alazar", "delay_us"), "Line clock later than the pulse by", "float", lo=0, hi=1000, decimals=2, suffix=" µs", tip="Only if the pulse does not come where the mirror turns round"),
            F(("alazar", "delay_counter"), "Second counter, for this delay"),
            F(("alazar", "system"), "System", "int", lo=1, hi=16), F(("alazar", "board"), "Board", "int", lo=1, hi=16, tip="As the program AlazarDSO counts them"),
            F(("digitizer", "buffer_s"), "Buffer", "float", lo=0.1, hi=60, suffix=" s")]


def sections(cfg: dict) -> list[tuple]:
    chosen, detectors = devices("detector").get(cfg["hardware"]["detector"]), []
    silicon = chosen is not None and chosen.driver == "hamamatsu_c11204"
    for k, d in enumerate(cfg["detectors"]):
        detectors += [F(("detectors", k, "name"), f"Detector {k + 1}: name", tip="Shown with the channel in brackets"),
                      F(("channels", k, "suffix"), f"Detector {k + 1}: channel",
                        tip="Shown in brackets, and the end of the file names (S1-T350000_ch525.bin): letters, digits and -. "
                            "The colour follows the number until you choose one."),
                      *([F(("detectors", k, "com_port"), f"{d['name']}: serial port of its supply"),
                         F(("detectors", k, "lowest_v"), f"{d['name']}: voltage at a gain of 0 %", "number", tip="At 25 °C: the breakdown voltage on its sheet"),
                         F(("detectors", k, "highest_v"), f"{d['name']}: voltage at a gain of 100 % (refused above)", "number", tip="At 25 °C")]
                        if silicon else
                        [F(("detectors", k, "gain_line"), f"{d['name']}: gain output"), F(("detectors", k, "on_line"), f"{d['name']}: on/off line")])]
    detectors += [*(F(("detectors", k, "default_percent"), f"{d['name']}: gain at the start", "float", lo=0, hi=100, suffix=" %")
                    for k, d in enumerate(cfg["detectors"])),
                  F(("detector", "max_percent"), "Highest gain (refused above)", "float", lo=0, hi=100, suffix=" %"),
                  *([] if silicon else [F(("detector", "volts_at_100"), "Control voltage at 100 %", "float", lo=0, hi=10, suffix=" V")])]
    stage = [F(("stage", "shared_line"), "Move the stage with pyRIS", "not",
               tip="Arrows, Go to, Move there, Calibrate, z series and recordings at several locations. Without the tick only the physical controller "
                   "moves the stage, and pyRIS does not open a real one at all.",
               warning="The physical controller sends on the same RS232 line. Two that send at once garble each other's commands, and a garbled command "
                       "can move the stage anywhere. Tick this only if one of them is unplugged or a switch lets only one send."),
             F(("stage", "com_port"), "Serial port"), F(("stage", "baud"), "Baud rate", "int"),
             F(("stage", "tolerance"), "Has arrived within", "float", lo=0.01, hi=100, suffix=" µm"),
             F(("stage", "plane_um"), "Counts as the present plane within", "float", lo=0, hi=1000, suffix=" µm"),
             F(("stage", "max_goto_um"), "Go-to with fine z, at most", "float", lo=0, hi=100000, suffix=" µm",
               tip="A go-to never moves coarse z. A depth farther away than this is refused: bring coarse z nearer at the microscope."),
             F(("stage", "max_goto_xy_um"), "Go-to in x and y, at most", "float", lo=0, hi=100000, suffix=" µm",
               tip="A saved place farther away than this is refused: perhaps the controller counts from another zero since it was off"),
             F(("stage", "unexpected_um"), "Stop if it moves without an order by", "float", lo=1, hi=1000, suffix=" µm",
               tip="Moved by the control box or by a garbled command. More than its readings vary and than it overshoots"),
             F(("stage", "backlash_um"), "Last part of a go-to, always from above", "float", lo=0, hi=1000, suffix=" µm",
               tip="More than the play of the stage, so that the same z is the same place again"),
             F(("stage", "calibration_um"), "Calibrate: move by", "float", lo=1, hi=1000, suffix=" µm")]
    room = {k: F(("stage", k), f"Room to move: {words}", "float", lo=0, hi=limit, suffix=unit,
                 tip="How far pyRIS may go from the place where Take control was pressed. Counted from there, so it holds even if the controller has a new "
                     "zero. For more: Leave to box, then Take control. The allowed travel holds as well")
            for k, words, limit, unit in (("room_xy_um", "x and y", 50000, " µm"), ("room_deg", "rotation", 180, "°"),
                                          ("room_up_um", "up", 50000, " µm"), ("room_down_um", "down", 20000, " µm"))}
    axes = {}
    for a in cfg["stage"]["axes"]:
        per = "degree" if a == "rotation" else "µm"
        axes[a] = [F(("stage", "axes", a, "motor"), f"{AXES[a]}: motor number", "number"),
                  F(("stage", "axes", a, "counts"), f"{AXES[a]}: encoder counts per {per}", "number", tip="In which the position is read"),
                  F(("stage", "axes", a, "steps"), f"{AXES[a]}: motor steps per {per}", "number",
                    tip="In which a move is ordered. Not the same as the counts. Negative if the motor counts against its encoder"),
                  F(("stage", "axes", a, "min"), f"{AXES[a]}: lowest position", "number"),
                  F(("stage", "axes", a, "max"), f"{AXES[a]}: highest position", "number"),
                  F(("stage", "axes", a, "invert"), f"{AXES[a]}: other direction", "bool")]
    inputs = [(v, words) for v, words in catalogue.choices_of(cfg, "laser", "laser.input") if not v.endswith("_analog")]  # the power is not set by a voltage here
    return [
        ("General", ("file_prefix", "raw_ending", "nwb", "stack_id_folder", "records_folder", "ephys_folders", "min_free_disk_gb", "hardware"), RESTART, [
            F(("file_prefix",), "File name prefix"),
            *own_ending(cfg, ".bin"),
            *nwb_file(cfg),
            F(("stack_id_folder",), "Folder with the lab's stack IDs",
              tip="On the NAS, the same for all setups. Empty: test numbers of this computer."),
            F(("records_folder",), "Folder for the details of recordings",
              tip="Frame lists of recordings that lost frames, stimulation, ROIs, snapshots. The save folder gets only the movies with their settings. "
                  "Recordings made before a change are then found only without these."),
            F(("ephys_folders",), EPHYS_FOLDERS,
              tip="Only for folders that are not found by themselves. Those of the linked computers are, if they are shared in Windows. "
                  "The save folders of ePhys, auxiliary recorder, photometry, behaviour camera, and the folder of the ePhys program for events and settings, with ; between them. The data viewer then shows all of it in line with the images."),
            F(("min_free_disk_gb",), "Keep free on disk", "float", lo=0, hi=100000, decimals=0, suffix=" GB"),
            *(F(("hardware", k), NAMES[k], "choice", choices(k), off=_other_heads(cfg, k)) for k in kinds(cfg)),
            F(("hardware", "opto"), "An optogenetic laser is on this setup", "bool"),
            F(("hardware", "opto_from"), "The opto stimulation line is on", "choice",
              [("imaging", "Main: the board of the imaging"), ("aux", "Listener: the board of the auxiliary recorder")],
              tip="On the Listener: pyRIS leaves the laser alone here, and only the Stimulation page says so."),
            F(("hardware", "opto_scan_head"), "The optogenetic laser has a scan head of its own", "bool",
              tip="Then the Opto stimulation page has targets. Without one the laser lights the whole field.")]),
        ("Mouse folder", ("mouse_folder", "mouse_folder_local", "mouse_folder_keep_days", "iris"), RESTART, [
            F(("mouse_folder",), "Folder of the mice on the server",
              tip="It has a folder for each user, and in it one for each mouse. The same for all setups. Empty: the places, ROIs and reference "
                  "images of the mice stay on this computer. A path without drive or server, like data/mice_dummy_server, is a dummy on this "
                  "computer."),
            F(("mouse_folder_local",), "Folder on this computer",
              tip="Everything is written here first and then copied to the server"),
            F(("mouse_folder_keep_days",), "Delete on this computer when not used for", "int", lo=1, hi=3650, suffix=" days",
              tip="Only what is on the server with the same content"),
            *(F(("iris", a), f"Iris lists: {a} counts", "choice", [("", "not known"), ("same", "in the same direction"), ("opposite", "in the "
                "opposite direction")], tip=f"Move the stage in {a} and compare the numbers of Iris and pyRIS. Needed to read the lists of "
                "Iris; they do not say it.") for a in ("x", "y", "z"))]),
        ("Scanner", ("scan", "scanner", "piezo"), RESTART, _scanner(cfg)),
        ("Monitor flicker", ("flicker",), RESTART, [
            F(("flicker", "line"), "Digital line of the monitor (high = lit)", tip="On the board of the scanner, for example port0/line10"),
            F(("flicker", "inverted_line"), "Line with the opposite, for a projector"),
            F(("flicker", "second_line"), "Second line, for a gate of the opto laser",
              tip="It flickers with the monitor, and goes on when the monitor is dark. High while the monitor is lit all the time."),
            F(("flicker", "clock_in"), "Pulses of the resonant scanner, one per period", tip="Terminal of the board, for example /Dev2/PFI2"),
            F(("flicker", "counter"), "Counter", tip="A free one of the board, for example ctr2. Not one of the opto laser's"),
            F(("flicker", "margin_us"), "Calculated times: dark before and after the pixels for", "float", lo=0, hi=20, suffix=" µs")]),
        ("Digitizer", ("digitizer", "alazar"), RESTART, _digitizer(cfg)),
        ("Detectors", ("detectors", "detector", "channels"), RESTART, detectors),
        ("Image view", ("display",), f"{FLIP_NOTE} {LIVE}", [
            F(("display", "flip_x"), "Flip the PMT images left to right (view only, not the saved files)", "bool"),
            F(("display", "flip_y"), "Flip the PMT images top to bottom (view only, not the saved files)", "bool")]),
        ("Imaging laser", ("imaging_laser", "power"), RESTART, [
            F(("imaging_laser", "name"), "Name"), F(("imaging_laser", "com_port"), "Serial port"),
            F(("imaging_laser", "baud"), "Baud rate", "int"),
            F(("power", "max_percent"), "Highest power (refused above)", "float", lo=0, hi=100, suffix=" %"),
            F(("power", "max_power_mw"), "Highest power at the sample (refused above)", "float", lo=0, hi=1000, suffix=" mW"),
            F(("power", "com_port"), "Rotation stage: serial port"),
            F(("power", "zero_deg"), "Rotation stage: angle with the least light (°)", "number"),
            F(("power", "counts_per_deg"), "Rotation stage: counts per degree", "number"),
            F(("power", "analog_line"), "Pockels cell: output"),
            F(("power", "zero_v"), "Pockels cell: volts with the least light", "number"),
            F(("power", "full_v"), "Pockels cell: volts with the most light", "number")]),
        ("Stage", ("stage",), RESTART, stage),
        *((words, ("stage",), RESTART, [*(room[k] for k in rooms), *(f for a in some if a in axes for f in axes[a])])
          for words, rooms, some in (("Stage x, y, rotation", ("room_xy_um", "room_deg"), ("x", "y", "rotation")),
                                     ("Stage z", ("room_up_um", "room_down_um"), ("z_fine", "z_coarse")))),
        ("Laser", ("laser",), RESTART, [
            F(("laser", "name"), "Name"), F(("laser", "com_port"), "Serial port"),
            F(("laser", "wavelength_nm"), "Wavelength", "float", lo=0, hi=2000, decimals=0, suffix=" nm"),
            *([F(("laser", "input"), "Light follows", "choice", inputs, tip="The input of the laser at which the TTL line is plugged in")] if inputs else []),
            F(("laser", "shutter_open_ms"), "Shutter: opening time", "float", lo=0, hi=1000, suffix=" ms",
              tip="Only for a laser whose TTL line moves a shutter: from the edge of the TTL until the light is full"),
            F(("laser", "shutter_close_ms"), "Shutter: closing time", "float", lo=0, hi=1000, suffix=" ms",
              tip="From the edge of the TTL until the light is gone"),
            F(("laser", "max_power_mw"), "Maximum power (refused above)", "float", lo=0, hi=10000, suffix=" mW")]),
        ("Averaging", ("averaging",), LIVE, [
            *([F(("averaging", "lines"), "Line averaging", "bool",
                 tip="Shows a field on the Imaging page: how many times each line is scanned, for the mean of them, in live view and recordings")]
              if cfg["scan"]["mirrors"] == RESONANT else []),  # these have the dwell time of a pixel
            F(("averaging", "frames"), "Frame averaging", "bool",
              tip="Shows a field on the Imaging page: how many frames become one, their mean, in live view and recordings")]),
        ("Z series", ("zseries",), LIVE, [
            F(("zseries", "settle_frames"), "Frames left out after each move", "int", lo=1, hi=1000,
              tip="As the scanner makes them, before frames are averaged")]),
        ("Power meter", ("power_meter",), LIVE, [
            F(("power_meter", "folder"), "Folder of the measured laser powers and their log"),
            F(("power_meter", "library"), "TLPM library of Thorlabs"),
            F(("power_meter", "serial"), "Serial number of the meter", tip="Only needed if several are connected"),
            F(("power_meter", "readings"), "Readings averaged at each step", "int", lo=1, hi=1000)]),
        ("PSF", ("psf",), LIVE, [
            F(("psf", "folder"), "Folder of the measurements and their log"),
            F(("psf", "middle"), "Measure beads only in this middle part of the lines", "float", lo=0.1, hi=1, decimals=2,
              tip="A resonant scanner is slower near the ends of the lines, so the pixels are narrower there")]),
        ("Storage", ("storage",), LIVE, [
            *file_limit(),
            F(("storage", "max_lost_percent"), "Stop at the next file if more frames than this were lost", "float", lo=0,
              hi=100, suffix=" %"),
            F(("storage", "save_details"), "Save all details of each recording in a file beside the movies (_acq.json)", "bool",
              tip="A text file with everything pyRIS knows about a recording. Only in this file: session details and notes, devices, "
                  "changes made during the recording, which frames are of which depth, and the result of the frame check.\n"
                  "Off: only the movies and their .ini files are saved.")]),
        ("Display", ("display",), LIVE, [
            F(("display", "session_details"), "Session details and notes", "bool",
              tip="Experimenter, project, experiment, state and notes on the Recordings page, and a note for each recording on the "
                  "Imaging page. Off: the user profile is saved as the experimenter. What was entered before is kept.\n"
                  "They are saved in the _acq.json of a recording, which is switched on in Storage."),
            F(("display", "playback_after_recording"), "Open the data viewer when a recording has ended", "bool"),
            F(("display", "live_during_recording"), "Update the images while recording (display copies only)", "bool"),
            F(("display", "live_rate_hz"), "Live images while recording, at most", "int", lo=1, hi=30, suffix=" per second")]),
    ]
