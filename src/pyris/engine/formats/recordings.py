"""Recordings of electrodes and cells made with the programs of many makers, read with Neo (neuralensemble.org/neo, BSD-3-Clause): Intan, Axon, Blackrock, Neuralynx, Plexon,
Spike2, TDT, and the older format of Open Ephys. They have signals, events and spikes, and no images.

  Intan       .rhd, .rhs     one file, or one for each minute; or info.rhd with a file for each kind of signal, or for each channel
  Axon        .abf           versions 1 and 2. Each sweep is a piece at its own time
  Blackrock   .ns1 to .ns6   the signals, and .nev with the same name: spikes and digital inputs
  Neuralynx   .ncs           a file for each channel; all in the folder are one recording, with their events (.nev) and spikes (.nse, .ntt)
  Plexon      .plx           not .pl2, which only the maker's own library can read
  Spike2      .smr, .smrx    .smrx with the maker's package sonpy (CED, GPL-3.0 or later)
  TDT         .tsq           a block, with its .tev, .tbk and .sev
  Open Ephys  .continuous    a file for each channel; all in the folder are one recording
"""

from __future__ import annotations

import re
import struct
import threading
import warnings
from datetime import datetime
from pathlib import Path

import numpy as np

from .. import foreign
from ..stim.rows import Row
from .extra import library
from .other import File
from .pieces import MOST_TO_SEARCH, Piece, Pieces, changes_in, counts_of, lines_of, rows_of_words

READERS = {".rhd": "IntanRawIO", ".rhs": "IntanRawIO", ".abf": "AxonRawIO", ".ncs": "NeuralynxRawIO", ".plx": "PlexonRawIO", ".smr": "Spike2RawIO", ".smrx": "CedRawIO", ".tsq": "TdtRawIO",
           ".continuous": "OpenEphysRawIO", ".nev": "BlackrockRawIO", **{f".ns{k}": "BlackrockRawIO" for k in range(1, 10)}}
BEGIN = {".abf": (0, (b"ABF ", b"ABF2")), ".plx": (0, (b"PLEX",)), ".smr": (2, (b"(C) CED",)), ".smrx": (0, (b"S64",)), ".rhd": (0, (b"\x02\x27\x91\xc6",)),
         ".rhs": (0, (b"\xac\x27\x91\xd6",)), ".ncs": (0, (b"####",)), ".continuous": (0, (b"header.",)), ".nev": (0, (b"NEURALEV", b"BREVENTS")),
         **{f".ns{k}": (0, (b"NEURALSG", b"NEURALCD", b"BRSMPGRP")) for k in range(1, 10)}}  # (place, what is there)
_PORT = re.compile(r"TTL (?:Input|Output) on (\S+) (?:board \d+ )?port (\d+) value \(0x([0-9A-Fa-f]{1,8})\)")  # words of Neuralynx
MINUTE = re.compile(r"(.+)_(\d{6}_\d{6})")  # Intan begins a new file so often as it is told, with the time in its name
JOINED_S = 2.0  # the names have whole seconds
GAP_MS = 1.0  # shorter ones are taken for the drift between two clocks (Neuralynx)
_BLACKROCK = [f".ns{k}" for k in range(9, 0, -1)] + [".nev"]


def main_in(folder, name: str, names, stop=None) -> Path:
    """The file that stands for the whole recording. names: of all files in the folder."""
    folder, stem, ending = Path(folder), Path(name).stem, Path(name).suffix.lower()
    if ending in _BLACKROCK:
        same = {Path(n).suffix.lower(): n for n in names if Path(n).stem == stem}
        name = next((same[e] for e in _BLACKROCK if e in same), name)
    elif ending in (".ncs", ".continuous"):
        name = min((n for n in names if n.lower().endswith(ending)), key=_by_number, default=name)
    elif ending in (".rhd", ".rhs") and (m := MINUTE.fullmatch(stem)):
        name = _minutes(folder, m[1], ending, names, name)[0]
    return folder / name


