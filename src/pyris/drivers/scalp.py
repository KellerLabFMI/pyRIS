"""What the amplifiers for human EEG have in common, however they are reached (electrodes/brain_flow.py, lsl.py, brainvision_rda.py).

  EEG1, EEG2 ...   its electrodes on the scalp, in the order in which the amplifier sends them, in uV
  AUX1, AUX2 ...   whatever else it sends: analog inputs, movement, pulse, trigger lines

The samples are saved as they come, as floating point numbers. Events come in words, from the amplifier itself or as a marker stream of the Lab Streaming Layer, which programs for
stimuli give. pyRIS only listens to these amplifiers: no current, no impedances, and no setting is changed but those that are entered.

pyRIS is no medical device. The isolation of a person from the mains is a matter of the amplifier and its power supply, not of this program.
"""

from __future__ import annotations

import time

import numpy as np

from .counted import CountedBoard

EXTRA = "uv sync --extra human-eeg"
NO_DATA_S = 5.0  # without a sample for so long: an error. Bluetooth can stand still for a second
RATE_AFTER_S, RATE_OFF = 20.0, 0.05  # so long after the start the rate is looked at once, and may differ by this share


def ten_twenty(*names: str) -> tuple:
    """The channels of a new setup: electrodes with these names."""
    return tuple({"name": n, "input": f"EEG{k}", "units": "uV"} for k, n in enumerate(names, 1))


class ScalpAmplifier(CountedBoard):
    digital = analog = 0
    finds_shunts = False
    source, stream = "Human EEG", "EEG"

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._eeg: list[str] = []  # names of its electrodes, as far as it tells them
        self._aux: list[tuple[str, str]] = []  # name and unit of the others
        self._words: list[str] = []  # what the window says about it
        self._marks: list[tuple[int, str, str]] = []
        self._streams: Markers | None = None

    def about(self) -> dict:
        told = [{"name": n or f"EEG{k}", "input": f"EEG{k}", "units": "uV"} for k, n in enumerate(self._eeg, 1)]
        aux = ", ".join(f"AUX{k}: {n}{f' ({u})' if u else ''}" for k, (n, u) in enumerate(self._aux, 1))
        return {"headstages": [f"{len(self._eeg)} electrodes", *([aux] if aux else []), *self._words, *(self._streams.words if self._streams else [])],
                "channels": [*told, *({"name": n, "input": f"AUX{k}", "units": u or "steps"} for k, (n, u) in enumerate(self._aux, 1))]}

    def _columns(self) -> list[int]:
        """Where each channel is among the electrodes and then the others. RuntimeError if the amplifier does not have it."""
        out = []
        for c, (kind, _, number) in zip(self.cfg["channels"], self.inputs):
            if kind not in ("eeg", "aux"):
                raise RuntimeError(f"Channel {c['name']}: {c['input']} is no input of an amplifier for human EEG. They are EEG1 and so on, and AUX1 and so on.")
            there = len(self._eeg if kind == "eeg" else self._aux)
            if number > there:
                raise RuntimeError(f"Channel {c['name']}: there is no {c['input']}. This amplifier sends {len(self._eeg)} electrodes and {len(self._aux)} other channels. "
                                   "Usual channels, on the page Channels, enters those that there are.")
            out.append(number - 1 + (kind == "aux") * len(self._eeg))
        return out

    def look_at_rate(self) -> None:
        """Once: does it really take so many samples per second? If not, all times would be wrong."""
        now = time.perf_counter()
        if self._since is None and self._taken:
            self._since = now, self._taken
        if not self._looked and self._since is not None and (seconds := now - self._since[0]) > RATE_AFTER_S:
            self._looked, real = True, (self._taken - self._since[1]) / seconds
            if abs(real / self.rate - 1) > RATE_OFF:
                raise RuntimeError(f"The amplifier sends {real:.0f} samples per second, not {self.rate:g}. All times would be wrong.")

    def per_bit(self, channel) -> float:
        return 1.0

    # ------------------------------------------------------------------ events
    def listen_to_markers(self) -> None:
        """With open(): the marker streams that are named in the settings."""
        if name := str(self.cfg["person"]["markers"]).strip():
            self._streams = Markers(name)

    def markers(self) -> list[tuple[int, str, str]]:
        """Those of the streams have the time of a clock: the sample that was taken then."""
        out, self._marks = self._marks, []
        if self._streams is not None:
            out += [(max(0, self.sample_at(at)), kind, text) for at, kind, text in self._streams.read()]
        return out

    def sample_at(self, seconds: float) -> int:
        """The sample that was taken at this time, by time.perf_counter(). As exact as the way of the samples to the computer always takes equally long."""
        return round((seconds - self._first_at) * self.rate)

    def begin(self, first: int | None) -> None:
        super().begin(first)
        self._marks, self._looked, self._since = [], False, None
        if self._streams is not None:
            self._streams.read()  # those from before

    def close(self) -> None:
        self.stop()
        streams, self._streams = self._streams, None
        if streams is not None:
            streams.close()


