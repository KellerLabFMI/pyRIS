"""The EEG of a person also as BrainVision files, which MNE, EEGLAB, FieldTrip and BrainVision Analyzer open: a head (.vhdr) and the markers (.vmrk) beside the raw data.

The samples are not copied: the head names the .dat file that is there already. Written once the recording has its name, because both files hold it. They are made from the
.oebin file and the list of the events, so they can be made again at any time.
"""

from __future__ import annotations

import csv
import datetime
import json
from pathlib import Path

from .. import savefile

HEAD, MARKERS = ".vhdr", ".vmrk"
UNITS = {"uV": "µV", "g": "g", "V": "V", "mV": "mV"}  # all others as they are
START = "Start trigger"


def _safe(text) -> str:
    r"""In a line whose parts have commas between them; \1 stands for one."""
    return "".join(c if c.isprintable() else " " for c in str(text)).replace(",", r"\1")


def markers_of(events: Path, samples: int) -> list[tuple[int, str, str]]:
    """(sample in the file from 0, type, text) of the markers in a list of events. Those beyond the file are left out."""
    if not events.is_file():
        return []
    with open(events, encoding="utf-8", newline="") as f:
        rows = [r for r in csv.reader(f) if len(r) == 6 and r[2] == "marker"]
    return sorted((at, r[5], r[3]) for r in rows if 0 <= (at := int(r[0])) < samples)


def write(dat: Path, events: Path, samples: int, started: datetime.datetime | None = None) -> list[Path]:
    """Both files beside the raw data. OSError: they could not be written; ValueError: the description of the raw data cannot be used."""
    about = json.loads(dat.with_suffix(".oebin").read_text(encoding="utf-8"))
    stream = about["continuous"][0]
    if about.get("sample_format") != "float32":
        raise ValueError(f"{dat.name} has no floating point numbers")
    electrodes = {k for k, c in enumerate(stream["channels"]) if str(c.get("input", "")).upper().startswith("EEG")}
    reference, ground = about.get("reference_electrode", ""), about.get("ground_electrode", "")
    lines = ["Brain Vision Data Exchange Header File Version 1.0", "; Written by pyRIS", "", "[Common Infos]", "Codepage=UTF-8", f"DataFile={dat.name}",
             f"MarkerFile={dat.with_suffix(MARKERS).name}", "DataFormat=BINARY", "DataOrientation=MULTIPLEXED", f"NumberOfChannels={stream['num_channels']}",
             "; Time from one sample to the next in microseconds", f"SamplingInterval={1e6 / stream['sample_rate']:.10g}", "", "[Binary Infos]", "BinaryFormat=IEEE_FLOAT_32", "",
             "[Channel Infos]", "; Name, reference, resolution, unit"]
    lines += [f"Ch{k + 1}={_safe(c['channel_name'])},{_safe(reference) if k in electrodes else ''},{c['bit_volts']:.10g},{_safe(UNITS.get(c['units'], c['units']))}"
              for k, c in enumerate(stream["channels"])]
    lines += ["", "[Comment]", f"Reference electrode: {reference or 'not entered'}", f"Ground electrode: {ground or 'not entered'}"]
    trigger = (about.get("start_trigger") or {}).get("high_at_sample")
    marks = markers_of(events, samples)
    if trigger is not None and 0 <= trigger < samples:
        marks = sorted([*marks, (trigger, "Comment", START)], key=lambda m: m[0])
    when = f",{started:%Y%m%d%H%M%S%f}" if started else ""
    text = ["Brain Vision Data Exchange Marker File, Version 1.0", "", "[Common Infos]", "Codepage=UTF-8", f"DataFile={dat.name}", "", "[Marker Infos]",
            "; Type, text, sample (from 1), length in samples, channel (0: all)", f"Mk1=New Segment,,1,1,0{when}"]
    text += [f"Mk{n}={_safe(kind) or 'Comment'},{_safe(words)},{at + 1},1,0" for n, (at, kind, words) in enumerate(marks, 2)]
    paths = [dat.with_suffix(MARKERS), dat.with_suffix(HEAD)]  # the head last: with it the recording is complete
    for path, content in zip(paths, (text, lines)):
        savefile.write_text(path, "\n".join(content) + "\n")
    return paths
