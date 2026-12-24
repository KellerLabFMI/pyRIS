"""Violet light that marks the neurons that are active at certain moments (photoconversion of CaMPARI2), as in the lab's LabVIEW programs
(photoConversionMasterGUI, cameraControlledLaserStim_photoConversion, read_mouse_sensor_PhotoConversion) and O'Toole, Oyibo and Keller, Neuron 2023,
https://doi.org/10.1016/j.neuron.2023.08.015. The presets are those of the paper: 1 s of light, 50 times at most, two places in turn at 60 Hz.

The light comes at fixed times, which the board plays like the pulses of any module, or at events: Events finds them in the inputs of the
auxiliary recorder, and its board then plays one stimulus. No devices in here.
"""

from __future__ import annotations

import numpy as np

from .base import Field, Module
from .pattern import Timing

TIMES, RUNNING, VISUAL, MISMATCH = "times", "running", "visual", "mismatch"
WHEN = {TIMES: "At fixed times", RUNNING: "Running onset", VISUAL: "Visual onset", MISMATCH: "Mismatch"}
LEAD_S = 0.002  # the mirrors move this long before the light
GALVOS = ("galvo_x", "galvo_y")


class Photoconversion(Module):
    key, name = "photoconversion", "Photoconversion"
    about = "Violet laser light at fixed times, or when the mouse starts to run, a visual stimulus begins or the visual flow halts. " \
            "The power is set at the laser."
    everywhere = False
    nm = 405
    signals = {"trigger": "Laser trigger line", "galvo_x": "Mirror X line", "galvo_y": "Mirror Y line"}
    fields = (
        Field("when", "Light", choices=WHEN, start=TIMES, tip="What starts a stimulus. Events are found in the inputs of the auxiliary recorder"),
        Field("pulse_ms", "Light on", " ms", start=1000.0, tip="Length of one stimulus"),
        Field("number", "Number of stimuli", lo=1, hi=10000, decimals=0, start=50, tip="In one recording. With events: not more than these"),
        Field("start_delay_s", "First stimulus after", " s", start=10.0, tip="Counted from the start of the recording. Events before it get no light"),
        Field("gap_s", "Time between stimuli", " s", lo=0.001, start=5.0, tip="From the start of one to the start of the next. With events: at least this"),
        Field("cm_per_v", "Running signal", " cm/V", start=0.0, tip="Way of the ball for one volt of the running channel (of a speed signal: cm/s for one "
              "volt). 0: taken from the VR controller, if its ball is calibrated"),
        Field("rise_cm_s", "Speed rises by", " cm/s", lo=0.01, start=1.4, tip="Within 500 ms"),
        Field("rest_cm_s", "After rest below", " cm/s", start=1.0, tip="Speed from 1500 to 500 ms before"),
        Field("below_cm_s", "Only when slower than", " cm/s", start=0.5, tip="Speed of the mouse when the visual stimulus begins"),
        Field("above_cm_s", "Only when faster than", " cm/s", start=2.0, tip="Speed of the mouse when the visual flow halts"),
        Field("x1_v", "Place 1, X", " V", lo=-5, hi=5, start=0.0, tip="Voltage of the mirror. The light goes to place 1 first"),
        Field("y1_v", "Place 1, Y", " V", lo=-5, hi=5, start=0.0),
        Field("x2_v", "Place 2, X", " V", lo=-5, hi=5, start=0.0),
        Field("y2_v", "Place 2, Y", " V", lo=-5, hi=5, start=0.0),
        Field("sides_hz", "Both places in turn at", " Hz", hi=200, start=60.0, tip="60 Hz: 8.3 ms at each place. 0: only place 1"))
    _shown = {TIMES: (), RUNNING: ("cm_per_v", "rise_cm_s", "rest_cm_s"), VISUAL: ("cm_per_v", "below_cm_s"), MISMATCH: ("cm_per_v", "above_cm_s")}

    def defaults(self):
        return {f.key: f.start for f in self.fields}

    def needs(self, s, lines):
        mirrors = [f.key for f in self.fields if f.suffix in (" V", " Hz")] if any(g in lines for g in GALVOS) else []
        return {"when", "pulse_ms", "number", "start_delay_s", "gap_s", *self._shown.get(s["when"], ()), *mirrors}

    def on_events(self, s):
        return s["when"] != TIMES

    def timing(self, s) -> Timing:
        """All stimuli at fixed times: one train."""
        return Timing(start_delay_s=float(s["start_delay_s"]), pulse_ms=float(s["pulse_ms"]), inter_hz=1 / float(s["gap_s"]),
                      train_on_s=int(s["number"]) * float(s["gap_s"]))

    def problems(self, s, lines, rate):
        s = {**self.defaults(), **s}
        if s["when"] not in WHEN:
            return [f"There is no {s['when']} for the light to begin at."]
        if not float(s["gap_s"]) > 0:
            return ["The time between stimuli has to be above 0."]
        if float(s["pulse_ms"]) / 1000 + LEAD_S >= float(s["gap_s"]):
            return ["The next stimulus would begin before the light is off: more time between stimuli, or shorter light."]
        out = self.timing(s).problems(rate)
        mirrors = [g for g in GALVOS if g in lines]
        if mirrors:
            if len(mirrors) == 1:
                out.append("Both mirrors need a line, or none.")
            if any(not lines[g].split("/")[-1].lower().startswith("ao") for g in mirrors):
                out.append("The lines of the mirrors have to be analog outputs, for example Dev1/ao0.")
            if any(abs(float(s[k])) > 5 for k in ("x1_v", "y1_v", "x2_v", "y2_v")):
                out.append("The mirrors get 5 V at most.")
            if float(s["sides_hz"]) < 0 or float(s["sides_hz"]) > 200:
                out.append("The places can be changed 200 times per second at most.")
            if float(s["start_delay_s"]) < LEAD_S and not self.on_events(s):
                out.append(f"The mirrors move {1000 * LEAD_S:g} ms before the light: start later than that.")
        if self.on_events(s) and not float(s["cm_per_v"]) > 0:
            out.append("Enter the running signal in cm for one volt, or calibrate the ball in the VR controller.")
        return out

    # ------------------------------------------------------------------ pulses
    def edges(self, s, rate):
        """At fixed times. With events nothing is known before: see one()."""
        if self.on_events(s):
            return {}
        return self._with_mirrors(s, rate, *self.timing(s).ticks(rate))

    def one(self, s, rate) -> dict:
        """The stimulus that an event starts. The mirrors move at once, the light follows."""
        lead = round(LEAD_S * rate)
        return self._with_mirrors(s, rate, np.array([lead]), np.array([lead + round(float(s["pulse_ms"]) / 1000 * rate)]))

    def _with_mirrors(self, s, rate, on, off):
        steps = self._steps(s, rate, int(off[0] - on[0]))
        a, b = steps[:-1], steps[1:]
        moves = (on[:, None] + a).ravel(), (on[:, None] + b).ravel()
        return {"trigger": (on, off), **dict.fromkeys(GALVOS, moves)}

    @staticmethod
    def _steps(s, rate, length) -> np.ndarray:
        """When the mirrors move, in samples from the start of the light."""
        half = rate / float(s["sides_hz"]) / 2 if float(s["sides_hz"]) > 0 else length
        inside = np.rint(np.arange(1, int(np.ceil(length / half - 1e-9))) * half).astype(np.int64)
        return np.concatenate([[-round(LEAD_S * rate)], inside, [length]]).astype(np.int64)

    def forms(self, s, rate=10000.0):
        places = len(self._steps(s, rate, round(float(s["pulse_ms"]) / 1000 * rate))) - 1
        times = 1 if self.on_events(s) else int(s["number"])
        return {g: tuple((1, "square", float(s[f"{g[-1]}{1 + k % 2}_v"])) for k in range(places)) * times for g in GALVOS}

    def words(self, s):
        shown = self.needs(s, GALVOS)
        return super().words({k: v for k, v in s.items() if k in shown})

    # ------------------------------------------------------------------ events
    def event_problems(self, s, cfg) -> list[str]:
        """What is missing at the inputs, for light at events. cfg: of the auxiliary recorder, section `events`."""
        names = [c["name"] for c in cfg["channels"]]
        out = []
        for what in (RUNNING,) if s["when"] == RUNNING else (RUNNING, s["when"]):
            channel = str(cfg["events"][what]["channel"]).strip()
            words = {RUNNING: "running signal", VISUAL: "visual stimulus", MISMATCH: "halt of the visual flow"}[what]
            if not channel:
                out.append(f"The input with the {words} is not known (events.{what}.channel in the settings of this setup).")
            elif channel not in names:
                out.append(f"There is no input {channel}, which should have the {words}.")
        if cfg["events"][RUNNING]["gives"] not in ("position", "speed"):
            out.append("events.running.gives has to be position or speed.")
        return out


