"""Raw files in the binary format of Open Ephys, with the names that the lab gives them (load_EEG.m of calliope reads them).

  <name>_EEG.dat    int16, little-endian, all channels of one sample next to each other. Times bit_volts: the unit of the channel
  <name>_EEG.npy    time of each sample in s, float64. It counts from the start of listening, not from the start of the file
  <name>_EEG.oebin  JSON: sample rate, and name, bit_volts and unit of each channel; keys as Open Ephys writes them
  <name>_DIs.npy, <name>_DIt.npy   changes of the digital inputs: +line or -line (from 1), and when, in s

Other recordings have another ending than EEG. Only pyRIS writes "start_trigger" into the .oebin file: the samples of the .dat file at which the start
trigger went high, and low again (null if it did not).

Every block goes to Windows at once, so all but the last moment is there if the program ends unexpectedly. The number of samples in the
head of the .npy file is then too small; the .dat file has them all.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np

from .. import savefile

GUI_VERSION = "0.6.7"  # whose layout this is
HEAD = 128  # bytes, the same for every length


class GrowingNpy:
    """A one-dimensional .npy file that gets longer."""

    def __init__(self, path, dtype):
        self.path, self.dtype, self.n = Path(path), np.dtype(dtype), 0
        self._file = open(self.path, "xb")  # never over an older file
        self._file.write(self._head())

    def _head(self) -> bytes:
        text = f"{{'descr': '{self.dtype.str}', 'fortran_order': False, 'shape': ({self.n},), }}"
        return b"\x93NUMPY\x01\x00" + (HEAD - 10).to_bytes(2, "little") + text.ljust(HEAD - 11).encode() + b"\n"

    def write(self, values) -> None:
        values = np.asarray(values, dtype=self.dtype)
        self._file.write(values.tobytes())
        self.n += len(values)

    def sync(self) -> None:
        self._file.seek(0)
        self._file.write(self._head())
        self._file.seek(0, os.SEEK_END)
        self._file.flush()

    def close(self) -> None:
        if not self._file.closed:
            try:
                self.sync()
                os.fsync(self._file.fileno())
            finally:
                self._file.close()


def endings(ending: str, digital: bool) -> list[str]:
    """What comes after the name of the recording, of all files of one stream."""
    return [f"_{ending}.dat", f"_{ending}.npy", f"_{ending}.oebin", *(["_DIs.npy", "_DIt.npy"] if digital else [])]


def oebin(rate: float, channels: list[dict], source: str, stream: str) -> dict:
    """channels: name, units, per_bit, and more that is kept as it is."""
    known = ("name", "units", "per_bit")
    return {"GUI version": GUI_VERSION, "written by": "pyRIS",
            "continuous": [{
                "folder_name": f"{stream}/", "sample_rate": float(rate), "source_processor_name": source, "source_processor_id": 100,
                "stream_name": stream, "recorded_processor": "pyRIS", "recorded_processor_id": 101, "num_channels": len(channels),
                "channels": [{"channel_name": c["name"], "description": c.get("description", ""), "identifier": "",
                              "history": f"{source} -> pyRIS", "bit_volts": float(c["per_bit"]), "units": c["units"],
                              **{k: v for k, v in c.items() if k not in (*known, "description")}} for c in channels]}],
            "events": [], "spikes": []}


class StreamWriter:
    """The files of one device in one recording. Samples are counted from the start of listening."""

    SYNC_S = 1.0

    def __init__(self, base, ending: str, rate: float, channels: list[dict], first: int, source: str, stream: str, lines: int = 0,
                 rise: int | None = None):
        """base: folder and name of the recording. lines: digital inputs, 0 for none. rise: sample of the start trigger."""
        self.base, self.rate, self.first, self.samples = Path(base), float(rate), int(first), 0
        self.channels, self.lines = len(channels), lines
        self.paths = [self.base.with_name(self.base.name + e) for e in endings(ending, bool(lines))]
        self._last, self._synced = None, 0
        self._npy = []
        self._dat = open(self.paths[0], "xb")
        try:
            self._times = self._growing(self.paths[1], "<f8")
            if lines:
                self._states, self._when = self._growing(self.paths[3], "<i2"), self._growing(self.paths[4], "<f8")
            self._about = oebin(rate, channels, source, stream)
            if rise is not None:
                self._about["start_trigger"] = {"high_at_sample": rise - self.first, "low_at_sample": None}
            with open(self.paths[2], "x", encoding="utf-8") as f:
                json.dump(self._about, f, indent=4)
        except Exception:
            self.close()
            raise

    def _growing(self, path, dtype) -> GrowingNpy:
        self._npy.append(GrowingNpy(path, dtype))
        return self._npy[-1]

    def write(self, data: np.ndarray, digital: np.ndarray | None = None) -> None:
        """data: int16 [samples x channels]. digital: one unsigned number per sample, bit 0 is line 1."""
        if data.dtype != np.int16 or data.ndim != 2 or data.shape[1] != self.channels:
            raise ValueError(f"{data.dtype} {data.shape} are not samples of {self.channels} channels")
        n = self.first + self.samples + np.arange(len(data))
        self._dat.write(np.ascontiguousarray(data, dtype="<i2").tobytes())
        self._dat.flush()
        self._times.write(n / self.rate)
        if self.lines and digital is not None and len(digital):
            self._changes(digital, n)
        self.samples += len(data)
        if self.samples - self._synced >= self.SYNC_S * self.rate:
            self._synced = self.samples
            for f in self._npy:
                f.sync()

    def _changes(self, digital, n) -> None:
        d = digital.astype(np.int64)
        before = np.concatenate([[d[0] if self._last is None else self._last], d[:-1]])
        self._last = int(d[-1])
        at = np.flatnonzero(d != before)
        out = [(n[i], (k + 1) if d[i] >> k & 1 else -(k + 1)) for i in at for k in range(self.lines) if (d[i] ^ before[i]) >> k & 1]
        if out:
            self._when.write([s / self.rate for s, _ in out])
            self._states.write([s for _, s in out])

    def close(self, fall: int | None = None) -> None:
        """fall: sample at which the start trigger went low."""
        errors = []
        if fall is not None and "start_trigger" in self._about:
            self._about["start_trigger"]["low_at_sample"] = fall - self.first
            try:
                savefile.write_text(self.paths[2], json.dumps(self._about, indent=4))
            except OSError as error:
                errors.append(error)
        for f in self._npy:
            try:
                f.close()
            except OSError as error:
                errors.append(error)
        if not self._dat.closed:
            try:
                self._dat.flush()
                os.fsync(self._dat.fileno())
            except OSError as error:
                errors.append(error)
            finally:
                self._dat.close()
        if errors:
            raise errors[0]


def read(base) -> dict:
    """A recording as it was written, by the name of its files without .dat: {"data" int16 [samples x channels], "times", "rate",
    "channels" (of the .oebin file)}."""
    base = Path(base)
    about = json.loads(base.with_name(base.name + ".oebin").read_text(encoding="utf-8"))["continuous"][0]
    data = np.fromfile(base.with_name(base.name + ".dat"), "<i2")
    n = about["num_channels"]
    return {"data": data[:len(data) // n * n].reshape(-1, n), "times": np.load(base.with_name(base.name + ".npy")),
            "rate": about["sample_rate"], "channels": about["channels"]}
