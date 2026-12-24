"""Defaults of a setup with the eye tracker, each with its explanation, and what makes settings unusable."""

from __future__ import annotations

EYETRACKER: dict = {
    "save_folder": "data",
    "file_prefix": "S1-T",
    "min_free_disk_gb": 5,  # less is an error message; the recording is made all the same
    # Written by the leader (the computer that starts the recordings) before the shutter signal rises: see
    # engine/stackid.py, write_current. Usually on the NAS. Its path does not belong into the repository.
    "current_stack_id_file": "",
    "test_stack_id_folder": "data/stackid_test",  # a simulated shutter signal takes its numbers here
    "rig": {},  # title, engine, computers, ready: see pyris/rigs.py
    "hardware": {"eye_camera": "simulated", "trigger_in": "simulated"},  # imaqdx | simulated, ni | simulated
    "eye": "left",  # left: .eye files, right: .eyeR files
    "camera": {
        "name": "",  # in NI MAX
        # LabVIEW's eye_monitor used this attribute, in seconds. Others: NI MAX, Camera Attributes
        "exposure_attribute": "CameraAttributes::Exposure::Value",
        "exposure_unit_ms": 1000.0,  # one unit of the attribute in ms
        "buffers": 200,  # images that the driver keeps while the program is busy
    },
    "exposure_ms": 0.0,  # 0: left as it is in the camera
    "trigger": {"device": "Dev1", "line": "port0/line1"},  # high: the shutter is open, images are saved
    # [x, y, width, height] in pixels of the camera image, or None
    "regions": {
        "image": None,  # what is saved; None: the whole image
        "pupil": None,  # where the pupil is looked for; None: everywhere
        "pad": None,  # the whisker pad; None: it is not followed
    },
    "tracker": {
        "min_diameter": 12.0,  # of the pupil, in pixels. Larger than the reflection of a lamp
        "max_diameter": 150.0,
        "min_contrast": 10.0,  # pupil against its surround, in grey levels of 255
        "min_quality": 0.4,  # part of the outline that has to be seen
        "max_pad_shift": 20.0,  # pixels
    },
    "save": {
        "images": "all",  # all | check: only one image every check_every_s, beside the values of every image
        "check_every_s": 10.0,
    },
    "session_info": {},
    "display": {"page_names": False, "seconds": 20.0, "windows": []},
    "simulation": {"first_s": 3.0, "high_s": 8.0, "period_s": 14.0, "speed": 1.0, "fps": 30.0, "width": 320, "height": 240,
                   "laser_always": False, "lose_frames": [], "file": ""},  # file: play this .eye file
}

NAMES = {"image": "saved image", "pupil": "search for the pupil", "pad": "whisker pad"}
SMALLEST = {"image": 16, "pupil": 16, "pad": 16}


def check(cfg: dict) -> None:
    """ValueError with the reason when these settings cannot be used."""
    if cfg["eye"] not in ("left", "right"):
        raise ValueError(f"The eye is left or right, not {cfg['eye']!r}.")
    if cfg["save"]["images"] not in ("all", "check"):
        raise ValueError(f"save.images is all or check, not {cfg['save']['images']!r}.")
    if float(cfg["save"]["check_every_s"]) <= 0:
        raise ValueError("The time between two saved images has to be above 0.")
    for key, region in cfg["regions"].items():
        if region is not None and (len(region) != 4 or min(region[:2]) < 0 or min(region[2:]) < SMALLEST[key]):
            raise ValueError(f"The region for the {NAMES[key]} has to be inside the image and at least {SMALLEST[key]} pixels "
                             "wide and high.")
    t = cfg["tracker"]
    if not 4 <= float(t["min_diameter"]) < float(t["max_diameter"]):
        raise ValueError("The smallest pupil has to be at least 4 pixels, and smaller than the largest one.")
    if not 0 < float(t["min_quality"]) <= 1:
        raise ValueError("The part of the outline that has to be seen is between 0 and 1.")
    if float(cfg["camera"]["exposure_unit_ms"]) <= 0 or int(cfg["camera"]["buffers"]) < 2:
        raise ValueError("The unit of the exposure has to be above 0, and the driver needs at least 2 images.")
