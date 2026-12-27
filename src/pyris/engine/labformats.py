"""The standard file formats of a lab, entered once for all setups under `formats` in pyris/rigs/lab.yaml of its lab-config. No Qt.

    formats:
      compressed_copy: gzip
      behaviour_video: uncompressed

An entry comes before the saved settings and profiles (config.apply_lab), and its input in the window is locked. What is not entered is as in Settings. A setup with
the setting in its own private rig.yaml keeps that one. A new option for a file format gets a line in FORMATS and one in the template (lab_config.LAB)."""

from __future__ import annotations

# name in lab.yaml -> {value there: {setting of a program, with dots: its value}}. A program that does not have a setting is left as it is
FORMATS: dict[str, dict] = {
    "compressed_copy": {"none": {"storage.online_compression": False},
                        "zstd": {"storage.online_compression": True, "storage.codec": "zstd"},
                        "gzip": {"storage.online_compression": True, "storage.codec": "gzip"}},
    "details_file": {True: {"storage.save_details": True}, False: {"storage.save_details": False}},
    "behaviour_video": {"finest": {"save.format": "avi", "save.quality": 1}, "normal": {"save.format": "avi", "save.quality": 2},
                        "coarse": {"save.format": "avi", "save.quality": 5}, "uncompressed": {"save.format": "eye"}},
}


def _entries(lab: dict) -> dict:
    """lab: what lab.yaml says."""
    entries = lab.get("formats") or {}
    if not isinstance(entries, dict):
        raise ValueError("formats has no settings in it.")
    return entries


def unknown(lab: dict) -> list[str]:
    """Entries that this version of pyRIS does not have: a typing mistake, or the lab-config is for a newer one. They are told, but stop nothing."""
    return [str(name) for name in _entries(lab) if name not in FORMATS]


def settings(lab: dict) -> dict:
    """{setting: value} for all that is entered. ValueError: a value that does not exist."""
    out = {}
    for name, value in _entries(lab).items():
        if name not in FORMATS or value is None:
            continue
        choices = FORMATS[name]
        if isinstance(value, (list, dict)) or value not in choices or isinstance(value, bool) != isinstance(next(iter(choices)), bool):
            words = ", ".join(str(c).lower() for c in choices)
            raise ValueError(f"formats: {name}: {value} is none of {words}.")
        out.update(choices[value])
    return out


def _has(cfg: dict, setting: str) -> bool:
    for key in setting.split("."):
        if not isinstance(cfg, dict) or key not in cfg:
            return False
        cfg = cfg[key]
    return True


def put(cfg: dict, setting: str, value) -> None:
    *above, key = setting.split(".")
    for k in above:
        cfg = cfg[k]
    cfg[key] = value


def apply(cfg: dict, lab: dict, own: list[dict]) -> list[str]:
    """Enter the formats of the lab into the settings of a program. own: the private settings of its setup, which come first. Gives the settings that are now fixed."""
    wanted = {s: v for s, v in settings(lab).items() if _has(cfg, s) and not any(_has(f, s) for f in own)}
    for setting, value in wanted.items():
        put(cfg, setting, value)
    return list(wanted)


def fixed(cfg: dict, *path) -> bool:
    """Whether this setting is entered for the lab, so that it cannot be changed in the window."""
    return path[0] in cfg.get("_lab", ()) or ".".join(map(str, path)) in cfg.get("_lab_formats", ())
