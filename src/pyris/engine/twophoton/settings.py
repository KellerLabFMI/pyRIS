"""Defaults of a two-photon setup. A rig file with `engine: twophoton` is merged over these.

None and empty texts stand for what is not known: a driver refuses to start without them, it never guesses.
"""

import re

from ..confocal.settings import PINHOLE
from ..stim.settings import stim_defaults
from ..triggers.share import SHARE

TWOPHOTON: dict = {
    "traces": dict(SHARE),  # what other computers may take for triggers: engine/triggers/share.py
    **stim_defaults(),  # stim_lines, stim: the modules of the Stim page
    "save_folder": "data",
    "stack_id_folder": "",
    "test_stack_id_folder": "data/stackid_test",
    "stack_id_first": 350000,
    "current_stack_id_file": "data/current_stackid.json",
    # Everything about a recording that is not the movie or its .wii / .ini: frame lists, stimulation, ROIs, snapshots (files.py).
    "records_folder": "data/records",
    # Setups for electrophysiology that belong to this one, and whose computer has their board, imaging or aux: {rig4-ephys: aux}. See ephys/host.py
    "ephys": {},
    "auxrec": {},  # the same for the setup of the auxiliary recorder: {rig4-2p-aux: aux}. See streams.py
    "vr": {},  # and for the virtual reality and the VR controller: {rig4-2p-aux: aux}
    "behaviour": {},  # and for the behaviour camera: {behaviour-camera: aux}
    "started_by": "",  # who starts a recording: empty the imaging, or the name of one of these setups. See gui/ephys/starter.py
    "follows": {},  # setup of a page: which imaging it records along with, if there are several kinds: either, or the name of one. See gui/mixed_window.py
    "ephys_folders": "",  # for the data viewer: where ephys, auxiliary recorder, photometry and behaviour camera of other computers save, with ; in between
    "lost_frames_folder": "data/lost_frames",  # while a recording runs: which frames were lost. Deleted at its end if none were
    # Origin, places, ROIs and reference images of every mouse: see mouse.py. A folder with one folder per user, and in it one per
    # mouse; the same for all setups. Empty: they stay on this computer. A relative path, below the folder of pyRIS: a dummy
    # until the folder on the server is known; the window warns of it. Simulated devices always use the test folder.
    "mouse_folder": "",
    "mouse_folder_local": "data/mice",  # written first, then copied to mouse_folder
    "mouse_folder_keep_days": 30,  # what was not used for so long is deleted here, if it is in mouse_folder
    "test_mouse_folder": "data/mice_test",
    "iris": {"x": "", "y": "", "z": ""},  # does the axis count like that of the program Iris? same | opposite; empty: not known
    "file_prefix": "S1-T",
    "raw_ending": "",  # of the names of the raw files, for example raw. Empty: the usual one, .bin. See engine/endings.py
    "nwb": False,  # after each recording all its files in one .nwb file too, see engine/nwb.py. Setups made in the start window have it
    "min_free_disk_gb": 20,
    "rig": {},
    "hardware": {
        "scanner": "simulated",
        "digitizer": "simulated",
        "detector": "simulated",
        "imaging_laser": "simulated",
        "power": "simulated",
        "stage": "simulated",
        "power_meter": "simulated",  # for the power at the sample; connected only when it is used
        "laser": "simulated",  # the optogenetic laser
        "lifetime": "none",  # a photon timing unit for fluorescence lifetimes (flim/). Only setups that name one have anything of it
        "opto": True,
        "opto_from": "imaging",  # board with the line of its pulses. aux: that of the auxiliary computer, which then controls the laser
        "piezo": "none",  # for the focus, a module of setups made with New setup. Those of the lab have scanner.piezo alone (with_piezo)
        "pinhole": "none",  # for confocal imaging with one photon (engine/confocal/pinhole.py)
        "slm": "none",  # a light modulator that splits the beam of the opto laser into one spot for each target (slm.py)
        "opto_scan_head": False,  # True: the opto laser has galvos of its own and is aimed at targets. Else it lights the whole field
    },
    "channels": [{"suffix": "ch525"}, {"suffix": "ch610"}],  # one per detector; the suffix ends the file name
    "scan": {
        "mirrors": "resonant_galvo",  # resonant_galvo | galvo_galvo | mems: see scan.py. The scanner in devices/ says it
        "mirror_types": ["resonant_galvo", "galvo_galvo", "mems"],  # what the scan head of this setup can be; others are refused
        "pixel_us": 2.0,  # two galvos: time for a pixel, until acquisition.pixel_us is chosen
        "turn_us": 200.0,  # two galvos: to turn round at the end of each line, where nothing is recorded
        "turn_recorded_percent": 0,  # but for this share of it, at most 80: a line is shorter then, and its outer pixels get more light than those in the middle
        "mirror_lag_us": 100.0,  # two galvos: by so much they follow their voltage late; brings the two directions in line
        "resonance_hz": 12000,  # 12000 or 8000: lines are recorded in both directions, so twice as many per second
        "pixels": 750,  # of the full field
        "lines": 400,  # of the full field, with the flyback of the y galvo
        "flyback_lines": 14,  # first lines of every frame, in which the y galvo returns
        "regions": True,  # may a part of the field be imaged? False: always the full field, and no controls for it
        "min_lines": 64,  # smallest imaging region
        "min_pixels": 64,
        "roi_step": 2,
        "um_per_px": [0.5, 0.75],  # x, y; for distances on the map of the stage only
    },
    "scanner": {  # NI board of the scanner
        "device": "Dev2",
        "galvo_x": "",  # with two galvos; the fast axis of a MEMS mirror
        "galvo_y": "ao0",
        "resonant_amplitude": "ao2",
        "piezo": "ao3",
        "shutter_line": "",
        "line_clock_in": "",  # terminal on which the FPGA gives one pulse per line; clocks galvo and piezo
        "resonant_amplitude_v": 4.5,
        "resonant_limit_v": 5.0,
        "galvo_v": [-1.75, 1.75],  # at the first and the last line of the full field
        "galvo_x_v": [-1.75, 1.75],  # two galvos: at the first and the last pixel of the full field
        "galvo_delay_lines": 0,  # by so many lines the y galvo follows its voltage late; the voltage is given that much earlier
        "galvo_park_v": 0.0,
        "galvo_limit_v": 5.0,
        "shutter_open_ms": 20,  # waited after opening it, and after closing it before the beam stops moving
        "resonant_start_ms": 500,  # until the resonant scanner swings fully, when it is turned on; it then stays on until the program closes
        # A time series in several files: the scan stops after each file and starts again, so there are no images for about 2 s, and the auxiliary recorder,
        # which starts with the shutter, makes a file for each. false: no gap, and one auxiliary file for all of them
        "restart_for_each_file": False,
        # With restart_for_each_file. 0: as said there. More: the scan does not stop. Instead the shutter line is low for so many ms once a file has changed, which
        # is the signal for the auxiliary recorder, so a few images of the next file are dark. Only for an auxiliary recorder of pyRIS that records the frame
        # galvo: it counts the images. A shutter that must not blink so briefly: 0. For example 10; at least 3 samples of the recorder, less than 1 s
        "file_gap_ms": 0,
        "no_frames_s": 3.0,  # without a frame for so long the scan is ended and the shutter closed
        "pixel_clock_out": "",  # two galvos: terminal that gives a pulse for each pixel to the board of the opto laser's scan head
        "opto_line": "",  # digital line to the TTL input of the opto laser; hardware timed, for example port0/line1
        "opto_counters": ["", ""],  # two free counters of the board: they place the light in the turn-round of every line
        "turn_margin_us": 1.0,  # dark between the last pixel and the light, and between the light and the next pixel
    },
    "mems": {  # MEMS mirror in the head of a miniscope, both axes on scanner.galvo_x and galvo_y (mems.py)
        "frequency_hz": None,  # of the fast axis; the board plays the next one that its clock can do
        "min_hz": None, "max_hz": None,  # the range in which this mirror may be driven; refused outside, because it can break near its resonance
        "fast_v": None,  # amplitude of the sine of the fast axis for the full field, at the input of the mirror's amplifier
        "slow_first_v": None, "slow_last_v": None,  # of the slow axis at the first and the last line of the full field
        "enabled_by_lens": False,  # True: the driver of the lens switches the amplifier on (UCLA 2P Miniscope), and the scan ends if it is off
        "fast_limit_v": None, "slow_limit_v": None,  # + and -: what the data sheet of this mirror allows, at the input of its amplifier; refused above
        "phase_us": 0.0,  # by so much the fast axis follows its voltage late; then Phase offset (Line) in the window
        "fill": 0.9,  # used share of the way of the fast axis; at its ends the mirror turns
        "grid_um": 50.0,  # between two lines of the slide with which the distortion is measured
        "grid_average": 30, "grid_channel": 0,  # frames, and the channel in which it is seen
        "ramp_ms": 500.0,  # until the mirror swings fully, and until it stands again; the shutter is closed meanwhile
        "ahead_s": 0.4,  # so far ahead the voltages are given to the board: also the delay after which the focus lens moves
        "ahead_recording_s": 1.0,  # the same during a time series
        "enable_line": "",  # digital line that switches the amplifier of the mirror on
        "fast_filter": "", "slow_filter": "",  # counters that clock the low pass filters of the amplifier; empty: none needed
        "fast_filter_hz": None, "slow_filter_hz": None,  # frequency of these clocks: 60 times the wanted limit of the filter (Mirrorcle PicoAmp)
    },
    "lens": {  # electrically tunable focus lens in the head, in place of a fine z axis (lens.py), on scanner.piezo
        "present": False,  # the stage device in devices/ says it
        "played": True,  # the board of the scanner plays its voltage. False: set by its own driver, without planes in turn
        "resource": "",  # of a Varioptic lens: name of the NI USB-845x in NI MAX
        "curve": [],  # [[V, µm], ...] measured: which voltage gives which depth, larger is deeper
        "lowest_v": 0.0, "highest_v": 10.0,  # at the input of its driver; refused outside
        "settle_ms": 0.5,  # until it stands at the next plane
        "slow_ms": 100.0,  # until one that is not played has arrived
    },
    "flicker": {  # of the monitor in front of the animal: dark while pixels are recorded (flicker.py). Lines of scanner.device
        "line": "",  # hardware timed digital line, high = lit
        "inverted_line": "",  # the opposite of it, for a projector; may stay empty
        "second_line": "",  # flickers with the monitor, and goes on when the monitor is dark: for a gate of the opto laser; may stay empty
        "clock_in": "",  # terminal with one pulse per period of the resonant scanner, also between scans
        "counter": "",  # a free counter of the board: starts the times anew with every pulse
        "timing_us": None,  # lit, dark, lit, dark after the pulse, then lit until the next one; None: calculated from the start delay
        "margin_us": 1.0,  # of the calculated times: dark before the first and after the last pixel of a line
    },
    "piezo": {
        "max_layers": 4,
        "um_per_v": None,  # measured at the sample: shows the distance of the layers in µm, and counts against the travel of fine z (piezo.py)
        "um_per_v_estimate": None,  # nobody has measured it: shown in the Piezo panel as an estimate until um_per_v is entered. Never counted, never written into a recording
        "more_volts": None,  # deeper | higher: where the objective goes with more volts. None: nobody has looked. Then nothing is counted, and the focus finder does not move
        "limit_v": [0.0, 10.0],  # refused outside
        "retrace_lines": 150,  # steady: it goes back within this many lines, the last of a round; steps: it reaches each layer within so many
        "settle_ms": 50,  # before the scan starts, after the piezo was somewhere else
    },
    "digitizer": {
        "resource": "RIO0",
        "bitfile": "",  # path of the FPGA bitfile on this computer; it is not part of this repository
        "signature": "",
        # "samples" are counted as the FPGA program does: one per cycle of its 200 MHz clock, in which 4 values of the 800 MS/s arrive
        "start_delay": 2512,  # samples from the line trigger to the first pixel; brings the two directions in line
        "samples_per_pixel": 4,
        "sample_rate_mhz": 200.0,
        # The shutter opens when the first frame has come, because without line pulses the y galvo stands still. A live view leaves out the
        # frames of so many ms from the start of the first one; a recording keeps them, dark as they are. 0: the shutter opens before the card starts
        "dark_ms": 0,
        "startup_delay": None,  # register StartupDelay; None: left as the bitfile has it
        "data_scaling": None,  # the numbers of the FIFO are divided by this before they become 16 bit pixels
        "packing": "",  # interleaved | two_int16: how the FPGA puts its two channels into its 32 bit FIFO
        "cosine": [],  # coefficients of the 80 MHz filter
        "sine": [],
        # Detectors on analog inputs of the scanner's board, for two galvos or a MEMS mirror. samples_per_pixel, sample_rate_mhz and start_delay follow from
        # the time for a pixel, input_rate_mhz and scan.mirror_lag_us, or from mems.frequency_hz and phase_us (scan.set_timing)
        "inputs": ["", ""],  # one per detector, for example ai0
        "input_range_v": 10.0,  # + and -
        "input_rate_mhz": 1.0,  # samples of each input; those of a pixel are averaged
        # Lasers with few pulses, as for three photons: one sample for each pulse, and the mirrors on the same clock (drivers/ni_laser_clock.py)
        "clock": "board",  # board: the inputs run at input_rate_mhz | laser: at imaging_laser.pulse_mhz, given by the laser itself. Two galvos only
        "clock_in": "",  # terminal with one TTL pulse for each pulse of light, for example /Dev1/PFI0
        "clock_counters": ["", ""],  # two free counters of the board: the first one delays the pulses, the second one counts them
        "clock_delay_us": 0.1,  # from the edge of that TTL pulse to the sample: where the signal of the detector is highest
        "polarity": None,  # 1: more light gives a higher voltage. -1: a lower one
        "buffer_s": 2.0,
    },
    # An AlazarTech digitizer (docs/other-boards.md). Its inputs (letters), range, rate, samples of a pixel, start delay and polarity are in "digitizer"
    "alazar": {
        "system": 1, "board": 1,  # as AlazarDSO counts them
        "clock": "internal",  # internal | external | external slow (TTL): for example the pulses of the laser. digitizer.sample_rate_mhz is then its frequency
        "coupling": "DC",  # DC | AC
        "impedance_ohm": 50,  # 50 | 1000000
        "bandwidth_limit": False,
        "trigger_range": "5 V",  # 5 V | 2.5 V | 1 V | TTL: what the trigger input of this card has
        "trigger_level_v": 1.5,
        "rearm_samples": None,  # after a record, until the card takes the next trigger: in its data sheet
        "sync_in": "",  # terminal of the scanner's board with one pulse per period of the resonant scanner
        "counter": "",  # of the same board: makes the line clock, which also triggers the card
        "delay_us": 0.0,  # from the pulse to the first tick of the line clock; the pulse has to come when the mirror turns round
        "delay_counter": "",  # needed for it
        # Two galvos and a laser with few pulses: a record for each pulse (drivers/digitizer/alazar_pulses.py)
        "card_rate_mhz": None,  # samples of the card. digitizer.sample_rate_mhz is then the rate of the pulses
        "signal_from_ns": 100.0, "signal_ns": 100.0,  # the time with the light, after the trigger
        "background_ns": 50.0,  # the mean of so long before it is taken away. 0: nothing
    },
    "detectors": [  # one per channel
        {"name": "PMT 1", "gain_line": "", "on_line": "", "default_percent": 50.0,
         "by_hand": "",  # of a detector that pyRIS does not set: what somebody has set at its supply, for the files
         "com_port": "", "lowest_v": None, "highest_v": None,  # of silicon detectors: their supply, and its voltages at a gain of 0 and 100 %
         "gate_line": "", "gate_closed": ""},  # of a PMT with a gate (gate.py): digital line, and at which level it sees nothing: high | low
        {"name": "PMT 2", "gain_line": "", "on_line": "", "default_percent": 50.0, "by_hand": "", "com_port": "", "lowest_v": None, "highest_v": None, "gate_line": "", "gate_closed": ""},
    ],
    "detector": {
        "volts_at_100": 1.0,  # as in Iris
        "max_percent": 90.0,  # Hamamatsu H7422: control voltage 0 to 0.9 V
        # PMTs with a gate, closed by the board while the stimulation laser is on (gate.py). From the data sheet of the PMT
        "gate_before_us": 10.0,  # closed so long before the light
        "gate_after_us": 10.0,  # and so long after it
        "gate_longest_ms": None,  # it must not be closed longer than this at a time; None: no limit
    },
    "imaging_laser": {
        "name": "Tuneable laser",
        "com_port": "",
        "baud": 9600,
        "address": "",  # of a laser that is reached over the network: the computer with its maker's program. Empty: this one
        "serial": "",  # and its serial number, which that program shows
        "channel": 1,  # and which of its outputs
        "fixed_nm": None,  # wavelength of a laser that pyRIS does not talk to
        "photons": 2,  # how many of them excite a molecule at a time: 1 (with a pinhole or without) | 2 | 3. For the Optics page, the size of the focus and the limit in mW
        "pulse_mhz": None,  # pulses of light per µs that reach the sample, behind a pulse picker. For the energy of a pulse, and digitizer.clock
        "attenuation_um": None,  # depth over which the light that reaches the focus falls to 1/e, for its energy there. None: not estimated
        "min_nm": 690,
        "max_nm": 1040,
        "shutter_line": "",  # a shutter in the beam of such a laser. Empty: pyRIS can neither move nor see its shutter
        "dispersion": False,  # True: its dispersion compensation is shown and set here. False: the laser is not even asked for it
    },
    "pinhole": PINHOLE,
    "power": {
        "name": "Laser power",
        "com_port": "",
        "max_percent": 100.0,  # of the light that the modulator lets through at most; refused above
        "max_power_mw": 75.0,  # at the sample; refused above, once it was measured (Laser power page) or mw_at_full is entered
        "mw_at_full": {},  # {wavelength in nm: mW at the sample at 100 %}, measured. Not needed with the Laser power page
        "max_one_photon_mw": None,  # at the sample, for light that excites with one photon: far less is needed than with two. Refused above, and no light without it
        "max_pulse_nj": None,  # energy of a pulse at the surface of the sample; refused above. None: only the limit in mW
        "max_focus_nj": None,  # the same at the focus, estimated from its depth; refused above. None: no such limit
        "zero_deg": None,  # rotation stage: angle of the half-wave plate with the least light
        "counts_per_deg": None,
        "motor": 1,
        "analog_line": "",  # Pockels cell: control voltage
        "zero_v": None,
        "full_v": None,
        "limit_v": [0.0, 2.0],  # nothing outside is ever sent to it
        "curve": "sine",  # sine | line: how the light follows the voltage
        "timed": False,  # True: a board switches the modulator together with the mirrors (beam.py). With two galvos the board that moves them, else a second one
        "clock_in": "",  # resonant mirror: terminal of that second board with the line pulse of the scanner
        "dark_return": True,  # timed: no light while the mirrors turn round and nothing is recorded
        "ahead_s": 0.5,  # timed: the voltages are given to the board so far ahead, so another power is there after this time
        "ahead_recording_s": 2.0,  # the same during a time series
        "tolerance_percent": 0.5,
    },
    "second_laser": {  # takes turns with the imaging laser, frame by frame, on the same path: its modulator is on the same board (beam.py)
        "present": False,
        "name": "Second laser",
        "nm": None,  # its wavelength, as set at the laser. pyRIS does not control the laser itself, only its modulator
        "analog_line": "",
        "zero_v": None,
        "full_v": None,
        "limit_v": [0.0, 2.0],
        "curve": "sine",
        "mw_at_full": None,  # at the sample with the most light, measured
        "max_power_mw": 75.0,  # refused above
        "pulse_mhz": None, "max_pulse_nj": None,  # as those of the imaging laser
    },
    "stage": {
        "name": "Stage",
        "com_port": "",
        "baud": 9600,
        # Can something else (the control box) send to the controller too? While this is true, or nobody has said it, pyRIS moves nothing and
        # does not even open a real stage: what a stage does if both send at once is not known. false: only one can ever send. Settings,
        # Stage: "Move the stage with pyRIS". The name is from when box and PC were thought to share one serial line at the MCM5000: they do not
        "shared_line": None,
        # counts of the encoder and steps of the motor per µm (rotation: per degree): the position is read in counts and moves are ordered in steps, which
        # are not alike (Iris: x 2 and 25.6). And the travel that is allowed. z is depth: larger is deeper.
        # Fine z on a controller of its own: that controller (a name in devices/) and its port. Empty: one controller has all axes
        "z_device": "",
        "z_com_port": "",
        "axes": {a: {"motor": None, "counts": None, "steps": None, "invert": False, "min": None, "max": None}
                 for a in ("x", "y", "z_fine", "z_coarse", "rotation")},
        "tolerance": 1.0,  # µm: a go-to has arrived
        "tolerance_deg": 0.1,
        "plane_um": 5.0,  # on the map, a location within this distance is in the present plane
        "timeout_s": 30.0,
        "backlash_um": 10.0,  # play: every go-to ends with a move of this length from above (searching: also in x and y)
        "max_goto_um": 500.0,  # a go-to moves only fine z; a depth farther away is refused: bring coarse z nearer first
        "max_goto_xy_um": 5000.0,  # the same for x and y
        # From where Take control was pressed: so far pyRIS may move it. Counted from there, so a new zero of the controller does not matter
        "room_xy_um": 2500.0,
        "room_up_um": 2000.0,
        "room_down_um": 500.0,
        "room_deg": 10.0,
        "unexpected_um": 10.0,  # farther than this from its place or its way: moved by something else, the stage is stopped
        "unexpected_deg": 0.5,
        # Sent somewhere by more than this, and its position does not change for so long: it is blocked, or its position is not read. The stage is stopped
        "unmoved_um": 3.0,
        "unmoved_deg": 0.3,
        "unmoved_s": 1.5,
        "calibration_um": 30.0,  # moved in x and y to measure how the image moves with the stage
        "steps_um": [1, 5, 10, 50, 100, 500],
        "step_um": 10,  # chosen at the start: of the arrows for x, y and z
        "turn_deg": 0.2,  # of the arrows for the rotation
    },
    "laser": {
        "name": "OBIS",
        "com_port": "",
        "max_power_mw": 50.0,
        "beam": "own",  # own: a laser of its own | imaging: the imaging laser itself, with two galvos (beam.py)
        "power_control": "usb",  # usb: one power for a recording | analog: a Pockels cell or AOM sets that of each event (drivers/ni_aim.py)
        "analog_line": "",  # of the modulator, on the board galvo.device
        "zero_v": None,  # its voltages with the least and the most light
        "full_v": None,
        "limit_v": [0.0, 2.0],  # nothing outside is ever sent to it
        "mw_at_full": None,  # at the sample, measured
        "curve": "sine",  # sine | line: how the light follows the voltage
        "gate": "ttl",  # ttl: the pulses are on scanner.opto_line | modulator: it makes them itself
        "min_pulse_us": 20,
        "switched_by": "modulation",  # what its TTL line does: modulation | shutter (in the beam, see engine/laser.py)
        "input": "digital",  # of the laser, where that line is plugged in: digital | enable, each also with _analog (drivers/serial_laser.py)
        "shutter_open_ms": 0.0,  # from the edge of the TTL until the light is full; 0: not measured
        "shutter_close_ms": 0.0,  # until it is gone
        "wavelength_nm": 0,
    },
    "galvo": {  # scan head of the opto laser, only with hardware.opto_scan_head
        "device": "",  # NI board of its galvos and of the modulator; not the one of the imaging scanner
        "galvo_x": "",
        "galvo_y": "",
        "clock_in": "",  # terminal of that board with the line pulse of the scanner; with two imaging galvos the pulse for each pixel
        "limit_v": 10.0,
        "park_v": [8.0, 8.0],  # outside the field of view
        "settle_us": 300,  # dark while it moves
        "calibration_file": "opto_calibration.yaml",  # beside the rig file: volts <-> pixels of the full two-photon field
        # calibration (head.py): a grid of spots that the opto laser bleaches into a slide
        "center_v": [0.0, 0.0],
        "half_range_v": 1.8,  # from the centre to the outer spots
        "grid": 5,  # spots along each axis
        "mark_ms": 500.0,  # light for each spot
        "mark_power_mw": 20.0,
        "mark_average": 30,  # frames of the images between the spots
        "tolerance_um": 10.0,  # a calibration whose spots fit worse is refused
    },
    "slm": {  # holographic stimulation, only with hardware.slm (slm.py)
        "pixels": None,  # width, height
        "pitch_um": None,  # size of a pixel
        "focal_mm": None,  # of the objective, divided by the magnification with which the SLM is imaged onto its back aperture
        "beam_mm": None,  # diameter (1/e²) of the beam on the SLM; None: lit evenly
        "index": 1.33,  # of what is under the objective
        "two_pi_level": 256,  # grey value for 2π at the wavelength of the laser; 256: 0 to 255 are 0 to 2π
        "correction_file": "",  # .bmp of its maker that makes it flat
        "library_folder": "",
        "lut_file": "",  # Meadowlark
        "monitor": None,  # number of the screen that it is
        "write_ms": 100.0,  # a pattern is on the SLM so long after it was given to it, at most
        "settle_ms": 150.0,  # until the liquid crystal has followed: 2 to 145 ms, by model and wavelength (see its data sheet)
        "ahead_s": 0.5,  # the pulses are given to the board so far ahead, and with them it is decided whether they get light
        "zero_order_um": 15.0,  # no target nearer than this to the middle, where the light goes that is not bent
        "field_um": None,  # farthest from the middle; None: as far as the pixels allow
        "max_z_um": 100.0,  # farthest above and below the imaging plane
        "z_scale": None,  # measured: real depth / calculated depth, negative if they go in opposite directions. None: only targets in the imaging plane
        "max_mw_per_target": 30.0,  # at the sample; refused above. laser.max_power_mw is the limit of all targets together
        "efficiency": [],  # [[µm from the middle, relative power], ...] measured; empty: calculated from the size of the pixels
        "spiral_v": 0.0,  # with a scan head too: all spots together move in a spiral of this radius. 0: they stand still
        "spiral_turns": 5.0,  # in one pulse
        "calibration_file": "hologram_calibration.yaml",  # beside the rig file: µm of the hologram <-> pixels of the full two-photon field
        "half_range_um": 100.0,  # calibration: from the middle to the outer spots
    },
    "acquisition": {
        "type": "time",  # time | z | time_z
        "duration_s": 300.0,
        "roi": None,  # [x0, y0, width, height] in pixels of the full field; ignored without scan.regions
        "layers": 1,  # planes that the piezo visits in turn, frame by frame
        "piezo_movement": "steady",  # steady: at one speed through all layers | steps: it stands still at each layer
        "piezo_amplitude_v": 4.0,  # of the steady movement in one round; the layers are this / layers apart, with steps too
        "piezo_offset_v": 0.0,  # where the movement begins; without layers the piezo stands there
        "plane_um": 20.0,  # focus lens: distance of the planes; the first one is at the focus
        "line_offset": 0,  # samples added to digitizer.start_delay: brings the two scan directions in line
        "average": 4,  # frames averaged for the display
        "pixel_us": None,  # two galvos: dwell time of a pixel; None: scan.pixel_us
        "line_average": 1,  # resonant mirror: each line is scanned so many times, and the mean is shown and saved
        "frame_average": 1,  # each frame that is shown and saved is the mean of so many of its layer
        "lasers": 1,  # 2: imaging laser and second_laser take turns, frame by frame
        "opto_turn_round": True,  # light of the opto laser only while the scanner turns round, where nothing is recorded
    },
    # Which of the two the Acquisition panel offers; off: nothing is averaged, whatever acquisition says (scan.averages)
    "averaging": {"lines": True, "frames": True},
    "zseries": {
        "start_um": None,  # fine + coarse z, as the stage counts them; only fine z moves
        "stop_um": None,
        "step_um": 5.0,
        "frames": 20,  # per depth
        "settle_frames": 3,  # after each move; as they are scanned, before frames are averaged
        "order": "stacks",  # time_z: stacks (whole stacks, repeated) | depths (a time series at each depth)
        "repeats": 5,
        "interval_s": 60.0,  # from the start of one stack to the start of the next; 0: at once
        "depth_duration_s": 60.0,
        "go_back": True,
        "power_on": False,  # compensation with depth
        "power_percent": [10.0, 30.0],  # at start, at stop; exponential in between
        "gain_on": False,
        "gain_percent": [[50.0, 50.0], [60.0, 60.0]],  # at start and at stop, one per detector; linear in between
    },
    "power_meter": {  # laser power at the sample, measured on the days of recordings (powerlog.py)
        "folder": "data/laser_power",  # all measurements and their log
        "library": r"C:\Program Files\IVI Foundation\VISA\Win64\Bin\TLPM_64.dll",  # comes with Thorlabs Optical Power Monitor
        "serial": "",  # of the meter, if several are connected
        "from_percent": 0.0,
        "to_percent": 100.0,
        "step_percent": 5.0,
        "sensor_max_mw": None,  # the most that the sensor takes: the measurement ends before it
        "sensor_nm": None,  # [lowest, highest] wavelength that the sensor measures, for a meter that is not connected and does not tell it
        "settle_s": 2.0,  # after each step; a thermal sensor is slow
        "readings": 10,  # averaged at each step
    },
    "lifetime": {  # fluorescence lifetime imaging, only with hardware.lifetime (flim/)
        "laser_mhz": 80.0,  # pulses of the laser
        "inputs": [1, 2],  # of the unit, for each detector; 0: not connected
        "boards": [1, 1],  # board of each detector, if there are several of the same kind
        "serials": ["", "", "", ""],  # of the boards, only with several
        "line_marker": 1,  # marker input with one pulse for each line
        "frame_marker": 0,  # with one at the start of each frame; 0: none
        "lens_marker": 0,  # with one for each period of a TAG lens, which moves the focus up and down all the time; 0: no such lens
        "lens_planes": 10,  # depths that the images are made for
        "lens_range_um": 50.0,  # the focus goes so far up and down from its middle
        "lens_phase": 0.0,  # part of a period from the pulse of the lens to one end of its travel (Align depths in the window for lifetimes)
        "lens_up": False,  # that end is the upper one
        "marker_edge": "rising",
        "sync_level_mv": None,  # trigger levels: they depend on the detectors and the laser
        "input_level_mv": None,
        "sync_edge": "falling",
        "input_edge": "falling",
        "zero_cross_mv": -10,  # TimeHarp 260 P, boards of Becker & Hickl
        "sync_divider": 0,  # 0: as small as the unit allows for this laser
        "sync_offset_ps": 0,
        "input_offset_ps": 0,
        "serial": "",
        "library": "",
        "shift_us": 0.0,  # the unit gets the line pulse by so much earlier than the digitizer (Align in the window for lifetimes)
        "calibration": [],  # of each detector, {} if it has none: t0_ns, sigma_ns: when the light of a pulse arrives, and its spread. Measured in the window for lifetimes
        "seconds": 5.0,  # the images are made from the photons of this time
        "sine": False,  # places as the mirror moves, instead of the pixels of the .bin files
        "tau_ns": [1.0, 3.5],  # colours of the image
        "least_photons": 20,  # pixels with fewer have no colour
        "smooth": 3,  # lifetime of a pixel from so many pixels in each direction
    },
    "focus_finder": {  # looks for the best depth around the present one (focusfinder.py), experimental
        "offered": False,  # True: its panel is on the Imaging page. Not on the setups that existed before it
        "range_um": 20.0,  # up to so far from the present depth on both sides, as last chosen
        "most_um": 50.0,  # farther is refused; more than 50 is never possible
        "step_um": 3.0,  # between two depths of the first look, about
        "frames": 16,  # at each depth
    },
    "fret": {  # ratio of two channels (fret.py)
        "offered": False,  # True: the button FRET is there. Not on the setups that existed before it
        "donor": 0,  # number of the channel
        "acceptor": 1,
        "zero": None,  # what the PMTs give in the dark, for each channel; with the gains that it holds for
        "leak": None,  # share of the donor's light that is seen in the acceptor channel; with gains and wavelength
        "direct": None,  # with two lasers in turn: light of the acceptor with the imaging laser / with the second one; with the powers of both
        "back": None,  # share of the acceptor's light that is seen in the donor channel
        "colors": [0.0, 2.0],  # ratio at the two ends of the colours
        "smooth": 3,  # ratio of a pixel from so many pixels in each direction
        "least": 100,  # counts of both channels together: pixels with less have no ratio
    },
    "frap": {  # recovery after a bleach by the opto laser with its own scan head (engine/frap.py)
        "offered": False,  # True: the buttons FRAP are there
        "before_s": 5.0,
        "after_s": 60.0,
        "pulse_ms": 100.0,  # over each target
        "passes": 1,  # so often
        "power_mw": 20.0,
    },
    "drift": {  # correction between the rounds at several locations (drift.py)
        "offered": True,  # False: the table of the locations has no tick box for it
        "frames": 30,  # of the live image that are compared
        "range_um": 6.0,  # above and below each location in the first round
        "step_um": 2.0,
        "most_um": 15.0,  # it never follows farther from where the first round was
    },
    "psf": {  # point spread function, measured with fluorescent beads (psf.py)
        "folder": "data/psf",  # all measurements and their log
        "bead_um": None,  # diameter
        "bead_name": "",
        "objective": "",
        "zoom": 8.0,
        "range_um": 10.0,  # above and below the present depth
        "step_um": 0.5,
        "average": 30,  # frames per depth
        "measure_pixels": True,  # first measure the size of a pixel at this zoom, with small moves of the stage
        "channel": 0,
        "middle": 0.5,  # only beads in this middle part of the lines count: near the ends a resonant scanner is slower
    },
    "stack3d": {  # data viewer, z series in 3D (gui/twophoton/stack_window.py, experimental)
        "network": "",  # .onnx file of a network that was trained in DeepD3: tools/deepd3/export_model.py. Empty: the newest of Quests
        "auto": True,  # dendrites and spines are looked for as soon as a z series is shown in 3D, if there is a network
        "network_um": [0.135, 0.135],  # x, y of the pixels that it gets, if its file does not say it; 0: as recorded
        "dendrite": 0.5, "spine_peak": 0.4, "spine_likely": 0.6, "max_spine_um3": 40.0,  # see spines.Settings
        "frames_in_line": True, "depths_in_line": True, "even_shift": True,  # moved onto each other before, by what the check has found (stackcheck.py)
        "um_per_px": [0.0, 0.0],  # x, y as entered last, for files that do not say it (Iris)
        "um_by_zoom": [],  # the same for each zoom of Iris: [volt of the resonant scanner, volt of the y galvo, pixels, lines, µm in x, µm in y] (zlayout.um_for)
        "sharpen": True,  # with the PSF of the recording or of the setup, if one was measured (sharpen.py), else guessed (psf_guess.py)
        "flat": True,  # shown without the background (sideviews.background)
        "around_um": 3.0,  # to each side of the dendrites that are shown alone (dendrite.py)
        "sharp_network": False,  # the network sees the sharpened images: only for one that was trained with such
        "short_z": True,  # drawn without the spread in z of the focus (render.Z_DRAWN)
        "solid": False,  # what was found as solid shapes above a flat grey picture (solid.py), in place of the images in 3D
    },
    "hologram": {  # data viewer, any z series in 3D (gui/twophoton/hologram_window.py)
        "way": "brightest",  # see hologram.WAYS
        "deconvolved": False,  # with the PSF of the setup, if one was measured, else inferred from the images
        "corrected": True,  # movement in x and y is taken out; off: the plain mean of the frames of each depth
        "low": {"brightest": 25, "through": 20, "solid": 40}, "high": 90,  # %, Auto contrast: what is darker is left out, what is brighter has full light
        "own": {},  # contrast that was set by hand: {"channel, way": [Auto contrast, low, high, gamma]}, 0 to 255
        "by_depth": False,  # colours from the top to the bottom of the stack in place of those of the channels
        "short_z": False,  # drawn without the spread in z of the focus (render.Z_DRAWN)
    },
    "cells": {  # data viewer, cells of a time series (gui/twophoton/cells_window.py, experimental)
        "network": "",  # .onnx file of a network of Cellpose: tools/cellpose/export_model.py. Empty: the newest that was trained with the labels
        "auto": False,  # on: as soon as a time series is shown in the data viewer, if there is a network. Off: when somebody asks for them
        "diameter_um": 12.0,  # of a cell
        "diameter_px": 0.0,  # the same for files that do not say the size of a pixel (Iris). 0: as large as most cells are that a first look finds
        "likely": 0.5, "misfit": 0.4, "picture": "", "over_time": True, "found_by": "first",  # see cells.Settings
        "follow": True,  # their traces are read where the animal has moved the cells to in each frame
    },
    "saved_lifetimes": {  # data viewer, files with lifetimes (gui/twophoton/saved_lifetimes_window.py)
        "tau_ns": [1.0, 3.5], "least_photons": 20, "smooth": 3,  # as those of the live images, see lifetime
        "laser_mhz": 80.0,  # for files that do not say how often the laser pulses
        "calibration": [],  # measured with a dye: see flim/saved.keep
    },
    "storage": {
        "record_nwb": False,  # the images go straight into one .nwb file per channel that has its settings in it, instead of .bin and .ini (../nwbmovie.py)
        "limit_file": True,  # off: a recording is one file, however long it is
        "max_file_min": 5.0,
        "disk_mb_per_s": 1000,
        "max_lost_percent": 1.0,
        "save_details": False,  # an _acq.json with all details beside each recording
        "frame_details": False,  # stage, power, PMTs and so on for each frame: engine/framelog.py. New setups have it on (newrig.py)
    },
    "session_info": {"subject_id": "", "experimenter": "", "experimenters": [], "project": "", "experiment": "",
                     "state": "awake", "notes": ""},
    "display": {
        "channel_colors": {"ch525": "grey", "ch610": "grey"},
        "live_during_recording": True,
        "flip_x": False, "flip_y": False,  # left to right, top to bottom: the view only, never the files
        "overlay": False,  # Acquire: the channels on top of each other in one image, each in its own colour
        "corrected": True,  # Acquire: images of a MEMS mirror without its distortion, once that was measured
        "check_after_go_to": False,  # Saved locations: after a go-to compare the live image with that of the place
        "playback_after_recording": False,
        "stim_trace": True,  # the stimulation in line with the traces
        "event_trace": True,  # data viewer: digital inputs, events and spikes in line with the traces
        "signals_keep_percent": 1,  # data viewer: share of the samples of EEG, LFP and so on that is drawn, lowest and highest value of each stretch
        "ephys_traces": {},  # data viewer: which signals are shown, and where (gui/ephys_traces.py)
        "responses": {},  # data viewer: the mean around each trigger, its baseline and times (engine/responses.py)
        "flips": {},  # data viewer: {setup/channel: [left to right, top to bottom]} of the images on screen, of further cameras compared with the first
        "spikes": {},  # data viewer: for each channel its indicator and decay time, for the estimated spikes (gui/spikes.py)
        "linked_computers": True,  # data viewer: also what Main and Listeners have saved on their own computers (engine/linked.py)
        "page_names": False,
        "page_order": [],  # as the user has put the pages. Empty: the usual order
        "session_details": False,  # the form on the Recordings page and the note of a recording. Off: the user profile is the experimenter
        "windows": [],  # parts in windows of their own, and where (gui/detach.py)
        "borders": [],  # borders between panels that were dragged (gui/borders.py)
        "live_rate_hz": 10,
        "register": False,  # Imaging: the movement of the animal is taken out of the images on screen (engine/registration.py)
        "trace": "dff",  # dff | mean
    },
    "simulation": {
        "lose_frames": [],  # frame numbers that the simulated digitizer does not deliver (tests)
        "stops_at_frame": None,  # from this frame on the simulated digitizer gives nothing any more (tests)
        "not_connected": [],  # kinds of devices that cannot be opened (tests)
        "noise": None,  # a number: the same noise in every scan (tests)
        "stage_um_per_s": 1500.0,
        "stage_taken": False,  # as if somebody pressed Take control at the start (tests)
        "line_offset": 0,  # the offset at which the simulated lines are in line (tests)
        "tissue_at": [0.0, 0.0, 0.0, 0.0],  # x, y, z, turn: the mouse is mounted differently (tests, trying it out)
        "scan_head": [4.0, 1.06, 14.0, -9.0],  # how the simulated scan head is mounted: turned, scaled, shifted in x and y (pixels)
        "slm": [-5.0, 1.04, 9.0, 6.0],  # how the simulated hologram lies in the field: turned, scaled, shifted in x and y (pixels)
        "slm_late_s": 0.0,  # the simulated light modulator is slower than it says (tests)
        "mw_at_full": 180.0,  # under the objective at 930 nm
        "room_light_mw": 0.05,  # on the sensor of the simulated power meter
        "bead_um": 0.2,  # of the simulated slide, which is there while the scan is zoomed
        "psf_um": [0.55, 0.60, 3.5],  # width of the simulated PSF in x, y and z (FWHM), without the size of the beads
        "mirror_degrees": 5.0,  # tilt of the simulated MEMS mirror at the edge of the field: the more, the more the image is bent. 0: not at all
        "speed": 1.0,  # faster than real time (tests)
        "zero": [0.0, 0.0],  # counts of the PMTs in the dark
        "fret": None,  # efficiency at rest: the cells have a FRET sensor whose acceptor is seen by the second PMT
        "leak": 0.0,  # of the simulated donor into the second PMT
        "direct": 0.0,  # light of the acceptor that the imaging laser excites itself, compared with the second laser at the same power
        "donor": 1.0,  # 0: a sample with the acceptor alone
        "bleach_per_mj": 0.0,  # how fast the opto laser with a scan head bleaches the cells: with a FRET sensor their acceptor, else the green
        "mobile": 0.7,  # share that is replaced after the bleach
        "recovery_s": 3.0,  # time constant
        "imaging_bleach_s": 0.0,  # time constant with which the imaging bleaches; 0: not
        "moves_px": 0,  # how far the animal moves (to try the registration of the live images)
    },
}


