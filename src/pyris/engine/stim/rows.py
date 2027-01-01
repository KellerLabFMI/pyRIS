"""The stimulation of a recording as lines over time, to be shown in line with its traces: of the one that runs, or from its files. No Qt."""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import NamedTuple

import numpy as np

from ..optics import laser_nm, load_optics, microscope
from .modules import MODULES


OTHERS = {"vr": "VR perturbation"}  # in the files, but not given by a module of this page


class Row(NamedTuple):
    """The pulses of one line, in s from the start of the recording, in the order in which they begin. forms: as in control.Play; empty: TTL.
    nm: the wavelength of its light, if it is known: its colour is that of the light."""
    name: str
    on: np.ndarray
    off: np.ndarray
    forms: tuple = ()
    nm: float | None = None


def source_nm(cfg: dict, key: str, name: str = "", signal: str = "trigger") -> float | None:
    """The wavelength of the light that a module gives: of opto that of the laser on the Optics page, of an own module the one in its name (LED 595).
    What was entered about the device under Devices counts first."""
    entered = re.search(r"\b([3-9]\d\d) ?nm\b", str((((cfg.get("stim") or {}).get("devices") or {}).get(key) or {}).get("light", "")))
    if entered and signal == "trigger":
        return float(entered[1])
    if key == "opto":
        if signal != "trigger":  # the control light, whose wavelength is not known, and the signal to the VR controller
            return None
        return laser_nm(cfg, microscope(load_optics(cfg))) if cfg.get("laser") else None
    if key in MODULES and MODULES[key].nm:
        return MODULES[key].nm
    light = re.search(r"\b([3-7]\d\d) ?nm\b|\b(?:led|laser|light|obis|solis) ?([3-7]\d\d)\b", name, re.IGNORECASE)
    return float(light[1] or light[2]) if light else None


def line_name(module, signal: str) -> str:
    """What a line is called in a plot. module: a Module."""
    what = module.row if signal == "trigger" else module.signals.get(signal, signal).removesuffix(" line")
    return f"{module.name}, {what}" if what else module.name


def rows_of_run(engine) -> list[Row]:
    """What the recording that runs gives, the pulses to come too. What another computer gives is not known here."""
    job = engine.job or {}
    out, stim = [], getattr(engine, "stim", None)
    if stim is None:
        return out
    pulses, table = job.get("pulses"), job.get("table")
    if pulses is not None:  # two-photon: timed by the lines of the scanner
        out.append(Row(MODULES["opto"].name, pulses.on / pulses.line_rate_hz, pulses.off / pulses.line_rate_hz, nm=source_nm(engine.cfg, "opto")))
    elif table is not None and table.log:
        on, off = np.array([row[:2] for row in table.log], float).T / job["schedule"].sample_rate_hz
        out.append(Row(MODULES["opto"].name, on, off, nm=source_nm(engine.cfg, "opto")))
    rate = stim.rate() if job.get("stim") else 1.0
    for p in job.get("stim") or ():
        name = line_name(stim.modules[p.module], p.signal)
        out.append(Row(name, p.on / rate, p.off / rate, p.forms, source_nm(engine.cfg, p.module, name, p.signal)))
    return out


def name_of(key: str, signal: str, modules=MODULES) -> str:
    """What the line of a module is called in a plot, also of a module that this setup does not have."""
    if key in modules:
        return line_name(modules[key], signal)
    return OTHERS.get(key) or (key if signal == "trigger" else f"{key}, {signal}")


def forms_of(pulses) -> tuple:
    """Row.forms of pulses with (shape, volts or µA) each."""
    out = []
    for what in pulses:
        if what[0] == "ttl":
            return ()
        if out and out[-1][1:] == what:
            out[-1] = (out[-1][0] + 1, *what)
        else:
            out.append((1, *what))
    return tuple(out)


def rows_of_files(folders, base: str, modules=MODULES, cfg: dict | None = None) -> list[Row]:
    """What was given in a recording: laser pulses (_stim.csv) and all other modules (_estim.csv). modules: of the setup, for the names of own ones. cfg: for the
    wavelength of its laser.
    Raises OSError or ValueError if a file cannot be read."""
    out = []
    for ending in ("stim", "estim"):
        path = next((p for f in dict.fromkeys(map(Path, folders)) if (p := f / f"{base}_{ending}.csv").exists()), None)
        if path is None:
            continue
        groups, before = {}, None
        with open(path, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                if "light" in r:  # holograms: a row for each target of a pulse, and pulses that got no light
                    again, before = r["on_s"] == before, r["on_s"]
                    if again or r["light"] == "0":
                        continue
                groups.setdefault((r.get("module", "opto"), r.get("signal", "trigger")), []).append(r)
        for (key, signal), rs in groups.items():
            try:
                on, off = (np.array([float(r[k]) for r in rs]) for k in ("on_s", "off_s"))
                forms = forms_of((r.get("shape", "ttl"), float(r.get("volts") or r.get("current_ua") or 0)) for r in rs)
                name = name_of(key, signal, modules)
                out.append(Row(name, on, off, forms, source_nm(cfg or {}, key, name, signal)))
            except (KeyError, TypeError) as error:
                raise ValueError(f"{path.name} has no {error}") from error
    return out
