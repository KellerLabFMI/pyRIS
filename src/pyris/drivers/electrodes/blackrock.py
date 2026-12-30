"""Neural signal processors of Blackrock Neurotech: Cerebus and NeuroPort (legacy NSP), Gemini NSP and Gemini Hubs, over the network.

Through pycbsdk (github.com/CerebusOSS/CereLink, BSD-2-Clause), which talks to the instrument itself; Central, the maker's program, may run beside it or not. Every
sample comes with the time of the instrument, which tells whether one is missing.

Names of the inputs, each instrument with its own numbers:

  H1-1 to H1-256   its electrodes (front end). How many microvolts 1 is, the instrument says
  ADC1 to ADC16    its analog inputs. A Gemini Hub has none, they are at the NSP
  TTL1 to TTL16    the digital input port. The instrument sends its state whenever a bit changes; until the first change all are taken as low

At 30 kHz it is the raw signal, as the instrument gives it without a filter, unless the filtered one is chosen in the settings. The lower rates are always filtered by the
instrument, with the filter that it has for them. The band is therefore not told here.

pyRIS changes the instrument only where it has to: channels that are not yet sent at this rate, and the digital port if it is off. close() puts both back. A channel can
be sent raw or filtered at 30 kHz, not both, so a recording that Central makes meanwhile may lose the other one.

Not yet run with a real instrument. CHECK there (a file played by nPlay goes the same way, as device "NPLAY"):
  - the same signal recorded by Central and by pyRIS: size, sign, order of the electrodes, analog and digital inputs
  - a pulse at the digital port and at an analog input at once: the same sample
  - an hour with all electrodes: no lost samples
  - the network cable pulled out while listening; pyRIS ended in the Task Manager and started again
  - what Central shows for the channels after pyRIS is closed: as before
"""

from __future__ import annotations

import threading
import time
from collections import deque

import numpy as np

from ...engine.device import Need
from ...engine.ephys.settings import BLACKROCK as DEVICES
from ..counted import CountedBoard

RAW = 6  # number of the group of channels that is sent raw
GROUPS = {500: 1, 1000: 2, 2000: 3, 10000: 4, 30000: 5}  # samples per second: number of the group, filtered
VOLTS = {"uV": 1e-6, "mV": 1e-3, "V": 1.0}
NO_DATA_S, OPENS_S = 3.0, 10.0
QUEUE = 65536  # packets that wait in the library while pyRIS is late, about 2 s