MANY = {1: "One-photon", 2: "Two-photon", 3: "Three-photon"}
VISIBLE_NM = 650  # light below this excites with one photon, whatever was entered


def photons(cfg: dict) -> int:
    """How many photons of the imaging laser excite a molecule at a time."""
    n = (cfg.get("imaging_laser") or {}).get("photons", 2)
    if n not in MANY:
        raise ValueError(f"imaging_laser.photons has to be 1, 2 or 3, not {n!r}.")
    return n


def many_photons(cfg: dict) -> str:
    """For what is on the screen."""
    return MANY[photons(cfg)]


def with_pinhole(cfg: dict) -> bool:
    """The setup has a pinhole. It may be taken out at the moment."""
    return (cfg.get("hardware") or {}).get("pinhole", "none") not in (None, "", "none")


def with_piezo(cfg: dict) -> bool:
    """The scanner moves the focus with a piezo. Without one the motorized z of the stage does it. In setups made with New setup it is a module that can be
    added and removed; in those written by hand it is there if its output is entered."""
    if (cfg.get("rig") or {}).get("made_in_pyris"):
        return cfg["hardware"].get("piezo", "none") not in (None, "", "none")
    return bool(cfg["scanner"]["piezo"]) and not cfg["lens"]["present"]


def ask_for_piezo(cfg: dict, data: dict) -> None:
    """data: what the file of a setup says. If it was made before the piezo was a module, complete_piezo decides once all settings are together: its output
    may have been entered in Settings or in a user profile."""
    if "piezo" not in (data.get("hardware") or {}):
        cfg["hardware"]["piezo"] = ""


