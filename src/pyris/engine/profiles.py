"""User profiles: every setting of the program under one name, in profiles/<name>.yaml of the setup.

A profile holds the whole configuration and the microscope set-up of the Optics page. It never holds
what belongs to one animal or one experiment: mouse ID, session notes and the stimulation plan (which
would switch on the laser in the next recording). The galvo calibration stays the rig's.

While a profile is open (cfg["_profile"]), rig.yaml, settings.yaml, session.yaml and optics.yaml
are not changed: Apply in Settings, Save session and changes of the optics go to the profile.
"""

from __future__ import annotations

import copy
import re
import time
from pathlib import Path

import yaml

from .config import DEFAULT_CONFIG_PATH, _merge, apply_lab, complete, defaults, load_config, read_rig
from .savefile import replace, write_text

# what describes the rig, not the user: differences are shown before a profile is opened
DEVICE_KEYS = ("hardware", "cameras", "sensor", "leds", "led_limits", "board", "laser", "galvo", "shutters",
               "calibration", "channels", "scan", "scanner", "piezo", "digitizer", "detectors", "detector",
               "flicker", "imaging_laser", "power", "stage", "analog_in", "trigger", "ball", "outputs")
NOT_KEPT = {"mouse_id": "", "notes": ""}  # of session_info
_NAME = re.compile(r"^\w[\w .\-]{0,39}$")
_RESERVED = {"con", "prn", "aux", "nul", *(f"{d}{i}" for d in ("com", "lpt") for i in range(1, 10))}


def folder(cfg_path=None) -> Path:
    return Path(cfg_path or DEFAULT_CONFIG_PATH).with_name("profiles")


def _file(name: str, cfg_path=None) -> Path:
    problem = check_name(name)
    if problem:
        raise ValueError(problem)
    return folder(cfg_path) / f"{name}.yaml"


def check_name(name: str) -> str:
    """What is wrong with a profile name, or an empty text."""
    if not name.strip():
        return "Enter a name."
    if not _NAME.match(name) or name[-1] in " .":
        return "Use letters, digits, spaces, - _ and . (at most 40, no space or dot at the end)."
    if name.split(".")[0].strip().lower() in _RESERVED:
        return f"Windows does not allow the name {name}."
    return ""


def names(cfg_path=None) -> list[str]:
    return sorted((p.stem for p in folder(cfg_path).glob("*.yaml")), key=str.lower)


def exists(name: str, cfg_path=None) -> bool:
    return name.lower() in (n.lower() for n in names(cfg_path))


def read(name: str, cfg_path=None) -> dict:
    """The file: name, saved, config, optics. ValueError when it cannot be used."""
    p = _file(name, cfg_path)
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"There is no profile {name}.") from None
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise ValueError(f"{p.name} cannot be read: {error}") from None
    if not isinstance(data, dict) or not isinstance(data.get("config"), dict):
        raise ValueError(f"{p.name} is not a profile.")
    known = defaults((data["config"].get("rig") or {}).get("engine", "widefield"))
    cfg = _merge(known, data["config"])
    for key, default in known.items():  # a hand edit gone wrong must not stop the program half way
        if isinstance(default, (dict, list)) and not isinstance(cfg.get(key), type(default)):
            raise ValueError(f"{p.name}: '{key}' has the wrong form.")
    return data


