"""Violet light that marks the neurons that are active at certain moments (photoconversion of CaMPARI2), as in the lab's LabVIEW programs
(photoConversionMasterGUI, cameraControlledLaserStim_photoConversion, read_mouse_sensor_PhotoConversion) and O'Toole, Oyibo and Keller, Neuron 2023,
https://doi.org/10.1016/j.neuron.2023.08.015. The presets are those of the paper: 1 s of light, 50 times at most, two places in turn at 60 Hz.

The light comes at fixed times, which the board plays like the pulses of any module, or at events, a trace or a script (engine/triggers/): these are found in the
inputs of the auxiliary recorder, and its board then plays one stimulus. No devices in here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import Field, Module
from .pattern import Timing

if TYPE_CHECKING:  # see pattern.py
    import numpy as np

TIMES, RUNNING, VISUAL, MISMATCH = "times", "running", "visual", "mismatch"
WHEN = {TIMES: "At fixed times", RUNNING: "Running onset", VISUAL: "Visual onset", MISMATCH: "Mismatch", "trace": "A trace", "script": "Make my own"}
LEAD_S = 0.002  # the mirrors move this long before the light
GALVOS = ("galvo_x", "galvo_y")


class Photoconversion(Module):
    key, name = "photoconversion", "Photoconversion"
    about = "Violet laser light at fixed times, or when the animal starts to run, a visual stimulus begins or the visual flow halts. " \
            "The power is set at the laser."
    everywhere = False
    nm = 405
    own_start = True
    signals = {"trigger": "Laser trigger line", "galvo_x": "Mirror X line", "galvo_y": "Mirror Y line"}
    fields = (
        Field("when", "Light", choices=WHEN, start=TIMES, tip="What starts a stimulus. Events are found in the inputs of the auxiliary recorder"),
        Field("pulse_ms", "Light on", " ms", start=1000.0, tip="Length of one stimulus", empty="Not entered"),
        Field("number", "Number of stimuli", lo=1, hi=10000, decimals=0, start=50, tip="In one recording. With events: not more than these"),
        Field("start_delay_s", "First stimulus after", " s", start=10.0, tip="Counted from the start of the recording. Events before it get no light"),
        Field("gap_s", "Time between stimuli", " s", lo=0.001, start=5.0, tip="From the start of one to the start of the next. With events: at least this"),
        Field("cm_per_v", "Running signal", " cm/V", start=0.0, empty="Not entered", tip="Way of the ball for one volt of the running channel (of a speed signal: cm/s for one "
              "volt). 0: taken from the VR controller, if its ball is calibrated"),
        Field("rise_cm_s", "Speed rises by", " cm/s", lo=0.01, start=1.4, tip="Within 500 ms"),
        Field("rest_cm_s", "After rest below", " cm/s", start=1.0, tip="Speed from 1500 to 500 ms before"),
        Field("below_cm_s", "Only when slower than", " cm/s", start=0.5, tip="Speed of the animal when the visual stimulus begins"),
        Field("above_cm_s", "Only when faster than", " cm/s", start=2.0, tip="Speed of the animal when the visual flow halts"),
        Field("x1_v", "Place 1, X", " V", lo=-5, hi=5, start=0.0, tip="Voltage of the mirror. The light goes to place 1 first"),
        Field("y1_v", "Place 1, Y", " V", lo=-5, hi=5, start=0.0, tip="Voltage of the mirror at this place"),
        Field("x2_v", "Place 2, X", " V", lo=-5, hi=5, start=0.0, tip="Voltage of the mirror at this place"),
        Field("y2_v", "Place 2, Y", " V", lo=-5, hi=5, start=0.0, tip="Voltage of the mirror at this place"),
        Field("sides_hz", "Both places in turn at", " Hz", hi=200, start=60.0, tip="60 Hz: 8.3 ms at each place. 0: only place 1"))
    _shown = {TIMES: (), RUNNING: ("cm_per_v", "rise_cm_s", "rest_cm_s"), VISUAL: ("cm_per_v", "below_cm_s"), MISMATCH: ("cm_per_v", "above_cm_s")}

    def defaults(self):
        return {f.key: f.start for f in self.fields}

    def short(self, s):
        return f"{float(s['pulse_ms']):g} ms, {WHEN[s['when']].lower()}" if s["when"] in WHEN else ""

    def one_train(self, s):
        """One stimulus. The mirrors move before the light."""
        return {**s, "when": TIMES, "number": 1, "start_delay_s": 5 * LEAD_S}

    def needs(self, s, lines):
        mirrors = [f.key for f in self.fields if f.suffix in (" V", " Hz")] if any(g in lines for g in GALVOS) else []
        return {"when", "pulse_ms", "number", "start_delay_s", "gap_s", *self._shown.get(s["when"], ()), *mirrors}

    @staticmethod
    def on_events(s) -> bool:
        return s["when"] != TIMES

    def trigger(self, s, t):
        """Its own settings, which were there before the other modules had triggers."""
        if not self.on_events(s):
            return {**t, "starts": "recording"}
        return {**t, "starts": s["when"], "after_s": s["start_delay_s"], "gap_s": s["gap_s"], "most": s["number"],
                **{k: s[k] for k in ("cm_per_v", "rise_cm_s", "rest_cm_s", "below_cm_s", "above_cm_s")}}

    def without_pause(self, s):
        return {}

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
        if s["when"] in (RUNNING, VISUAL, MISMATCH) and not float(s["cm_per_v"]) > 0:
            out.append("Enter the running signal in cm for one volt, or calibrate the ball in the VR controller.")
        return out

    # ------------------------------------------------------------------ pulses
    def edges(self, s, rate):
        """At fixed times. With events nothing is known before: see one()."""
        if self.on_events(s):
            return {}
        return self._with_mirrors(s, rate, *self.timing(s).ticks(rate))

    def one(self, s, rate):
        """The stimulus that an event starts. The mirrors move at once, the light follows."""
        import numpy as np
        lead = round(LEAD_S * rate)
        return self._with_mirrors(s, rate, np.array([lead]), np.array([lead + round(float(s["pulse_ms"]) / 1000 * rate)])), self.forms(s, rate)

    def _with_mirrors(self, s, rate, on, off):
        steps = self._steps(s, rate, int(off[0] - on[0]))
        a, b = steps[:-1], steps[1:]
        moves = (on[:, None] + a).ravel(), (on[:, None] + b).ravel()
        return {"trigger": (on, off), **dict.fromkeys(GALVOS, moves)}

    @staticmethod
    def _steps(s, rate, length) -> np.ndarray:
        """When the mirrors move, in samples from the start of the light."""
        import numpy as np
        half = rate / float(s["sides_hz"]) / 2 if float(s["sides_hz"]) > 0 else length
        inside = np.rint(np.arange(1, int(np.ceil(length / half - 1e-9))) * half).astype(np.int64)
        return np.concatenate([[-round(LEAD_S * rate)], inside, [length]]).astype(np.int64)

    def forms(self, s, rate=None):
        rate = rate or 10000.0
        places = len(self._steps(s, rate, round(float(s["pulse_ms"]) / 1000 * rate))) - 1
        times = 1 if self.on_events(s) else int(s["number"])
        return {g: tuple((1, "square", float(s[f"{g[-1]}{1 + k % 2}_v"])) for k in range(places)) * times for g in GALVOS}

    def words(self, s):
        shown = self.needs(s, GALVOS)
        return super().words({k: v for k, v in s.items() if k in shown})