def complete_piezo(cfg: dict) -> None:
    """Only setups made with New setup. One from before there was the module has it if an output is entered. If there is none, nothing is sent to its output any
    more, no planes take turns, and the voltages of one that was taken out do not count."""
    if not (cfg.get("rig") or {}).get("made_in_pyris"):
        return
    if cfg["hardware"]["piezo"] == "":
        cfg["hardware"]["piezo"] = "voltage-piezo" if cfg["scanner"]["piezo"] and not _plays_lens(cfg) else "none"
    if not with_piezo(cfg) and not _plays_lens(cfg):
        cfg["piezo"]["limit_v"] = list(TWOPHOTON["piezo"]["limit_v"])
        cfg["scanner"]["piezo"] = ""
        cfg["acquisition"].update(layers=1, piezo_offset_v=0.0)


def _plays_lens(cfg: dict) -> bool:
    """scanner.piezo is the output for a focus lens."""
    from ...drivers import devices
    scanner = cfg["hardware"].get("scanner")
    return bool(cfg["lens"]["present"]) or cfg["scan"]["mirrors"] == "mems" or getattr(devices().get(scanner), "driver", scanner) == "ni_mems"


KINDS = ("scanner", "digitizer", "detector", "imaging_laser", "power", "stage", "laser")


def pmt_name(cfg: dict, k: int) -> str:
    """PMT 1 (ch525): the detector and, in brackets, the channel that its files are named after."""
    return f"{cfg['detectors'][k]['name']} ({cfg['channels'][k]['suffix']})"


def channel_words(cfg: dict, suffix: str) -> str:
    """The channel of a recording as on the Acquire page: with its PMT, if this setup has one for it."""
    names = [c["suffix"] for c in cfg.get("channels") or [] if isinstance(c, dict) and "suffix" in c]
    k = names.index(suffix) if cfg.get("detectors") and suffix in names else None
    return suffix if k is None or k >= len(cfg["detectors"]) else pmt_name(cfg, k)


def check_channels(cfg: dict) -> None:
    """The channel names end the file names: two alike would write into the same file."""
    names = [str(c["suffix"]) for c in cfg["channels"]]
    for name in names:
        if not re.fullmatch(r"[A-Za-z0-9-]+", name):
            raise ValueError(f"Channel name {name!r}: it ends the file names, so only letters, digits and - are possible.")
    if len({n.lower() for n in names}) < len(names):
        raise ValueError(f"Every PMT needs a channel name of its own, not {' and '.join(names)}.")
