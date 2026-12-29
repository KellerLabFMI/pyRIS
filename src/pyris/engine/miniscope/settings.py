"""Default settings of a miniscope setup: those of the widefield engine, with what is different here."""

from __future__ import annotations

from ..commutator import DEFAULTS as COMMUTATOR
from ..config import DEFAULTS, _merge

MINISCOPE = _merge(DEFAULTS, {
    "camera_folders": [""],
    "hardware": {"opto": False, "usual_camera": "miniscope-v4-bno", "commutator": "none"},
    "commutator": dict(COMMUTATOR),
    "cameras": [{"suffix": "ch525", "serial": 0, "interface": "", "led": 0, "installed": True,
                 "scope": {},  # what the model needs to be sent, from its file in devices/
                 "usb_path": "",  # which Miniscope DAQ, if there are several
                 "read_with": "media foundation"}],  # or directshow, see drivers/camera/miniscope.py
    "sensor": {"width": 608, "height": 608, "bits": 8, "line_time_us": 20, "dual_half_readout": False, "roi_x_step": 608, "roi_y_step": 608,
               "roi_symmetric_vertical": False, "pixel_rate_hz": 0, "timestamp": "none", "frame_overhead_us": 0, "fifo_frames": 600},
    "leds": [{"name": "LED of the miniscope", "do_line": "", "suffix": "ch525", "center_nm": 470, "fwhm_nm": 25}],  # switched by the miniscope, not by a board
    "board": {"frames_started_by": "camera", "camera_trigger_lines": [""], "laser_line": "", "acquisition_active_line": "", "recording_trigger_line": "",
              "camera_exposure_in": [""]},
    "acquisition": {"channel_mode": "single", "single": {"camera": 0, "led": 0}, "mode": "simultaneous", "simultaneous_led": "continuous", "enforce": "fps",
                    "fps": 20.0, "roi": None, "duration_s": 300.0, "cameras_enabled": [True]},
    "display": {"channel_colors": {"ch525": "green"}, "live_rate_hz": 20,
                "background": False},  # Imaging: the uneven background is taken out of the images on screen (background.py)
    "simulation": {"miniscope": True, "moves_px": 6},
    "miniscope": {
        "led_percent": 10.0,  # of the highest current; 0 is dark
        "led2_percent": 0.0,  # of a second LED, if the model has one
        "gain": "Low",
        "focus": 0.0,  # of the electric lens
        "neuron_px": 12.0,  # width of a neuron in the image: what is much wider is taken for background
        "held_level": [],  # quaternion that the sensor gave while the head was held level; empty: the angles are those of the sensor itself
        "nose": [],  # where the nose is, as a direction in the sensor; empty: along its x axis (orientation.py)
    },
})
