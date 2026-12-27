"""Any amplifier whose program gives a stream of the Lab Streaming Layer (labstreaminglayer.org), through pylsl (MIT licence).

That are most amplifiers for the EEG of people: the makers' own programs or those of the Lab Streaming Layer give streams for Brain Products, BioSemi, ANT Neuro, g.tec, EGI, Neuroscan,
TMSi, NeurOne, Neuroelectrics, mBrainTrain, Cognionics, Wearable Sensing, Emotiv, Mentalab, Bitbrain, OpenBCI, Muse and others. That program has to run, on this computer or on
another one in the same network.

The names and units of the channels are taken from the description of the stream. Channels that it calls EEG are EEG1, EEG2 and so on; the others are AUX1 and so on. If it does not
say what they are, all are electrodes.

Every sample has a time, corrected for the clock of the other computer. A stream has no numbers, so what is missing is seen by a gap between two times.

Not yet run with a real amplifier. CHECK there:
  - the same signal recorded by the maker's program and by pyRIS: size, sign, order of the channels
  - a pulse at the trigger input of the amplifier, and a marker sent at the same moment: how many ms between them, and whether it is always the same
  - an hour with all channels: no lost samples
  - the program of the maker ended while listening, and started again
"""

from __future__ import annotations

import time

import numpy as np

from ...engine.ephys.settings import LSL_UNITS
from ..scalp import NO_DATA_S, ScalpAmplifier, library, shift, ten_twenty

FIND_S, OPENS_S = 5.0, 10.0
GAP_S = 0.5  # times jump by less than this without anything being lost: many samples come at once
BUFFER_S = 60
MICROVOLTS = {"microvolts": "uV", "microvolt": "uV", "uv": "uV", "µv": "uV", "μv": "uV", "millivolts": "mV", "millivolt": "mV", "mv": "mV", "volts": "V", "volt": "V", "v": "V"}
MOST = 4096  # samples that are taken at once


