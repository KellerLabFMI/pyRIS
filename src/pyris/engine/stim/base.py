"""What the kinds of stimulation have in common: a setting, the usual settings of pulses, and a module that switches a stimulator."""

from __future__ import annotations

from dataclasses import dataclass, fields

from .pattern import Timing
from .precision import STIMULATOR, Need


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
    choices: dict | None = None  # value -> words: a list instead of a number
    start: object = None  # preset, of a module without a Timing
    text: bool = False  # a text instead of a number
    empty: str = ""  # words in place of the lowest value, which means that nothing was entered


START = Field("start_delay_s", "First pulse after", " s", tip="Counted from the start of the recording, or from the trigger")
PULSES = (
    START,
    Field("pulse_ms", "Pulse width", " ms", tip="How long the line is high for each pulse", empty="Not entered"),
    Field("pulses_per_burst", "Pulses per burst", lo=1, hi=1000, decimals=0, tip="1: single pulses at the inter burst frequency"),
    Field("intra_hz", "Intra burst frequency", " Hz", lo=0.001, tip="Pulses within a burst"),
    Field("inter_hz", "Inter burst frequency", " Hz", lo=0.001, tip="Bursts within a train"),
    Field("train_on_s", "Train on", " s", lo=0.001, tip="How long each train of pulses lasts"),
    Field("train_off_s", "Train off", " s", tip="Pause after each train"),
    Field("trains", "Number of trains", lo=1, hi=100000, decimals=0, tip="How many trains are given one after the other, with the pause between them"))


class Module:
    """A TTL signal that switches a stimulator."""
    key = name = ""
    about = ""  # one sentence for the page
    signals = {"trigger": "Trigger line"}  # its output lines, by their key in stim_lines
    # without a trigger line a module is not driven; the others may be left out
    fields: tuple = PULSES
    once = False  # armed for one recording only
    start = {}  # values that differ from those of Timing
    everywhere = True  # False: only on setups that name it in stim_lines
    sensory = False  # True: the animal sees or hears it, so it is on the page Sensory stimuli and not on Stimulation
    board = "pulse_out"  # the kind of device on the auxiliary computer that plays it
    nm = None  # wavelength of its light, if it is always the same
    device: tuple = ()  # Fields of what is connected to its lines, such as mA for one volt. They are kept with the lines and are part of its settings
    row = ""  # what its trigger line is called in a plot, beside the name of the module
    example = ""  # of a line on the auxiliary computer, if only one kind will do

    @property
    def page(self) -> str:
        """The page that has it, for messages."""
        return "Sensory stimuli" if self.sensory else "Stimulation"

    def defaults(self) -> dict:
        known = {f.name: f.default for f in fields(Timing)}
        return {f.key: self.start.get(f.key, known[f.key]) for f in self.fields}

    def timing(self, s: dict) -> Timing:
        whole = {f.name: isinstance(f.default, int) for f in fields(Timing)}
        return Timing(**{k: int(v) if whole[k] else float(v) for k, v in {**self.defaults(), **s}.items() if k in whole})

    def needs(self, s: dict, lines: dict) -> set:
        """The settings that count now; the page hides the others."""
        return {f.key for f in self.fields}

    own_start = False  # True: one of its fields says what starts it, and the page asks only for the trace or the script

    def trigger(self, s: dict, t: dict) -> dict:
        """What starts its pulses (engine/triggers/settings.py). t: what is set for it on the page; a module can have settings of its own for that."""
        return t

    def without_pause(self, s: dict) -> dict:
        """What to change in s when a trigger starts it from now on: no pause before the first pulse, if it is only the preset one."""
        preset = self.defaults().get("start_delay_s")
        return {"start_delay_s": 0.0} if preset and s["start_delay_s"] == preset else {}

    def draws(self, s: dict) -> bool:
        """Its pulses are drawn by chance, with the number `drawn_with` that is then in s: another one for each recording."""
        return False

    def problems(self, s: dict, lines: dict, rate: float) -> list[str]:
        """Why these settings cannot be played; lines: those of its signals that are set."""
        return self.timing(s).problems(rate)

    def refused(self, s: dict, lines: dict) -> list[str]:
        """What is missing or too much for what is connected to its lines. It can be looked at in the plot, but not armed."""
        return []

    def edges(self, s: dict, rate: float) -> dict:
        """signal -> (on, off) in samples after the start trigger."""
        return {"trigger": self.timing(s).ticks(rate)}

    def forms(self, s: dict, rate: float | None = None) -> dict:
        """signal -> ((number of pulses, shape, volts), ...) in turn. Without an entry its pulses are TTL. rate: as in edges(), for a number of pulses that depends on it."""
        return {}

    def one(self, s: dict, rate: float) -> tuple[dict, dict]:
        """(edges, forms) of what one trigger starts, in samples after it."""
        return self.edges(s, rate), self.forms(s, rate)

    def not_with_triggers(self, s: dict) -> str:
        """Why these settings need the start of a recording, or an empty text."""
        return ""

    def line_problem(self, line: str) -> str:
        """Why this module cannot use such a line, or an empty text."""
        return ""

    def note(self, s: dict) -> str:
        """What follows from the settings, for the page."""
        return ""

    def stimulator(self, s: dict) -> tuple[Need, ...]:
        """What it needs beside the board. Only a person can tell whether it is met."""
        return (STIMULATOR,)

    def short(self, s: dict) -> str:
        """The settings in a few words, for a list."""
        t = self.timing(s)
        many = f"{t.pulses_per_burst} pulses at {t.intra_hz:g} Hz, " if t.pulses_per_burst > 1 else ""
        return f"{many}{t.inter_hz:g} Hz, {t.pulse_ms:g} ms, {t.train_on_s:g} s" + (f", {t.trains} trains" if t.trains > 1 else "")

    def one_train(self, s: dict) -> dict:
        """The settings with which it gives one train now, by hand. ValueError: why it gives none like that."""
        return {**s, **{k: v for k, v in (("start_delay_s", 0.0), ("trains", 1), ("blocks", 1)) if k in s}}

    def words(self, s: dict) -> str:
        """The settings, for the file of a recording."""
        return ", ".join(f"{k} {v}" for k, v in s.items())
