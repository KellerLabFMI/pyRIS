"""Recordings of Trodes (SpikeGadgets): .rec files, also those that were read out of a logger without a cable. They have signals and no images.

The file begins with the settings of Trodes as XML. Then comes a packet for each sample: 0x55, some bytes of each device (digital and analog inputs, motion
sensors), the number of the sample (32 bits), and 16 bits for each electrode.

Follows Trodes 2.8.5 (bitbucket.org/mkarlsso/trodes; configuration.cpp, fileSourceThread.cpp, readTrodesFileConfig.m; GPL-3.0 or later, Copyright (C) 2012
Mattias Karlsson), written new in Python.
"""

from __future__ import annotations

import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..ephys.trace import Source
from .other import File
from .signals import AT_FIRST

SYNC = 0x55
END = b"</Configuration>"
LONGEST_HEADER = 1 << 25  # bytes
LOOK = 200  # packets, to see whether they are built as the settings say
GROUP = 32  # electrodes
HELD = 1500  # samples: a value of a motion sensor comes at least so often. In between, the one before it holds
MOST_GAPS = 5000
UNITS = {"Accel": ("g", 2 / 32767), "Gyro": ("deg/s", 2000 / 32767)}  # as the maker says. The others are shown in steps of the file


@dataclass(frozen=True)
class Input:
    """One that is no electrode."""
    name: str
    unit: str
    per_bit: float
    byte: int  # in the packet
    bit: int | None  # None: 16 bits
    flag: tuple | None  # (byte, bit) that is set when there is a new value in the packet. None: there always is


