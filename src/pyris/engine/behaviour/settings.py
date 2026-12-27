"""Defaults of a setup with the behaviour camera, each with its explanation, and what makes settings unusable."""

from __future__ import annotations

from pathlib import Path

from ..config import REPO_ROOT
from ..triggers.share import SHARE

EXAMPLE = "example"  # as tracking.model: a network that nobody trained and that finds the brightest spot, to try the program

BEHAVIOUR: dict = {
    "save_folder": "data",
    "file_prefix": "S1-T",
    "nwb": False,  # after each recording all its files in one .nwb file too, see engine/nwb.py. Setups made in the start window have it
    "min_free_disk_gb": 5,  # less is an error message; the recording is made all the same
    # A longer recording by hand goes on in a new file. The files of the start signal are as long as those of the Main computer
    "storage": {"limit_file": True, "max_file_min": 5.0},
    # Written by the Main computer (the one that starts the recordings) before the start signal rises: see engine/stackid.py,
    # write_current. In the shared folder of the Main, worked out by shared.py.
    "current_stack_id_file": "",
    "traces": dict(SHARE),  # what other computers may take for triggers: engine/triggers/share.py
    "test_stack_id_folder": "data/stackid_test",  # a simulated start signal takes its numbers here
    "rig": {},  # title, engine, computers, ready: see pyris/rigs.py
    "hardware": {"behaviour_camera": "simulated", "trigger_in": "simulated", "pulse_in": "simulated"},  # a file in devices/, imaqdx | ni | recorder, or simulated
    "camera": {
        "name": "",  # in NI MAX
        # LabVIEW's eye_monitor used this attribute, in seconds. Others: NI MAX, Camera Attributes
        "exposure_attribute": "CameraAttributes::Exposure::Value",
        "exposure_unit_ms": 1000.0,  # one unit of the attribute in ms
        "buffers": 200,  # images that the driver keeps while the program is busy
    },
    "exposure_ms": 0.0,  # 0: left as it is in the camera
    "genicam": {  # only for cameras with the driver genicam. Their camera.name is the serial number
        "fps": 0.0,  # images per second. 0: left as it is in the camera
        "line": "",  # name of the output of the camera that is on during each exposure, such as Line2. Empty: none is changed
        "ptp": False,  # the clock of the camera follows the one of the network (IEEE 1588)
        "settings": [],  # others of the camera, by the names that the maker's software shows: ["Width=1280", "Gain=6"]. Set in this order when it is opened
    },
    # High: the Main computer records, images are saved. Not used with hardware.trigger_in: recorder-start-signal, which takes it from the trigger
    # channel of the auxiliary recorder on the same computer
    "trigger": {"device": "Dev1", "line": "port0/line1"},
    # The exposure output (strobe) of the camera on a channel of the auxiliary recorder on this computer: then the true time of each image is saved too,
    # see exposures.py. channel: its name there, empty: not used; low: the line is low while the camera exposes
    "exposures": {"channel": "", "low": False},
    # Digital inputs with copies of the stimulation lines, for example through a T junction. Their pulses are shown with the body parts and saved
    # with each recording. With the wavelength in its name, as in Opto 473 nm, an input has that colour. Without a line it is not used
    "stimulation": {
        "device": "",  # in NI MAX. Empty: the board with the start signal
        "inputs": [{"name": "Stimulation", "line": ""}, *({"name": f"Stimulation {n}", "line": ""} for n in (2, 3, 4))],
    },
    "save": {
        # all: every image, and beside them the values of those that were followed | some: the values of every image, and as a check one image every
        # some_every_s, uncompressed | none: only the values. With some and none an image whose values do not come in time is itself saved, and as long as
        # nothing is followed every image is
        "images": "all",
        "some_every_s": 10.0,
        "region": None,  # [x, y, width, height] in pixels of the camera image. None: the whole image
        "format": "avi",  # if every image is saved. avi: Motion JPEG, see video.py | eye: uncompressed, the file of LabVIEW's eye_monitor, about 10 times larger
        "quality": 2,  # of the JPEG images: 1 is the best, 31 the smallest. From 5 on, faint whiskers are lost
        "ending": "eye",  # in the names of the files. As in LabVIEW: eye, and eyeR for the right eye. Any other word for other views. Each camera has its own
    },
    # Body parts are followed live. This never holds up the recording: images are left out here when the tracking is not fast enough, and those are
    # in the file. See docs/behaviour-camera.md.
    "tracking": {
        "on": True,
        "method": "network",  # network: trained in DeepLabCut on another computer | pupil: pupil and whisker pad | arena: one animal from above. These need no training
        "model": "",  # one of NETWORKS, or the .onnx file made by tools/deeplabcut/export_model.py. Empty: there is none
        "region": None,  # [x, y, width, height] in pixels of the camera image: where to look. None: the whole image
        "binning": 2,  # so many pixels in x and y become one for the tracking. The images are saved at full size all the same
        "max_rate_hz": 0.0,  # images per second that are followed at most. 0: as many as it can
        "cores": 0,  # of the processor, that a network may use at a time. 0: as many as there are to spare, see model.py
        "min_likelihood": 0.6,  # points below are not drawn, nor used for the pupil; they are saved all the same, with their likelihood
        # Body parts that were clicked in a still image. They are found again by their look, beside the method, unless its network knows them
        "clicked": [],
        # The body parts of the network that lie on the edge of the pupil: an ellipse through them gives its place and diameter. None: as the
        # file of the network says, or else those with "pupil" in their name. []: none
        "pupil_points": None,
        "pupil": {  # for the method pupil, in pixels of the camera image
            "looks": "bright",  # bright: the light of the two-photon laser comes out of it | dark: an infrared lamp lights the eye
            "min_diameter": 12.0,  # larger than the reflection of a lamp
            "max_diameter": 150.0,
            "min_contrast": 10.0,  # pupil against its surround, in grey levels of 255
            "pad": None,  # region of the whisker pad. None: it is not followed
            "max_pad_shift": 20.0,
        },
        "arena": {  # for the method arena, see arena.py
            "looks": "dark",  # dark: the animal is darker than the floor | bright
            "width_cm": 40.0,  # of the region for the tracking, or of the whole image if there is none: from it come all centimetres
            "length_cm": 8.0,  # of the body, without the tail
            "min_contrast": 25.0,  # animal against the floor, in grey levels of 255
        },
    },
    # The images in which body parts were clicked, and the computer that trains networks with them: see training.py
    "training": {
        "labels_folder": "data/behaviour_labels",  # on this computer
        "folder": "",  # shared with the computer that trains, usually on the NAS. Its path does not belong into the repository
        "any_direction": False,  # the animal can face any direction in the image, as from below or above: the network learns the images turned by any angle
        "images": 20,  # that are taken from a recording at a time
    },
    "session_info": {},
    "display": {"page_names": False, "seconds": 20.0, "windows": [], "channel_colors": {"behaviour camera": "grey"},  # or magma, green, "#rrggbb"
                "parts": {},  # name of a body part: true or false, whether it is drawn. Not named: true, but false on the edge of a pupil
                "marker_px": 11},  # size of the marks of the body parts in the image, in pixels of the screen
    "simulation": {"first_s": 3.0, "high_s": 8.0, "period_s": 14.0, "speed": 1.0, "fps": 30.0, "exposure_ms": 10.0, "width": 744, "height": 480,
                   "lose_frames": [], "own_clock": False, "view": "eye", "file": ""},  # view: eye | below, a mouse on a transparent floor; file: play this .avi or .eye file of a real recording
}

