"""The sound card of this computer (PortAudio, through sounddevice). The sounds are put into the stream at the sample that belongs to their time, by the clock of the card.

Not yet run with a real card. CHECK with a microphone or a cable to an input of the amplifier: how long after its marker a sound comes, that this is always equally long, and its level at the ear.
"""

from __future__ import annotations

import threading
import time

import numpy as np

from ...engine.person.device import PersonSound

EXTRA = "uv sync --extra person-stimuli"


class SoundCard(PersonSound):
    driver, title = "sound_card", "Sound card of this computer"
    note = "Switch off all sound effects and the sounds of the system for this card, or they are heard too."
    LATE_S = 0.002  # a sound that begins later than planned by more than this is told

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._stream = None
        self._lock = threading.Lock()
        self._wait: list = []  # (number, when, samples), the next one first
        self._now: list = []  # (samples, how many of them were given)
        self._told: list = []
        self._bad = 0
        self._late = 0

    def _library(self):
        try:
            import sounddevice
        except (ImportError, OSError) as error:
            raise RuntimeError(f"The package sounddevice is missing: {EXTRA} ({error})") from None
        return sounddevice

    def open(self) -> str:
        sd = self._library()
        wanted = str(self.cfg["person_stimuli"]["sound"]["device"]).strip()
        try:
            card = sd.query_devices(wanted or None, "output")
            self.rate = int(card["default_samplerate"])
            self._stream = sd.OutputStream(samplerate=self.rate, channels=2, dtype="float32", device=card["index"], latency="low", callback=self._fill)
            self._stream.start()
        except (ValueError, sd.PortAudioError) as error:
            raise RuntimeError(f"no sound card {wanted or 'for sounds'} could be used: {error}") from None
        self.label = f"{card['name']}, {self.rate} Hz"
        return self.label

    def _fill(self, out, frames, times, status) -> None:
        """Called by the card, in a thread of its own."""
        out[:] = 0
        # when the first of these samples is heard, by the clock of this computer
        first = time.perf_counter() + max(0.0, times.outputBufferDacTime - times.currentTime)
        with self._lock:
            self._bad += bool(status)
            while self._wait and self._wait[0][1] < first + frames / self.rate:
                number, at, samples = self._wait.pop(0)
                k = max(0, round((at - first) * self.rate))
                self._late += first - at > self.LATE_S
                if k < frames:
                    self._told.append((number, first + k / self.rate))
                    self._now.append([samples, -k])
                else:  # by rounding
                    self._wait.insert(0, (number, at, samples))
                    break
            for one in self._now:
                samples, given = one
                a = max(0, -given)
                part = samples[max(0, given):max(0, given) + frames - a]
                out[a:a + len(part)] += part
                one[1] = given + frames
            self._now = [x for x in self._now if x[1] < len(x[0])]
        np.clip(out, -1, 1, out=out)

    def give(self, sounds) -> None:
        with self._lock:
            self._wait, self._now, self._told, self._bad, self._late = list(sounds), [], [], 0, 0

    def stop(self) -> None:
        with self._lock:
            self._wait, self._now = [], []

    def told(self) -> list[tuple[int, float]]:
        with self._lock:
            told, self._told = self._told, []
        return told

    def problem(self) -> str:
        with self._lock:
            bad, late, self._bad, self._late = self._bad, self._late, 0, 0
        return "; ".join(([f"The sound card had to wait for the computer {bad} times: sounds have gaps"] if bad else []) + ([f"{late} sounds came late"] if late else []))

    def close(self) -> None:
        self.stop()
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.stop()
            stream.close()