class Header:
    """What the settings in the file say about its packets."""

    def __init__(self, path):
        path = Path(path)
        with open(path, "rb") as f:
            text = f.read(1 << 20)
            while END not in text and len(text) < LONGEST_HEADER and (more := f.read(1 << 20)):
                text += more
        end = text.find(END)
        if not text.lstrip().startswith(b"<") or end < 0:
            raise ValueError(f"{path.name} does not begin with the settings of Trodes.")
        end += len(END)
        try:
            root = ElementTree.fromstring(text[:end])
            self._read(root)
        except (ElementTree.ParseError, AttributeError, KeyError, TypeError, ValueError) as error:
            raise ValueError(f"The settings in {path.name} cannot be read: {type(error).__name__} {error}") from None
        self.begin = end + next((len(e) for e in (b"\r\n", b"\n") if text[end:end + 2].startswith(e)), 0)
        self.samples = max(0, path.stat().st_size - self.begin) // self.size

    def _read(self, root) -> None:
        hardware, everything, spikes = root.find("HardwareConfiguration"), root.find("GlobalConfiguration"), root.find("SpikeConfiguration")
        if everything is None:
            everything = root.find("GlobalOptions")
        self.rate = float(hardware.get("samplingRate") or hardware.get("sampingRate"))  # older versions of Trodes write it so
        electrodes = int(hardware.get("numChannels"))
        if self.rate <= 0 or electrodes < 0:
            raise ValueError("no sampling rate, or no number of channels")
        at, inputs = 1, {}
        devices = [d for d in hardware.iter("Device") if d.get("available", "1") == "1"]
        for d in sorted(devices, key=lambda d: int(d.get("packetOrderPreference", 0))):
            for c in d.iter("Channel"):
                inputs[d.get("name"), c.get("id")] = self._input(c, at)
            at += int(d.get("numBytes"))
        self.number = at  # byte of the number of the sample
        shown = [inputs.get((c.get("device"), c.get("id"))) for name in ("AuxDisplayConfiguration", "HeaderDisplay") for part in root.iter(name) for c in part]
        self.inputs = [i for i in dict.fromkeys(shown) if i is not None]
        self.names, self.scales, places = [], [], []
        for trode in spikes.iter("SpikeNTrode") if spikes is not None else ():
            scale = float(trode.get("rawScalingToUv") or trode.get("spikeScalingToUv") or 0.195)
            for k, c in enumerate(trode.iter("SpikeChannel"), 1):
                place = int(c.get("hwChan"))
                if not 0 <= place < electrodes:
                    raise ValueError(f"there is no electrode {place}")
                if spikes.get("device", "intan") == "intan":  # the first of every group of 32, the second of every group, and so on
                    place = place % GROUP * (electrodes // GROUP) + place // GROUP
                places.append(place)
                self.names.append(f"{trode.get('id')}-{k}")
                self.scales.append(scale)
        if everything is not None and everything.get("saveDisplayedChanOnly") == "1":  # the others are not in the file
            there = sorted(set(places))
            places, electrodes = [there.index(p) for p in places], len(there)
        self.places = np.array(places, int)
        self.electrodes, self.size = electrodes, at + 4 + 2 * electrodes

    @staticmethod
    def _input(c, at: int) -> Input:
        name, digital = str(c.get("id")), c.get("dataType") == "digital"
        unit, per_bit = ("0/1", 1.0) if digital else next((u for word, u in UNITS.items() if name.startswith(word)), ("steps", 1.0))
        flag = (at + int(c.get("interleavedDataIDByte")), int(c.get("interleavedDataIDBit"))) if int(c.get("interleavedDataIDByte", -1)) >= 0 else None
        return Input(name, unit, per_bit, at + int(c.get("startByte")), int(c.get("bit", 0)) if digital else None, flag)


class _Samples:
    """[samples x channels]: the electrodes, then the other inputs. Read when they are used."""

    def __init__(self, path, h: Header):
        self._h, self._rows = h, np.memmap(path, np.uint8, "r", offset=h.begin, shape=(h.samples, h.size))

    def __getitem__(self, some: slice) -> np.ndarray:
        h = self._h
        a, b, _ = some.indices(h.samples)
        before = min(a, HELD) if any(i.flag for i in h.inputs) else 0
        rows = np.asarray(self._rows[a - before:max(a, b)])
        here = rows[before:]
        out = np.empty((len(here), len(h.places) + len(h.inputs)), np.int16)
        out[:, :len(h.places)] = here[:, h.number + 4:].copy().view("<i2")[:, h.places]
        for k, i in enumerate(h.inputs, len(h.places)):
            if i.bit is not None:
                out[:, k] = here[:, i.byte] >> i.bit & 1
                continue
            of = rows if i.flag else here
            x = of[:, i.byte:i.byte + 2].copy().view("<i2")[:, 0]
            if i.flag:
                new = of[:, i.flag[0]] >> i.flag[1] & 1
                last = np.maximum.accumulate(np.where(new, np.arange(len(new)), -1))
                x = np.where(last >= 0, x[last], 0)[before:]
            out[:, k] = x
        return out


class Trodes(Source):
    dtype = np.dtype(np.int16)

    def __init__(self, path):
        """OSError or ValueError if it cannot be read."""
        self.path, self.header = Path(path), (h := Header(path))
        self.kind = self.label = "Trodes"
        self.rate, self.samples, self.count = h.rate, h.samples, len(h.places) + len(h.inputs)
        if not self.count or not self.samples:
            raise ValueError(f"{self.path.name} has no signals.")
        self.channels = [(n, "uV") for n in h.names] + [(i.name, i.unit) for i in h.inputs]
        self.per_bit = np.array([*h.scales, *(i.per_bit for i in h.inputs)])
        self.at_first = list(range(min(AT_FIRST, self.count)))
        self._rows = np.memmap(self.path, np.uint8, "r", offset=h.begin, shape=(h.samples, h.size))
        if (self._rows[:LOOK, 0] != SYNC).any() or self._rows[-1, 0] != SYNC:
            raise ValueError(f"The packets in {self.path.name} are not built as its settings say.")
        self.problems = []
        self._breaks, self._missing = self._gaps()
        self.start, self.stop = 0, None
        self._ready()

    def _number(self, sample: int) -> int:
        at = self.header.number
        return int.from_bytes(self._rows[sample, at:at + 4].tobytes(), "little")

    def _gaps(self) -> tuple[np.ndarray, np.ndarray]:
        """(first sample after each gap, how many are missing until there). Found by halves, without reading the whole file."""
        found, parts = [], [(0, self.samples - 1, self._number(0), self._number(self.samples - 1))]
        while parts:
            a, b, first, last = parts.pop()
            more = (last - first) % (1 << 32) - (b - a)
            if more < 0 or more > 1 << 31 or len(found) > MOST_GAPS:
                self.problems.append("Trodes: samples are missing in the file, and their numbers do not tell where. The times are not exact")
                return np.zeros(0, int), np.zeros(1, int)
            if more and b - a == 1:
                found.append((b, more))
            elif more:
                middle = (a + b) // 2
                at = self._number(middle)
                parts += [(middle, b, at, last), (a, middle, first, at)]
        if found:
            self.problems.append(f"Trodes: {sum(n for _, n in found):,} samples are missing at {len(found):,} places. The times are right")
        return np.array([at for at, _ in found], int), np.concatenate([[0], np.cumsum([n for _, n in found], dtype=int)])

    def line_up(self, seconds, of="") -> None:
        self.words = "Times from the first sample"

    def time(self, sample, channel: int = 0):
        return (sample + self._missing[np.searchsorted(self._breaks, sample, "right")]) / self.rate

    def from_start(self, seconds):
        return seconds

    def sample(self, t: float) -> int:
        wanted = round(t * self.rate)
        after = self._breaks + self._missing[1:]  # numbers of the first samples after the gaps
        k = int(np.searchsorted(after, wanted, "right"))
        most = self._breaks[k] if k < len(self._breaks) else self.samples
        return int(np.clip(wanted - self._missing[k], 0, most))

    def data(self):
        return _Samples(self.path, self.header)

    def together(self, channel: int) -> bool:
        return channel < len(self.header.places)

    def signals(self) -> dict[str, list[int]]:
        return {"uV": list(range(len(self.header.places)))} if len(self.header.places) else {}


def open_file(path) -> File:
    Header(path)  # is it one?
    return File(path).ready()


def signals_of(path, zero: float = 0.0) -> tuple[list[Source], list[str]]:
    """zero: time of the first image. There are none."""
    source = Trodes(path)
    return [source], list(source.problems)
