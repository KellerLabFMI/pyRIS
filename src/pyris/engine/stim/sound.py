"""Sounds for the animal: tones and white noise, from a sound card of its own (engine/auxrec/sound_out.py) through an amplifier to a speaker.

As the tonotopy program of the lab in LabVIEW: a list of frequencies, each with the volts that give the wanted level at the ear, edges that rise and fall
as a cosine, several repetitions, in turn or shuffled. A second output gives the slow copy for the auxiliary recorder: a hundredth of the
frequency, and as amplitude the level in dB SPL divided by 10, as its channel TonotopyID describes it.
"""

from __future__ import annotations

import re

import numpy as np

from .base import Field, Module
from .pattern import MOST_PULSES

TONES, NOISE = "tones", "noise"
_NUMBER = re.compile(r"[\s,;]+")


def numbers(text) -> list[float]:
    """"4000, 8000" -> [4000.0, 8000.0]. ValueError with the word that is no number."""
    out = []
    for word in _NUMBER.split(str(text).strip()):
        if word:
            try:
                value = float(word)
            except ValueError:
                value = np.nan
            if not np.isfinite(value):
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
    about = "Tones or white noise from a sound card, through an amplifier to a speaker. The volts of each tone come from the calibration with a microphone."
    signals = {"trigger": "Sound output", "copy": "Copy for the recorder"}
    board = "sound_out"
    fields = (
        Field("what", "Sound", choices={TONES: "Tones", NOISE: "White noise"}, start=TONES),
        Field("hz", "Frequencies (Hz)", text=True, start="4000, 8000, 16000, 32000", tip="One after the other, with commas between them"),
        Field("level_db", "Level", " dB SPL", hi=130, decimals=1, start=0.0, tip="At the ear, as measured with these volts. pyRIS only writes it down and gives it on "
              "the copy for the recorder. 0: not measured"),
        Field("volts", "Peak volts of each", text=True, start="", tip="As many as there are frequencies, or one for all. Those of the calibration at the wanted level"),
        Field("start_delay_s", "First sound after", " s", start=1.0, tip="Counted from the start of the recording (its start trigger)"),
        Field("pulse_ms", "Length of a sound", " ms", start=500.0),
        Field("ramp_ms", "Rise and fall", " ms", start=5.0, tip="The sound begins and ends softly, without a click"),
        Field("gap_s", "Time between sounds", " s", lo=0.001, start=2.0, tip="From the start of one to the start of the next"),
        Field("repeats", "Repetitions", lo=1, hi=10000, decimals=0, start=10, tip="Of the whole list"),
        Field("shuffle", "Shuffle", hi=99999, decimals=0, start=0, tip="0: always in the order of the list. Another number: a new order in each repetition; "
              "the same number gives the same orders again"))

    def defaults(self):
        return {f.key: f.start for f in self.fields}

    def needs(self, s, lines):
        return {f.key for f in self.fields} - ({"hz", "shuffle"} if s["what"] == NOISE else set())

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
        if length * rate < 1:
            out.append("Enter the length of a sound.")
        if float(s["ramp_ms"]) < 0 or 2 * float(s["ramp_ms"]) > float(s["pulse_ms"]):
            out.append("The sound is too short to rise and fall that slowly.")
        if gap <= length:
            out.append("The next sound would begin before this one ends.")
        if float(s["start_delay_s"]) < 0 or int(s["repeats"]) < 1:
            out.append("At least one repetition, not before the start trigger.")
        if int(s["repeats"]) * len(sounds) > MOST_PULSES:
            out.append(f"More than {MOST_PULSES:,} sounds.")
        if lines.get("copy") and not 0 < float(s["level_db"]) <= 100:
            out.append("The copy for the recorder shows the level: enter it, 100 dB at most.")
        return out

    def order(self, s) -> list[tuple[float, float]]:
        """All sounds in turn."""
        sounds, seed = self.sounds(s), int(s["shuffle"])
        rng = np.random.default_rng(seed)
        return [sounds[i] for _ in range(int(s["repeats"])) for i in (rng.permutation(len(sounds)) if seed and s["what"] == TONES else range(len(sounds)))]

    def edges(self, s, rate):
        n = int(s["repeats"]) * len(self.sounds(s))
        on = np.rint((float(s["start_delay_s"]) + np.arange(n) * float(s["gap_s"])) * rate).astype(np.int64)
        off = on + round(float(s["pulse_ms"]) / 1000 * rate)
        return {"trigger": (on, off), "copy": (on, off)}

    def forms(self, s):
        try:
            order, ramp, level = self.order(s), float(s["ramp_ms"]), float(s["level_db"]) / 10
        except ValueError:
            return {}
        return {"trigger": tuple((1, tone(hz, ramp) if hz else noise(ramp), v) for hz, v in order),
                "copy": tuple((1, tone(hz / 100, 0) if hz else "square", level) for hz, _ in order)}
