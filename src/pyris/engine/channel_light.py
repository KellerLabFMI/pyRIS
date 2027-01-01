"""Emission filter and illumination of each channel: entered once for a setup, confirmed once by every user, and written into every recording. No Qt.

The filters are in the microscope, so their values belong to the setup and not to a profile: filters.yaml beside its settings.yaml. A user has confirmed them
if the values, the light source and the channels are still those that this user saw. After a change, or with a channel that was not there before, everybody is asked again.

Until something is entered, the number in the name of a channel is its filter (ch525: 525 nm), unless the channel is named after its light (ch405 of an LED with
405 nm). With a two-photon laser the illumination is its wavelength at the recording: pyRIS has it already, and it is not entered here.
"""

from __future__ import annotations

import copy
import datetime as dt
import re
from pathlib import Path

import yaml

from . import journal
from .config import read_yaml
from .savefile import write_text
from .timing import channels_from_config

UNKNOWN = "not entered"
NONE = "none"  # there is no emission filter
ENGINES = ("widefield", "twophoton")
_KEY = "_filters"  # in cfg: what filters.yaml says. It is replaced as a whole, never changed, so a recording that runs keeps its own


def applies(cfg: dict) -> bool:
    return (cfg.get("rig") or {}).get("engine", "widefield") in ENGINES


def by_laser(cfg: dict) -> bool:
    """All channels have the light of the two-photon laser."""
    return "detectors" in cfg


def _file(cfg: dict) -> Path | None:
    """What was confirmed while trying with simulated devices does not count for the real ones."""
    path = cfg.get("_path")
    return Path(path).with_name("filters_simulated.yaml" if cfg.get("_simulate") else "filters.yaml") if path else None


def _said(cfg: dict) -> dict:
    if _KEY not in cfg:
        file, said = _file(cfg), {}
        try:
            said = read_yaml(file) if file else {}
            if not all(isinstance(said.get(k) or {}, dict) for k in ("channels", "confirmed")):
                raise ValueError(f"{file.name} has the wrong form.")
        except (OSError, ValueError) as error:  # nothing that is needed to record: it is asked for again
            journal.write("WARN", f"The filters that were entered could not be read: {error}")
            said = {}
        cfg[_KEY] = {k: said.get(k) or {} for k in ("channels", "confirmed")}
    return cfg[_KEY]


def _sources(cfg: dict) -> dict[str, dict | None]:
    """The channels that are recorded now, each with its LED."""
    if by_laser(cfg):
        return {c["suffix"]: None for c in cfg["channels"]}
    return {c["suffix"]: cfg["leds"][c["led"]] for c in channels_from_config(cfg)}


def _in_name(suffix: str, light_nm: float) -> float | None:
    found = re.fullmatch(r"\D*(\d{3})\D*", suffix)
    nm = float(found[1]) if found else 0.0
    return nm if 400 <= nm <= 900 and nm > light_nm + 10 else None


def channels(cfg: dict) -> dict[str, dict]:
    """{suffix: filter_nm (middle, None: not entered, "none": no filter), width_nm (None: not entered), light_nm (None: not entered), source}.
    light_nm and source are missing if the light is that of the two-photon laser."""
    out = {}
    for suffix, led in _sources(cfg).items():
        own = _said(cfg)["channels"].get(suffix)
        own = own if isinstance(own, dict) else {}
        light = float((led or {}).get("center_nm") or 0)
        of = {"filter_nm": own.get("filter_nm", _in_name(suffix, light)), "width_nm": own.get("width_nm")}
        if led is not None:
            source = f"{led['name']}, {light:g} nm"
            same = own.get("source") == source  # another LED since: what was entered for the one before does not describe it
            of.update(light_nm=own.get("light_nm") if same else light or None, source=source)
        out[suffix] = of
    return out


def user(cfg: dict) -> str:
    return str(cfg.get("_profile") or "").partition("/")[0]


def confirmed(cfg: dict) -> bool:
    """This user has confirmed what is entered now."""
    by = _said(cfg)["confirmed"].get(user(cfg))
    seen = by.get("channels") if isinstance(by, dict) else None
    return isinstance(seen, dict) and all(seen.get(suffix) == of for suffix, of in channels(cfg).items())


def confirm(cfg: dict, entered: dict[str, dict]) -> None:
    """Keeps these values (form of channels()) for the setup, and that this user has confirmed them. ValueError, with the reason, if something is missing."""
    now = channels(cfg)
    if missing := [s for s in now if entered[s]["filter_nm"] is None]:
        raise ValueError(f"Enter the emission filter of {' and '.join(missing)}, or tick No filter.")
    if missing := [s for s, of in now.items() if "light_nm" in of and entered[s]["light_nm"] is None]:
        raise ValueError(f"Enter the illumination of {' and '.join(missing)}.")
    values = {s: {**of, **{k: entered[s][k] for k in of if k != "source"}} for s, of in now.items()}
    before = {k: v for k, v in cfg.items() if k != _KEY}  # another window or program may have written since
    said = copy.deepcopy(_said(before))
    by = said["confirmed"].get(user(cfg))
    seen = by.get("channels") if isinstance(by, dict) else None
    said["channels"].update(values)
    said["confirmed"][user(cfg)] = {"at": dt.datetime.now().isoformat(timespec="seconds"), "channels": {**(seen if isinstance(seen, dict) else {}), **copy.deepcopy(values)}}
    if file := _file(cfg):
        write_text(file, "# Emission filter and illumination of each channel, entered in the settings of pyRIS, and which user has confirmed them.\n"
                         + yaml.safe_dump(said, sort_keys=False))
    cfg[_KEY] = said


def for_file(cfg: dict, suffix: str) -> dict:
    """What a recording says about this channel, in words where something is not known."""
    of = channels(cfg).get(suffix)
    if of is None:
        return {}

    def words(value):
        return UNKNOWN if value is None else value if isinstance(value, str) else f"{value:g}"
    out = {"emission_filter_nm": words(of["filter_nm"]), "emission_filter_width_nm": words(NONE if of["filter_nm"] == NONE else of["width_nm"])}
    if "light_nm" in of:
        out["illumination_nm"] = words(of["light_nm"])
    return {**out, "filters_confirmed": "yes" if confirmed(cfg) else "no"}
