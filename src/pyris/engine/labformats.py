"""The standard file formats of a lab, entered once for all setups under `formats` in pyris/rigs/lab.yaml of its lab-config. No Qt.

    formats:
      widefield: wid                          one entry for each source of data, see SOURCES
      two_photon: {format: bin, ending: raw}  the same format with another ending of the raw file, where the program can have one (its setting raw_ending)
      behaviour_camera: eye
      compressed_copy: gzip                   and what is made beside them, see EXTRAS

An entry comes before the saved settings and profiles (config.apply_lab), and its input in the window is locked. What is not entered is as in Settings. A setup with
the setting in its own private rig.yaml keeps that one. A new format gets a value in SOURCES, a new option a line in EXTRAS, and each a line in the template
(lab_config.LAB) and in docs/files.md."""

from __future__ import annotations

import re

# name in lab.yaml -> (engines, {format: {setting of the program, with dots: its value}}). The first format is the usual one. {}: nothing to set, the program has only this one
SOURCES: dict[str, tuple] = {
    "widefield": (("widefield",), {"wid": {"storage.record_nwb": False}, "nwb": {"storage.record_nwb": True}}),
    "miniscope": (("miniscope",), {"wid": {"storage.record_nwb": False}, "nwb": {"storage.record_nwb": True}}),
    "two_photon": (("twophoton",), {"bin": {"storage.record_nwb": False}, "nwb": {"storage.record_nwb": True}}),
    "fibers": (("fiber",), {"tif": {}}),
    "photometry": (("photometry",), {"lvd": {}}),
    "auxiliary_recorder": (("auxrec",), {"lvd": {}}),
    "patch_clamp": (("ephys",), {"dat": {}}),
    "electrodes": (("electrodes",), {"dat": {}}),  # EEG, LFP, tetrodes, Neuropixels
    "behaviour_camera": (("behaviour",), {"avi": {"save.format": "avi", "save.quality": 2}, "avi_finest": {"save.format": "avi", "save.quality": 1},
                                          "avi_coarse": {"save.format": "avi", "save.quality": 5}, "eye": {"save.format": "eye"}}),
}
# the same for whatever program has these settings
EXTRAS: dict[str, dict] = {
    "compressed_copy": {"none": {"storage.online_compression": False},
                        "zstd": {"storage.online_compression": True, "storage.codec": "zstd"},
                        "gzip": {"storage.online_compression": True, "storage.codec": "gzip"}},
    "details_file": {True: {"storage.save_details": True}, False: {"storage.save_details": False}},
    "nwb_file": {True: {"nwb": True}, False: {"nwb": False}},
}
ENDING = "raw_ending"  # setting: of the names of the raw files
CAN_END = ("wid", "bin", "lvd", "dat")  # formats whose files can have it. Other programs open .tif, .avi and .eye by their ending


def _entries(lab: dict) -> dict:
    """lab: what lab.yaml says."""
    entries = lab.get("formats") or {}
    if not isinstance(entries, dict):
        raise ValueError("formats has no settings in it.")
    return {str(name): value for name, value in entries.items() if value is not None}


def _of_source(name: str, value) -> tuple[str, str]:
    """(format, own ending or an empty text) of an entry."""
    entry = value if isinstance(value, dict) else {"format": value}
    if wrong := [str(k) for k in entry if k not in ("format", "ending")]:
        raise ValueError(f"formats: {name}: there is only format and ending, not {', '.join(wrong)}.")
    known = SOURCES[name][1]
    kind = str(entry.get("format") or next(iter(known))).lower().removeprefix(".")
    if kind not in known:
        raise ValueError(f"formats: {name}: {kind} is none of {', '.join(known)}.")
    ending = str(entry.get("ending") or "").removeprefix(".")
    if ending and not re.fullmatch(r"[A-Za-z0-9]{1,16}", ending):
        raise ValueError(f"formats: {name}: the ending can only have letters and digits, at most 16, not {ending}.")
    if ending.lower() == kind:
        ending = ""
    if ending and kind not in CAN_END:
        raise ValueError(f"formats: {name}: files of the format {kind} cannot have another ending, because other programs open them by it.")
    return kind, ending


def unknown(lab: dict, cfg: dict | None = None) -> list[str]:
    """Entries that this version of pyRIS does not have: a typing mistake, or the lab-config is for a newer one. They are told, but stop nothing.
    cfg: also an ending of its own for the source of this program, if it can have none."""
    out = [name for name in _entries(lab) if name not in SOURCES and name not in EXTRAS]
    for name, value in _entries(lab).items():
        if cfg is not None and name in SOURCES and engine_of(cfg) in SOURCES[name][0] and _of_source(name, value)[1] and ENDING not in cfg:
            out.append(f"{name}: ending")
    return out


def engine_of(cfg: dict) -> str:
    return (cfg.get("rig") or {}).get("engine", "widefield")


def settings(lab: dict, engine: str = "") -> dict:
    """{setting: value} for a program with this engine. All entries are looked at. ValueError: a value that does not exist."""
    out = {}
    for name, value in _entries(lab).items():
        if name in SOURCES:
            kind, ending = _of_source(name, value)
            if engine in SOURCES[name][0]:
                out.update(SOURCES[name][1][kind])
                if ending:
                    out[ENDING] = ending
        elif name in EXTRAS:
            choices = EXTRAS[name]
            if isinstance(value, (list, dict)) or value not in choices or isinstance(value, bool) != isinstance(next(iter(choices)), bool):
                raise ValueError(f"formats: {name}: {value} is none of {', '.join(str(c).lower() for c in choices)}.")
            out.update(choices[value])
    return out


def get(cfg, path, missing=None):
    """The value of a setting. path: its keys, also the number of an entry in a list, as a number or as a text."""
    for key in path:
        if isinstance(cfg, list) and str(key).isdigit() and int(key) < len(cfg):
            cfg = cfg[int(key)]
        elif isinstance(cfg, dict) and key in cfg:
            cfg = cfg[key]
        else:
            return missing
    return cfg


def has(cfg: dict, setting: str) -> bool:
    return get(cfg, setting.split("."), has) is not has


def put(cfg: dict, setting: str, value) -> None:
    *above, key = setting.split(".")
    for k in above:
        cfg = cfg[int(k)] if isinstance(cfg, list) else cfg.setdefault(k, {})
    cfg[int(key) if isinstance(cfg, list) else key] = value


def apply(cfg: dict, lab: dict, own: list[dict]) -> list[str]:
    """Enter the formats of the lab into the settings of a program. own: the private settings of its setup, which come first. Gives the settings that are now fixed."""
    wanted = {s: v for s, v in settings(lab, engine_of(cfg)).items() if has(cfg, s) and not any(has(f, s) for f in own)}
    for setting, value in wanted.items():
        put(cfg, setting, value)
    return list(wanted)


def fixed(cfg: dict, *path) -> bool:
    """Whether this setting is entered for the lab, so that it cannot be changed in the window."""
    return path[0] in cfg.get("_lab", ()) or any(".".join(map(str, path[:n])) in cfg.get("_lab_formats", ()) for n in range(1, len(path) + 1))
