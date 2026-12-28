"""Sounds for the animal: tones and white noise, from a sound card of its own (engine/auxrec/sound_out.py) through an amplifier to a speaker.

As the tonotopy program of the lab in LabVIEW: a list of frequencies, each with the volts that give the wanted level at the ear, edges that rise and fall
as a cosine, several repetitions, in turn or shuffled. The recorder gets the same output through a T junction.
"""

from __future__ import annotations

import math
import re
from dataclasses import replace
from itertools import islice
from typing import TYPE_CHECKING

from .base import PULSES, Field, Module
from .pattern import MOST_PULSES, Timing

if TYPE_CHECKING:  # see pattern.py
    import numpy as np

TONES, NOISE = "tones", "noise"
EVEN, TRAINS = "even", "trains"
EVEN_ONLY, TRAINS_ONLY = {"gap_s", "repeats"}, {f.key for f in PULSES[2:]}
_PRESET = {"pulses_per_burst": 1, "intra_hz": 10.0, "inter_hz": 1.0, "train_on_s": 5.0, "train_off_s": 5.0, "trains": 4}
_ABOUT = {"pulses_per_burst": "Sounds per burst", "trains": "Number of trains"}
_NUMBER = re.compile(r"[\s,;]+")


def numbers(text) -> list[float]:
    """"4000, 8000" -> [4000.0, 8000.0]. ValueError with the word that is no number."""
    out = []
    for word in _NUMBER.split(str(text).strip()):
        if word:
            try:
                value = float(word)
            except ValueError:
                value = math.nan
            if not math.isfinite(value):
                raise ValueError(f"{word} is not a number.")
            out.append(value)
    return out


def tone(hz: float, ramp_ms: float) -> str:
    """The shape of a pulse, as it is in the files."""
    return f"tone {hz:g} Hz, ramp {ramp_ms:g} ms"


def noise(ramp_ms: float) -> str:
    return f"noise, ramp {ramp_ms:g} ms"


