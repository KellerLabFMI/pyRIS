"""What can follow body parts in the images. All of them have the same form, so that they can be exchanged and compared:

    parts                names of the points
    others               names of further values of an image
    about                dict for the window and for the file about a recording
    find(image)          -> (points [parts x (x, y, likelihood)], others): in pixels of the camera image, NaN where nothing was found

A new one is a new class here and a name in settings.METHODS.
"""

from __future__ import annotations

import numpy as np

from .model import PoseModel
from .pupil import PadTracker, PupilTracker
from .small import in_the_image, part_of, small


class Network:
    """Trained in DeepLabCut, see model.py."""

    others: tuple = ()

    def __init__(self, settings: dict, width: int, height: int):
        self.region, self.binning = settings["region"], int(settings["binning"])
        self.model = m = PoseModel(str(settings["model"]).strip(), int(settings["threads"]))
        self.parts = m.parts
        self.about = {"name": m.name, "network": m.network, "trained_on": m.trained_on}

    def find(self, image: np.ndarray):
        h, w = image.shape
        return in_the_image(self.model.find(small(image, self.region, self.binning)), self.region, w, h, self.binning), ()


class PupilAndPad:
    """See pupil.py. The likelihood of the pupil is the part of its outline that was found, that of the pad its likeness with the first image."""

    def __init__(self, settings: dict, width: int, height: int):
        self.region, self.binning, s = settings["region"], int(settings["binning"]), settings["pupil"]
        n = self.binning
        self.pupil = PupilTracker(None, max(4.0, s["min_diameter"] / n), s["max_diameter"] / n, s["min_contrast"])
        self.pad = self.pad_region = None
        self.parts, self.others = ["pupil"], ("pupil_diameter", "pupil_long_axis", "pupil_short_axis", "pupil_brightness")
        if s["pad"]:
            self.pad_region = s["pad"]
            _, _, w, h = part_of(self.pad_region, width, height, n)
            self.pad = PadTracker([0, 0, w // n, h // n], s["max_pad_shift"] / n)
            self.parts.append("whisker_pad")
            self.others += ("whisker_pad_motion",)
        self.about = {"name": "pupil and whisker pad", "network": "", "trained_on": None}

    def find(self, image: np.ndarray):
        h, w = image.shape
        n = self.binning
        p = self.pupil.find(small(image, self.region, n))
        points = in_the_image([(p.x, p.y, p.quality if p.found else 0.0)], self.region, w, h, n)
        others = [p.diameter * n, p.long_axis * n, p.short_axis * n, p.brightness]
        if self.pad is not None:
            q = self.pad.find(small(image, self.pad_region, n))
            points = np.vstack([points, in_the_image([(q.x, q.y, max(q.match, 0.0))], self.pad_region, w, h, n)])
            others.append(q.motion)
        return points, others


_CLASSES = {"network": Network, "pupil": PupilAndPad}


def load(settings: dict, width: int, height: int):
    """What the settings ask for, ready to work, or None if there is nothing to follow."""
    if not settings["on"] or settings["method"] == "network" and not str(settings["model"]).strip():
        return None
    tracker = _CLASSES[settings["method"]](settings, width, height)
    for _ in range(2):  # the first image takes longer than the others: it should not be one of a recording
        tracker.find(np.zeros((height, width), np.uint8))
    return _CLASSES[settings["method"]](settings, width, height) if settings["method"] == "pupil" else tracker  # it remembers the last image
