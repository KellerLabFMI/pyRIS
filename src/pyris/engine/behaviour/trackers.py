"""What can follow body parts in the images. All of them have the same form, so that they can be exchanged and compared:

    parts                names of the points
    others               names of further values of an image
    about                dict for the window and for the file about a recording
    look(image)          the first half of the work: what does not depend on any other image
    place(image, seen)   the second half, for one image after the other. seen: what look() gave
                         -> (points [parts x (x, y, likelihood)], others): in pixels of the camera image, NaN where nothing was found
    at_a_time            for so many images look() may be at work at the same time, in threads of their own (tracking.py)
    use(settings)        takes settings in LIGHT without a new start

A pupil is the point PUPIL and the values SHAPE, whatever finds it. A new one is a new class here and a name in settings.METHODS. Body parts that
were clicked are followed beside any of them (WithClicked).
"""

from __future__ import annotations

import numpy as np

from .clicked import MOST_LOOKS, Clicked
from .frames import MOST_PARTS
from .labels import Labels
from .model import PoseModel
from .pupil import NAN, RAYS, PadTracker, PupilTracker, _circle_as_ellipse, _ellipse
from .small import in_the_image, part_of, small

LIGHT = ("max_rate_hz", "min_likelihood", "pupil_points", "clicked", "labels")
PUPIL = "pupil"
# of the ellipse. The diameter is that of the circle with the same area, the angle that of the long axis, in degrees from the right downwards
SHAPE = ("pupil_diameter", "pupil_long_axis", "pupil_short_axis", "pupil_angle")
SEEN = 0.4  # so much of the outline has to be seen, as in pupil.py


def through(points: np.ndarray) -> tuple | None:
    """(x, y, long axis, short axis, angle) of the ellipse through points on the edge of a pupil [n x (x, y)]. None if they do not say where
    it is: fewer than three, or all on one side."""
    if len(points) < 3:
        return None
    middle = points.mean(0)
    x, y = (points - middle).T
    cx, cy, long, short, directions = len(points) > 5 and _ellipse(x, y) or _circle_as_ellipse(x, y)
    around = np.sort(np.arctan2(y - cy, x - cx))
    if np.diff(around, append=around[0] + 2 * np.pi).max() > (1 - SEEN) * 2 * np.pi:
        return None
    return middle[0] + cx, middle[1] + cy, long, short, _angle(directions)


def _angle(directions) -> float:
    x, y = directions[:, 0]
    return float(np.degrees(np.arctan2(y, x) if x > 0 else np.arctan2(-y, -x)))


def on_the_edge(parts: list[str], chosen: list[str] | None, told: list[str] | None) -> list[str]:
    """The body parts of a network that lie on the edge of the pupil: those chosen in the window, else those that its file tells, else by
    their names. Fewer than three make no pupil."""
    if chosen is None:
        chosen = told if told is not None else [p for p in parts if PUPIL in p.lower() and p.lower() != PUPIL and "cent" not in p.lower()]
    edge = [p for p in parts if p in chosen]
    return edge if len(edge) > 2 else []


