"""Neuropixels probes: which there are, which of their electrodes are recorded, and what the drivers for the three systems that read them have in common.

A probe has more electrodes than its 384 channels. Each channel can be connected to one of a few electrodes, those that `Probe.site` gives. Electrodes are
counted from 0 at the tip and channels from 0, as imec does. The inputs of pyRIS are channels, counted from 1:

  P1-1 to P1-384         what the probe gives at 30 kHz: the spike band of a probe 1.0 or Opto, everything of a probe 2.0
  P1-1lfp to P1-384lfp   the LFP band of a probe 1.0 or Opto. It has 2500 samples per second: each of them is in the file 12 times

One board of pyRIS is one probe, because every headstage has a clock of its own. Samples are numbered by the time that comes with each of them, so that lost
ones are noticed.

The maps and the order of the steps follow the plugin neuropixels-pxi of Open Ephys (github.com/open-ephys-plugins; Geometry.cpp, Neuropixels1.cpp, Neuropixels2.cpp,
NeuropixelsOpto.cpp, PxiBasestation.cpp, OneBox.cpp; GPL-3.0, Copyright (C) Allen Institute for Brain Science and Open Ephys), written new in Python. The volts for
1 are those of SpikeGLX (github.com/billkarsh/SpikeGLX; IMROTbl_T*.h): numbers only, no code.
"""

from __future__ import annotations

import contextlib
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..engine.ephys.settings import input_of
from .counted import CountedBoard

CHANNELS = 384
RATE = 30000.0
GAINS = (50, 125, 250, 500, 1000, 1500, 2000, 3000)  # of a probe 1.0, in the order of its numbers for them
NO_DATA_S = 3.0
NAP_S = 0.0003  # between two looks for samples
SITES = 14  # for light on a probe Opto, for each colour
COLOURS = ("blue", "red")
REFERENCES = ("external", "tip", "tip 2", "tip 3", "tip 4", "ground")
# Four shanks: which 48 channels the electrodes 0 to 47, 48 to 95, ... of each shank can have
BLOCKS = ((0, 2, 4, 6, 5, 7, 1, 3), (1, 3, 5, 7, 4, 6, 0, 2), (4, 6, 0, 2, 1, 3, 5, 7), (5, 7, 1, 3, 0, 2, 4, 6))
# One shank of a probe 2.0: (factor, addend of the right column) of the banks
TURNS = ((1, 0), (7, 4), (5, 8), (3, 12))


