"""User profiles: every setting of the program for one user on one setup, in users/<user>/<setup>/<profile>.yaml (users.py).

A user has one profile on a setup, or several for different uses. The first is called Standard and is named by the user alone
("Anna"); the others have a name of their own ("Anna/opto"). A user who is new to a setup starts with the settings of the setup.

A profile holds the whole configuration and the microscope set-up of the Optics page. It never holds
what belongs to one animal or one experiment: subject ID, session notes and the stimulation plan (which
would switch on the laser in the next recording). The galvo calibration stays the rig's.

While a profile is open (cfg["_profile"]), rig.yaml, settings.yaml, session.yaml and optics.yaml
are not changed: Apply in Settings, Save session and changes of the optics go to the profile.

Profiles come from a folder that all users share. What a computer would run because of one (RUNS: a script, the library of a maker, a bitfile) is
only used if it was entered on this computer, is the same in the setup itself, or somebody here has agreed to it (Unseen, ask).

A profile that may not be changed now (rights.py) can be opened all the same. What would go to it is then kept only until the program ends.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import yaml

from . import enforced, labformats, rights, users
from .config import DEFAULT_CONFIG_PATH, YAML_LOADER, _merge, apply_lab, complete, defaults, load_config, read_rig
from .savefile import write_text
from .users import check_name  # noqa: F401  of one part of the name

# what describes the rig, not the user: differences are shown before a profile is opened
DEVICE_KEYS = ("hardware", "cameras", "sensor", "leds", "led_limits", "board", "laser", "galvo", "shutters",
               "calibration", "channels", "scan", "scanner", "piezo", "digitizer", "alazar", "detectors", "detector",
                "flicker", "imaging_laser", "power", "stage", "analog_in", "trigger", "ball", "outputs", "stim_modules", "stim_lines",
                "pulse_out", "sound_out", "valves", "extra_outputs", "bonsai", "harp", "microcontroller", "labjack", "mcc", "ced", "bpod", "lights", "modulation", "patch", "amplifier", "pulse_outputs", "electrodes", "intan", "blackrock", "onix", "brainflow", "lsl", "brainvision", "lines", "manipulator",
                "commutator", "stimulator", "ephys", "auxrec", "behaviour", "vr", "camera", "disk", "pinhole", "focus", "splitter", "fret", "slm")
NOT_KEPT = {"subject_id": "", "notes": ""}  # of session_info
MAIN = "Standard"
_only_here: dict[Path, dict] = {}  # file of a profile that may not be changed: what would be in it
RUNS = {"script": "Trigger script", "library": "Library", "library_folder": "Folder of a library", "bitfile": "Bitfile"}  # settings that name something to run
SEEN = "seen_here.json"  # in the folder of the users on this computer, never on the NAS: hashes of what may run here

ask = None  # (name, [(what, value)]) -> bool, set by the program: whether somebody at this computer agrees to it


class Unseen(ValueError):
    """The profile brings something to run that nobody has agreed to on this computer."""


# ------------------------------------------------------------------ names
def split(name: str) -> tuple[str, str]:
    """(user, profile) of a full name."""
    user, _, own = name.partition("/")
    return user, own or MAIN


def full_name(user: str, own: str = MAIN) -> str:
    return user if own.lower() == MAIN.lower() else f"{user}/{own}"


def title(name: str) -> str:
    """As it is shown."""
    return name.replace("/", ": ")


def folder(user: str, cfg_path=None) -> Path:
    """The profiles of a user on this setup."""
    return users.folder(cfg_path) / user / users.setup_name(cfg_path)


def _file(name: str, cfg_path=None) -> Path:
    user, own = split(name)
    problem = check_name(user) or check_name(own)
    if problem:
        raise ValueError(problem)
    return folder(user, cfg_path) / f"{own}.yaml"


def why_not(name: str, cfg_path=None) -> str:
    """Why this profile cannot be changed now, or an empty text."""
    return rights.why_not(split(name or "")[0], users.folder(cfg_path))


def not_kept(cfg: dict) -> str:
    """To be said beside "saved", if it holds only until the program ends, or an empty text."""
    why = why_not(cfg.get("_profile", ""), cfg.get("_path"))
    return f"{why} This holds until pyRIS is closed." if why else ""


def not_saved(cfg: dict) -> str:
    """The same for settings that would be used only after the next start."""
    why = why_not(cfg.get("_profile", ""), cfg.get("_path"))
    return f"Not saved, and so not used at the next start. {why} Save a copy with the profile button." if why else ""


def of_user(user: str, cfg_path=None) -> list[str]:
    """Full names of the profiles of a user on this setup, Standard first."""
    own = sorted((p.stem for p in folder(user, cfg_path).glob("*.yaml")), key=lambda n: (n.lower() != MAIN.lower(), n.lower()))
    return [full_name(user, n) for n in own]


def names(cfg_path=None) -> list[str]:
    return [n for user in users.names(users.folder(cfg_path)) for n in of_user(user, cfg_path)]


def exists(name: str, cfg_path=None) -> bool:
    return full_name(*split(name)).lower() in (n.lower() for n in names(cfg_path))


def read(name: str, cfg_path=None) -> dict:
    """The file: name, saved, config, optics. ValueError when it cannot be used."""
    p = _file(name, cfg_path)
    if p in _only_here:
        return copy.deepcopy(_only_here[p])
    try:
        data = yaml.load(p.read_text(encoding="utf-8"), Loader=YAML_LOADER)
    except FileNotFoundError:
        raise ValueError(f"There is no profile {title(name)}.") from None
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
    file = _file(name, cfg_path)
    _only_here.pop(file, None)
    return users.write(file, {"name": name, "saved": users.now(), "config": data["config"], "optics": data.get("optics")})


def rewrite(name: str, data: dict, cfg_path=None) -> Path:
    """Replace what read() gave, for changes of the setup that its profiles have to follow. Also of those with a PIN: nobody's choice is changed.
    Where the file server allows nothing, it would only come back: the start window shows the difference there."""
    if not rights.refused(split(name)[0], users.folder(cfg_path)):
        _write(name, data, cfg_path)
    return _file(name, cfg_path)


def settle(name: str, cfg_path=None) -> None:
    """The PIN was entered: what was kept only here goes to the file."""
    if (data := _only_here.get(_file(name, cfg_path))) and not why_not(name, cfg_path):
        _write(name, data, cfg_path)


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
    for *path, key in (setting.split(".") for setting in cfg.get("_lab_formats", ())):
        at = labformats.get(out, path)
        if isinstance(at, dict) and not (path and path[0] in enforced.BY_NUMBER):  # a camera or LED keeps all its settings: its list replaces that of the setup
            at.pop(key, None)
    for key in cfg.get("_lab", ()):
        out.pop(key, None)
    out["session_info"] = {**(out.get("session_info") or {}), **NOT_KEPT}
    if cfg.get("_piezo_from_v") is not None:  # found by the focus finder for this place: at the next start it could be too deep
        out["acquisition"]["piezo_offset_v"] = cfg["_piezo_from_v"]
    from .viewing import without
    return without(out, cfg)


def comparable(settings: dict) -> dict:
    """Without the one of exposure and frame rate that the program computes from the other, and without
    the state of the page list, which is no reason to call a profile changed."""
    out = copy.deepcopy(settings)
    a = out.get("acquisition", {})
    a.pop("exposure_ms" if a.get("enforce") == "fps" else "fps", None)
    out.get("display", {}).pop("page_names", None)
    return out


# ------------------------------------------------------------------ what a profile would run
def _runs(settings) -> list[tuple[str, str]]:
    """(key, value) of everything in these settings that names something to run."""
    if isinstance(settings, dict):
        own = [(k, v) for k, v in settings.items() if k in RUNS and isinstance(v, str) and v.strip()]
        return own + [x for v in settings.values() for x in _runs(v)]
    return [x for v in settings for x in _runs(v)] if isinstance(settings, (list, tuple)) else []


def _hash(item: tuple[str, str]) -> str:
    return hashlib.sha256("\0".join(item).encode("utf-8", "surrogatepass")).hexdigest()


def _seen(cfg_path) -> list[str]:
    try:
        return [str(x) for x in json.loads((users.folder(cfg_path) / SEEN).read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError):
        return []  # asked again


def _agree(items, cfg_path) -> None:
    seen = _seen(cfg_path)
    if new := [h for h in dict.fromkeys(map(_hash, items)) if h not in seen]:
        root = users.folder(cfg_path)
        root.mkdir(parents=True, exist_ok=True)
        write_text(root / SEEN, json.dumps([*seen, *new], indent=0))


def unseen(settings: dict, cfg_path=None) -> list[tuple[str, str]]:
    """(what it is, value) of what these settings of a profile would run, and nobody has entered or agreed to on this computer."""
    seen = _seen(cfg_path)
    items = [x for x in dict.fromkeys(_runs(settings)) if _hash(x) not in seen]
    if items:
        of_setup = _runs(load_config(cfg_path, session=False))
        items = [x for x in items if x not in of_setup]
    return items


def load(name: str, cfg_path=None) -> dict:
    """The configuration of a profile, ready for the engine. Settings that the profile does not know
    (made by an older version) come from the rig file and the defaults. Unseen: see the top of this file."""
    data = read(name, cfg_path)
    if items := unseen(data["config"], cfg_path):
        shown = [(RUNS[key], value) for key, value in items]
        if ask is None or not ask(name, shown):
            raise Unseen(f"The profile {title(name)} is not opened: nobody on this computer has agreed to what it would run "
                         f"({', '.join(dict.fromkeys(what for what, _ in shown))}).")
        _agree(items, cfg_path)
    return _load(name, data, cfg_path)


def _load(name: str, data: dict, cfg_path) -> dict:
    path = Path(cfg_path or DEFAULT_CONFIG_PATH)
    cfg = _merge(read_rig(path), data["config"])
    cfg["session_info"].update(NOT_KEPT)
    cfg["_path"] = str(path)
    cfg["_profile"] = name
    return complete(apply_lab(cfg, path))


def save(name: str, cfg: dict, optics: dict, entered: bool = True) -> Path:
    """Write all present settings under this name (new, or over the old ones). NotYours if that is not allowed now. entered: false for what comes from
    a file of elsewhere. What it would run is then asked when the profile is opened."""
    rights.check(split(name)[0], users.folder(cfg.get("_path")))
    config = snapshot(cfg)
    if entered:
        _agree(_runs(config), cfg.get("_path"))
    return _write(name, {"config": config, "optics": optics}, cfg.get("_path"))


def create(user: str, cfg_path=None) -> str:
    """The first profile of a user on this setup: the settings of the setup, without what others used last. Full name."""
    from .optics import load_optics
    cfg = load_config(cfg_path, session=False)
    if "session_info" in cfg:
        cfg["session_info"]["experimenter"] = user
    save(user, cfg, load_optics(cfg) if "cameras" in cfg or "detectors" in cfg else None)
    return user


def update(cfg: dict, sections: dict | None = None, optics: dict | None = None) -> Path:
    """Replace only some sections, or the optics, of the open profile."""
    try:
        data = read(cfg["_profile"], cfg.get("_path"))
    except ValueError as error:  # deleted or damaged while it was open
        raise OSError(str(error)) from None
    data["config"].update(copy.deepcopy(sections or {}))
    _agree(_runs(sections or {}), cfg.get("_path"))  # not the rest of the file: it may have come from another computer meanwhile
    if "session_info" in (sections or {}):
        data["config"]["session_info"].update(NOT_KEPT)
    if optics is not None:
        data["optics"] = optics
    if why_not(cfg["_profile"], cfg.get("_path")):
        file = _file(cfg["_profile"], cfg.get("_path"))
        _only_here[file] = copy.deepcopy(data)
        return file
    return _write(cfg["_profile"], data, cfg.get("_path"))


def delete(name: str, cfg_path=None) -> Path:
    """Move the profile to .deleted in the folder of the user, from where it can be put back by hand."""
    file = users.delete(_file(name, cfg_path), users.folder(cfg_path))
    _only_here.pop(_file(name, cfg_path), None)
    return file


def differences(a, b, path=()):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in [*a, *(k for k in b if k not in a)]:
            yield from differences(a.get(k), b.get(k), (*path, str(k)))
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and any(isinstance(x, dict) for x in a):
        for i, (x, y) in enumerate(zip(a, b)):
            yield from differences(x, y, (*path, str(i)))
    elif a != b:
        yield " ".join(path).replace("_", " "), a, b


def device_differences(name: str, cfg_path=None) -> list[tuple]:
    """(setting, value of the rig, value in the profile) for the settings that describe the devices."""
    rig, own = load_config(cfg_path), _load(name, read(name, cfg_path), cfg_path)  # only to be shown
    return [d for k in DEVICE_KEYS for d in differences(_wired(rig.get(k)), _wired(own.get(k)), (k,))]


def _wired(section):
    """Without what the user chose for the channels of the auxiliary recorder: it says nothing about the devices."""
    if not isinstance(section, list):
        return section
    return [{k: v for k, v in x.items() if k not in ("show", "save")} if isinstance(x, dict) else x for x in section]


# ------------------------------------------------------------------ last choice
def last_used(cfg_path=None) -> str:
    """Name chosen at the last start; empty: none, or the rig's own settings."""
    have = names(cfg_path)
    name = users.last(users.folder(cfg_path))["open"].get(users.setup_name(cfg_path), "")
    return name if name in have else ""


def last_of(user: str, cfg_path=None) -> str:
    """The profile this user had last on this setup; empty: the user has none here yet."""
    have = of_user(user, cfg_path) if user else []
    name = (users.last(users.folder(cfg_path))["profiles"].get(users.setup_name(cfg_path)) or {}).get(user)
    return name if name in have else have[0] if have else ""


def last_user(cfg_path=None) -> str:
    root = users.folder(cfg_path)
    user = users.last(root)["user"]
    return user if user in users.names(root) else ""


def remember(name: str, cfg_path=None) -> None:
    root, setup = users.folder(cfg_path), users.setup_name(cfg_path)
    data = users.last(root)
    data["user"] = split(name)[0]
    data["open"][setup] = name
    if name:
        data["profiles"].setdefault(setup, {})[data["user"]] = name
    users.remember(root, data)
