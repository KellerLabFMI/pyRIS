"""Times of electrical and light pulses: pulses in bursts, bursts in trains.

    train on                      train off
    |||   |||   |||   |||                        |||   |||   ...
    burst: pulses_per_burst pulses at intra_hz; the bursts follow each other at inter_hz

Single pulses at a steady rate are bursts of one pulse. What a pulse looks like (current, polarity, volts) belongs to the module.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, fields
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # numpy is loaded where it is used: the settings are read before the logo is shown
    import numpy as np

MOST_PULSES = 1_000_000


@dataclass(frozen=True)
class Timing:
    start_delay_s: float = 1.0  # from the start trigger to the first pulse
    pulse_ms: float = 1.0  # the whole pulse; of a biphasic one both phases with the gap
    pulses_per_burst: int = 1
    intra_hz: float = 50.0  # pulses within a burst
    inter_hz: float = 5.0  # bursts within a train
    train_on_s: float = 1.0
    train_off_s: float = 0.0
    trains: int = 1

    @property
    def bursts_per_train(self) -> int:
        """A burst that would begin at the end of the train does not belong to it."""
        return max(1, math.ceil(round(self.train_on_s * self.inter_hz, 6)))

    @property
    def burst_s(self) -> float:
        """From the start of the first pulse to the end of the last one."""
        return (self.pulses_per_burst - 1) / self.intra_hz + self.pulse_ms / 1000 if self.pulses_per_burst > 1 else self.pulse_ms / 1000

    def problems(self, rate: float, touching: bool = False) -> list[str]:
        """What makes these times impossible at this number of samples per second, in words. Nothing is made to fit.
        touching: a pulse may begin where the one before ends."""
        values = {f.name: getattr(self, f.name) for f in fields(self)}
        if not all(math.isfinite(v) for v in values.values()):
            return ["A value is not a number."]
        out = []
        if self.start_delay_s < 0:
            out.append("The first pulse would come before the start trigger.")
        if self.pulse_ms <= 0:
            out.append("Enter the length of a pulse.")
        elif self.pulse_ms * rate < 999.999:
            out.append(f"A pulse of {self.pulse_ms:g} ms is shorter than one sample of the board ({1000 / rate:g} ms).")
        elif abs((steps := self.pulse_ms * rate / 1000) - round(steps)) > 1e-3:
            below, above = (f"{1000 * f(steps) / rate:.6g}" for f in (math.floor, math.ceil))
            out.append(f"A pulse of {self.pulse_ms:g} ms is not a whole number of steps of the board ({1000 / rate:.3g} ms). Possible: {below} or {above} ms.")
        if self.trains < 1 or self.pulses_per_burst < 1:
            out.append("At least one train and one pulse per burst.")
        if self.train_on_s <= 0 or self.inter_hz <= 0 or self.train_off_s < 0 or self.pulses_per_burst > 1 and self.intra_hz <= 0:
            out.append("Frequencies and the length of a train have to be above 0.")
        if out:
            return out
        slack = 0.5 / rate if touching else -1e-9
        if self.pulses_per_burst > 1 and self.pulse_ms / 1000 > 1 / self.intra_hz + slack:
            out.append(f"A pulse of {self.pulse_ms:g} ms does not fit into a burst at {self.intra_hz:g} Hz.")
        if self.bursts_per_train > 1 and self.burst_s > 1 / self.inter_hz + slack:
            out.append(f"A burst takes {1000 * self.burst_s:.4g} ms: too long for {self.inter_hz:g} bursts per second.")
        last = (self.bursts_per_train - 1) / self.inter_hz + self.burst_s
        if last > self.train_on_s + 0.5 / rate:
            out.append(f"The last burst would end {1000 * (last - self.train_on_s):.4g} ms after its train.")
        elif self.trains > 1 and last > self.train_on_s + self.train_off_s + slack:
            out.append("Without a pause the last pulse of a train runs into the next train.")
        if self.trains * self.bursts_per_train * self.pulses_per_burst > MOST_PULSES:
            out.append(f"More than {MOST_PULSES:,} pulses.")
        return out

    def onsets(self) -> np.ndarray:
        """Start of every pulse in s after the start trigger."""
        import numpy as np
        trains = np.arange(self.trains) * (self.train_on_s + self.train_off_s)
        bursts = np.arange(self.bursts_per_train) / self.inter_hz
        pulses = np.arange(self.pulses_per_burst) / self.intra_hz if self.pulses_per_burst > 1 else np.zeros(1)
        return self.start_delay_s + (trains[:, None, None] + bursts[None, :, None] + pulses[None, None, :]).ravel()

    def ticks(self, rate: float) -> tuple[np.ndarray, np.ndarray]:
        """(on, off) of every pulse in samples after the start trigger; off is the first sample without it. All have the same length."""
        import numpy as np
        on = np.rint(self.onsets() * rate).astype(np.int64)
        return on, on + int(round(self.pulse_ms / 1000 * rate))