@dataclass(frozen=True)
class Probe:
    name: str
    kind: str  # 1.0 | 2.0
    electrodes: int  # of a shank
    volts: float  # for 1, at the output of the amplifier
    gain: float = 0.0  # 0: can be set
    shanks: int = 1
    ground: bool = False  # can the reference be the ground?
    light: bool = False

    @property
    def lfp(self) -> bool:
        return self.kind == "1.0"

    def site(self, shank: int, electrode: int) -> tuple[int, int]:
        """(channel, bank)"""
        bank, k = divmod(electrode, CHANNELS)
        if self.kind == "1.0":
            return k, bank
        if self.shanks == 4:
            return 48 * BLOCKS[shank][k // 48] + k % 48, bank
        factor, more = TURNS[bank]
        block, row, right = k // 32, k % 32 // 2, k % 2
        return 32 * block + 2 * ((row * factor + right * more) % 16) + right, bank

    def is_reference(self, electrode: int) -> bool:
        return self.kind == "1.0" and electrode % CHANNELS == 191

    def place(self, electrode: int) -> tuple[float, float]:
        """um from the left edge of the shank, and from the lowest electrode."""
        if self.light:
            return (11.0, 59.0)[electrode % 2], electrode // 2 * 20.0
        if self.kind == "1.0":
            return (27.0, 59.0, 11.0, 43.0)[electrode % 4], electrode // 2 * 20.0
        return 27.0 + 32 * (electrode % 2), electrode // 2 * 15.0


ONE = {"kind": "1.0", "electrodes": 960, "volts": 0.6 / 512}
TWO = {"kind": "2.0", "electrodes": 1280}
OLD, NEW = {"volts": 0.5 / 8192, "gain": 80.0}, {"volts": 0.62 / 2048, "gain": 100.0, "ground": True}  # 14 and 12 bits
PROBES = {
    **dict.fromkeys(("PRB_1_4_0480_1", "PRB_1_4_0480_1_C", "PRB_1_2_0480_2", "NP1000", "NP1001"), Probe("Neuropixels 1.0", **ONE)),
    **dict.fromkeys(("PRB2_1_2_0640_0", "PRB2_1_4_0480_1", "NP2000"), Probe("Neuropixels 2.0, one shank", **TWO, **OLD)),
    **dict.fromkeys(("NP2003", "NP2004"), Probe("Neuropixels 2.0, one shank", **TWO, **NEW)),
    **dict.fromkeys(("PRB2_4_2_0640_0", "NP2010"), Probe("Neuropixels 2.0, four shanks", shanks=4, **TWO, **OLD)),
    **dict.fromkeys(("NP2013", "NP2014"), Probe("Neuropixels 2.0, four shanks", shanks=4, **TWO, **NEW)),
    "NP1300": Probe("Neuropixels Opto", light=True, **ONE),
}


def choose(text: str, probe: Probe) -> dict[int, tuple[int, int]]:
    """{channel: (shank from 0, electrode)} of electrodes as they are entered: "0-383", or for four shanks "1:0-95, 2:0-95, 3:0-95, 4:0-95". Empty: the 384
    nearest to the tip of the first shank. ValueError if they cannot be recorded together."""
    out: dict[int, tuple[int, int]] = {}
    for part in (str(text or "").strip() or f"0-{CHANNELS - 1}").split(","):
        m = re.fullmatch(r"(?:(\d)\s*:)?\s*(\d+)(?:\s*-\s*(\d+))?", part.strip())
        if m is None:
            raise ValueError(f"Electrodes of the probe: {part.strip()!r} is no range. For example 0-383, or 2:0-95 for the second shank.")
        shank, first, last = int(m[1] or 1) - 1, int(m[2]), int(m[3] or m[2])
        if not 0 <= shank < probe.shanks:
            raise ValueError(f"Electrodes of the probe: there is no shank {shank + 1}, the probe has {probe.shanks}.")
        if not first <= last < probe.electrodes:
            raise ValueError(f"Electrodes of the probe: {part.strip()} is not within 0 to {probe.electrodes - 1}.")
        for e in range(first, last + 1):
            channel, _ = probe.site(shank, e)
            if (other := out.setdefault(channel, (shank, e))) != (shank, e):
                raise ValueError(f"The electrodes {other[0] + 1}:{other[1]} and {shank + 1}:{e} have the same channel of the probe, {channel + 1}. Only one of "
                                 "them can be recorded.")
    return out


def calibration_folder(entered: str, serial: str) -> Path | None:
    """Where the files are that imec made for this probe. entered: a folder, with or without one for each serial number in it."""
    if entered:
        homes = [Path(entered)]
    else:
        homes = [Path(os.environ[k]) / "Open Ephys" / "CalibrationInfo" for k in ("LOCALAPPDATA", "PROGRAMDATA") if os.environ.get(k)]
    return next((p for home in homes for p in (home / serial, home) if (p / f"{serial}_gainCalValues.csv").is_file()), None)


class NeuropixelsBoard(CountedBoard):
    """What a driver adds: find() and set_up() while opening, go() and rest(), packets(), shut()."""

    note = ("The only probe that is connected is used. If there are several, enter which one. The files with the calibration of the probe come from imec: they "
            "belong into the folder CalibrationInfo of Open Ephys, or into the one that is entered in Settings.")
    channels = tuple({"name": f"CH{k}", "input": f"P1-{k}", "units": "uV"} for k in range(1, CHANNELS + 1))
    digital = 1
    opens_s = 120
    ticks, wrap = 100e3, 1 << 30  # of the time that comes with the samples: per second, and when it begins at 0 again
    analog = 0  # how many analog inputs are on the same clock

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self.wish = cfg["neuropixels"]
        self.probe: Probe | None = None
        self.serial, self.told = "", []  # words for the window
        self.chosen: dict[int, tuple[int, int]] = {}
        self._time = None

    # ------------------------------------------------------------------ of each system
    def find(self) -> tuple[str, str]:
        """Open the system and the probe. (part number, serial number)"""
        raise NotImplementedError

    def set_up(self) -> None:
        """The probe as the settings say."""
        raise NotImplementedError

    def go(self) -> None:
        raise NotImplementedError

    def rest(self) -> None:
        raise NotImplementedError

    def packets(self, most: int) -> tuple:
        """What is there, about so many samples at most, without waiting: (time of each, [samples x 384], the same of the LFP band with a row for each 12
        samples or None, digital inputs, [samples x 8] analog inputs or None)"""
        raise NotImplementedError

    def shut(self) -> None:
        raise NotImplementedError

    # ------------------------------------------------------------------ opening
    def open(self) -> str:
        if self.rate != RATE:
            raise RuntimeError(f"A Neuropixels probe takes {RATE:g} samples per second, not {self.rate:g}.")
        for c, (kind, headstage, number) in zip(self.cfg["channels"], self.inputs):
            if kind == "adc" and number > self.analog:
                raise RuntimeError(f"Channel {c['name']}: there is no analog input {c['input']} on the clock of the probe.")
            if kind == "dc" or kind != "adc" and (headstage != "P1" or number > CHANNELS):
                raise RuntimeError(f"Channel {c['name']}: {c['input']} is no input of a probe. They are P1-1 to P1-{CHANNELS}. The button Usual channels on the "
                                   "page Channels enters them.")
        part, self.serial = self.find()
        if part not in PROBES:
            raise RuntimeError(f"The probe {part} (serial number {self.serial}) is not known to pyRIS. Known: {', '.join(PROBES)}.")
        self.probe = PROBES[part]
        self.told = []
        self._check()
        self.set_up()
        self.label = f"{self.probe.name}, {part}, serial number {self.serial}"
        self.check_identity(self.label)
        return self.label

    def _check(self) -> None:
        p, w = self.probe, self.wish
        try:
            self.chosen = choose(w["electrodes"], p)
        except ValueError as error:
            raise RuntimeError(str(error)) from None
        for c, (kind, _, number) in zip(self.cfg["channels"], self.inputs):
            if kind == "lfp" and not p.lfp:
                raise RuntimeError(f"Channel {c['name']}: a probe 2.0 has no LFP band of its own. It is in the other signal.")
            if kind != "adc" and number - 1 not in self.chosen:
                raise RuntimeError(f"Channel {c['name']}: no electrode is chosen for {c['input']}. Chosen are: {w['electrodes']}.")
        can = [r for r in REFERENCES if (r != "ground" or p.ground) and (not r.startswith("tip ") or p.shanks == 4)]
        if w["reference"] not in can:
            raise RuntimeError(f"The {p.name} ({self.serial}) has no reference {w['reference']!r}. It has: {', '.join(can)}.")
        if p.lfp and (missing := [g for g in (w["ap_gain"], w["lfp_gain"]) if g not in GAINS]):
            raise RuntimeError(f"The gain {missing[0]} is not one of the probe. It can: {', '.join(map(str, GAINS))}.")
        if not p.light and any(w[f"{c}_site"] for c in COLOURS):
            raise RuntimeError(f"A site for light is entered, but the {p.name} gives no light.")

    def calibration(self, *names: str) -> list[Path]:
        """The files of the probe with these ends, empty if it is to be used without."""
        if self.wish["without_calibration"]:
            self.told.append("without calibration: only for trying")
            return []
        folder = calibration_folder(str(self.wish["calibration"]).strip(), self.serial)
        files = [folder / f"{self.serial}_{n}.csv" for n in names] if folder else []
        if not files or not all(f.is_file() for f in files):
            raise RuntimeError(f"The calibration of the probe {self.serial} was not found. It needs {', '.join(f'{self.serial}_{n}.csv' for n in names)}, which "
                               f"imec sends for each probe, in the folder CalibrationInfo/{self.serial} of Open Ephys or in the one that is entered in Settings.")
        return files

    def per_bit(self, channel) -> float:
        if channel["units"] == "V":
            return super().per_bit(channel)
        p, lfp = self.probe, str(channel["input"]).lower().endswith("lfp")
        return 1e6 * p.volts / (p.gain or self.wish["lfp_gain" if lfp else "ap_gain"])

    def place(self, channel) -> dict:
        kind, _, number = input_of(channel)
        if kind == "adc":
            return {}
        shank, electrode = self.chosen[number - 1]
        x, y = self.probe.place(electrode)
        return {"shank": shank + 1, "electrode": electrode, "x_um": x, "y_um": y}

    def about(self) -> dict:
        p, w = self.probe, self.wish
        low = 300.0 if p.lfp and w["ap_from_300_hz"] else 0.5
        words = [self.label, f"electrodes {w['electrodes'] or f'0-{CHANNELS - 1}'}, reference {w['reference']}"]
        if p.lfp:
            words.append(f"gain {w['ap_gain']}, of the LFP band {w['lfp_gain']}")
        return {"headstages": words + self.told, "low_hz": low, "high_hz": 10000.0, "dsp_hz": 0.0}

    # ------------------------------------------------------------------ samples
    def start(self) -> None:
        self._time, self._count = None, 0
        self._columns = {kind: [(k, n - 1) for k, (what, _, n) in enumerate(self.inputs) if what == kind] for kind in ("amp", "lfp", "adc")}
        try:
            self.go()
        except Exception:
            with contextlib.suppress(RuntimeError):  # the first one counts
                self.rest()
            raise
        self.begin(first=0)

    def _numbers(self, at: np.ndarray) -> np.ndarray:
        """Number of each sample, from its time, which has steps of 10 or 1 us. The clocks of samples and time need not go alike, so only the steps count."""
        at = at.astype(np.int64)
        gone = np.diff(at, prepend=at[0] if self._time is None else self._time) % self.wrap
        steps = np.maximum(1, np.rint(gone * (RATE / self.ticks))).astype(np.int64)
        if self._count < RATE:
            steps[steps > RATE] = 1  # just after the start: what was still there from before
        self._time = int(at[-1])
        numbers = self._count - 1 + np.cumsum(steps)
        self._count = int(numbers[-1]) + 1
        return numbers

    def read(self) -> np.ndarray:
        n, parts, until = self.due(self.now() - self._taken), [], time.monotonic() + NO_DATA_S + self.block / RATE
        while n > 0:
            at, ap, lfp, lines, volts = self.packets(n)
            if not len(at):
                if time.monotonic() > until:
                    raise RuntimeError("The probe sends nothing any more.")
                time.sleep(NAP_S)
                continue
            n -= len(at)
            out = np.empty((len(at), len(self.inputs) + 1), np.int16)
            for kind, source in (("amp", ap), ("lfp", lfp), ("adc", volts)):
                if columns := self._columns[kind]:
                    to, of = map(list, zip(*columns))
                    out[:, to] = np.repeat(source[:, of], 12, axis=0) if kind == "lfp" else source[:, of]
            out[:, -1] = lines
            parts.append(self.in_order(self._numbers(at), out))
        return parts[0] if len(parts) == 1 else np.concatenate(parts)

    # ------------------------------------------------------------------ end
    def stop(self) -> None:
        if self._seen is None:
            return
        self.ended()
        self.rest()

    def close(self) -> None:
        try:
            self.stop()
        finally:
            self.shut()