class Blackrock(CountedBoard):
    driver, title = "blackrock", "Blackrock neural signal processor"
    note = ("Choose which instrument it is in Settings. H1-1 is its first electrode. The network card needs the address that Blackrock gives for the computer "
            "that records.")
    channels = tuple({"name": f"CH{k}", "input": f"H1-{k}", "units": "uV"} for k in range(1, 33))
    digital, analog = 16, 16
    needs = (Need(f"A sampling rate that the instrument has: {', '.join(f'{r:,}' for r in GROUPS)} per second.",
                  lambda cfg, beside: float(cfg["electrodes"]["sample_rate_hz"]) in GROUPS, fix=(("electrodes", "sample_rate_hz"), 30000.0, "Set 30 kHz")),)
    source, stream = "Blackrock", "NSP"

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.wish = cfg["blackrock"]
        self.session = None
        self._changed: dict[int, int] = {}  # channel: the group it was in
        self._port: tuple | None = None  # (channel of the digital port, how it was)
        self._ready = threading.Condition()
        self._on = False
        self._batches: deque = deque()  # (times, samples)
        self._events: deque = deque()  # (time, digital port from then on)
        self._state = 0  # of the digital port

    # ------------------------------------------------------------------ opening
    def _library(self):
        try:
            import pycbsdk
        except ImportError as error:
            raise RuntimeError(f"The package pycbsdk is missing: uv sync --extra electrodes-blackrock ({error})") from None
        return pycbsdk

    def open(self) -> str:
        self.no_lfp()
        for c, (kind, where, _) in zip(self.cfg["channels"], self.inputs):
            if kind == "dc" or kind == "amp" and where != "H1":
                raise RuntimeError(f"Channel {c['name']}: {c['input']} is no input of a Blackrock instrument. They are H1-1 to H1-256 and ADC1 to ADC16.")
        rate = round(self.rate)
        if rate != self.rate or rate not in GROUPS:
            raise RuntimeError(f"The instrument cannot send {self.rate:g} samples per second. It can: {', '.join(map(str, GROUPS))}.")
        self.group = RAW if rate == 30000 and not self.wish["filtered"] else GROUPS[rate]
        try:
            return self._open()
        except BaseException:
            self.close()
            raise

    def _open(self) -> str:
        sdk, name = self._library(), self.wish["device"]
        try:
            self.session = s = sdk.Session(sdk.DeviceType[name], callback_queue_depth=QUEUE)
        except RuntimeError as error:
            raise RuntimeError(f"{DEVICES[name]} does not answer. Is it on, and has the network card the address that Blackrock gives? ({error})") from None
        s.sync(OPENS_S)
        self.label = f"{self.title}, {s.proc_ident or DEVICES[name]}"
        self.check_identity(self.label)
        self._front, analog = (s.get_matching_channel_ids(sdk.ChannelType[k]) for k in ("FRONTEND", "ANALOG_IN"))
        chosen = []
        for c, (kind, _, number) in zip(self.cfg["channels"], self.inputs):
            there = analog if kind == "adc" else self._front
            if number > len(there):
                raise RuntimeError(f"Channel {c['name']}: this instrument has {len(self._front)} electrodes and {len(analog)} analog inputs, so there is no {c['input']}.")
            chosen.append(there[number - 1])
        self._bits = [self._bit(c, channel) for c, channel in zip(self.cfg["channels"], chosen)]
        self._sample(sdk, chosen)
        self._digital(sdk)
        s.on_group_batch(sdk.SampleRate(self.group))(self._take)
        s.on_event(sdk.ChannelType.DIGITAL_IN)(self._event)
        return self.label

    def _bit(self, c: dict, channel: int) -> float:
        """Units of the channel for 1, as the instrument tells it."""
        told = self.session.get_channel_conversion(channel)
        if told is None or told["unit"] not in VOLTS or not told["scale"] or abs(told["offset"]) > abs(told["scale"]):
            raise RuntimeError(f"Channel {c['name']}: the instrument does not say what its numbers mean ({told}).")
        return told["scale"] * VOLTS[told["unit"]] / VOLTS[c["units"]]

    def _sample(self, sdk, chosen: list[int]) -> None:
        """Let the instrument send these channels, and find where each is in a packet."""
        s, raw = self.session, set(self.session.get_group_channels(RAW))
        have = s.get_group_channels(self.group)
        if more := sorted(set(chosen) - set(have)):
            for channel in more:
                self._changed[channel] = RAW if channel in raw else s.get_channel_smpgroup(channel)
                s.set_channel_smpgroup(channel, sdk.SampleRate(self.group))
            s.sync(OPENS_S)
            have = s.get_group_channels(self.group)
        if missing := set(chosen) - set(have):
            raise RuntimeError(f"The instrument does not send the channels {', '.join(map(str, sorted(missing)))} at this rate.")
        self._sent = have
        self._columns = np.array([have.index(channel) for channel in chosen], int)

    def _digital(self, sdk) -> None:
        s, mode = self.session, sdk.DigitalInputMode
        self._lines = ""
        for channel in s.get_matching_channel_ids(sdk.ChannelType.DIGITAL_IN)[:1]:
            now = s.get_channel_dinp_mode(channel)
            if now == mode.DISABLED:
                self._port = channel, now
                s.set_channel_dinp_mode(channel, mode.ANY_BIT)
                s.sync(OPENS_S)
            elif now != mode.ANY_BIT:
                self._lines = "the digital port sends its state only with a strobe or one kind of edge, as set in Central: TTL1 to TTL16 may miss changes"

    def about(self) -> dict:
        n = len(self._front)
        return {"headstages": [f"H1: {n} electrodes", "raw signal, not filtered" if self.group == RAW else "filtered by the instrument", *([self._lines] if self._lines else [])],
                "electrodes": {"H1": n}}

    def per_bit(self, channel) -> float:
        return self._bits[[c["name"] for c in self.cfg["channels"]].index(channel["name"])]

    # ------------------------------------------------------------------ what the library calls, in a thread of its own
    def _take(self, samples: np.ndarray, times: np.ndarray) -> None:
        with self._ready:
            if self._on:
                self._batches.append((times, samples))
                self._waiting += len(times)
                self._ready.notify()

    def _event(self, header, data) -> None:
        with self._ready:
            port = int(data[0]) | int(data[1]) << 8
            if self._on:
                self._events.append((int(header.time), port))
            else:
                self._state = port

    # ------------------------------------------------------------------ samples
    def start(self) -> None:
        with self._ready:
            self._batches = deque()
            self._waiting, self._on = 0, True
        self.begin(first=None)

    def read(self) -> np.ndarray:
        """All but the newest packets: a change of the digital port comes after the samples that it belongs to, and before the next ones."""
        want, until = self.due(self.now() - self._taken), time.monotonic() + NO_DATA_S
        with self._ready:
            while len(self._batches) < 2 or self._waiting - len(self._batches[-1][0]) < want:
                if not self._ready.wait(until - time.monotonic()) and time.monotonic() >= until:
                    raise RuntimeError("No samples come from the instrument any more.")
            got = [self._batches.popleft() for _ in range(len(self._batches) - 1)]
            times = np.concatenate([t for t, _ in got]).astype(np.int64)
            self._waiting -= len(times)
            events = []
            while self._events and self._events[0][0] <= times[-1]:
                events.append(self._events.popleft())
        if any(s.shape[1] < len(self._sent) for _, s in got) or self._sent != self.session.get_group_channels(self.group):
            raise RuntimeError("The channels that the instrument sends were changed while pyRIS was listening.")
        out = np.empty((len(times), len(self._columns) + 1), np.int16)
        np.concatenate([s[:, self._columns] for _, s in got], out=out[:, :-1])
        out[:, -1] = self._port_at(times, events)
        return self.in_order(self.numbers(times, 1e9), out)

    def _port_at(self, times: np.ndarray, events: list) -> np.ndarray:
        states = np.array([self._state, *(value for _, value in events)], np.uint16)
        self._state = int(states[-1])
        return states[np.searchsorted(np.array([t for t, _ in events], np.int64), times, "right")].view(np.int16)

    # ------------------------------------------------------------------ end
    def stop(self) -> None:
        self.ended()
        with self._ready:
            self._on = False
            if self._events:
                self._state = self._events[-1][1]
                self._events.clear()

    def close(self) -> None:
        self.stop()
        session, self.session = self.session, None
        if session is None:
            return
        try:
            for channel, group in self._changed.items():
                session.set_channel_smpgroup(channel, group)
            if self._port:
                session.set_channel_dinp_mode(*self._port)
            if self._changed or self._port:
                session.sync()
        finally:
            self._changed, self._port = {}, None
            session.close()
