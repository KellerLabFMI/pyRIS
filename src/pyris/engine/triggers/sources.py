"""What each engine has for triggers beside the traces of the auxiliary recorder: names of its values, and the newest ones. Everything here only reads.

One class per kind of engine. signals() says what there is; new() what came since the last call: rows of values, and when each was true (perf_counter), as far as the
engine knows that. Both are called in the thread of the Hub (live.py) and return at once.
"""

from __future__ import annotations

import math
import time
import weakref
from collections import deque
from pathlib import Path

import numpy as np

from .live import AGAIN_S, Series, Signal


class Clock:
    """When something was true that has a number and no time: the quickest of the last seconds is taken as not late at all."""
    KEPT_S = 10.0

    def __init__(self):
        self._seen: deque = deque()

    def __call__(self, seconds, now: float):
        """seconds: by the clock of the source, the newest last."""
        begins = now - float(seconds[-1])
        if self._seen and abs(begins - self._seen[-1][1]) > 1:  # it counts anew
            self._seen.clear()
        self._seen.append((now, begins))
        while now - self._seen[0][0] > self.KEPT_S:
            self._seen.popleft()
        return min(b for _, b in self._seen) + np.asarray(seconds, float)


class Source:
    title = kind = ""

    def __init__(self, engine):
        self._engine = weakref.ref(engine)
        self.series = Series(self.title or self.called(engine), self.kind)
        self.problem, self._again = "", 0.0
        self.begin()

    @staticmethod
    def called(engine) -> str:
        return ""

    @property
    def engine(self):
        return self._engine()

    def begin(self) -> None:
        """Other signals: what was taken so far does not count."""

    def look(self) -> None:
        if (e := self.engine) is None:
            return
        try:
            signals = [Signal(f"{self.series.title}: {s.name}", s.what, s.unit) for s in self.signals(e)]
        except Exception as error:  # an engine that is just starting or closing
            self.problem = f"{type(error).__name__}: {error}"
            return
        if self.series.describe(signals):
            self.begin()

    def take(self) -> tuple | None:
        """What is new, also for the series: (rows, when they were true or None)."""
        if (e := self.engine) is None or not self.series.signals or time.monotonic() < self._again:
            return None
        try:
            new = self.new(e)
            if new is None or not len(new[0]) or np.shape(new[0])[1] != len(self.series.signals):
                return None
            self.series.add(*new)
        except Exception as error:
            self.problem, self._again = f"{type(error).__name__}: {error}", time.monotonic() + AGAIN_S
            return None
        self.problem = ""
        return new

    def signals(self, e) -> list[Signal]:
        raise NotImplementedError

    def new(self, e):
        raise NotImplementedError


class Widefield(Source):
    """The mean of each image on the screen: at most 30 per second, and none while the display pauses for the recording."""
    title, kind = "Imaging", "imaging"

    def begin(self):
        self._seen = {}

    def _channels(self, e):
        from ..timing import channels_from_config
        return [(c["suffix"], c.get("slot")) for c in e.channels] or [(c["suffix"], None) for c in channels_from_config(e.cfg)]

    def signals(self, e):
        return [Signal(name, "Mean of the image on the screen", "counts") for name, _ in self._channels(e)]

    def new(self, e):
        row, at = [], math.nan
        for k, (_, slot) in enumerate(self._channels(e)):
            got = None if slot is None else e.previews[slot].mean(self._seen.get(k, -1))
            if got is not None:
                self._seen[k], mean, at = got
                self._last = {**getattr(self, "_last", {}), k: mean}
            row.append(getattr(self, "_last", {}).get(k, math.nan))
        return None if math.isnan(at) else ([row], [at])


class Miniscope(Widefield):
    """The same, and where the head points."""

    def signals(self, e):
        return [*super().signals(e), *(Signal(name, words, "deg") for name, words in (
            ("heading", "Where the head points, 0 to 360"), ("pitch", "Nose up or down"), ("roll", "Head to its right or left side")))]

    def new(self, e):
        got = super().new(e)
        if got is None:
            return None
        angles = [math.nan] * 3 if e.pose is None else [float(v) for v in e.angles([e.pose])[0]]
        return [[*row, *angles] for row in got[0]], got[1]