def _write(name: str, data: dict, cfg_path=None) -> Path:
    p = _file(name, cfg_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = {"name": name, "saved": time.strftime("%Y-%m-%d %H:%M:%S"), "config": data["config"],
            "optics": data.get("optics")}
    return write_text(p, yaml.safe_dump(data, sort_keys=False, allow_unicode=True))


# ------------------------------------------------------------------ settings <-> profile
def snapshot(cfg: dict) -> dict:
    """The settings as a profile keeps them, with device settings that wait for a restart. Without what the devices
    in use bring along: that comes from devices/, and changes with the device. The same for what the lab's private settings have."""
    from ..drivers import fixed_settings
    out = {k: copy.deepcopy(v) for k, v in cfg.items() if not k.startswith("_")}
    out.update(copy.deepcopy(cfg.get("_pending") or {}))
    for *path, key in fixed_settings(cfg):
        at = out
        for k in path:
            at = at[k]
        at.pop(key, None)
    for key in cfg.get("_lab", ()):
        out.pop(key, None)
    out["session_info"] = {**(out.get("session_info") or {}), **NOT_KEPT}
    return out


def comparable(settings: dict) -> dict:
    """Without the one of exposure and frame rate that the program computes from the other, and without
    the state of the page list, which is no reason to call a profile changed."""
    out = copy.deepcopy(settings)
    a = out.get("acquisition", {})
    a.pop("exposure_ms" if a.get("enforce") == "fps" else "fps", None)
    out.get("display", {}).pop("page_names", None)
    return out


def load(name: str, cfg_path=None) -> dict:
    """The configuration of a profile, ready for the engine. Settings that the profile does not know
    (made by an older version) come from the rig file and the defaults."""
    data = read(name, cfg_path)
    path = Path(cfg_path or DEFAULT_CONFIG_PATH)
    cfg = _merge(read_rig(path), data["config"])
    cfg["session_info"].update(NOT_KEPT)
    cfg["_path"] = str(path)
    cfg["_profile"] = name
    return complete(apply_lab(cfg, path))


def save(name: str, cfg: dict, optics: dict) -> Path:
    """Write all present settings under this name (new, or over the old ones)."""
    return _write(name, {"config": snapshot(cfg), "optics": optics}, cfg.get("_path"))


def update(cfg: dict, sections: dict | None = None, optics: dict | None = None) -> Path:
    """Replace only some sections, or the optics, of the open profile."""
    try:
        data = read(cfg["_profile"], cfg.get("_path"))
    except ValueError as error:  # deleted or damaged while it was open
        raise OSError(str(error)) from None
    data["config"].update(copy.deepcopy(sections or {}))
    if "session_info" in (sections or {}):
        data["config"]["session_info"].update(NOT_KEPT)
    if optics is not None:
        data["optics"] = optics
    return _write(cfg["_profile"], data, cfg.get("_path"))


def delete(name: str, cfg_path=None) -> Path:
    """Move the profile to profiles/deleted, from where it can be put back by hand."""
    p = _file(name, cfg_path)
    bin_ = p.parent / "deleted"
    bin_.mkdir(exist_ok=True)
    to = bin_ / f"{name} {time.strftime('%Y-%m-%d %H%M%S')}.yaml"
    replace(p, to)
    return to


def _differences(a, b, path=()):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in [*a, *(k for k in b if k not in a)]:
            yield from _differences(a.get(k), b.get(k), (*path, str(k)))
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and any(isinstance(x, dict) for x in a):
        for i, (x, y) in enumerate(zip(a, b)):
            yield from _differences(x, y, (*path, str(i)))
    elif a != b:
        yield " ".join(path).replace("_", " "), a, b


def device_differences(name: str, cfg_path=None) -> list[tuple]:
    """(setting, value of the rig, value in the profile) for the settings that describe the devices."""
    rig, own = load_config(cfg_path), load(name, cfg_path)
    return [d for k in DEVICE_KEYS for d in _differences(_wired(rig.get(k)), _wired(own.get(k)), (k,))]


def _wired(section):
    """Without what the user chose for the channels of the auxiliary recorder: it says nothing about the devices."""
    if not isinstance(section, list):
        return section
    return [{k: v for k, v in x.items() if k not in ("show", "save")} if isinstance(x, dict) else x for x in section]


# ------------------------------------------------------------------ last choice
def last_used(cfg_path=None) -> str:
    """Name chosen at the last start; empty: none, or the rig's own settings."""
    try:
        name = (folder(cfg_path) / "last.txt").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""
    return name if name in names(cfg_path) else ""


def remember(name: str, cfg_path=None) -> None:
    try:
        folder(cfg_path).mkdir(parents=True, exist_ok=True)
        (folder(cfg_path) / "last.txt").write_text(name, encoding="utf-8")
    except OSError:
        pass  # only the preselected line of the next start