def waveform(shape: str, volts: float, n: int, rate: float, which: int = 0) -> np.ndarray:
    """All n samples of one sound. which: another noise for each."""
    import numpy as np
    m = re.fullmatch(r"(?:tone ([\d.e+-]+) Hz|noise), ramp ([\d.e+-]+) ms", shape)
    if shape == "square":
        return np.full(n, volts)
    if not m:
        raise ValueError(f"There is no sound {shape}.")
    y = np.sin(2 * np.pi * float(m[1]) / rate * np.arange(n)) if m[1] else np.random.default_rng(which).uniform(-1, 1, n)
    k = min(n // 2, round(float(m[2]) / 1000 * rate))
    if k:
        edge = np.sin(np.pi / 2 * np.arange(k) / k) ** 2
        y[:k] *= edge
        y[n - k:] *= edge[::-1]
    return volts * y


class Sound(Module):
    key, name = "sound", "Sound"
    sensory = True
    about = "Tones or white noise from a sound card, through an amplifier to a speaker. The volts of each tone come from the calibration with a microphone."
    signals = {"trigger": "Sound output"}
    board = "sound_out"
    fields = (
        Field("timed", "Timing", choices={EVEN: "At equal intervals", TRAINS: "Bursts and trains"}, start=EVEN,
              tip="At equal intervals: the list, one sound after the other. Bursts and trains: every train has the next sound of the list"),
        Field("what", "Sound", choices={TONES: "Tones", NOISE: "White noise"}, start=TONES,
              tip="Pure tones of the frequencies below, or noise with all frequencies"),
        Field("hz", "Frequencies (Hz)", text=True, start="4000, 8000, 16000, 32000", tip="One after the other, with commas between them"),
        Field("level_db", "Level", " dB SPL", hi=130, decimals=1, start=0.0, tip="At the ear, as measured with these volts. pyRIS only writes it down. 0: not measured"),
        Field("volts", "Peak volts of each", text=True, start="", tip="As many as there are frequencies, or one for all. Those of the calibration at the wanted level"),
        Field("start_delay_s", "First sound after", " s", start=1.0, tip="Counted from the start of the recording (its start trigger)"),
        Field("pulse_ms", "Length of a sound", " ms", start=500.0, empty="Not entered", tip="Of each sound, with its rise and fall"),
        Field("ramp_ms", "Rise and fall", " ms", start=5.0, tip="The sound begins and ends softly, without a click"),
        Field("gap_s", "Time between sounds", " s", lo=0.001, start=2.0, tip="From the start of one to the start of the next"),
        Field("repeats", "Repetitions", lo=1, hi=10000, decimals=0, start=10, tip="Of the whole list"),
        *(replace(f, name=_ABOUT.get(f.key, f.name), tip=f.tip.replace("pulses", "sounds").replace("Pulses", "Sounds"), start=_PRESET[f.key]) for f in PULSES[2:]),
        Field("shuffle", "Shuffle", hi=99999, decimals=0, start=0, tip="0: always in the order of the list. Another number: a new order each time the list is through; "
              "the same number gives the same orders again"))

    def defaults(self):
        return {f.key: f.start for f in self.fields}

    def needs(self, s, lines):
        return {f.key for f in self.fields} - ({"hz", "shuffle"} if s["what"] == NOISE else set()) - (EVEN_ONLY if s["timed"] == TRAINS else TRAINS_ONLY)

    def timing(self, s) -> Timing:
        """Of bursts and trains."""
        return Timing(**{f.key: (int if f.decimals == 0 else float)(s[f.key]) for f in PULSES})

    def words(self, s):
        shown = self.needs(s, {})
        return super().words({k: str(v).replace(", ", " ") for k, v in s.items() if k in shown})

    def sounds(self, s) -> list[tuple[float, float]]:
        """(Hz, volts) of the list; 0 Hz: noise. ValueError if the texts are wrong."""
        hz, volts = [0.0] if s["what"] == NOISE else numbers(s["hz"]), numbers(s["volts"])
        if not hz:
            raise ValueError("Enter the frequencies.")
        if not volts:
            raise ValueError("Enter the volts: they come from the calibration of the speaker.")
        if len(volts) not in (1, len(hz)):
            raise ValueError(f"{len(hz)} sound{'s' * (len(hz) > 1)}, but {len(volts)} values of volts.")
        return list(zip(hz, volts * len(hz) if len(volts) == 1 else volts))

    def problems(self, s, lines, rate):
        s = {**self.defaults(), **s}
        if s["what"] not in (TONES, NOISE):
            return [f"There is no sound {s['what']}."]
        if s["timed"] not in (EVEN, TRAINS):
            return [f"There is no timing {s['timed']}."]
        try:
            sounds = self.sounds(s)
        except ValueError as error:
            return [str(error)]
        out = []
        if any(v <= 0 for _, v in sounds):
            out.append("The volts have to be above 0.")
        if any(hz < 20 for hz, _ in sounds if s["what"] == TONES):
            out.append("A tone has at least 20 Hz.")
        length, gap = float(s["pulse_ms"]) / 1000, float(s["gap_s"])
        if float(s["ramp_ms"]) < 0 or 2 * float(s["ramp_ms"]) > float(s["pulse_ms"]) > 0:
            out.append("The sound is too short to rise and fall that slowly.")
        if s["timed"] == TRAINS:
            return out + self.timing(s).problems(rate)
        if length * rate < 1:
            out.append("Enter the length of a sound.")
        if gap <= length:
            out.append("The next sound would begin before this one ends.")
        if float(s["start_delay_s"]) < 0 or int(s["repeats"]) < 1:
            out.append("At least one repetition, not before the start trigger.")
        if int(s["repeats"]) * len(sounds) > MOST_PULSES:
            out.append(f"More than {MOST_PULSES:,} sounds.")
        return out

    def order(self, s) -> list[tuple[float, float]]:
        """The sounds in turn: each one at equal intervals, or that of each train. The list begins again when it is through."""
        import numpy as np
        sounds, seed = self.sounds(s), int(s["shuffle"])
        n = int(s["trains"]) if s["timed"] == TRAINS else int(s["repeats"]) * len(sounds)

        def turns():
            rng = np.random.default_rng(seed)
            while True:
                yield from rng.permutation(len(sounds)) if seed and s["what"] == TONES else range(len(sounds))
        return [sounds[i] for i in islice(turns(), n)]

    def edges(self, s, rate):
        if s["timed"] == TRAINS:
            return {"trigger": self.timing(s).ticks(rate)}
        import numpy as np
        n = int(s["repeats"]) * len(self.sounds(s))
        on = np.rint((float(s["start_delay_s"]) + np.arange(n) * float(s["gap_s"])) * rate).astype(np.int64)
        off = on + round(float(s["pulse_ms"]) / 1000 * rate)
        return {"trigger": (on, off)}

    def forms(self, s, rate=None):
        try:
            order, ramp = self.order(s), float(s["ramp_ms"])
        except ValueError:
            return {}
        t = self.timing(s)
        each = t.bursts_per_train * t.pulses_per_burst if s["timed"] == TRAINS else 1
        return {"trigger": tuple((each, tone(hz, ramp) if hz else noise(ramp), v) for hz, v in order)}