class Fiber(Source):
    title, kind = "Imaging", "imaging"

    def signals(self, e):
        return [Signal(r.name, "Mean of this fiber in every frame" + (", the background" if r.is_background else ""), "counts") for r in e.fibers]

    def new(self, e):
        got = [x for x in e.quick.take() if x[0] == e.rois_version]
        return ([means for _, _, means in got], [t for _, t, _ in got]) if got and e.state != "calibrating" else None


class TwoPhoton(Source):
    title, kind = "Imaging", "imaging"

    def _regions(self, e):
        return [r.name for r in e.regions] or ["Whole image"]

    def signals(self, e):
        return [Signal(f"{roi} {channel}", f"Mean of {'the whole image' if roi == 'Whole image' else 'this ROI'} in every frame, {channel}", "counts")
                for channel in e.channels for roi in self._regions(e)]

    def new(self, e):
        got = [x for x in e.quick.take() if x[0] == e.traces.key]
        return ([np.ravel(v) for _, _, v in got], [t for _, t, _ in got]) if got else None


class Ephys(Source):
    """All channels as means of 1 ms, and how often each detector has found something."""
    kind = "ephys"
    HZ, MOST_S = 1000.0, 0.5

    @staticmethod
    def called(engine) -> str:
        from ..ephys.host import called
        return called(engine.cfg)

    def begin(self):
        self._at, self._clock = None, Clock()

    def signals(self, e):
        return [*(Signal(c["name"], f"{c.get('description') or 'Channel'}, mean of each ms", c.get("unit") or "") for c in e.cfg["channels"]),
                *(Signal(f"{d['name']}, count", f"How often the detector {d['name']} has found something since Listen", "") for d in e.cfg["event_detectors"] if d["on"])]

    def new(self, e):
        with e.reading:  # it is a moment's work, and the memory is not closed or made anew meanwhile
            return self._new(e)

    def _new(self, e):
        end, there = e._newest(self.MOST_S)
        step = max(1, round(e.rate / self.HZ))
        if self._at is None or end < self._at:  # a new Listen
            self._at = end // step * step
        self._at = max(self._at, -(-(end - there) // step) * step)
        n = (end - self._at) // step
        if n <= 0:
            return None
        values = e._screen.values(self._at, n * step) * e.per_bit
        rows = values.reshape(n, step, -1).mean(axis=1)
        ends = (self._at + step * (np.arange(n) + 1)) / e.rate
        self._at += n * step
        found = [e.found.get(d["name"], 0) for d in e.cfg["event_detectors"] if d["on"]]
        return np.concatenate([rows, np.tile(np.asarray(found, float), (n, 1))], axis=1), self._clock(ends, time.perf_counter())


class Behaviour(Source):
    title, kind = "Behaviour camera", "behaviour"

    def begin(self):
        self._t = -math.inf

    def signals(self, e):
        from ..behaviour.film import UNITS
        t = e.tracker
        return [*(Signal(f"{part} {axis}", words.format(part), unit) for part in t.get("parts", ()) for axis, words, unit in
                  (("x", "Place of {} in the camera image", "px"), ("y", "Place of {} in the camera image, from the top", "px"),
                   ("likelihood", "How sure the tracking is of {}, 0 to 1", ""))),
                *(Signal(name := str(o).replace("_", " "), f"{name.capitalize()}, from the same image", UNITS.get(o, "")) for o in t.get("others", ()))]

    def new(self, e):
        points, got = e._points, []
        for k in range(1, len(points) + 1):  # only the newest: there can be many thousands
            p = points[-k]
            if p[0] <= self._t:
                break
            got.append(p)
        if not got:
            return None
        got.reverse()
        self._t = got[-1][0]
        return [np.concatenate([np.ravel(places), np.asarray(others, float)]) for _, _, _, places, others in got], [p[0] for p in got]


class VRControl(Source):
    title, kind = "VR controller", "vr"
    WORDS = {"running": ("running", "Running signal that it gives out"), "visual_flow": ("visual flow", "Visual flow that it gives out"),
             "rotation": ("rotation", "Rotation of the ball that it gives out"), "perturbation": ("perturbation", "High while it gives a perturbation")}

    def begin(self):
        self._at = None

    def signals(self, e):
        return [Signal(name, what, "V") for name, what in self.WORDS.values()]

    def new(self, e):
        self._at, rows = e.rows_since(e._at - 1 if self._at is None or self._at > e._at else self._at)
        return rows[:, 1:], rows[:, 0]


class VR(Source):
    title, kind = "Virtual reality", "vr"
    SHOWN = {"on": ("stimulus on", "1 while a stimulus is on the screen", ""), "shown": ("number", "Stimuli, or rounds in the tunnel, until now", ""),
             "condition": ("condition", "Number of the condition that is shown, from 0", ""), "units": ("position", "Position in the tunnel", ""),
             "heading_deg": ("heading", "Direction in the 2D tunnel", "deg"), "volts": ("input", "Voltage of the position at its input", "V")}

    def begin(self):
        self._seen = 0.0

    def signals(self, e):
        return [Signal(*about) for about in self.SHOWN.values()]

    def new(self, e):
        n = e.numbers()
        if n["at"] <= self._seen:
            return None
        self._seen = n["at"]
        return [[n[k] for k in self.SHOWN]], [n["at"]]


class Photometry(Source):
    title, kind = "Photometry", ""

    def begin(self):
        self._last, self._clock = None, Clock()

    def signals(self, e):
        return [Signal(light["name"], "Detector while this light is on, without the dark value", "V") for light in e.lights.entries()]

    def new(self, e):
        with e._lock:
            now, newest = e._at, [seen[-1] if seen else (0, math.nan) for seen in e._seen]
        if newest == self._last or not any(at for at, _ in newest):  # no light has been on yet
            return None
        self._last = newest
        return [[v for _, v in newest]], self._clock([max(at for at, _ in newest) / e.rate], time.perf_counter())


KINDS = {"widefield": Widefield, "twophoton": TwoPhoton, "fiber": Fiber, "miniscope": Miniscope, "ephys": Ephys, "electrodes": Ephys, "behaviour": Behaviour, "vrcontrol": VRControl, "vr": VR,
         "photometry": Photometry}


def of(engine) -> Source | None:
    from ..config import whole_setup
    kind = KINDS.get((engine.cfg.get("rig") or {}).get("engine", "widefield"))
    if kind is None or kind in (Widefield, Miniscope) and not hasattr(engine, "previews"):
        return None
    source, path = kind(engine), Path(engine.cfg.get("_path") or "")
    if whole_setup(path) is not None:  # one of several equal ones: Imaging A
        source.series.title += f" {path.parent.name}"
    return source


# ---------------------------------------------------------------------- which there could be
TITLES = {"imaging": "Imaging", "ephys": "Electrophysiology", "vr": "VR controller", "behaviour": "Behaviour camera"}


def place_of(cfg: dict) -> str:
    """What the computer of this program is called in its setup, or nothing."""
    own = _machines(cfg)[1]
    return own.words if own is not None else ""


def absent(cfg: dict, present) -> list[tuple[str, str]]:
    """(title, the computer that has it, empty: this one) of the sources of this setup that give nothing here. present: kinds of those that do."""
    setup, own = _machines(cfg)
    return [(TITLES[m], "" if machine is own else machine.words) for machine in (setup.machines if setup else ()) for m in machine.modules if m in TITLES and m not in present]


def _machines(cfg: dict) -> tuple:
    from ... import rigs
    from .. import machines
    from ..config import rig_name, setup_id, whole_setup
    path = Path(cfg.get("_path") or "")
    return (machines.find(rigs.setups(), setup_id(whole_setup(path) or path)) if rig_name(cfg) else None) or (None, None)
