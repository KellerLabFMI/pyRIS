"""BrainVision Recorder of Brain Products, through its Remote Data Access: actiCHamp, BrainAmp, LiveAmp and whatever else Recorder records.

Recorder sends its samples over the network to whoever asks for them, as 32-bit floating point numbers (port 51244). In Recorder: File, Configuration, Remote Data Access, switched on; and
its monitor or a recording has to run. Its own markers (Stimulus S  1, Response R  1, R128 of a scanner) come with the samples to which they belong.

A message has a head of 24 bytes: 16 that are always the same, its length with the head, and its kind. All numbers are little-endian.
  1  start: number of channels, microseconds from sample to sample, the resolution of each channel in uV, and their names, each with a 0 at its end
  4  samples: number of the block, samples, markers; the samples, all channels of one next to each other; the markers
  3  stop

Every block has a number, which tells whether one is missing. What Recorder filters for its own file is not always in what it sends: compare both.

Not yet run with a real one. CHECK there:
  - the same signal in the file of Recorder and in that of pyRIS: size, sign, order, markers at the same sample
  - monitor stopped and started again in Recorder, another workspace while pyRIS listens
  - an hour with all channels at the highest rate: no lost blocks
"""

from __future__ import annotations

import select
import socket
import struct
import time

import numpy as np

from ..scalp import NO_DATA_S, ScalpAmplifier, ten_twenty

GUID = bytes.fromhex("8e45584396c9864caf4a98bbf6c91450")
HEAD = struct.Struct("<16sII")
START, STOP, DATA = 1, 3, 4
MARKER = struct.Struct("<IIIi")  # length of all of it, sample in the block, samples, channel
OPENS_S = 10.0
LARGEST = 1 << 26  # bytes: a longer message is none
RECEIVE = 1 << 18


def text(data: bytes) -> str:
    """Recorder writes names in the code of Windows, newer ones in UTF-8."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def start_of(data: bytes) -> tuple[float, list[float], list[str]]:
    """Rate, resolutions and names of a start message."""
    count, interval_us = struct.unpack_from("<Id", data)
    resolutions = list(struct.unpack_from(f"<{count}d", data, 12))
    names = [text(n) for n in data[12 + 8 * count:].split(b"\0")[:count]]
    if not count or not interval_us > 0 or len(names) < count:
        raise RuntimeError("The first message of BrainVision Recorder cannot be understood.")
    return 1e6 / interval_us, resolutions, names


def block_of(data: bytes, channels: int) -> tuple[int, np.ndarray, list[tuple[int, str, str]]]:
    """Number, samples and markers (sample in the block, type, text) of a message with samples."""
    number, points, markers = struct.unpack_from("<III", data)
    at = 12 + 4 * points * channels
    samples = np.frombuffer(data, "<f4", points * channels, 12).reshape(points, channels)
    out = []
    for _ in range(markers):
        size, sample, _, _ = MARKER.unpack_from(data, at)
        kind, words, *_ = [*data[at + MARKER.size:at + size].split(b"\0"), b"", b""]
        out.append((sample, text(kind), text(words)))
        at += size
    return number, samples, out


class BrainVisionRda(ScalpAmplifier):
    driver, title = "brainvision_rda", "BrainVision Recorder"
    note = ("Switch on Remote Data Access in Recorder, and start its monitor first. The names of the electrodes come from its workspace: Usual channels on the page Channels takes them over. "
            "pyRIS records only, through any amplifier for human EEG.")
    channels = ten_twenty("Fp1", "Fp2", "F3", "F4", "C3", "C4", "P3", "P4", "O1", "O2", "F7", "F8", "T7", "T8", "P7", "P8",
                          "Fz", "Cz", "Pz", "Oz", "FC1", "FC2", "CP1", "CP2", "FC5", "FC6", "CP5", "CP6", "TP9", "TP10", "POz", "ECG")

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.wish = cfg["brainvision"]
        self._socket, self._buffer = None, bytearray()

    def open(self) -> str:
        try:
            self._connect()
            self.label = f"BrainVision Recorder at {self.wish['address']}, {self.rate:g} Hz"
            self.listen_to_markers()
            return self.label
        except BaseException:
            self.close()
            raise

    def _connect(self) -> None:
        address = str(self.wish["address"]).strip(), int(self.wish["port"])
        self._hang_up()
        try:
            self._socket = socket.create_connection(address, timeout=OPENS_S)
        except OSError as error:
            raise RuntimeError(f"BrainVision Recorder does not answer at {address[0]}, port {address[1]}. Is Remote Data Access switched on in it? ({error})") from None
        until = time.monotonic() + OPENS_S
        while (message := self._message(until)) is None or message[0] != START:
            if message is None:
                raise RuntimeError("BrainVision Recorder sends nothing. Start its monitor.")
        self.rate, resolutions, self._eeg = start_of(message[1])
        self._resolutions = np.array(resolutions, np.float32)

    def _message(self, until: float) -> tuple[int, bytes] | None:
        """(kind, what is in it) of the next message, None if none has come until then."""
        while True:
            if len(self._buffer) >= HEAD.size:
                guid, size, kind = HEAD.unpack_from(self._buffer)
                if guid != GUID or not HEAD.size <= size <= LARGEST:
                    raise RuntimeError("What comes is not from BrainVision Recorder. The port for 32-bit samples is 51244.")
                if len(self._buffer) >= size:
                    out = kind, bytes(self._buffer[HEAD.size:size])
                    del self._buffer[:size]
                    return out
            left = until - time.monotonic()
            if left <= 0 or not select.select([self._socket], [], [], left)[0]:
                return None
            if not (part := self._socket.recv(RECEIVE)):
                raise RuntimeError("BrainVision Recorder has closed the connection.")
            self._buffer += part

    # ------------------------------------------------------------------ samples
    def start(self) -> None:
        self._connect()  # anew, because what was sent since it was opened waits there
        self._take = np.array(self._columns(), int)
        self._scale = self._resolutions[self._take]
        self._block, self._points = None, 0
        self.begin(first=0)

    def read(self) -> np.ndarray:
        got, want, until = [], self.due(self.now() - self._taken), time.monotonic() + NO_DATA_S
        numbers = []
        while sum(map(len, got)) < want:
            message = self._message(until)
            if message is None:
                raise RuntimeError("No samples come from BrainVision Recorder any more.")
            kind, data = message
            if kind == STOP:
                raise RuntimeError("The monitor or the recording was stopped in BrainVision Recorder.")
            if kind == START and start_of(data)[2] != self._eeg:
                raise RuntimeError("The channels were changed in BrainVision Recorder.")
            if kind != DATA:
                continue
            number, samples, marks = block_of(data, len(self._eeg))
            # blocks are equally long, so those that are missing had as many samples as this one
            missing = 0 if self._block is None else (number - self._block - 1) % (1 << 32) * len(samples)
            first = self._points + missing
            self._block, self._points = number, first + len(samples)
            numbers.append(np.arange(first, first + len(samples)))
            got.append(samples)
            self._marks += [(first + at, what or "Comment", words) for at, what, words in marks]
            until = time.monotonic() + NO_DATA_S
        self.look_at_rate()
        return self.in_order(np.concatenate(numbers), np.concatenate(got)[:, self._take] * self._scale)

    def _hang_up(self) -> None:
        connection, self._socket = self._socket, None
        self._buffer = bytearray()
        if connection is not None:
            connection.close()

    def stop(self) -> None:
        self.ended()
        self._hang_up()