def files_of(path) -> list[Path]:
    path = Path(path)
    ending, names = path.suffix.lower(), sorted(p.name for p in path.parent.iterdir())
    if ending in _BLACKROCK:
        return [path.with_name(n) for n in names if Path(n).stem == path.stem and Path(n).suffix.lower() in _BLACKROCK]
    if ending == ".ncs":
        return [path.with_name(n) for n in names if Path(n).suffix.lower() in (".ncs", ".nev", ".nse", ".ntt", ".nst")]
    if ending == ".continuous":
        return [path.with_name(n) for n in names if Path(n).suffix.lower() in (".continuous", ".events", ".spikes", ".openephys")]
    if ending == ".tsq":
        return [path.with_name(n) for n in names if n.startswith(path.stem) and Path(n).suffix.lower() in (".tsq", ".tev", ".tbk", ".tdx", ".sev")]
    if ending in (".rhd", ".rhs"):
        if path.stem == "info":
            return [path, *(path.with_name(n) for n in names if n.endswith(".dat"))]
        if m := MINUTE.fullmatch(path.stem):
            return [path.with_name(n) for n in _minutes(path.parent, m[1], ending, names, path.name)]
    return [path]


def _by_number(name: str) -> list:
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", name)]


def _minutes(folder, base: str, ending: str, names, name: str) -> list[str]:
    """The files of Intan that go on where the one before ended: each lasted until the next one began. All but the last one of a recording are equally large."""
    found = []
    for n in names:
        if Path(n).suffix.lower() == ending and (m := MINUTE.fullmatch(Path(n).stem)) and m[1] == base:
            try:
                found.append((datetime.strptime(m[2], "%y%m%d_%H%M%S"), n, (Path(folder) / n).stat().st_size))
            except (OSError, ValueError):
                continue
    runs, steps = [], []
    for at, n, size in sorted(found):
        if runs and size <= runs[-1][-1][2] == runs[-1][0][2]:
            step = (at - runs[-1][-1][0]).total_seconds()
            if step > 0 and step % 60 in (0, 1, 59) and (steps[-1] is None or abs(step - steps[-1]) <= JOINED_S):
                runs[-1].append((at, n, size))
                steps[-1] = step
                continue
        runs.append([(at, n, size)])
        steps.append(None)
    return next(([n for _, n, _ in run] for run in runs if name in (n for _, n, _ in run)), [name])


