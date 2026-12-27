"""Raw files in the binary format of Open Ephys, with the names that the lab gives them (load_EEG.m of calliope reads them).

  <name>_EEG.dat    int16, little-endian, all channels of one sample next to each other. Times bit_volts: the unit of the channel
  <name>_EEG.npy    time of each sample in s, float64. It counts from the start of listening, not from the start of the file
  <name>_EEG.oebin  JSON: sample rate, and name, bit_volts and unit of each channel; keys as Open Ephys writes them
  <name>_DIs.npy, <name>_DIt.npy   changes of the digital inputs: +line or -line (from 1), and when, in s

The EEG of people is float32 instead of int16, because its amplifiers measure with 24 bits. The .oebin file then says "sample_format": "float32", and has the electrodes for
reference and ground. brainvision.py writes two more files beside it, for other programs.

Other recordings have another ending than EEG, also in the names of the digital inputs (<name>_LFP_DIs.npy), so that several boards can record under one
stack ID. Only pyRIS writes "start_trigger" into the .oebin file: the samples of the .dat file at which the start trigger went high, and low again (null
if it did not). If this program has started the recording, that is its own start. "start_trigger_of_images" is then that of the imaging which followed it:
null if it is not known.

Every block goes to Windows at once, so all but the last moment is there if the program ends unexpectedly. The number of samples in the
head of the .npy file is then too small; the .dat file has them all, and repair() sets it right.

A block that could not be written (disk full, server gone) leaves the files as they were, so that it can be written again.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np

from .. import savefile
from ..endings import raw_beside, said

GUI_VERSION = "0.6.7"  # whose layout this is
HEAD = 128  # bytes, the same for every length
INT16 = np.dtype("<i2")


def format_of(about: dict) -> np.dtype:
    """Of the samples. about: what is in the .oebin file. ValueError if pyRIS does not know it."""
    name = about.get("sample_format", "int16")
    if name not in ("int16", "float32"):
        raise ValueError(f"samples of the format {name} are not known")
    return np.dtype(name).newbyteorder("<")


class GrowingFile:
    """A file that only gets longer. An append that failed counts as not done: the next one begins at the same place, also when the file had to be
    opened again for it."""

    def __init__(self, path):
        self.path, self.size = Path(path), 0
        self._file = open(self.path, "xb", buffering=0)  # never over an older file

    def append(self, data) -> None:
        data = memoryview(data).cast("B")
        self._put(self.size, data)
        self.size += len(data)

    def _put(self, at: int, data) -> None:
        try:
            if self._file is None:
                self._file = open(self.path, "r+b", buffering=0)
            self._file.seek(at)
            done = 0
            while done < len(data):
                if not (n := self._file.write(data[done:])):
                    raise OSError(f"{self.path.name}: the disk takes no more")
                done += n
        except OSError:
            self._drop()  # after a server was gone the handle is of no use any more
            raise

    def _drop(self) -> None:
        file, self._file = self._file, None
        if file is not None:
            try:
                file.close()
            except OSError:
                pass

    def close(self) -> None:
        if self._file is None:
            self._file = open(self.path, "r+b", buffering=0)
        try:
            self._file.truncate(self.size)  # what an append that failed has left
            os.fsync(self._file.fileno())
        finally:
            self._drop()


class GrowingNpy(GrowingFile):
    """A one-dimensional .npy file that gets longer."""

    def __init__(self, path, dtype):
        super().__init__(path)
        self.dtype = np.dtype(dtype)
        try:
            self.append(self._head(0))
        except OSError:
            self._drop()
            self.path.unlink(missing_ok=True)
            raise

    def _head(self, n: int) -> bytes:
        text = f"{{'descr': '{self.dtype.str}', 'fortran_order': False, 'shape': ({n},), }}"
        return b"\x93NUMPY\x01\x00" + (HEAD - 10).to_bytes(2, "little") + text.ljust(HEAD - 11).encode() + b"\n"

    def write(self, values) -> None:
        self.append(np.ascontiguousarray(values, dtype=self.dtype).tobytes())

    def sync(self) -> None:
        self._put(0, memoryview(self._head((self.size - HEAD) // self.dtype.itemsize)))

    def close(self) -> None:
        try:
            self.sync()
        finally:
            super().close()


def endings(ending: str, digital: bool, raw: str = ".dat") -> list[str]:
    """What comes after the name of the recording, of all files of one stream."""
    lines = "" if ending == "EEG" else f"_{ending}"  # the lab's readers know them without
    return [f"_{ending}{raw}", f"_{ending}.npy", f"_{ending}.oebin", *([f"{lines}_DIs.npy", f"{lines}_DIt.npy"] if digital else [])]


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
                 here: bool = False, rise: int | None = None, raw: str = ".dat",
                 dtype=np.int16, about: dict | None = None):
        """base: folder and name of the recording. lines: digital inputs, 0 for none. here: it was started here. rise: sample of the start trigger.
        raw: the ending of the file with the samples. dtype: of the samples, int16 or float32. about: more for the description."""
        self.base, self.rate, self.first, self.samples = Path(base), float(rate), int(first), 0
        self.channels, self.lines = len(channels), lines
        self.paths = [self.base.with_name(self.base.name + e) for e in endings(ending, bool(lines), raw)]
        self._last, self._synced = None, 0
        self._npy, made = [], []
        self.dtype = np.dtype(dtype).newbyteorder("<")
        self._about = oebin(rate, channels, source, stream) | (about or {})
        if self.dtype != INT16:
            self._about["sample_format"] = self.dtype.name
        if own := said(raw, ".dat"):
            self._about["raw_ending"] = own
        if rise is not None:
            self._about["start_trigger"] = self._high(rise)
        if here:
            self._about["start_trigger_of_images"] = None
        try:
            self._dat = GrowingFile(self.paths[0])
            made.append(self._dat)
            for path, dtype in zip((self.paths[1], *self.paths[3:]), ("<f8", "<i2", "<f8")):
                self._npy.append(GrowingNpy(path, dtype))
                made.append(self._npy[-1])
            with open(self.paths[2], "x", encoding="utf-8") as f:
                made.append(f)
                json.dump(self._about, f, indent=4)
        except Exception:  # none of them, so that it can be tried again
            for f in made:
                f._drop() if isinstance(f, GrowingFile) else f.close()
                (f.path if isinstance(f, GrowingFile) else self.paths[2]).unlink(missing_ok=True)
            raise
        self._times, (self._states, self._when) = self._npy[0], self._npy[1:] or (None, None)

    def write(self, data: np.ndarray, digital: np.ndarray | None = None) -> None:
        """data: [samples x channels]. digital: one unsigned number per sample, bit 0 is line 1. OSError: nothing of it counts as written, the
        same data can be given again."""
        if data.dtype != self.dtype or data.ndim != 2 or data.shape[1] != self.channels:
            raise ValueError(f"{data.dtype} {data.shape} are not samples of {self.channels} channels")
        n = self.first + self.samples + np.arange(len(data))
        files = [self._dat, *self._npy]
        before, last = [f.size for f in files], self._last
        try:
            if len(data):
                self._dat.append(np.ascontiguousarray(data, dtype=self.dtype))
            self._times.write(n / self.rate)
            if self.lines and digital is not None and len(digital):
                self._changes(digital, n)
        except OSError:
            self._last = last
            for f, size in zip(files, before):
                f.size = size
            raise
        self.samples += len(data)
        if self.samples - self._synced >= self.SYNC_S * self.rate:
            self._synced = self.samples
            for f in self._npy:
                try:
                    f.sync()
                except OSError:  # it comes again; the samples are written
                    pass

    def _changes(self, digital, n) -> None:
        d = digital.astype(np.int64)
        before = np.concatenate([[d[0] if self._last is None else self._last], d[:-1]])
        self._last = int(d[-1])
        at = np.flatnonzero(d != before)
        out = [(n[i], (k + 1) if d[i] >> k & 1 else -(k + 1)) for i in at for k in range(self.lines) if (d[i] ^ before[i]) >> k & 1]
        if out:
            self._when.write([s / self.rate for s, _ in out])
            self._states.write([s for _, s in out])

    def _high(self, rise: int, fall: int | None = None) -> dict:
        return {"high_at_sample": rise - self.first, "low_at_sample": None if fall is None else fall - self.first}

    def _say(self, **more) -> None:
        """OSError: it is written with close()."""
        self._about.update(more)
        savefile.write_text(self.paths[2], json.dumps(self._about, indent=4))

    def rose(self, rise: int) -> None:
        """Another sample of the start trigger than was thought at first."""
        self._say(start_trigger=self._high(rise))

    def images_began(self, rise: int) -> None:
        """The start trigger of the imaging, which follows this program."""
        self._say(start_trigger_of_images=self._high(rise))

    def close(self, fall: int | None = None, images: tuple[int, int | None] | None = None) -> None:
        """fall: sample at which the start trigger went low. images: where that of the imaging went high and low, if this program has started both."""
        errors = []
        if "start_trigger" in self._about and (fall is not None or images):
            self._about["start_trigger"]["low_at_sample"] = None if fall is None else fall - self.first
            try:
                self._say(**({"start_trigger_of_images": self._high(*images)} if images else {}))
            except OSError as error:
                errors.append(error)
        for f in (*self._npy, self._dat):
            try:
                f.close()
            except OSError as error:
                errors.append(error)
        if errors:
            raise errors[0]


def repair(dat) -> int:
    """After the program or the computer has ended in the middle of a recording: the heads of the .npy files say again how much there is. Returns the
    number of samples. dat: path of the .dat file. Not while it is being written."""
    dat = Path(dat)
    about = json.loads(dat.with_suffix(".oebin").read_text(encoding="utf-8"))
    count = about["continuous"][0]["num_channels"]
    ending = dat.stem.rpartition("_")[2]
    for end, dtype in zip((f"_{ending}.npy", *endings(ending, True)[3:]), ("<f8", "<i2", "<f8")):
        path = dat.with_name(dat.stem.removesuffix(f"_{ending}") + end)
        if path.exists():
            f = GrowingNpy.__new__(GrowingNpy)
            f.path, f.dtype, f._file = path, np.dtype(dtype), None
            f.size = HEAD + (path.stat().st_size - HEAD) // f.dtype.itemsize * f.dtype.itemsize
            f.close()
    return dat.stat().st_size // (format_of(about).itemsize * count)


def read(base) -> dict:
    """A recording as it was written, by the name of its files without .dat: {"data" [samples x channels], "times", "rate",
    "channels" (of the .oebin file)}."""
    base = Path(base)
    about = json.loads(base.with_name(base.name + ".oebin").read_text(encoding="utf-8"))
    dtype, about = format_of(about), about["continuous"][0]
    data = np.fromfile(raw_beside(base.with_name(base.name + ".oebin")), dtype)
    n = about["num_channels"]
    return {"data": data[:len(data) // n * n].reshape(-1, n), "times": np.load(base.with_name(base.name + ".npy")),
            "rate": about["sample_rate"], "channels": about["channels"]}
