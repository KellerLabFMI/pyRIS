"""The kinds of stimulation, one class each. A new one is a class with an entry in MODULES and its lines in settings.py.

A module only knows its lines, what the user can set, and which pulses that gives. Where its line is and whether it is armed is in
control.py; the pulses are played by the engine of the program.
"""

from __future__ import annotations

from dataclasses import replace

from .base import PULSES, START, Field, Module  # noqa: F401
from .current import DirectCurrent, TemporalInterference
from .opto import Opto
from .photoconversion import Photoconversion
from .sound import Sound


class Ect(Module):
    """One shock. The EEG is cut off from the animal around it, so that its amplifier is safe."""
    key, name = "ect", "ECT"
    about = "One trigger for the shock generator. Current and shape of the shock are set at the generator."
    signals = {"trigger": "Trigger line", "eeg_off": "EEG relay line"}
    fields = (replace(START, name="Shock after"), Field("pulse_ms", "Shock duration", " ms", tip="How long the trigger line is high. 0: not entered yet", empty="Not entered"))
    once = True
    start = {"start_delay_s": 10.0, "pulse_ms": 0.0}
    EEG_OFF_S = 0.2  # before and after the shock, as in the lab's LabVIEW program

    def timing(self, s):
        """One pulse, whatever its length."""
        t = super().timing(s)
        return replace(t, train_on_s=t.pulse_ms / 1000, inter_hz=1000 / t.pulse_ms) if t.pulse_ms > 0 else t

    def short(self, s):
        return f"{float(s['pulse_ms']):g} ms after {float(s['start_delay_s']):g} s" if float(s["pulse_ms"]) else "duration not entered"

    def one_train(self, s):
        raise ValueError("A shock is only given in a recording.")

    def problems(self, s, lines, rate):
        out = super().problems(s, lines, rate)
        if lines.get("eeg_off") and self.timing(s).start_delay_s < self.EEG_OFF_S:
            out.append(f"The EEG is disconnected {1000 * self.EEG_OFF_S:g} ms before the shock: start it later than that.")
        return out

    def without_pause(self, s):
        """The EEG is cut off before the shock."""
        return {k: self.EEG_OFF_S for k in super().without_pause(s)}

    def edges(self, s, rate):
        on, off = self.timing(s).ticks(rate)
        room = int(round(self.EEG_OFF_S * rate))
        return {"trigger": (on, off), "eeg_off": ((on - room).clip(0), off + room)}


class Tms(Module):
    key, name = "tms", "TMS"
    about = "One trigger per magnetic pulse. The strength is set at the stimulator."
    start = {"pulse_ms": 1.0, "inter_hz": 1.0, "train_on_s": 10.0}


class Dbs(Module):
    key, name = "dbs", "DBS"
    about = "Triggers for a stimulator of deep brain stimulation. The current is set at the stimulator."
    start = {"pulse_ms": 0.1, "inter_hz": 130.0}


class Transcranial(Module):
    key, name = "transcranial", "Transcranial"
    about = "Triggers for a transcranial stimulator. The current is set at the stimulator."


class Patch(Module):
    """Current or voltage through the pipette, by the program with the amplifier (engine/ephys/). Its protocol is in cfg["protocol"]."""
    key, name = "patch", "Patch clamp"
    about = "Current or voltage through the pipette."
    signals, fields = {}, ()
    everywhere = False


MODULES = {m.key: m for m in (Opto(), Photoconversion(), Ect(), Tms(), Dbs(), Transcranial(), TemporalInterference(), DirectCurrent(), Sound(), Patch())}
