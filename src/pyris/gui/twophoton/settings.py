"""The sections of the Settings page of a two-photon setup (settings_page.py)."""

from __future__ import annotations

from ...drivers import catalogue, choices, devices, drivers, kinds, load, named
from ...engine.twophoton.engine import NAMES
from ...engine.twophoton.scan import BOARD, GALVOS, LASER, MEMS, MIRRORS, MOST_TURN_PERCENT, RESONANT, by_laser, why_not
from ...engine.twophoton.settings import with_piezo
from ..ephys_traces import SETTING as EPHYS_FOLDERS
from ..image_panel import FLIP_NOTE
from ..settings_page import LIVE, RESTART, _Field as F, file_limit, nwb_file, own_ending, record_nwb, where_the_laser_is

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
                  F(("scan", "turn_recorded_percent"), "Record during this share of the turn", "float", lo=0, hi=MOST_TURN_PERCENT, decimals=0, suffix=" %",
                    tip="A frame is faster then. At its left and right edge the image gets more light: twice as much with 50 %"),
                  F(("scan", "mirror_lag_us"), "The mirrors follow their voltage after", "float", lo=0, hi=10000, suffix=" µs",
                    tip="Brings the two scan directions in line, together with Phase offset (Line) on the Imaging page")]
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
                     tip="Up to half a period near the resonance. Then Phase offset (Line) on the Imaging page"),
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
            *(_lens(cfg) if cfg["lens"]["present"] else [] if (cfg.get("rig") or {}).get("made_in_pyris") and not with_piezo(cfg) else [
                F(("scanner", "piezo"), "Piezo output"), F(("piezo", "um_per_v"), "Piezo µm per volt", "number"),
                F(("piezo", "more_volts"), "With more volts the piezo moves the objective", "choice", [(None, "not known"), ("deeper", "deeper"), ("higher", "higher")]),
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


def _pulses_of_the_laser(until="the sample", tip="Change it in small steps until the image is brightest") -> list:
    return [F(("digitizer", "clock_in"), "Pulses of the laser: terminal", tip="For example /Dev1/PFI0. A TTL output of the laser with one pulse for each pulse of light, "
                                                                          "also while its shutter is closed"),
            F(("digitizer", "clock_counters"), "Two free counters for these pulses", "list", tip="For example ctr0, ctr1"),
            F(("digitizer", "clock_delay_us"), f"From such a pulse to {until}", "float", lo=0.02, hi=100, decimals=2, suffix=" µs", tip=tip)]


def _digitizer(cfg: dict) -> list:
    known = devices("digitizer").get(cfg["hardware"]["digitizer"])
    driver = known.driver if known else cfg["hardware"]["digitizer"]
    if driver == "alazar_pulses":
        return _alazar_pulses()
    if cfg["scan"]["mirrors"] != RESONANT:
        laser = by_laser(cfg)
        return [F(("digitizer", "inputs"), "Analog inputs of the detectors, in their order", "list", tip="On the board of the scanner, for example ai0, ai1"),
                F(("digitizer", "polarity"), "More light gives", "choice", [(None, "not known"), (1, "a higher voltage"), (-1, "a lower voltage")]),
                F(("digitizer", "input_range_v"), "Range of the inputs (±)", "float", lo=0.05, hi=10, suffix=" V"),
                *([F(("digitizer", "clock"), "The inputs are read", "choice", [(BOARD, "All the time"), (LASER, "Once for each pulse of the laser")],
                     tip="With each pulse for lasers of a few MHz or less, as for three photons. The mirrors then move on the same pulses")]
                  if cfg["scan"]["mirrors"] == GALVOS else []),
                *(_pulses_of_the_laser() if laser else
                  [F(("digitizer", "input_rate_mhz"), "Samples of each input", "float", lo=0.01, hi=100, decimals=3, suffix=" MS/s",
                     tip="A pixel has a whole number of them, which are averaged")]),
                F(("digitizer", "buffer_s"), "Buffer", "float", lo=0.1, hi=60, suffix=" s")]
    if driver == "alazar":
        return _alazar()
    return [F(("digitizer", "resource"), "FPGA card"), F(("digitizer", "bitfile"), "Bitfile"),
            F(("digitizer", "signature"), "Signature of the bitfile"),
            F(("digitizer", "start_delay"), "Start delay (brings both scan directions in line)", "int", lo=0, hi=100000,
              suffix=" samples"),
            F(("digitizer", "packing"), "Two channels in one FIFO word", "choice",
              [("", "not known"), ("interleaved", "one after the other"), ("two_int16", "two 16 bit halves")]),
            F(("digitizer", "buffer_s"), "Buffer", "float", lo=0.1, hi=60, suffix=" s")]


def _z_controller(cfg) -> list:
    """Not with stages whose driver cannot share the axes with another controller."""
    options = catalogue.choices_of(cfg, "stage", "stage.z_device")
    return [F(("stage", "z_device"), "Controller of fine z", "choice", options), F(("stage", "z_com_port"), "Serial port of the controller of fine z")] if options else []


def _position_while_locked(cfg) -> list:
    """Only for a stage whose driver can be opened just to read."""
    if not named(cfg, "stage").reads_while_locked:
        return []
    return [F(("stage", "read_while_locked"), "Show the position while that is locked", "bool",
              tip="pyRIS then asks the stage for its position all the time, and never moves or stops it. Close other programs of the "
                  "microscope first: only one can use the port")]


def _alazar_card(rate) -> list:
    """A card of AlazarTech. What it cannot do, its library refuses."""
    return [F(("digitizer", "inputs"), "Inputs of the detectors, in their order", "list", tip="Letters of the card, for example A, B"),
            F(("digitizer", "polarity"), "More light gives", "choice", [(None, "not known"), (1, "a higher voltage"), (-1, "a lower voltage")]),
            F(("digitizer", "input_range_v"), "Range of the inputs (±)", "float", lo=0.04, hi=40, decimals=3, suffix=" V", tip="One that this card has"),
            F(("alazar", "coupling"), "Coupling of the inputs", "choice", [("DC", "DC"), ("AC", "AC")], tip="DC: the voltage as it is. AC: without its steady part"),
            F(("alazar", "impedance_ohm"), "Impedance of the inputs", "choice", [(50, "50 Ω"), (1000000, "1 MΩ")], tip="What the amplifier of the detector is made for, mostly 50 Ω"),
            F(("alazar", "bandwidth_limit"), "Limit the bandwidth of the inputs", "bool", tip="The card then takes out fast noise. Its data sheet says from which frequency on"),
            F(("alazar", "clock"), "Sample clock", "choice", [("internal", "of the card"), ("external", "from outside"), ("external slow", "from outside, slow (TTL)")],
              tip="From outside: for example the pulses of the laser"),
            F(rate, "Samples of each input", "float", lo=1, hi=10000, decimals=3, suffix=" MS/s", tip="With a clock from outside: its frequency"),
            F(("alazar", "rearm_samples"), "Ready for the next trigger after (samples)", "number", tip="Re-arm time in the data sheet of the card"),
            F(("alazar", "trigger_range"), "Range of the trigger input", "choice", [(k, k) for k in ("5 V", "2.5 V", "1 V", "TTL")], tip="Has to hold the ticks of the NI board, mostly 5 V"),
            F(("alazar", "trigger_level_v"), "Level of the trigger", "float", lo=-5, hi=5, decimals=2, suffix=" V", tip="About half the height of the ticks of the NI board"),
            F(("alazar", "system"), "System", "int", lo=1, hi=16, tip="As the program AlazarDSO counts them. 1 with a single card"), F(("alazar", "board"), "Board", "int", lo=1, hi=16, tip="As the program AlazarDSO counts them"),
            F(("digitizer", "buffer_s"), "Buffer", "float", lo=0.1, hi=60, suffix=" s")]


def _alazar_pulses() -> list:
    return [*_alazar_card(("alazar", "card_rate_mhz")),
            F(("alazar", "signal_from_ns"), "Light of a pulse: from", "float", lo=0, hi=100000, decimals=1, suffix=" ns", tip="After the trigger, as an oscilloscope shows it. Change it in small steps "
                                                                                                                             "until the image is brightest"),
            F(("alazar", "signal_ns"), "Light of a pulse: for", "float", lo=0.1, hi=100000, decimals=1, suffix=" ns", tip="As long as the signal lasts, and 20 ns more, because the ticks come in steps of 10 ns"),
            F(("alazar", "background_ns"), "Taken away: the mean of the time before it", "float", lo=0, hi=100000, decimals=1, suffix=" ns", tip="What the detector gives without light. 0: nothing is taken away"),
            *_pulses_of_the_laser("the trigger of the card", "Longer only if the light of a pulse comes before the trigger")]


def _alazar() -> list:
    return [*_alazar_card(("digitizer", "sample_rate_mhz")),
            F(("digitizer", "samples_per_pixel"), "Samples of a pixel, which are averaged", "int", lo=1, hi=1000, tip="More give less noise, as long as a line fits into half a period of the scanner"),
            F(("digitizer", "start_delay"), "Start delay (brings both scan directions in line)", "int", lo=0, hi=1000000, suffix=" samples"),
            F(("alazar", "sync_in"), "Pulse of the resonant scanner", tip="Terminal of the scanner's NI board, for example /Dev1/PFI0"),
            F(("alazar", "counter"), "Counter that makes the line clock", tip="Of the scanner's NI board, for example ctr0. A cable takes its output to the trigger input of the card."),
            F(("alazar", "delay_us"), "Line clock later than the pulse by", "float", lo=0, hi=1000, decimals=2, suffix=" µs", tip="Only if the pulse does not come where the mirror turns round"),
            F(("alazar", "delay_counter"), "Second counter, for this delay", tip="Another one of the same NI board, for example ctr1. Empty: no delay")]


def _lifetime(cfg: dict) -> list:
    edge = [("falling", "falls"), ("rising", "rises")]
    return [F(("lifetime", "laser_mhz"), "Pulses of the laser", "float", lo=1, hi=1000, decimals=3, suffix=" MHz"),
            *(F(("lifetime", "inputs", k), f"{d['name']}: input of the unit", "int", lo=0, hi=64, tip="1 is the first one. 0: not connected")
              for k, d in enumerate(cfg["detectors"]) if k < len(cfg["lifetime"]["inputs"])),
            F(("lifetime", "line_marker"), "Marker input with the line pulses", "int", lo=1, hi=4),
            F(("lifetime", "frame_marker"), "Marker input with the start of each frame", "int", lo=0, hi=4, tip="0: none"),
            F(("lifetime", "lens_marker"), "Marker input with the pulses of a TAG lens", "int", lo=0, hi=4, tip="0: there is no such lens"),
            F(("lifetime", "marker_edge"), "A marker begins when the voltage", "choice", edge),
            F(("lifetime", "sync_level_mv"), "Trigger level of the laser pulses (mV)", "number"),
            F(("lifetime", "input_level_mv"), "Trigger level of the photons (mV)", "number"),
            F(("lifetime", "sync_offset_ps"), "Laser pulses: delay", "int", lo=-99999, hi=99999, suffix=" ps"),
            F(("lifetime", "input_offset_ps"), "Photons: delay", "int", lo=-99999, hi=99999, suffix=" ps"),
            F(("lifetime", "serial"), "Serial number of the unit", tip="Only needed if several are connected"),
            F(("lifetime", "library"), "Library of its maker", tip="Folder or file. Only needed if Windows does not find it"),
            *(F(("lifetime", "boards", k), f"{d['name']}: number of its board", "int", lo=1, hi=4, tip="With several boards at once. Each needs the pulses of the laser and of the lines")
              for k, d in enumerate(cfg["detectors"]) if k < len(cfg["lifetime"]["boards"])),
            *(F(("lifetime", "serials", k), f"Board {k + 1}: serial number", tip="Only with several boards") for k in range(len(cfg["lifetime"]["serials"])))]


def _pulses() -> list:
    """Of the imaging laser. For lasers with few pulses, where the mean power does not say how strong each one is."""
    return [F(("imaging_laser", "photons"), "A molecule is excited by", "choice", [(1, "One photon"), (2, "Two photons"), (3, "Three photons")],
              tip="For the Optics page, the size of the focus and the limit below. One photon: with a pinhole, or without one"),
            F(("power", "max_one_photon_mw"), "Highest power at the sample with one photon (mW)", "number",
              tip="Refused above. Far less than with two photons. Needed for one photon and for visible light: without it there is no light"),
            F(("imaging_laser", "pulse_mhz"), "Pulses of light at the sample (MHz)", "number", tip="Behind the pulse picker. 1 MHz is one pulse per µs"),
            F(("power", "max_pulse_nj"), "Highest energy of a pulse at the surface (nJ)", "number", tip="Refused above. mW divided by MHz. Empty: only the limit in mW"),
            F(("power", "max_focus_nj"), "Highest energy of a pulse at the focus (nJ)", "number",
              tip="Refused above. Estimated from the depth of the focus and the length below. Empty: no such limit"),
            F(("imaging_laser", "attenuation_um"), "The light at the focus falls to 1/e every (µm)", "number",
              tip="Effective attenuation length of your tissue at this wavelength. Empty: the energy at the focus is not estimated")]


def _timed(cfg: dict) -> list:
    """A modulator that is switched together with the mirrors, and a second laser. Only for setups made with pyRIS."""
    curves, second = (("sine", "As a squared sine (Pockels cell, AOM)"), ("line", "In proportion")), cfg["second_laser"]["present"]
    return [F(("power", "limit_v"), "Pockels cell or AOM: lowest and highest voltage (V)", "pair", tip="From its data sheet. Nothing outside is ever sent to it"),
            F(("power", "curve"), "Pockels cell or AOM: the light follows the voltage", "choice", curves),
            F(("power", "timed"), "The board switches it together with the mirrors", "bool",
              tip="Dark while the mirrors turn round, stimulation with the imaging beam, two lasers in turn. With two galvos on an output of the board that moves "
                  "them; with a resonant mirror on a second NI board"),
            *([F(("power", "clock_in"), "Line pulse of the scanner on that second board", tip="A terminal, for example /Dev3/PFI0. Over a cable or RTSI")]
              if cfg["scan"]["mirrors"] == RESONANT else []),
            F(("power", "dark_return"), "Dark while nothing is recorded", "bool", tip="The tissue gets less light, with the same images"),
            F(("power", "ahead_s"), "Another power arrives after", "float", lo=0.1, hi=10, decimals=2, suffix=" s",
              tip="The voltages are given to the board so far ahead. Longer is safer on a slow computer"),
            F(("power", "ahead_recording_s"), "The same during a time series", "float", lo=0.1, hi=10, decimals=2, suffix=" s"),
            F(("second_laser", "present"), "A second imaging laser on the same path", "bool",
              tip="With a modulator of its own, on the same board. The two take turns, frame by frame. pyRIS controls only its modulator"),
            *([F(("second_laser", "name"), "Second laser: name"),
               F(("second_laser", "nm"), "Second laser: wavelength (nm)", "number", tip="As it is set at the laser"),
               F(("second_laser", "analog_line"), "Second laser: output for its modulator"),
               F(("second_laser", "zero_v"), "Second laser: volts with the least light", "number"),
               F(("second_laser", "full_v"), "Second laser: volts with the most light", "number"),
               F(("second_laser", "limit_v"), "Second laser: lowest and highest voltage (V)", "pair", tip="Nothing outside is ever sent to its modulator"),
               F(("second_laser", "curve"), "Second laser: the light follows the voltage", "choice", curves),
               F(("second_laser", "mw_at_full"), "Second laser: power at the sample with the most light (mW)", "number", tip="Measured with a power meter"),
               F(("second_laser", "max_power_mw"), "Second laser: highest power at the sample (refused above)", "float", lo=0, hi=1000, suffix=" mW"),
               F(("second_laser", "pulse_mhz"), "Second laser: pulses of light at the sample (MHz)", "number"),
               F(("second_laser", "max_pulse_nj"), "Second laser: highest energy of a pulse at the surface (nJ)", "number", tip="Refused above. Empty: only the limit in mW")]
              if second else [])]


def _gates(cfg: dict) -> list:
    out = []
    for k, d in enumerate(cfg["detectors"]):
        out += [F(("detectors", k, "gate_line"), f"{d['name']}: digital line of its gate", tip="Only for a PMT with a gate. On the board of the scanner"),
                F(("detectors", k, "gate_closed"), f"{d['name']}: the gate is closed when the line is", "choice", (("", "not known"), ("high", "high"), ("low", "low")),
                  tip="From the data sheet of the PMT")]
    return [*out,
            F(("detector", "gate_before_us"), "Gates: closed before the stimulation light", "float", lo=0, hi=10000, suffix=" µs"),
            F(("detector", "gate_after_us"), "Gates: closed after it", "float", lo=0, hi=10000, suffix=" µs", tip="With the time in which the fluorescence is gone and the PMT is itself again"),
            F(("detector", "gate_longest_ms"), "Gates: closed at most (longer is refused, ms)", "number", tip="From the data sheet of the PMT. Empty: no limit")]


def _slm(cfg: dict) -> list:
    unit = devices("slm").get(cfg["hardware"]["slm"])
    known = unit.settings.get("slm", {}) if unit is not None else {}  # what the file of the unit says cannot be another way
    return [F(("slm", "library_folder"), "Folder of its maker's library", tip="Meadowlark on a PCIe card: with Blink_C_wrapper.dll and .h. Hamamatsu on USB: with hpkSLMdaLV.dll"),
            F(("slm", "lut_file"), "Meadowlark: LUT file", tip="For this unit and the wavelength of the laser"),
            F(("slm", "monitor"), "Connected as a screen: its number", "number", tip="1 is the main screen of the PC, which it must not be"),
            *([] if "pixels" in known else [F(("slm", "pixels"), "Pixels: width, height", "pair")]),
            *([] if "pitch_um" in known else [F(("slm", "pitch_um"), "Size of a pixel (µm)", "number")]),
            F(("slm", "two_pi_level"), "Grey value for 2π", "float", lo=1, hi=256, decimals=0, tip="At the wavelength of the laser, from the papers of the unit. 256: 0 to 255 are 0 to 2π"),
            F(("slm", "correction_file"), "Picture that makes it flat (.bmp)", tip="Comes with most units, for one wavelength. Empty: none"),
            F(("slm", "focal_mm"), "Focal length of the objective / magnification (mm)", "number",
              tip="The magnification with which the modulator is imaged onto the back aperture of the objective: 2 if the image there is twice as large"),
            F(("slm", "beam_mm"), "Diameter of the beam on it (1/e², mm)", "number", tip="Empty: lit evenly"),
            F(("slm", "index"), "Refractive index under the objective", "float", lo=1, hi=2, decimals=3),
            F(("slm", "max_mw_per_target"), "Highest power at one target (refused above)", "float", lo=0, hi=1000, suffix=" mW",
              tip="At the sample. The maximum power of the laser (Laser) is the limit of all targets together"),
            F(("slm", "zero_order_um"), "No target nearer to the middle than", "float", lo=0, hi=1000, suffix=" µm",
              tip="There goes the light that is not bent. It has to be blocked in the light path"),
            F(("slm", "field_um"), "No target farther from the middle than (µm)", "number", tip="Empty: as far as the pixels allow"),
            F(("slm", "max_z_um"), "No target farther from the imaging plane than", "float", lo=0, hi=2000, suffix=" µm"),
            F(("slm", "z_scale"), "Real depth / calculated depth", "number", tip="Measured with a thin fluorescent layer. Negative if they go in opposite directions. Empty: only targets "
              "in the imaging plane"),
            F(("slm", "write_ms"), "A pattern is written within", "float", lo=0, hi=10000, suffix=" ms", tip="pyRIS says after a run if it took longer"),
            F(("slm", "settle_ms"), "The liquid crystal follows within", "float", lo=0, hi=10000, suffix=" ms", tip="From its data sheet, at the wavelength of the laser. As a screen: with "
              "what its electronics need"),
            F(("slm", "ahead_s"), "Pulses are given to the board ahead by", "float", lo=0.1, hi=10, decimals=2, suffix=" s",
              tip="Shorter: faster from one group of targets to the next. Longer is safer on a slow computer"),
            *([F(("slm", "spiral_v"), "Scan head: radius of a spiral of all spots (V)", "float", lo=0, hi=10, decimals=3, suffix=" V", tip="0: the spots stand still"),
               F(("slm", "spiral_turns"), "Scan head: turns of the spiral in a pulse", "float", lo=0.5, hi=1000)] if cfg["hardware"]["opto_scan_head"] else [])]


def sections(cfg: dict) -> list[tuple]:
    chosen, detectors = devices("detector").get(cfg["hardware"]["detector"]), []
    silicon, by_hand = chosen is not None and chosen.driver == "hamamatsu_c11204", named(cfg, "detector").by_hand
    for k, d in enumerate(cfg["detectors"]):
        detectors += [F(("detectors", k, "name"), f"Detector {k + 1}: name", tip="Shown with the channel in brackets"),
                      F(("channels", k, "suffix"), f"Detector {k + 1}: channel",
                        tip="Shown in brackets, and the end of the file names (S1-T350000_ch525.bin): letters, digits and -. "
                            "The colour follows the number until you choose one."),
                      *([F(("detectors", k, "com_port"), f"{d['name']}: serial port of its supply"),
                         F(("detectors", k, "lowest_v"), f"{d['name']}: voltage at a gain of 0 %", "number", tip="At 25 °C: the breakdown voltage on its sheet"),
                         F(("detectors", k, "highest_v"), f"{d['name']}: voltage at a gain of 100 % (refused above)", "number", tip="At 25 °C")]
                        if silicon else
                        [F(("detectors", k, "by_hand"), f"{d['name']}: set by hand at its supply", tip="For example 7 kV, 300 V. Written into the files")] if by_hand else
                        [F(("detectors", k, "gain_line"), f"{d['name']}: gain output"), F(("detectors", k, "on_line"), f"{d['name']}: on/off line")])]
    detectors += [] if by_hand else [
                  *(F(("detectors", k, "default_percent"), f"{d['name']}: gain at the start", "float", lo=0, hi=100, suffix=" %")
                    for k, d in enumerate(cfg["detectors"])),
                  F(("detector", "max_percent"), "Highest gain (refused above)", "float", lo=0, hi=100, suffix=" %"),
                  *([] if silicon else [F(("detector", "volts_at_100"), "Control voltage at 100 %", "float", lo=0, hi=10, suffix=" V")])]
    # for setups made with pyRIS, and wherever one is entered. Others keep the settings that they had; the tick box of the scan head brings these
    made = (cfg.get("rig") or {}).get("made_in_pyris")
    if made and not silicon:
        detectors += _gates(cfg)
    aims = made or cfg["hardware"]["opto_scan_head"] or cfg["laser"]["power_control"] != "usb"
    stage = [F(("stage", "shared_line"), "Move the stage with pyRIS", "not",
               tip="Arrows, Go to, Move there, Calibrate, z series and recordings at several locations. Without the tick only the physical controller "
                   "moves the stage.",
               warning="The physical controller can move the stage too. What the stage does if both send at once is not known, and a wrong move can drive "
                       "the objective into the animal. Tick this only if just one of them can send, for example because the other one is unplugged."),
             *_position_while_locked(cfg),
             F(("stage", "com_port"), "Serial port"), F(("stage", "baud"), "Baud rate", "int"),
             *_z_controller(cfg),
             F(("stage", "tolerance"), "Has arrived within", "float", lo=0.01, hi=100, suffix=" µm"),
             F(("stage", "plane_um"), "Counts as the present plane within", "float", lo=0, hi=1000, suffix=" µm"),
             F(("stage", "max_goto_um"), "Go-to with fine z, at most", "float", lo=0, hi=100000, suffix=" µm",
               tip="A go-to never moves coarse z. A depth farther away than this is refused: bring coarse z nearer at the microscope."),
             F(("stage", "max_goto_xy_um"), "Go-to in x and y, at most", "float", lo=0, hi=100000, suffix=" µm",
               tip="A saved place farther away than this is refused: perhaps the controller counts from another zero since it was off"),
             F(("stage", "unexpected_um"), "Stop if it moves without an order by", "float", lo=1, hi=1000, suffix=" µm",
               tip="Moved by the control box, or by a fault. More than its readings vary and than it overshoots"),
             F(("stage", "unmoved_s"), "Stop if its position does not change for", "float", lo=0.5, hi=10, suffix=" s",
               tip="Although it was sent somewhere: then it is blocked, or its position is not read. Longer only for a stage that starts slowly"),
             F(("stage", "unmoved_um"), "and it was sent farther than", "float", lo=1, hi=50, suffix=" µm",
               tip="More than the play of the stage when it turns back"),
             F(("stage", "backlash_um"), "Last part of a go-to, always from above", "float", lo=0, hi=1000, suffix=" µm",
               tip="More than the play of the stage, so that the same z is the same place again"),
             F(("stage", "calibration_um"), "Calibrate: move by", "float", lo=1, hi=1000, suffix=" µm")]
    room = {k: F(("stage", k), f"Room to move: {words}", "float", lo=0, hi=limit, suffix=unit,
                 tip="How far pyRIS may go from where Take control was pressed, whatever the controller counts. For more: Leave to box, then Take "
                     "control. The allowed travel holds as well")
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
              tip="Only for save folders of other programs (ephys, auxiliary recorder, behaviour camera ...) that are not found by themselves, "
                  "with ; between them. The data viewer shows them with the images"),
            F(("min_free_disk_gb",), "Keep free on disk", "float", lo=0, hi=100000, decimals=0, suffix=" GB"),
            *(F(("hardware", k), NAMES[k], "choice", choices(k), off=_other_heads(cfg, k)) for k in kinds(cfg)),
            F(("hardware", "opto"), "An optogenetic laser is on this setup", "bool"),
            F(("hardware", "opto_from"), "The opto stimulation line is on", "choice",
              [("imaging", "Main: the board of the imaging"), ("aux", "Aux: the board of the auxiliary recorder")],
              tip="On the Aux computer: pyRIS leaves the laser alone here, and only the Stimulation page says so."),
            F(("hardware", "opto_scan_head"), "The optogenetic laser has a scan head of its own", "bool",
              tip="Then the Opto stimulation page has targets. Without one the laser lights the whole field.")]),
        ("Subject folder", ("mouse_folder", "mouse_folder_local", "mouse_folder_keep_days", "iris"), RESTART, [
            F(("mouse_folder",), "Folder of the subjects on the server",
              tip="With a folder for each user and subject, the same for all setups. Empty: places, ROIs and reference images stay on this computer, "
                  "as with a path without drive or server"),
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
        ("Imaging laser", ("imaging_laser", "power", "second_laser") if made else ("imaging_laser", "power"), RESTART, [
            F(("imaging_laser", "name"), "Name"),
            *([*where_the_laser_is(cfg),
               F(("imaging_laser", "dispersion"), "Set its dispersion compensation in pyRIS", "bool", tip="For a DeepSee, a Chameleon Vision, a Discovery or a CRONUS-3P. "
                 "Without the tick it stays as set in the maker's program")] if named(cfg, "imaging_laser").talks else
              [F(("imaging_laser", "fixed_nm"), "Wavelength at the start (nm)" if named(cfg, "imaging_laser").typed else "Wavelength (nm)", "number",
                 tip="As the laser has it: pyRIS does not ask it. The laser power at the sample and the PSF are kept for each wavelength"
                     + (". Empty: it is typed on the Imaging page" if named(cfg, "imaging_laser").typed else "")),
               F(("imaging_laser", "shutter_line"), "Shutter in its beam: line", tip="High = open. Empty: pyRIS moves no shutter of this laser")]),
            F(("power", "max_percent"), "Highest power (refused above)", "float", lo=0, hi=100, suffix=" %"),
            F(("power", "max_power_mw"), "Highest power at the sample (refused above)", "float", lo=0, hi=1000, suffix=" mW"),
            *(_pulses() if made else []),
            F(("power", "com_port"), "Rotation stage: serial port"),
            F(("power", "zero_deg"), "Rotation stage: angle with the least light (°)", "number"),
            F(("power", "counts_per_deg"), "Rotation stage: counts per degree", "number"),
            F(("power", "analog_line"), "Pockels cell: output"),
            F(("power", "zero_v"), "Pockels cell: volts with the least light", "number"),
            F(("power", "full_v"), "Pockels cell: volts with the most light", "number"),
            *(_timed(cfg) if made else [])]),
        *([("Pinhole", ("pinhole",), RESTART, [
            F(("pinhole", "sizes_um"), "Sizes (µm), in the order of the positions. 0: none there", "list"),
            F(("pinhole", "library_folder"), "Folder of the Thorlabs library"),
            F(("pinhole", "emission_nm"), "Emission wavelength (nm)", "number", tip="For the size in Airy units, with the two below"),
            F(("pinhole", "magnification"), "Magnification between sample and pinhole", "number"),
            F(("pinhole", "na"), "NA of the objective", "number")])] if cfg["hardware"].get("pinhole", "none") != "none" else []),
        ("Stage", ("stage",), RESTART, stage),
        *((words, ("stage",), RESTART, [*(room[k] for k in rooms), *(f for a in some if a in axes for f in axes[a])])
          for words, rooms, some in (("Stage x, y, rotation", ("room_xy_um", "room_deg"), ("x", "y", "rotation")),
                                     ("Stage z", ("room_up_um", "room_down_um"), ("z_fine", "z_coarse")))),
        ("Laser", ("laser",), RESTART, [
            F(("laser", "name"), "Name"), F(("laser", "com_port"), "Serial port"),
            *([F(("laser", "beam"), "The light comes from", "choice", (("own", "A laser of its own"), ("imaging", "The imaging laser: its beam goes to the targets")),
                 tip="The imaging laser: with two galvos only, and with a Pockels cell or AOM that is switched together with the mirrors (Imaging laser). "
                     "Choose Imaging laser itself for the optogenetic laser under General too")]
              if made and cfg["scan"]["mirrors"] == GALVOS else []),
            F(("laser", "wavelength_nm"), "Wavelength", "float", lo=0, hi=2000, decimals=0, suffix=" nm"),
            *([F(("laser", "input"), "Light follows", "choice", inputs, tip="The input of the laser at which the TTL line is plugged in")] if inputs else []),
            F(("laser", "shutter_open_ms"), "Shutter: opening time", "float", lo=0, hi=1000, suffix=" ms",
              tip="Only for a laser whose TTL line moves a shutter: from the edge of the TTL until the light is full"),
            F(("laser", "shutter_close_ms"), "Shutter: closing time", "float", lo=0, hi=1000, suffix=" ms",
              tip="From the edge of the TTL until the light is gone"),
            F(("laser", "max_power_mw"), "Maximum power (refused above)", "float", lo=0, hi=10000, suffix=" mW"),
            *([F(("laser", "power_control"), "Its power is set", "choice", (("usb", "At the laser, once for a recording"), ("analog", "By a Pockels cell or AOM, for each event"))),
            F(("laser", "analog_line"), "Modulator: analog output", tip="On the board of the scan head, for example ao2"),
            F(("laser", "zero_v"), "Modulator: voltage with the least light (V)", "number"),
            F(("laser", "full_v"), "Modulator: voltage with the most light (V)", "number"),
            F(("laser", "limit_v"), "Modulator: lowest and highest voltage (V)", "pair", tip="Nothing outside is ever sent to it"),
            F(("laser", "mw_at_full"), "Modulator: power at the sample with the most light (mW)", "number", tip="Measured with a power meter at the wavelength that is used"),
            F(("laser", "curve"), "Modulator: the light follows the voltage", "choice", (("sine", "As a squared sine (Pockels cell, AOM)"), ("line", "In proportion"))),
            F(("laser", "gate"), "The pulses come from", "choice", (("ttl", "The digital line of the pulses"), ("modulator", "The modulator alone, in whole lines")))] if aims else [])]),
        *([("Opto scan head", ("galvo",), RESTART, [
            F(("galvo", "device"), "NI board of its galvos and of the modulator", tip="Not the board of the imaging scanner, whose outputs already have a clock"),
            F(("galvo", "galvo_x"), "X galvo output"), F(("galvo", "galvo_y"), "Y galvo output"),
            F(("galvo", "clock_in"), "Clock of the imaging scanner on that board", tip="A terminal, for example /Dev3/PFI0, that gets its line pulse; with two "
              "imaging galvos the pulse for each pixel. Over a cable or RTSI"),
            F(("galvo", "limit_v"), "Limit (±)", "float", lo=0, hi=10, suffix=" V"),
            F(("galvo", "park_v"), "Park position x, y (V), outside the field", "pair"),
            F(("galvo", "settle_us"), "Settle time", "float", lo=0, hi=100000, decimals=0, suffix=" µs", tip="Dark while the galvos move")])] if aims else []),
        *([("Light modulator", ("slm",), RESTART, _slm(cfg))] if cfg["hardware"].get("slm", "none") != "none" else []),
        *([("Photon timing unit", ("lifetime",), RESTART, _lifetime(cfg))] if cfg["hardware"]["lifetime"] != "none" else []),
        *([("FRET", ("fret",), RESTART, [
            F(("fret", "offered"), "FRET as the ratio of two channels", "bool", tip="Shows the button FRET above the images. Donor and acceptor are chosen in its window")])]
          if len(cfg["channels"]) > 1 and (made or cfg["fret"]["offered"]) else []),
        *([("FRAP", ("frap",), RESTART, [
            F(("frap", "offered"), "FRAP with the optogenetic laser", "bool", tip="Shows the button FRAP on the Opto stimulation page. It needs a scan head for this laser")])]
          if made or cfg["frap"]["offered"] else []),
        *([("Find focus (experimental)", ("focus_finder",), RESTART, [
            F(("focus_finder", "offered"), "Find focus on the Imaging page", "bool", tip="Shows the panel that looks for the best depth around the present one"),
            F(("focus_finder", "most_um"), "Farthest from the present depth, up and down", "float", lo=1, hi=50, suffix=" µm", tip="A larger range is refused. The objective comes nearer to the sample by as much"),
            F(("focus_finder", "step_um"), "Distance of the depths in the first look", "float", lo=0.5, hi=20, suffix=" µm", tip="Not more than the thickness of an optical section"),
            F(("focus_finder", "frames"), "Images at each depth", "int", lo=4, hi=200, tip="More of them find a dim depth more surely and take longer")])]
          if made or cfg["focus_finder"]["offered"] else []),
        ("Averaging", ("averaging",), LIVE, [
            *([F(("averaging", "lines"), "Line averaging", "bool",
                 tip="Shows a field on the Imaging page: how many times each line is scanned, for the mean of them, in live view and recordings")]
              if cfg["scan"]["mirrors"] == RESONANT else []),  # these have the dwell time of a pixel
            F(("averaging", "frames"), "Frame averaging", "bool",
              tip="Shows a field on the Imaging page: how many frames become one, their mean, in live view and recordings")]),
        ("Z series", ("zseries",), LIVE, [
            F(("zseries", "settle_frames"), "Frames left out after each move", "int", lo=1, hi=1000,
              tip="As the scanner makes them, before frames are averaged")]),
        *([("Drift correction", ("drift",), LIVE, [
            F(("drift", "frames"), "Images compared at each location", "int", lo=4, hi=1000, tip="Of the live view, before each recording at several locations"),
            F(("drift", "range_um"), "Depths looked at in the first round, up to ±", "float", lo=1, hi=50, suffix=" µm"),
            F(("drift", "step_um"), "Distance between them", "float", lo=0.5, hi=10, suffix=" µm"),
            F(("drift", "most_um"), "Farthest that the stage follows", "float", lo=1, hi=100, suffix=" µm",
              tip="Counted from the position in the first round. If the tissue has moved farther, the series stops")])] if cfg["drift"]["offered"] else []),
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
            *(file_limit(longer="A longer recording goes on in a new file with its own stack ID. Between two files of a time series the scan stops: about 2 s without images.")
              if cfg["scanner"]["restart_for_each_file"] else file_limit()), *record_nwb(cfg, ".bin and .ini"),
            F(("storage", "max_lost_percent"), "Stop at the next file if more frames than this were lost", "float", lo=0,
              hi=100, suffix=" %"),
            F(("storage", "save_details"), "Save all details of each recording in a file beside the movies (_acq.json)", "bool",
              tip="A text file with everything pyRIS knows about a recording, such as notes, devices, changes and the frame check. Off: only the "
                  "movies and their .ini files are saved"),
            F(("storage", "frame_details"), "Save the details of each frame in a table (_framelog.csv)", "bool",
              tip="One row for each frame: stage, laser power, PMTs, lost scans, saturated pixels, opto light, and the age of each reading. The "
                  "NWB file has the same table, and the .ini file more fields")]),
        ("Display", ("display",), LIVE, [
            F(("display", "session_details"), "Session details and notes", "bool",
              tip="Shows fields for experimenter, project, experiment, state and notes. Off: the user profile is the experimenter. They are saved "
                  "only in the _acq.json (Storage)"),
            F(("display", "playback_after_recording"), "Open the data viewer when a recording has ended", "bool"),
            F(("display", "live_during_recording"), "Update the images while recording (display copies only)", "bool"),
            F(("display", "live_rate_hz"), "Live images while recording, at most", "int", lo=1, hi=30, suffix=" per second")]),
    ]
