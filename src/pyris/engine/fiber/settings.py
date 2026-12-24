"""Default settings of a fiber photometry setup: those of the widefield engine, with what is different here."""

from __future__ import annotations

from ..config import DEFAULTS, _merge

PRESETS_MW = [1.0, 2.5, 5.0, 25.0]

FIBER = _merge(DEFAULTS, {
    "camera_folders": [""],
    "hardware": {"usual_camera": "prime-95b"},
    # suffix: the name of the channel in the window; the files of a fiber recording have none (S1-T350012.tif)
    "cameras": [{"suffix": "fibers", "serial": 0, "interface": "", "led": 0, "installed": True,
                 # Prime 95B: fan High | Medium | Low, sensor setpoint in degrees C. Empty: left as they are
                 "fan_speed": "", "temperature_c": "",
                 "offset_counts": 100}],  # what the camera adds to every pixel; only for ΔF/F on the screen
    "sensor": {"width": 1200, "height": 1200, "line_time_us": 20.56, "dual_half_readout": False, "roi_x_step": 4, "roi_y_step": 4,
               "roi_symmetric_vertical": False, "pixel_rate_hz": 0, "timestamp": "none", "readout_overlap": False,
               "frame_overhead_us": 100},
    "leds": [{"name": "LED 565", "do_line": "", "suffix": "fibers", "center_nm": 565, "fwhm_nm": 30}],  # no line: on all the time
    # buffer_s: also how long it takes until the laser can be blocked in the board during a run
    "board": {"buffer_s": 1.0, "camera_trigger_lines": ["port0/line0"], "laser_line": "port0/line1", "acquisition_active_line": "",
              "recording_trigger_line": "", "camera_exposure_in": [""]},
    "galvo": {"limit_v": 5.0, "park_v": [0.0, 0.0]},
    "laser": {"name": "OBIS 473", "max_power_mw": 75.0},
    "acquisition": {"channel_mode": "single", "single": {"camera": 0, "led": 0}, "mode": "simultaneous",
                    "simultaneous_led": "continuous", "exposure_ms": 11.0, "fps": 50.0, "roi": [400, 520, 400, 160],
                    "duration_s": 300.0, "cameras_enabled": [True]},
    "storage": {"max_file_min": 0},  # one movie, however long the recording is
    "display": {"channel_colors": {"fibers": "grey"}, "live_rate_hz": 20},
    "simulation": {  # the simulated camera sees nine fibers, which answer to the laser
        "fibers": True, "true_volts_to_px": [[249.66, -13.08, 612.0], [13.08, 249.66, 592.0]]},
    "fiber": {
        "sets_folder": "data/fiber_sets",  # named fiber sets, one .csv each (fiber_sets.py)
        "set": "",  # the one that is loaded at the start
        "protocols_folder": "data/protocols",  # stimulation protocols, one .yaml each (protocol.py)
        "protocol": "",  # the one that is chosen; empty: no stimulation, for acquisition.duration_s
        "pulse_ms": 5.0,  # one laser pulse in the dark gap of each stimulation frame
        "margin_ms": 0.5,  # of the gap that stays free, half before the pulse and half after it
        "power_mw": 1.0,  # by hand and for the fiber scan
        "presets_mw": PRESETS_MW,
        "scan": {"centre_v": [0.0, 0.0], "half_width_v": 1.0, "points": 20, "fine_points": 9},  # fine_points 0: no fine scan
        "aligned": {"on": True, "frames_before": 50, "frames_after": 150, "max_trials": 50},  # trial averages on the screen
        "traces": {"samples": 1000, "stacked": False},
    },
})