FORMATS = {"avi 1": "Motion JPEG (.avi), finest, about 4 times smaller", "avi 2": "Motion JPEG (.avi), about 10 times smaller",
           "avi 5": "Motion JPEG (.avi), coarse, about 20 times smaller", "eye": "Uncompressed (.eye), as from LabVIEW"}  # format and quality
SMALLER = {"avi 1": 4, "avi 2": 10, "avi 5": 20, "eye": 1}  # so many times, about
METHODS = {"network": "Network from DeepLabCut", "pupil": "Pupil and whisker pad, without a network",
           "arena": "One animal in an arena from above, without a network"}
ANIMALS = {"dark": "Darker than the floor", "bright": "Brighter than the floor"}
LOOKS = {"bright": "Bright (two-photon laser)", "dark": "Dark (infrared lamp)"}  # of a pupil
# As tracking.model: those that come with pyRIS. What they find, from what they learned it and how exact they are: docs/behaviour-camera.md
NETWORKS = {"models/behaviour/pupil.onnx": "Pupil, dark or bright", "models/behaviour/mouse_from_the_side.onnx": "Mouse from the side: snout, ear, eye, tail, paw"}
FOLDER = REPO_ROOT / "models" / "behaviour"  # also for those that were trained with clicked images
# words in the names of other files of a recording, see engine/recorded.py
NOT_AN_ENDING = ("few", "camera", "acq", "rois", "brain", "config", "aux", "stim", "opto", "estim", "frames", "times", "points", "exposures", "tracked", "repaired", "events", "units", "photometry", "ephys")
SMALLEST = 32  # pixels of a region, after binning


def offered() -> dict[str, str]:
    """{tracking.model: words}: those that come with pyRIS, and others that somebody has put into the same folder, by the names of their files."""
    own = (f"models/behaviour/{f.name}" for f in sorted(FOLDER.glob("*.onnx")))
    return {**NETWORKS, **{f: Path(f).name for f in own if f not in NETWORKS}}


