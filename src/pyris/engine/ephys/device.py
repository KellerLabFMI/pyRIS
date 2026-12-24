"""What the patch clamp drivers (drivers/patch/) have in common."""

from __future__ import annotations

import numpy as np

from ..device import Driver


SIMULATED_SCALE = {"mV": 100.0, "pA": 1000.0}  # units per V at the inputs


class PatchBoard(Driver):
    """One board that samples the inputs, gives the command to the amplifier, and gives digital pulses.

    Everything runs on the clock of the inputs: a waveform for the command has one value for each sample. Only the start of a waveform
    or of pulses is given by the program; both then say at which sample the board was. What was really given is recorded with the
    readback channel, and pulses with an input that they are wired to."""

    RANGE = 32000  # numbers for the range of the inputs: the rest up to 32767 is for the little more that a board measures

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        p = cfg["patch"]
        self.rate = float(p["sample_rate_hz"])  # start() puts the rate here that the board really has
        self.block = max(1, round(self.rate * float(p["block_ms"]) / 1000))
        self.step = float(p["range_v"]) / self.RANGE  # V for 1 in the file
        self.label = self.title

    def units_per_volt(self, channel: dict) -> float:
        """At the input, without the gain. A simulated board does not need the sensitivity of the amplifier to be known."""
        value = channel.get("per_volt")
        if value is None:
            if not self.simulated:
                raise RuntimeError(f"Units per volt of the channel {channel['name']} are not entered.")
            value = SIMULATED_SCALE.get(channel["units"], 1.0)
        return float(value)

    def open(self) -> str:
        """Find the board, command to 0 V, start trigger low. Returns its name."""
        raise NotImplementedError

    def start(self) -> None:
        """Start sampling."""
        raise NotImplementedError

    def read(self) -> np.ndarray:
        """The next samples, int16 [samples x channels]; waits for them. An error if any were lost."""
        raise NotImplementedError

    def now(self) -> int:
        """How many samples the board has taken since start()."""
        raise NotImplementedError

    def hold(self, volts: float) -> None:
        """A constant command. Ends a waveform."""
        raise NotImplementedError

    def play(self, volts: np.ndarray, again: bool = False) -> int:
        """Start a waveform for the command, once or again and again, while sampling. Ends one that is running. The last value of it stays.
        Returns the sample at which the board was right after the start."""
        raise NotImplementedError

    def arm(self, output: str, delay_s: float, width_s: float, count: int, frequency_hz: float) -> None:
        """Prepare pulses, so that fire() is quick."""
        raise NotImplementedError

    def fire(self, output: str) -> int:
        """Give the pulses that were prepared. An error if the last ones are still running. Returns the sample as play()."""
        raise NotImplementedError

    def disarm(self) -> None:
        """All pulse outputs low, nothing prepared any more."""
        raise NotImplementedError

    def start_line(self, high: bool) -> None:
        """The start trigger for other programs."""
        raise NotImplementedError

    def leader(self) -> dict | None:
        """Simulated only: in place of the leader's file on the NAS."""
        return None

    def stop(self) -> None:
        """Command to 0 V, pulses low, start trigger low, no sampling. Every step is done, also after one that failed."""
        raise NotImplementedError

    def close(self) -> None:
        self.stop()


def pulse_output(cfg: dict, name: str) -> dict:
    return next(o for o in cfg["pulse_outputs"] if o["name"] == name)


def missing(cfg: dict) -> list[str]:
    """What has to be entered before a real board may be used. Never guessed."""
    out = [] if str(cfg["patch"]["device"]).strip() else ["the name of the board"]
    out += [f"units per volt of the channel {c['name']}" for c in cfg["channels"] if c.get("per_volt") is None]
    out += [f"units per volt of the command ({k})" for k in ("pa_per_v", "mv_per_v") if cfg["command"][k] is None]
    if not cfg["command"]["output"]:
        out.append("the output for the command")
    return out
