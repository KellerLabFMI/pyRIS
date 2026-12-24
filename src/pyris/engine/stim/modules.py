"""The kinds of stimulation, one class each. A new one is a class with an entry in MODULES and its lines in settings.py.

A module only knows its lines, what the user can set, and which pulses that gives. Where its line is and whether it is armed is in
control.py; the pulses are played by the engine of the program.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace

import numpy as np

from .pattern import Timing


@dataclass(frozen=True)
class Field:
    """One setting, for the page."""
    key: str
    name: str
    suffix: str = ""
    lo: float = 0.0
    hi: float = 1e5
    decimals: int = 3  # 0: a whole number
    tip: str = ""


START = Field("start_delay_s", "First pulse after", " s", tip="Counted from the start of the recording (its start trigger)")
PULSES = (
    START,
    Field("pulse_ms", "Pulse width", " ms", tip="How long the line is high for each pulse"),
    Field("pulses_per_burst", "Pulses per burst", lo=1, hi=1000, decimals=0, tip="1: single pulses at the inter burst frequency"),
    Field("intra_hz", "Intra burst frequency", " Hz", lo=0.001, tip="Pulses within a burst"),
    Field("inter_hz", "Inter burst frequency", " Hz", lo=0.001, tip="Bursts within a train"),
    Field("train_on_s", "Train on", " s", lo=0.001),
    Field("train_off_s", "Train off", " s", tip="Pause after each train"),
    Field("trains", "Number of trains", lo=1, hi=100000, decimals=0))


class Module:
    """A TTL signal that switches a stimulator."""
    key = name = ""
    about = ""  # one sentence for the page
    signals = {"trigger": "Trigger line"}  # its output lines, by their key in stim_lines
    # without a trigger line a module is not driven; the others may be left out
    fields: tuple = PULSES
    once = False  # armed for one recording only
    anywhere = True  # its stimulator can be moved to any setup. False: only on setups that say that they have it
    start = {}  # values that differ from those of Timing

    def defaults(self) -> dict:
        known = {f.name: f.default for f in fields(Timing)}
        return {f.key: self.start.get(f.key, known[f.key]) for f in self.fields}

    def timing(self, s: dict) -> Timing:
        whole = {f.name for f in fields(Timing) if isinstance(f.default, int)}
        return Timing(**{k: int(v) if k in whole else float(v) for k, v in {**self.defaults(), **s}.items()})

    def problems(self, s: dict, lines: dict, rate: float) -> list[str]:
        """Why these settings cannot be played; lines: those of its signals that are set."""
        return self.timing(s).problems(rate)

    def edges(self, s: dict, rate: float) -> dict:
        """signal -> (on, off) in samples after the start trigger."""
        return {"trigger": self.timing(s).ticks(rate)}

    def forms(self, s: dict) -> dict:
        """signal -> ((number of pulses, shape, volts), ...) in turn. Without an entry its pulses are TTL."""
        return {}

    def line_problem(self, line: str) -> str:
        """Why this module cannot use such a line, or an empty text."""
        return ""

    def words(self, s: dict) -> str:
        """The settings, for the file of a recording."""
        return ", ".join(f"{k} {v}" for k, v in s.items())


class Opto(Module):
    """On the imaging computer it has a page of its own (targets, laser power). On an auxiliary computer it is a line with pulses."""
    key, name = "opto", "Opto"
    about = "Pulses for the optogenetic laser. Its power is set at the laser."
    start = {"pulse_ms": 5.0, "inter_hz": 20.0}
    anywhere = False


class Ect(Module):
    """One shock. The EEG is cut off from the animal around it, so that its amplifier is safe."""
    key, name = "ect", "ECT"
    about = "One trigger for the shock generator. Current and shape of the shock are set at the generator."
    signals = {"trigger": "Trigger line", "eeg_off": "EEG relay line"}
    fields = (replace(START, name="Shock after"), Field("pulse_ms", "Shock duration", " ms", tip="How long the trigger line is high. 0: not entered yet"))
    once = True
    start = {"start_delay_s": 10.0, "pulse_ms": 0.0}
    EEG_OFF_S = 0.2  # before and after the shock, as in the lab's LabVIEW program

    def timing(self, s):
        """One pulse, whatever its length."""
        t = super().timing(s)
        return replace(t, train_on_s=t.pulse_ms / 1000, inter_hz=1000 / t.pulse_ms) if t.pulse_ms > 0 else t

    def problems(self, s, lines, rate):
        out = super().problems(s, lines, rate)
        if lines.get("eeg_off") and self.timing(s).start_delay_s < self.EEG_OFF_S:
            out.append(f"The EEG is disconnected {1000 * self.EEG_OFF_S:g} ms before the shock: start it later than that.")
        return out

    def edges(self, s, rate):
        on, off = self.timing(s).ticks(rate)
        room = int(round(self.EEG_OFF_S * rate))
        return {"trigger": (on, off), "eeg_off": (np.maximum(0, on - room), off + room)}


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
    anywhere = False


MODULES = {m.key: m for m in (Opto(), Ect(), Tms(), Dbs(), Transcranial(), Patch())}