def present(model: str) -> str:
    """tracking.model as it is now: until 26 December 2026 the networks that come with pyRIS were in networks/, and saved settings still say so."""
    old, file = REPO_ROOT / "networks", REPO_ROOT / model
    now = f"models/behaviour/{file.name}"
    return now if now in NETWORKS and file.parent == old and not file.is_file() else model


def format_of(save: dict) -> str:
    """Format and quality in cfg["save"], as the keys of FORMATS."""
    return f"avi {save['quality']}" if save["format"] == "avi" else save["format"]


def pulse_inputs(cfg: dict, simulated: bool = False) -> list[dict]:
    """name and line of the inputs for the stimulation that are used. A simulated setup without any has one, to show it."""
    lines = [(str(i.get("line") or "").strip(), str(i.get("name") or "").strip()) for i in cfg["stimulation"]["inputs"]]
    used = [{"name": name or line, "line": line} for line, name in lines if line]
    return used or ([{"name": "Opto 473 nm", "line": ""}] if simulated else [])


def check(cfg: dict) -> None:
    """ValueError with the reason when these settings cannot be used."""
    t, save = cfg["tracking"], cfg["save"]
    if t["method"] not in METHODS:
        raise ValueError(f"tracking.method is one of {', '.join(METHODS)}, not {t['method']!r}.")
    if not 1 <= int(t["binning"]) <= 16:
        raise ValueError("The binning for the tracking has to be between 1 and 16.")
    if not 0 <= int(t["cores"]) <= 128:
        raise ValueError("The network needs a number of processor cores, or 0 for all that there are to spare.")
    if not 0 <= float(t["max_rate_hz"]) <= 1000:
        raise ValueError("The highest rate of the tracking has to be above 0, or 0 for as many images as it can.")
    if not 0 <= float(t["min_likelihood"]) <= 1:
        raise ValueError("The likelihood is between 0 and 1.")
    if t["pupil_points"] is not None and not isinstance(t["pupil_points"], list):
        raise ValueError("tracking.pupil_points is a list of body parts, or nothing.")
    if not isinstance(t["clicked"], list):
        raise ValueError("tracking.clicked is a list of body parts.")
    if not str(cfg["training"]["labels_folder"]).strip():
        raise ValueError("Enter the folder for the images in which body parts are clicked.")
    if t["pupil"]["looks"] not in LOOKS:
        raise ValueError(f"tracking.pupil.looks is bright or dark, not {t['pupil']['looks']!r}.")
    if not 4 <= float(t["pupil"]["min_diameter"]) < float(t["pupil"]["max_diameter"]):
        raise ValueError("The smallest pupil has to be at least 4 pixels, and smaller than the largest one.")
    arena = t["arena"]
    if arena["looks"] not in ANIMALS:
        raise ValueError(f"tracking.arena.looks is dark or bright, not {arena['looks']!r}.")
    if not 0 < float(arena["length_cm"]) < float(arena["width_cm"]):
        raise ValueError("The arena has to be wider than the animal is long.")
    if not 1 <= float(arena["min_contrast"]) <= 255:
        raise ValueError("The contrast of the animal is between 1 and 255 grey levels.")
    least = SMALLEST * int(t["binning"])
    for name, region, pixels in (("tracking", t["region"], least), ("whisker pad", t["pupil"]["pad"], least), ("saved image", save["region"], 16)):
        if region is not None and (len(region) != 4 or min(region[:2]) < 0 or min(region[2:]) < pixels):
            raise ValueError(f"The region for the {name} has to be inside the image and at least {pixels} pixels wide and high.")
    if save["images"] not in ("all", "some", "none"):
        raise ValueError(f"save.images is all, some or none, not {save['images']!r}.")
    if save["format"] not in ("avi", "eye"):
        raise ValueError(f"save.format is avi or eye, not {save['format']!r}.")
    if not 1 <= int(save["quality"]) <= 31:
        raise ValueError("The quality of the JPEG images is between 1, the best, and 31, the smallest.")
    if float(save["some_every_s"]) <= 0:
        raise ValueError("The time between two saved images has to be above 0.")
    ending = str(save["ending"])
    if not ending.isalnum() or not ending[0].isalpha():
        raise ValueError("The word in the names of the files has to be letters and digits, and to begin with a letter.")
    if ending.lower() in NOT_AN_ENDING:
        raise ValueError(f"Other files of a recording have {ending} in their names. Choose another word.")
    for key, words in (("name", "Two inputs of the stimulation have the name {}."), ("line", "The digital input {} is entered twice for the stimulation.")):
        values = [i[key].lower() for i in pulse_inputs(cfg)]
        for v in values:
            if values.count(v) > 1:
                raise ValueError(words.format(v))
    if float(cfg["camera"]["exposure_unit_ms"]) <= 0 or int(cfg["camera"]["buffers"]) < 2:
        raise ValueError("The unit of the exposure has to be above 0, and the driver needs at least 2 images.")