class Network:
    """Trained in DeepLabCut, see model.py. If it finds points on the edge of a pupil, the ellipse through them is the pupil."""

    def __init__(self, settings: dict, width: int, height: int):
        self.region, self.binning = settings["region"], int(settings["binning"])
        self.model = PoseModel(str(settings["model"]).strip(), int(settings["cores"]))
        self.at_a_time = self.model.at_a_time
        self.use(settings)

    def use(self, settings: dict) -> None:
        m, self.least = self.model, float(settings["min_likelihood"])
        edge = on_the_edge(m.parts, settings["pupil_points"], m.pupil_points)
        self.edge = [m.parts.index(p) for p in edge]
        self.parts = [PUPIL, *m.parts] if edge and PUPIL not in m.parts else m.parts
        self.others = SHAPE if edge else ()
        if len(self.parts) > MOST_PARTS:
            raise RuntimeError(f"{m.name} has {len(m.parts)} body parts. With a pupil, at most {MOST_PARTS - 1} can be followed.")
        self.about = {"name": m.name, "network": m.network, "trained_on": m.trained_on, "pupil_points": edge}

    def look(self, image: np.ndarray):
        h, w = image.shape
        n = self.binning
        points, others = self.model.find(small(image, self.region, n)), ()
        if self.edge:
            edge = points[self.edge]
            edge = edge[edge[:, 2] >= self.least]
            found = through(edge[:, :2])
            x, y, long, short, angle = found or (NAN,) * 5
            others = (np.sqrt(long * short) * n, long * n, short * n, angle)
            if len(self.parts) > len(points):
                points = np.vstack([(x, y, edge[:, 2].mean() if found else 0.0), points])
        return in_the_image(points, self.region, w, h, n), others

    def place(self, image: np.ndarray, seen):
        return seen


class _Pupil(PupilTracker):
    """Also gives the direction of the long axis, which pupil.py finds but does not tell."""

    def find(self, frame: np.ndarray):
        self._angles = {}  # of every pupil that is looked at in this image
        found = super().find(frame)
        self.angle = self._angles.get((found.x, found.y), NAN)
        return found

    def _edge(self, image, x, y, r):
        found = super()._edge(image, x, y, r)
        self._angles[found.x, found.y] = self._newest if found.found else NAN
        return found

    def _outline(self, ex, ey, good):
        agree, shape = super()._outline(ex, ey, good)
        ellipse = _ellipse(ex[agree], ey[agree]) if agree is not None and agree.sum() > 0.65 * RAYS else None
        self._newest = _angle(ellipse[4]) if ellipse else 0.0
        return agree, shape