class Events:
    """Finds the events in the inputs, block by block, each at the sample at which it is certain."""

    SPEED_S = 0.1  # the speed is the way in this time
    RISE_S = 0.5  # running onset: speed now against this long ago ...
    REST_S = 1.0  # ... and rest for this long before that
    HOLD_S = 0.005  # a signal has to stay that long: not a glitch, not the passage to a higher level
    WRAP_V = 20.0  # a position goes from 10 to -10 V

    def __init__(self, s: dict, cfg: dict, rate: float):
        names = [c["name"] for c in cfg["channels"]]
        e = cfg["events"]
        self.s, self.when, self.rate = s, s["when"], rate
        self.run = names.index(e[RUNNING]["channel"])
        self.position = e[RUNNING]["gives"] == "position"
        if self.when != RUNNING:
            self.signal = names.index(e[self.when]["channel"])
            self.band = float(e[self.when]["from_v"]), float(e[self.when]["to_v"])
        self.w, self.rise, self.rest = (round(t * rate) for t in (self.SPEED_S, self.RISE_S, self.REST_S))
        self.hold = max(1, round(self.HOLD_S * rate))
        self.path = np.full(self.w + self.rise + self.rest + 1, np.nan)  # in cm; not a number: before the start
        self.inside = np.ones(self.hold, bool)  # a signal that is there already at the start is no event
        self.last = None
        self.was = True

    def _way(self, v) -> np.ndarray:
        if not self.position:
            return v / self.rate
        d = np.diff(v, prepend=v[0] if self.last is None else self.last)
        self.last = v[-1]
        return d - self.WRAP_V * np.round(d / self.WRAP_V)

    def feed(self, block: np.ndarray) -> np.ndarray:
        """block: volts, [samples x channels]. Returns the samples of this block at which there is an event."""
        n = len(block)
        if not n:
            return np.zeros(0, int)
        start = self.path[-1] if np.isfinite(self.path[-1]) else 0.0
        way = np.cumsum(self._way(block[:, self.run])) * float(self.s["cm_per_v"])
        path = np.concatenate([self.path, start + way])
        keep = len(self.path)
        self.path = path[-keep:]
        speed = np.abs(path[self.w:] - path[:-self.w]) / self.SPEED_S  # its last n samples belong to the block
        now = speed[-n:]
        if self.when == RUNNING:
            moved = np.concatenate([[0], np.cumsum(~(speed <= float(self.s["rest_cm_s"])))])
            end = len(speed) - n + np.arange(n) - self.rise
            there = now - speed[end] >= float(self.s["rise_cm_s"])
            there &= moved[end + 1] == moved[end + 1 - self.rest]
        else:
            v = block[:, self.signal]
            inside = np.concatenate([self.inside, (v >= self.band[0]) & (v <= self.band[1])])
            self.inside = inside[-self.hold:]
            many = np.concatenate([[0], np.cumsum(inside)])
            there = (many[self.hold + 1:] - many[1:-self.hold]) == self.hold
        new = there & ~np.concatenate([[self.was], there[:-1]])
        self.was = bool(there[-1])
        if self.when == VISUAL:
            new &= now < float(self.s["below_cm_s"])
        elif self.when == MISMATCH:
            new &= now > float(self.s["above_cm_s"])
        return np.flatnonzero(new)