class Lsl(ScalpAmplifier):
    driver, title = "lsl", "Lab Streaming Layer"
    note = ("Start the program of the amplifier first, and let it stream. The names of the electrodes come from the stream: Usual channels on the page Channels takes them over. "
            "pyRIS records only, through any amplifier for people.")
    channels = ten_twenty("Fp1", "Fp2", "C3", "C4", "P3", "P4", "O1", "O2")

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.wish = cfg["lsl"]
        self._inlet = None

    def open(self) -> str:
        lsl = self._lsl = library()
        try:
            return self._open(lsl)
        except BaseException:
            self.close()
            raise

    def _open(self, lsl) -> str:
        info = self._find(lsl)
        if not info.nominal_srate():
            raise RuntimeError(f"The stream {info.name()} has no sampling rate. A marker stream is entered at Marker stream.")
        if info.channel_format() == lsl.cf_string:
            raise RuntimeError(f"The stream {info.name()} has texts, not signals.")
        self.rate = float(info.nominal_srate())
        # recover: a stream that comes back under another number would go on without anybody knowing. pyRIS connects anew itself
        self._inlet = lsl.StreamInlet(info, max_buflen=BUFFER_S, recover=False, processing_flags=lsl.proc_clocksync | lsl.proc_dejitter | lsl.proc_monotonize)
        info = self._inlet.info(timeout=OPENS_S)
        self._describe(info)
        if info.channel_format() in (lsl.cf_double64, lsl.cf_int32, getattr(lsl, "cf_int64", None)):
            self._words.append("the stream has more digits than the file: about 7 are kept")
        self.label = f"{info.name()} at {info.hostname()}, {self.rate:g} Hz"
        self.check_identity(self.label)
        self.listen_to_markers()
        return self.label

    def _find(self, lsl):
        name, source = str(self.wish["stream"]).strip(), str(self.wish["source_id"]).strip()
        found = [s for s in (lsl.resolve_byprop("name", name, 1, FIND_S) if name else lsl.resolve_byprop("type", "EEG", 1, FIND_S)) if source in ("", s.source_id())]
        if not found:
            raise RuntimeError(f"There is no stream {name}." if name else "There is no stream of type EEG. Start the program of the amplifier and let it stream, or enter the name of the stream in Settings.")
        if len(found) > 1:
            raise RuntimeError(f"There are several streams: {', '.join(f'{s.name()} (source {s.source_id()}) at {s.hostname()}' for s in found)}. Enter which one in Settings.")
        return found[0]

    def _describe(self, info) -> None:
        """What each channel is. _order: its place in the stream, the electrodes first; _factors: to uV."""
        at, told = info.desc().child("channels").child("channel"), []
        for _ in range(info.channel_count()):
            told.append(tuple(at.child_value(k).strip() for k in ("label", "type", "unit")))  # empty texts if there is no description
            at = at.next_sibling("channel")
        scalp = [k for k, (_, kind, _) in enumerate(told) if kind.upper() == "EEG"] or [k for k, (_, kind, _) in enumerate(told) if not kind]
        others = [k for k in range(len(told)) if k not in scalp]
        self._order = scalp + others
        self._eeg, self._aux = [told[k][0] for k in scalp], [(told[k][0] or f"channel {k + 1}", told[k][2]) for k in others]
        wish, factors, unsaid = self.wish["unit"], [], False
        for k in scalp:
            unit = MICROVOLTS.get(told[k][2].lower(), "")
            if told[k][2] and not unit and not wish:
                raise RuntimeError(f"The stream says that its electrodes are in {told[k][2]}. Enter in Settings what that is: uV, mV or V.")
            unsaid |= not unit and not wish
            factors.append(LSL_UNITS[wish or unit])
        if unsaid:
            self._words.append("the stream does not say its unit, µV is taken: compare the size of the signals")
        self._factors = factors + [1.0] * len(others)

    # ------------------------------------------------------------------ samples
    def start(self) -> None:
        chosen = self._columns()
        self._take = np.array([self._order[k] for k in chosen], int)
        self._scale = np.array([self._factors[k] for k in chosen], np.float32)
        self._inlet.open_stream(timeout=OPENS_S)
        self._inlet.flush()
        self._last_time = None
        self.begin(first=0)

    def read(self) -> np.ndarray:
        want, got, times, until = self.due(self.now() - self._taken), [], [], time.monotonic() + NO_DATA_S
        while len(times) < want:
            try:
                block, at = self._inlet.pull_chunk(timeout=min(0.2, 1 / self.rate), max_samples=max(1, min(MOST, want - len(times))))
            except self._lsl.LostError:
                raise RuntimeError("The stream has ended.") from None
            if at:
                got.append(np.asarray(block, np.float64))
                times += at
                until = time.monotonic() + NO_DATA_S
            elif time.monotonic() > until:
                raise RuntimeError("No samples come from the stream any more.")
        samples = (np.concatenate(got)[:, self._take] * self._scale).astype(np.float32)
        out = self.in_order(self._numbers(np.array(times)), samples)
        self._at_last = self._taken - 1, times[-1]
        self.look_at_rate()
        return out

    def _numbers(self, times: np.ndarray) -> np.ndarray:
        """Counted one after the other, but for a gap in time."""
        steps = np.diff(times, prepend=times[0] - 1 / self.rate if self._last_time is None else self._last_time)
        self._last_time = times[-1]
        gap = steps > GAP_S + 1 / self.rate
        return self._next - 1 + np.cumsum(np.where(gap, np.maximum(1, np.rint(steps * self.rate)), 1).astype(np.int64))

    def sample_at(self, seconds: float) -> int:
        """Samples and markers have times of the same clock."""
        number, at = self._at_last
        return number + round((seconds - shift(self._lsl) - at) * self.rate)

    def stop(self) -> None:
        self.ended()
        if self._inlet is not None:
            self._inlet.close_stream()

    def close(self) -> None:
        super().close()
        self._inlet = None