class PupilAndPad:
    """See pupil.py. The likelihood of the pupil is the part of its outline that was found, that of the pad its likeness with the reference.
    It goes on from what it found in the image before, so it looks at one after the other."""
    at_a_time = 1

    def __init__(self, settings: dict, width: int, height: int):
        self.region, self.binning, s = settings["region"], int(settings["binning"]), settings["pupil"]
        n = self.binning
        self.dark = s["looks"] == "dark"
        self.pupil = _Pupil(None, max(4.0, s["min_diameter"] / n), s["max_diameter"] / n, s["min_contrast"], s["min_quality"])
        self.pad = self.pad_region = None
        self.parts, self.others = [PUPIL], (*SHAPE, "pupil_brightness")
        if s["pad"]:
            self.pad_region = s["pad"]
            _, _, w, h = part_of(self.pad_region, width, height, n)
            self.pad = PadTracker([0, 0, w // n, h // n], s["max_pad_shift"] / n)
            self.pad_place = tuple(self.pad_region), n, width, height
            self.parts.append("whisker_pad")
            self.others += ("whisker_pad_motion",)
        self.about = {"name": "pupil and whisker pad", "network": "", "trained_on": None, "pupil_points": []}

    def use(self, settings: dict) -> None:
        """They are all for networks."""

    @property
    def reference(self) -> tuple | None:
        """Where the whisker pad is, and the image of it that its shift is measured from: that of the next image if there is none yet."""
        return None if self.pad is None or self.pad.reference is None else (self.pad_place, self.pad.reference)

    @reference.setter
    def reference(self, new: tuple | None) -> None:
        if self.pad is not None:  # one of another place says nothing about this one
            self.pad.set_reference(None if new is None or new[0] != self.pad_place else new[1])

    def look(self, image: np.ndarray):
        return None

    def place(self, image: np.ndarray, seen):
        h, w = image.shape
        n = self.binning
        eye = small(image, self.region, n)
        p = self.pupil.find(255 - eye if self.dark else eye)  # it looks for what is brighter than its surround
        points = in_the_image([(p.x, p.y, p.quality if p.found else 0.0)], self.region, w, h, n)
        others = [p.diameter * n, p.long_axis * n, p.short_axis * n, self.pupil.angle, 255 - p.brightness if self.dark else p.brightness]
        if self.pad is not None:
            q = self.pad.find(small(image, self.pad_region, n))
            points = np.vstack([points, in_the_image([(q.x, q.y, max(q.match, 0.0))], self.pad_region, w, h, n)])
            others.append(q.motion)
        return points, others


class WithClicked:
    """What the method finds, and after it the body parts that were clicked and that the method does not know."""

    def __init__(self, tracker, settings: dict, width: int, height: int):
        """tracker: None if there is only what was clicked."""
        self.tracker, self.size = tracker, (width, height)
        self.at_a_time = 1 if tracker is None else tracker.at_a_time
        self._from = None  # what self.clicked was made from
        self.use(settings)

    @property
    def reference(self) -> tuple | None:
        """Of the whisker pad, for the tracker after this one, see PupilAndPad."""
        return getattr(self.tracker, "reference", None)

    @reference.setter
    def reference(self, new: tuple | None) -> None:
        if hasattr(self.tracker, "reference"):
            self.tracker.reference = new

    def use(self, settings: dict) -> None:
        t = self.tracker
        if t is not None:
            t.use(settings)
        parts = [] if t is None else list(t.parts)
        names = [p for p in settings["clicked"] if p not in parts]
        if self._from != (names, settings.get("labels")):  # else it goes on from where the body parts are now
            self._from = names, settings.get("labels")
            looks = Labels(settings["labels"][0]).looks(names, MOST_LOOKS) if names else {}
            self.clicked = Clicked(looks, *self.size) if looks else None
        clicked = [] if self.clicked is None else self.clicked.parts
        self.parts, self.others = parts + clicked, () if t is None else t.others
        if len(self.parts) > MOST_PARTS:
            raise RuntimeError(f"At most {MOST_PARTS} body parts can be followed.")
        about = {"name": "", "network": "", "trained_on": None, "pupil_points": []} if t is None else t.about
        self.about = {**about, "clicked": clicked, "missing": [p for p in names if p not in clicked]}

    def look(self, image: np.ndarray):
        return None if self.tracker is None else self.tracker.look(image)

    def place(self, image: np.ndarray, seen):
        points, others = (np.zeros((0, 3)), ()) if self.tracker is None else self.tracker.place(image, seen)
        if self.clicked is not None:  # these are searched around their last place
            points = np.vstack([points, self.clicked.find(image)[0]])
        return points, others

    def find(self, image: np.ndarray):
        return self.place(image, self.look(image))

    def find_still(self, image: np.ndarray) -> dict[str, tuple[float, float, float]]:
        """What a network finds in an image that is not the next one of the camera. The other trackers go by the image before."""
        if not isinstance(self.tracker, Network):
            return {}
        return {p: tuple(at) for p, at in zip(self.tracker.parts, self.tracker.look(image)[0].tolist()) if p != PUPIL}


_CLASSES = {"network": Network, "pupil": PupilAndPad}


def _method(settings: dict, width: int, height: int):
    if settings["method"] == "network" and not str(settings["model"]).strip():
        return None
    tracker = _CLASSES[settings["method"]](settings, width, height)
    dark = np.zeros((height, width), np.uint8)
    for _ in range(2):  # the first image takes longer than the others: it should not be one of a recording
        tracker.place(dark, tracker.look(dark))
    return _CLASSES[settings["method"]](settings, width, height) if settings["method"] == "pupil" else tracker  # it remembers the last image


def load(settings: dict, width: int, height: int):
    """What the settings ask for, ready to work, or None if there is nothing to follow."""
    if not settings["on"]:
        return None
    tracker = WithClicked(_method(settings, width, height), settings, width, height)
    return tracker if tracker.parts else None