class _Reader:
    """A file, or a folder of them, as Neo reads it. One thread at a time."""

    def __init__(self, path):
        path = Path(path)
        ending, self.path = path.suffix.lower(), path
        if ending == ".smrx":
            library("sonpy")
        rawio = library("neo.rawio")
        if ending == ".tsq":
            rawio.tdtrawio.is_tdtblock = lambda folder: True  # else it wants a .tdx, which it does not read
        how = {".ncs": {"dirname": str(path.parent), "gap_tolerance_ms": GAP_MS}, ".continuous": {"dirname": str(path.parent)}, ".tsq": {"dirname": str(path)}, ".plx": {"filename": str(path), "progress_bar": False}}
        if ending in _BLACKROCK:
            nsx = [int(e[3]) for e in _BLACKROCK[:-1] if path.with_suffix(e).exists()]
            how[ending] = {"filename": str(path.with_suffix("")), "nsx_to_load": nsx or None, "load_nev": path.with_suffix(".nev").exists()}
        self.lock = threading.Lock()
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                self.io = getattr(rawio, READERS[ending])(**how.get(ending, {"filename": str(path)}))
                self.io.parse_header()
        except OSError:
            raise
        except Exception as error:  # Neo raises what comes up
            raise ValueError(f"{path.name} cannot be read: {type(error).__name__} {foreign.words(error)[:300]}") from error
        self.header = self.io.header
        self.parts = [(b, s) for b in range(self.io.block_count()) for s in range(self.io.segment_count(b))]

    def read(self, b: int, s: int, stream: int):
        def some(first: int, last: int):
            with self.lock:
                return self.io.get_analogsignal_chunk(b, s, int(first), int(last), stream)
        return some

    def tags(self) -> dict[str, list]:
        """The comments of Axon. Neo takes their times for samples, which they are in few files, and looks for those of the first version at a wrong place."""
        info = self.io._axon_info
        of = info if "fSynchTimeUnit" in info else info["protocol"]
        unit = float(of["fSynchTimeUnit"]) * 1e-6 or 1 / float(self.io._sampling_rate) / len(self.header["signal_channels"])
        end = max(float(self.io.segment_t_stop(b, s)) for b, s in self.parts)
        if of is info:
            with open(self.path, "rb") as f:
                f.seek(max(0, int(info["lTagSectionPtr"])) * 512)
                some = f.read(64 * min(max(0, int(info["lNumTagEntries"])), 100_000))
            found = list(struct.iter_unpack("<i56shh", some[:len(some) // 64 * 64]))
        else:
            found = [(t["lTagTime"], bytes(t["sComment"]), t["nTagType"], 0) for t in info["listTag"]]
        tags = [(at * unit, words.split(b"\0")[0].decode("cp1252", "replace").strip(" <>") or "Tag") for at, words, kind, _ in found if 0 <= kind <= 4]
        tags = [t for t in tags if 0 < t[0] <= end]  # others are left over from a part of the file that is not there
        return {"Tag": [(np.array([t for t, _ in tags]), np.zeros(len(tags)), [w for _, w in tags])]} if tags else {}


def _clean(text) -> str:
    return foreign.words(str(text).split("\0")[0].strip())


def _named(name: str) -> str:
    """How Neo calls a group of channels, in shorter words."""
    if m := re.fullmatch(r"nsx(\d)", name):
        return f"Blackrock .ns{m[1]}"
    if m := re.fullmatch(r"stream\d+_(\d+)Hz_.*", name):
        return f"Neuralynx {m[1]} Hz"
    if m := re.fullmatch(r"(?:RH[DS]2000|USB board)? ?(.*) channel", name):
        return m[1][:1].upper() + m[1][1:]
    return re.sub(r"^Signal stream (\d+)$|^\d+ (\d+)chans$", lambda m: f"Spike2 {int(m[1]) + 1}" if m[1] else f"Spike2, {m[2]} channels", name)


def _streams(readers: list[_Reader], shifts: list[float]) -> tuple[list, list[str]]:
    """(description of each stream with its pieces, what cannot be shown)"""
    first, out, problems = readers[0], [], []
    channels = first.header["signal_channels"]
    ending = first.path.suffix.lower()
    unknown = "mV" if ending == ".plx" else ""  # Neo knows the steps, but not that they are of mV
    for k, stream in enumerate(first.header["signal_streams"]):
        name, of = _named(_clean(stream["name"])), channels[channels["stream_id"] == stream["id"]]
        if not len(of):
            continue
        pieces = []
        for r, shift in zip(readers, shifts):
            here = r.header["signal_channels"]
            if len(r.header["signal_streams"]) != len(first.header["signal_streams"]) or list(here["name"]) != list(channels["name"]):
                problems.append(f"{r.path.name} has other channels than {first.path.name}, and is left out")
                continue
            for b, s in r.parts:
                n = int(r.io.get_signal_size(b, s, k))
                if n > 0:
                    pieces.append(Piece(n, shift + float(r.io.get_signal_t_start(b, s, k)), r.read(b, s, k)))
        if not pieces:
            continue
        if len({(c["dtype"], float(c["sampling_rate"])) for c in of}) > 1:
            problems.append(f"{name}: its channels are of different kinds, and cannot be shown")
            continue
        gain = np.array([float(c["gain"]) for c in of])
        gain[gain == 0] = 1.0
        offset = np.array([float(c["offset"]) for c in of]) / gain
        whole = np.round(offset)
        # TDT writes no unit: V, mV or µV, as the experiment was set up. Neo calls all of them µV
        out.append({"name": name, "channels": [(_clean(c["name"]), "" if ending == ".tsq" else _clean(c["units"]) or unknown) for c in of], "gain": gain,
                    "offset": np.where(abs(offset - whole) < 1e-3, whole, offset), "rate": float(of[0]["sampling_rate"]), "dtype": np.dtype(str(of[0]["dtype"])), "pieces": pieces})
    return out, problems


def _spikes(r: _Reader, shift: float) -> dict[str, list]:
    """{unit: times}"""
    out: dict = {}
    for k, unit in enumerate(r.header["spike_channels"]):
        for b, s in r.parts:
            if not r.io.spike_count(b, s, k):
                continue
            at = r.io.rescale_spike_timestamp(r.io.get_spike_timestamps(b, s, k), "float64")
            out.setdefault(_clean(unit["name"]) or f"unit {k + 1}", []).append(np.asarray(at, float) + shift)
    return out


def _events(r: _Reader, shift: float) -> dict[str, list]:
    """{channel: [(times, how long, words)]}"""
    if r.path.suffix.lower() == ".abf":
        return r.tags()
    out: dict = {}
    for k, one in enumerate(r.header["event_channels"]):
        for b, s in r.parts:
            if not r.io.event_count(b, s, k):
                continue
            at, long, words = r.io.get_event_timestamps(b, s, k)
            long = np.zeros(len(at)) if long is None else np.asarray(r.io.rescale_epoch_duration(long, "float64", k), float)
            at = np.asarray(r.io.rescale_event_timestamp(at, "float64", k), float) + shift
            words = [w.decode("utf-8", "replace") if isinstance(w, bytes) else str(w) for w in np.asarray(words)] if words is not None else [""] * len(at)
            out.setdefault(_clean(one["name"]) or f"events {k + 1}", []).append((at, long, words))
    return out


def _number(word: str) -> str:
    """The value of an event of TDT: Neo gives the bits of the number."""
    return f"{struct.unpack('<d', struct.pack('<q', int(word)))[0]:g}" if word.isdecimal() and 1 << 52 < int(word) < 1 << 63 else word


def _inputs(events: dict) -> tuple[dict, list[Row]]:
    """(messages, digital lines) of Neuralynx. Neo sorts them by kind and by the state of all lines of a port, which are said again in the words."""
    messages, ports = {}, {}
    for name, parts in events.items():
        base = re.split(r" event_id=", name)[0]
        for at, long, words in parts:
            for t, w in zip(at, words):
                if m := _PORT.search(w):
                    ports.setdefault(f"{_clean(m[1])} port {m[2]}", []).append((t, int(m[3], 16)))
                else:
                    messages.setdefault(base if base != "unknown" else "Events", []).append((np.array([t]), np.zeros(1), [w]))
    rows = []
    for port, changes in ports.items():
        at, value = (np.array(x) for x in zip(*sorted(changes)))
        rows += [lines_of(f"{port}, line {bit}", at, value >> bit & 1 != 0) for bit in range(32) if (value >> bit & 1).any()]
    return messages, rows


def _rows(readers, shifts) -> tuple[list[Row], list[Row], list[str]]:
    """(events, spikes, what cannot be read)"""
    spikes, events, problems = {}, {}, []
    for r, shift in zip(readers, shifts):
        for into, make, what in ((events, _events, "events"), (spikes, _spikes, "spikes")):
            try:
                for name, some in make(r, shift).items():
                    into.setdefault(name, []).extend(some)
            except Exception as error:
                problems.append(f"the {what} of {r.path.name} cannot be read: {type(error).__name__} {foreign.words(error)[:200]}")
    out = []
    if readers[0].path.suffix.lower() == ".ncs":
        events, out = _inputs(events)
    for name, parts in events.items():
        at, long = (np.concatenate([p[i] for p in parts]) for i in (0, 1))
        words = [_clean(w) for p in parts for w in p[2]]
        if readers[0].path.suffix.lower() == ".tsq":
            words = [_number(w) for w in words]
        if name.startswith("digital_input_port") and all(w.isdecimal() for w in words):  # Blackrock: what all lines were, each time one changed
            order, numbers = np.argsort(at, kind="stable"), np.array([int(w) for w in words], np.int64)
            for bit in range(16):
                high = numbers[order] >> bit & 1 != 0
                if high.any() and not high.all():
                    out.append(lines_of(f"Digital input {bit + 1}", at[order], high))
            continue
        if np.nanmax(long, initial=0) > 0:
            order = np.argsort(at, kind="stable")
            out.append(Row(name, at[order], at[order] + np.nan_to_num(long[order], posinf=0)))
        elif not any(words):
            out.append(Row(name, np.sort(at), np.sort(at)))
        else:
            out += [row if row.name == name else row._replace(name=f"{name} {row.name}") for row in rows_of_words(at, words, name)]
    return out, [Row(name, at, at) for name, parts in spikes.items() for at in [np.sort(np.concatenate(parts))]], problems


def _lines(readers, streams, shifts, problems) -> list[Row]:
    """When the digital inputs of Intan went on and off."""
    out = []
    for s in streams:
        if "digital" not in s["name"].lower():
            continue
        if sum(p.stat().st_size for r in readers for p in ([r.path] if r.path.stem != "info" else [r.path.with_name("digitalin.dat"), r.path.with_name("digitalout.dat")]) if p.exists()) > MOST_TO_SEARCH:
            problems.append("the file is too large to look through for the changes of its digital lines: they are shown as signals only")
            break
        for (_, column), (at, high) in changes_in([(p.count, p.at, p.read) for p in s["pieces"]], s["rate"], bits=1).items():
            out.append(lines_of(s["channels"][column][0], at, high))
    return out


def _is_electrode(ending: str, stream: dict, name: str, unit: str) -> bool:
    if ending in (".rhd", ".rhs"):
        return stream["name"].lower() == "amplifier"
    if ending == ".tsq":
        return len(stream["channels"]) > 1 and stream["rate"] > 500
    if ending == ".continuous":
        return "CH" in name.upper() or unit.lower() == "uv"
    return ending in (".ncs", ".plx", *_BLACKROCK) and unit.lower() in ("uv", "µv", "mv", "v") and not name.lower().startswith(("ainp", "analog", "ai0", "ai1"))


def open_file(path) -> File:
    path = Path(path)
    if path.suffix.lower() == ".pl2":
        raise ValueError(f"{path.name} can only be read with a library of Plexon. Save it as .plx in Plexon's Offline Sorter or PlexUtil, which pyRIS can open.")
    at, begins = BEGIN.get(path.suffix.lower(), (0, ()))
    with open(path, "rb") as f:
        f.seek(at)
        begin = f.read(8)
    if begins and not begin.startswith(begins):
        raise ValueError(f"{path.name} is damaged, or of another program than its ending says.")
    library("neo")
    return File(path).ready()


def signals_of(path, zero: float = 0.0) -> tuple[list, list[str]]:
    path = Path(path)
    ending, files = path.suffix.lower(), [path.name]
    if ending in (".rhd", ".rhs") and (m := MINUTE.fullmatch(path.stem)):
        files = _minutes(path.parent, m[1], ending, [p.name for p in path.parent.iterdir()], path.name)
    readers = [_Reader(path.with_name(name)) for name in files]
    try:
        return _signals(path, ending, readers)
    except OSError:
        raise
    except Exception as error:
        raise ValueError(f"{type(error).__name__} {foreign.words(error)[:300]}") from error


def _signals(path, ending: str, readers: list[_Reader]) -> tuple[list, list[str]]:
    shifts = [0.0]
    for before in readers[:-1]:  # the numbers of the samples go on from one file of Intan to the next
        shifts.append(shifts[-1] + max(float(before.io.segment_t_stop(b, s)) for b, s in before.parts))
    streams, problems = _streams(readers, shifts)
    events, spikes, wrong = _rows(readers, shifts)
    problems += wrong
    zero = min((p.at for s in streams for p in s["pieces"]), default=None)
    if zero is None:
        times = [float(r.on[0]) for r in (*events, *spikes)]
        zero = min(times, default=0.0) if min(times, default=0.0) > 1e6 else 0.0  # the clock of the computer
    for s in streams:
        for p in s["pieces"]:
            p.at -= zero
        s["pieces"] = _apart(s["pieces"], s["rate"], problems)
    moved = [[r._replace(on=r.on - zero, off=r.off - zero) for r in rows] for rows in (events, spikes)]
    if ending in (".rhd", ".rhs"):
        moved[0] += _lines(readers, streams, shifts, problems)
    out = []
    for s in streams:
        electrodes = [k for k, (name, unit) in enumerate(s["channels"]) if _is_electrode(ending, s, name, unit)]
        cells = range(len(s["channels"])) if ending == ".abf" else ()
        out.append(Pieces(path, s["name"] if len(streams) > 1 or s["name"] != "Signals" else "Axon", s["channels"], s["gain"], s["rate"], s["pieces"], s["dtype"], electrodes, offset=s["offset"], cells=cells))
    sweeps = max((s["pieces"] for s in streams), key=len, default=[])
    if ending == ".abf" and len(sweeps) > 1:
        begin = np.array([p.at for p in sweeps])
        moved[0].insert(0, Row("Sweeps", begin, begin + [p.count / streams[0]["rate"] for p in sweeps]))
    rows = [*moved[0], *moved[1]]
    if out:
        out[0]._rows = rows
    elif rows:
        out = [counts_of(path, moved[1] or moved[0], "The file has spikes or events, but no signals", "Spikes per second" if moved[1] else "Events per second")]
        out[0]._rows = rows
    else:
        raise ValueError(f"{path.name} has no signals, spikes or events.")
    return out, problems


def _apart(pieces: list[Piece], rate: float, problems: list[str]) -> list[Piece]:
    """Parts that begin before the one before has ended have no common clock. They follow each other."""
    pieces = sorted(pieces, key=lambda p: p.at)
    if all(b.at - a.at > (a.count - 1) / rate for a, b in zip(pieces, pieces[1:])):
        return pieces
    end = pieces[0].at
    for p in pieces:
        p.at, end = end, end + p.count / rate
    problems.append("the file does not say when its parts began: they follow each other, without the pauses")
    return pieces
