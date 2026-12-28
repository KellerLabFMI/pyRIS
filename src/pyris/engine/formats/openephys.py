"""Recordings of the Open Ephys program, in its binary format: a folder with structure.oebin, which says what is in it (open-ephys.github.io/gui-docs, "Binary format").
They have signals and no images.

  continuous/<stream>/continuous.dat      16 bits for each channel, one sample after the other
                      sample_numbers.npy  number of each sample. Before version 0.6 it was called timestamps.npy
                      timestamps.npy      since 0.6: its time in s, the same clock for all streams if they were synchronized
  events/<stream>/TTL/                    digital inputs: states.npy (3: line 3 went high, -3: low), before 0.6 channel_states.npy
  events/MessageCenter/                   messages: text.npy
  spikes/<electrode>/                     spikes that the program found: clusters.npy

pyRIS writes its own recordings of electrodes with the same words, but beside each other in one folder: ephys/trace.py reads them.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .. import foreign
from ..stim.rows import Row
from .other import File
from .pieces import Piece, Pieces, lines_of, raw, rows_of_words, runs

NAME = "structure.oebin"
MOST_BYTES = 1 << 26  # of the description
MOST_EVENTS = 5_000_000
SYNCED = "Times from the first sample, by the clock of the synchronized streams"


def _about(path) -> dict:
    path = Path(path)
    if path.stat().st_size > MOST_BYTES:
        raise ValueError(f"{path.name} is not a description of Open Ephys.")
    try:
        about = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except ValueError as error:
        raise ValueError(f"{path.name} cannot be read: {error}") from None
    if not isinstance(about, dict) or not isinstance(about.get("continuous", []), list):
        raise ValueError(f"{path.name} is not a description of Open Ephys.")
    return about


def _folder(path, kind: str, one: dict) -> Path:
    """Where the files of a stream are. ValueError if that is not below the folder of the recording."""
    return foreign.beside(path, f"{kind}/{str(one.get('folder_name', '')).strip('/')}")


def _numbers(folder: Path, *names: str):
    """The first one that is there, read when it is used."""
    for name in names:
        if (path := folder / f"{name}.npy").exists():
            found = np.load(path, mmap_mode="r", allow_pickle=False)
            if found.ndim == 1:
                return found
    return None


class _Clock:
    """The times of a stream: `numbers` of its samples, and `seconds` of each, if the program has written them."""

    def __init__(self, folder: Path, rate: float):
        self.rate = rate
        self.new = (folder / "sample_numbers.npy").exists()  # version 0.6 and later
        self.numbers = _numbers(folder, "sample_numbers", "timestamps")
        self.seconds = _numbers(folder, "timestamps") if self.new else None

    def synced(self, a: int, b: int) -> bool:
        """The times of the samples from a to b can be used: the program writes -1 as long as the streams are not synchronized."""
        if self.seconds is None or b >= len(self.seconds):
            return False
        first, last = float(self.seconds[a]), float(self.seconds[b])
        return first >= 0 and abs(last - first - (b - a) / self.rate) <= 0.01 * (b - a) / self.rate + 1 / self.rate


class Stream(Pieces):
    def __init__(self, path, about: dict):
        folder, name = _folder(path, "continuous", about), str(about.get("stream_name") or about.get("folder_name", "")).strip("/")
        try:
            rate, count = float(about["sample_rate"]), int(about["num_channels"])
            channels = [(c["channel_name"], c.get("units") or ("V" if _is_input(c["channel_name"]) else "uV")) for c in about["channels"]]
            per_bit = [float(c["bit_volts"]) for c in about["channels"]]
            electrodes = [k for k, (c, (n, _)) in enumerate(zip(about["channels"], channels)) if _is_electrode(c, str(n))]
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"{name}: {type(error).__name__} {error}") from None
        if rate <= 0 or len(channels) != count:
            raise ValueError(f"{name}: its number of channels contradicts itself")
        n, read = raw(folder / "continuous.dat", count)
        self.clock = clock = _Clock(folder, rate)
        first = runs(clock.numbers[:n]) if clock.numbers is not None and len(clock.numbers) else [(0, 0)]
        ends, pieces = [*(at for at, _ in first[1:]), n], []
        self.exact_clock = bool(n) and all(clock.synced(a, b - 1) for (a, _), b in zip(first, ends))
        for (a, number), b in zip(first, ends):
            at = float(clock.seconds[a]) if self.exact_clock else number / rate
            pieces.append(Piece(b - a, at, lambda i, k, a=a: read(a + i, a + k)))
        if len(pieces) > 1:
            self.gaps = len(pieces) - 1
        if self.exact_clock and len(pieces) == 1 and n > rate:  # the board measured a little faster or slower than it says
            rate = (n - 1) / (float(clock.seconds[n - 1]) - float(clock.seconds[0]))
        words = SYNCED if self.exact_clock else "Times from the first sample"
        super().__init__(folder / "continuous.dat", name, channels, per_bit, rate, pieces, electrodes=electrodes, words=words)
        self.folder_name = str(about.get("folder_name", "")).strip("/")

    gaps = 0

    def moved(self, seconds: float) -> None:
        """So much earlier."""
        self._at = self._at - seconds


def _is_input(name) -> bool:
    """Of an NI board, or an analog input of an acquisition board. Version 0.6 does not say their unit, which is V."""
    return str(name).upper().startswith(("AUX", "ADC", "AI", "ANALOG"))


def _is_electrode(about: dict, name: str) -> bool:
    kind = str(about.get("identifier") or "")
    return not _is_input(name) and not name.upper().endswith("SYNC") and not kind.endswith((".adc", ".aux", ".sync")) and str(about.get("units") or "uV") not in ("V", "mV")


def _events(path, about: dict, streams: list, zero: float) -> list[Row]:
    """zero: time of the first sample of all streams, s; numbers of samples count by the clock of their own stream."""
    out = []
    for one in about.get("events") or ():
        folder = _folder(path, "events", one)
        rate = float(one.get("sample_rate") or 0) or next((s.rate for s in streams), 0.0)
        clock = _Clock(folder, rate)
        if clock.numbers is None or not len(clock.numbers) or len(clock.numbers) > MOST_EVENTS or rate <= 0:
            continue
        whose = next((s for s in streams if str(one.get("folder_name", "")).startswith(s.folder_name)), streams[0] if streams else None)
        exact = whose.exact_clock if whose else clock.seconds is not None and float(clock.seconds[0]) >= 0
        if exact and clock.seconds is not None:
            at = np.asarray(clock.seconds, float) - zero
        else:
            at = np.asarray(clock.numbers, float) / rate - zero
        if (text := _numbers(folder, "text")) is not None:
            out += rows_of_words(at, [t.decode("utf-8", "replace") if isinstance(t, bytes) else t for t in text], "Messages")
            continue
        states = _numbers(folder, "states", "channel_states")
        if states is None:
            continue
        n = min(len(at), len(states))
        order = np.argsort(at[:n], kind="stable")
        lines, at = np.asarray(states[:n], int)[order], at[order]
        name = str(one.get("stream_name") or one.get("source_processor") or "Input")
        out += [lines_of(f"{name}, line {line}", at[abs(lines) == line], lines[abs(lines) == line] > 0) for line in np.unique(abs(lines)) if line]
    return out


def _spikes(path, about: dict, streams: list, zero: float) -> list[Row]:
    out = []
    for one in about.get("spikes") or ():
        folder = _folder(path, "spikes", {"folder_name": one.get("folder_name") or one.get("folder") or ""})
        rate = float(one.get("sample_rate") or 0) or next((s.rate for s in streams), 0.0)
        clock = _Clock(folder, rate)
        if clock.numbers is None or not len(clock.numbers) or rate <= 0:
            continue
        exact = clock.seconds is not None and (not streams or any(s.exact_clock for s in streams))
        at = np.asarray(clock.seconds if exact else np.asarray(clock.numbers, float) / rate, float) - zero
        units = _numbers(folder, "clusters", "spike_clusters")
        units = np.zeros(len(at), int) if units is None or len(units) != len(at) else np.asarray(units, int)
        name = str(one.get("name") or one.get("channel_name") or folder.name)
        out += [Row(f"{name}, unit {u}" if u else f"{name}, spikes", np.sort(at[units == u]), np.sort(at[units == u])) for u in np.unique(units)]
    return out


def files_of(path) -> list[Path]:
    top = Path(path).parent
    return [Path(path), *(p for part in ("continuous", "events", "spikes") for p in sorted((top / part).rglob("*")) if p.is_file())]


def open_file(path) -> File:
    _about(path)
    return File(path).ready()


def signals_of(path, zero: float = 0.0) -> tuple[list, list[str]]:
    about, out, problems = _about(path), [], []
    for one in about.get("continuous", []):
        try:
            out.append(Stream(path, one))
        except (OSError, ValueError, AttributeError) as error:
            problems.append(f"a stream of {Path(path).name} cannot be shown: {error}")
    if out and len({s.exact_clock for s in out}) > 1:  # some are synchronized, others count for themselves
        for s in out:
            if not s.exact_clock:
                s.moved(s._at[0] - min(x._at[0] for x in out if x.exact_clock))
                s._words = s.words = "Not synchronized with the other streams: its first sample is put at theirs"
    zero = min((float(s._at[0]) for s in out if s.samples), default=0.0)
    for s in out:
        s.moved(zero)
        if s.gaps:
            problems.append(f"{s.kind}: samples are missing at {s.gaps:,} places. The times are right")
    if out:
        try:
            out[0]._rows = _events(path, about, out, zero) + _spikes(path, about, out, zero)
        except (OSError, ValueError, TypeError) as error:
            problems.append(f"the events of {Path(path).name} cannot be shown: {error}")
    return out, problems
