"""The EEG of a person in an NWB file. Its electrodes are ScalpElectricalSeries with a table that has their names. What else the amplifier recorded (light sensor, acceleration) is a series
of its own: it was not measured on the head."""

from __future__ import annotations

import json

import numpy as np

from . import types

UNKNOWN = "not entered"
VOLTS = {"V": 1.0, "mV": 1e-3, "uV": 1e-6, "µV": 1e-6, "nV": 1e-9}


def columns_of(oebin) -> tuple[list[int], list[int], dict] | None:
    """(columns of the electrodes, the others, the description of the raw data). None: this is no EEG of a person."""
    about = json.loads(oebin.read_text(encoding="utf-8"))
    if about.get("sample_format") != "float32":
        return None
    channels = about["continuous"][0]["channels"]
    electrodes = [k for k, c in enumerate(channels) if str(c.get("input", "")).upper().startswith("EEG") and c.get("units") in VOLTS]
    return (electrodes, [k for k in range(len(channels)) if k not in electrodes], about) if electrodes else None


def series(file, name: str, about: dict, columns: list[int], data, start: float, rate: float):
    """ScalpElectricalSeries, whose electrodes are added to the table of this NWBFile."""
    stream = about["continuous"][0]
    channels = [stream["channels"][k] for k in columns]
    reference, ground = (str(about.get(f"{k}_electrode") or "").strip() or UNKNOWN for k in ("reference", "ground"))
    device = file.create_device(name=f"{name}_amplifier", description=str(stream.get("source_processor_name") or UNKNOWN))
    group = file.create_electrode_group(name=f"{name}_scalp", description="Electrodes on the head of a person", location="scalp", device=device)
    if file.electrodes is None or "label" not in file.electrodes.colnames:
        file.add_electrode_column("label", "Name of the electrode, as it was entered in pyRIS")
    first = len(file.electrodes) if file.electrodes is not None else 0
    for c in channels:
        file.add_electrode(location="scalp", group=group, reference=reference, label=str(c["channel_name"]))
    scale = np.array([float(c["bit_volts"]) * VOLTS[c["units"]] for c in channels])
    same = np.all(scale == scale[0])
    return types()["ScalpElectricalSeries"](
        name=name, description=f"EEG of a person [sample, electrode]. Electrodes: {', '.join(str(c['channel_name']) for c in channels)}", data=data,
        electrodes=file.create_electrode_table_region(list(range(first, first + len(channels))), "The electrodes, in the order of the columns of data"),
        conversion=float(scale[0]) if same else 1.0, **({} if same else {"channel_conversion": scale}), starting_time=start, rate=rate, reference=reference, ground=ground)