def library():
    """pylsl, with the library of the Lab Streaming Layer in it."""
    try:
        import pylsl
    except (ImportError, RuntimeError, OSError) as error:
        raise RuntimeError(f"The package pylsl is missing: {EXTRA} ({error})") from None
    return pylsl


def shift(lsl) -> float:
    """time.perf_counter() less the clock of the Lab Streaming Layer. The quickest of some questions counts."""
    best, out = np.inf, 0.0
    for _ in range(5):
        a = time.perf_counter()
        there = lsl.local_clock()
        b = time.perf_counter()
        if b - a < best:
            best, out = b - a, (a + b) / 2 - there
    return out


class Markers:
    """Marker streams: each sample is a text (or a number), with the time at which the program that gives it has sent it. One that goes away is looked for again by the library."""

    FIND_S = 2.0
    MOST = 1000  # at once

    def __init__(self, name: str):
        """name: of the stream, * for all of type Markers. RuntimeError if there is none, because a recording without its events is of no use."""
        lsl = self._lsl = library()
        found = [s for s in lsl.resolve_streams(self.FIND_S) if (s.name() == name or name == "*") and s.nominal_srate() == lsl.IRREGULAR_RATE]
        if not found:
            raise RuntimeError(("There is no marker stream" if name == "*" else f"There is no marker stream called {name}") +
                               ". Start the program for the stimuli first, or empty the field Marker stream in Settings.")
        self._inlets = [(s.name(), lsl.StreamInlet(s, processing_flags=lsl.proc_clocksync)) for s in found]
        for _, inlet in self._inlets:
            inlet.open_stream(timeout=5.0)
        self.words = [f"Markers from {', '.join(n for n, _ in self._inlets)}"]

    def read(self) -> list[tuple[float, str, str]]:
        """(time.perf_counter() of each, name of its stream, text)"""
        out = []
        for name, inlet in self._inlets:
            values, times = inlet.pull_chunk(timeout=0.0, max_samples=self.MOST)
            if times:
                off = shift(self._lsl)
                out += [(t + off, name, " ".join(str(x) for x in v if str(x))) for v, t in zip(values, times)]
        return sorted(out)

    def close(self) -> None:
        for _, inlet in self._inlets:
            inlet.close_stream()


class Outlet:
    """A marker stream that pyRIS gives: the stimuli for a participant, for programs that record on this or another computer."""

    def __init__(self, name: str):
        lsl = self._lsl = library()
        self._outlet = lsl.StreamOutlet(lsl.StreamInfo(name, "Markers", 1, lsl.IRREGULAR_RATE, lsl.cf_string, f"pyRIS {name}"))

    def send(self, text: str, at: float) -> None:
        """at: time.perf_counter() of the event."""
        self._outlet.push_sample([text], at - shift(self._lsl))

    def close(self) -> None:
        self._outlet = None
