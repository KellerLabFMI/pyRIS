"""What a simulated amplifier for the EEG of people sends: the electrodes of somebody who sits awake and closes the eyes now and then.

  electrodes  background that is weaker the quicker it is, alpha at 10 Hz at the back of the head, strong while the eyes are closed (EYES_S), blinks at the front, mains at 50 Hz.
              Where an electrode is, its name says (Fp1, O2)
  AUX1, ...   the start trigger, 0 or 5; a light sensor that sees every other stimulus; then a heart beat
  markers     "Stimulus", "S  1" and "S  2" in turn every STIMULUS_S, and at the back a potential that follows them, for the mean response
"""

from __future__ import annotations

import re

import numpy as np

EYES_S = 10.0  # open for so long, then closed for so long
STIMULUS_S = 1.0
BLINK_S = 4.3
ANSWER_UV, ANSWER_S = 12.0, 0.1  # P100 of a checkerboard that reverses


def place(name: str) -> tuple[float, float]:
    """(front, back) of an electrode of the 10-20 system, 0 to 1: how much it sees of the eyes and of the visual cortex."""
    m = re.match(r"[A-Za-z]+", name)
    area = m[0].lower() if m else ""
    back = 1.0 if area.startswith("o") or area.startswith("po") else 0.6 if area.startswith("p") else 0.15
    front = 1.0 if area.startswith("fp") else 0.5 if area.startswith("af") else 0.25 if area.startswith("f") else 0.03
    return front, 0.05 if area.startswith("fp") else back


class Scalp:
    def __init__(self, cfg: dict, inputs: list, rate: float, seed: int):
        self.rate, self.inputs, self.rng = rate, inputs, np.random.default_rng(seed)
        places = [place(str(c["name"])) for c in cfg["channels"]]
        self.front, self.back = (np.array([p[k] for p in places]) for k in (0, 1))
        self.scalp = np.array([kind == "eeg" for kind, _, _ in inputs])
        self._slow = np.zeros(len(inputs))
        self.trigger = cfg["trigger"]["channel"]
        self.names = [c["name"] for c in cfg["channels"]]

    def samples(self, first: int, n: int, high: np.ndarray) -> np.ndarray:
        """float32 [samples x channels]. high: the start trigger."""
        i = first + np.arange(n)
        t = i / self.rate
        out = np.zeros((n, len(self.inputs)))
        keep = np.exp(-2 * np.pi * 1.0 / self.rate)
        steps = self.rng.normal(0, 8 * np.sqrt(1 - keep ** 2), out.shape)
        for k in range(n):  # a few samples at a time
            self._slow = out[k] = keep * self._slow + steps[k]
        closed = t % (2 * EYES_S) >= EYES_S
        alpha = np.where(closed, 25.0, 4.0) * (1 + 0.4 * np.sin(2 * np.pi * 0.3 * t)) * np.sin(2 * np.pi * 10.0 * t)
        blink = np.where(closed, 0.0, 120.0) * np.exp(-((t % BLINK_S - 1.0) / 0.08) ** 2)
        since = t % STIMULUS_S
        answer = ANSWER_UV * np.exp(-((since - ANSWER_S) / 0.02) ** 2)
        out += (alpha + answer)[:, None] * self.back + blink[:, None] * self.front + 2.0 * np.sin(2 * np.pi * 50.0 * t)[:, None]
        out += self.rng.normal(0, 1.0, out.shape)
        for k, (kind, _, number) in enumerate(self.inputs):
            if self.names[k] == self.trigger or kind == "aux" and number == 1:
                out[:, k] = 5.0 * high
            elif kind == "aux" and number == 2:
                out[:, k] = np.floor(t / STIMULUS_S) % 2
            elif kind == "aux":
                out[:, k] = np.exp(-((t % 0.85 - 0.4) / 0.012) ** 2)
        return out.astype(np.float32)

    def markers(self, first: int, n: int) -> list[tuple[int, str, str]]:
        """Of the stimuli that began in these samples."""
        step = self.rate * STIMULUS_S
        a, b = int(np.ceil(first / step)), int(np.ceil((first + n) / step))
        return [(round(k * step), "Stimulus", f"S  {1 + k % 2}") for k in range(a, b)]
