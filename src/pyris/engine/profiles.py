"""User profiles: every setting of the program for one user on one setup, in users/<user>/<setup>/<profile>.yaml (users.py).

A user has one profile on a setup, or several for different uses. The first is called Standard and is named by the user alone
("Anna"); the others have a name of their own ("Anna/opto"). A user who is new to a setup starts with the settings of the setup.

A profile holds the whole configuration and the microscope set-up of the Optics page. It never holds
what belongs to one animal or one experiment: mouse ID, session notes and the stimulation plan (which
would switch on the laser in the next recording). The galvo calibration stays the rig's.

While a profile is open (cfg["_profile"]), rig.yaml, settings.yaml, session.yaml and optics.yaml
are not changed: Apply in Settings, Save session and changes of the optics go to the profile.
"""

from __future__ import annotations

import copy
from pathlib import Path

import yaml

from . import journal, renamed, users
from .config import DEFAULT_CONFIG_PATH, REPO_ROOT, _merge, apply_lab, complete, defaults, load_config, read_rig
from .users import check_name  # noqa: F401  of one part of the name

# what describes the rig, not the user: differences are shown before a profile is opened
DEVICE_KEYS = ("hardware", "cameras", "sensor", "leds", "led_limits", "board", "laser", "galvo", "shutters",
               "calibration", "channels", "scan", "scanner", "piezo", "digitizer", "alazar", "detectors", "detector",
                "flicker", "imaging_laser", "power", "stage", "analog_in", "trigger", "ball", "outputs", "stim_modules", "stim_lines",
                "pulse_out", "sound_out", "valves", "bonsai", "harp", "microcontroller", "labjack", "mcc", "ced", "bpod", "lights", "modulation", "patch", "amplifier", "pulse_outputs", "electrodes", "intan", "blackrock", "onix", "lines", "manipulator",
                "commutator", "stimulator", "ephys", "auxrec", "behaviour", "vr", "camera")
NOT_KEPT = {"mouse_id": "", "notes": ""}  # of session_info
MAIN = "Standard"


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


def of_user(user: str, cfg_path=None) -> list[str]:
    """Full names of the profiles of a user on this setup, Standard first."""
    own = sorted((p.stem for p in folder(user, cfg_path).glob("*.yaml")), key=lambda n: (n.lower() != MAIN.lower(), n.lower()))
    return [full_name(user, n) for n in own]


def names(cfg_path=None) -> list[str]:
    carry_over(cfg_path)
    return [n for user in users.names(users.folder(cfg_path)) for n in of_user(user, cfg_path)]


def exists(name: str, cfg_path=None) -> bool:
    return full_name(*split(name)).lower() in (n.lower() for n in names(cfg_path))


def read(name: str, cfg_path=None) -> dict:
    """The file: name, saved, config, optics. ValueError when it cannot be used."""
    carry_over(cfg_path)
    p = _file(name, cfg_path)
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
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
    return users.write(_file(name, cfg_path), {"name": name, "saved": users.now(), "config": data["config"], "optics": data.get("optics")})


def rewrite(name: str, data: dict, cfg_path=None) -> Path:
    """Replace what read() gave, for changes of the setup that its profiles have to follow."""
    return _write(name, data, cfg_path)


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
        at = out
        for k in path:
            at = at[k]
        at.pop(key, None)
    for key in cfg.get("_lab", ()):
        out.pop(key, None)
    out["session_info"] = {**(out.get("session_info") or {}), **NOT_KEPT}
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
    if "session_info" in (sections or {}):
        data["config"]["session_info"].update(NOT_KEPT)
    if optics is not None:
        data["optics"] = optics
    return _write(cfg["_profile"], data, cfg.get("_path"))


def delete(name: str, cfg_path=None) -> Path:
    """Move the profile to users/.deleted, from where it can be put back by hand."""
    return users.delete(_file(name, cfg_path), users.folder(cfg_path))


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
    have = names(cfg_path)
    name = users.last(users.folder(cfg_path))["open"].get(users.setup_name(cfg_path), "")
    return name if name in have else ""


def last_of(user: str, cfg_path=None) -> str:
    """The profile this user had last on this setup; empty: the user has none here yet."""
    carry_over(cfg_path)
    have = of_user(user, cfg_path) if user else []
    name = (users.last(users.folder(cfg_path))["profiles"].get(users.setup_name(cfg_path)) or {}).get(user)
    return name if name in have else have[0] if have else ""


def last_user(cfg_path=None) -> str:
    carry_over(cfg_path)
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


# ------------------------------------------------------------------ profiles from before there were users
_looked: set[Path] = set()  # old folders, once in every run of the program
_rounds = -1  # comparisons with the NAS, when profiles under old names of setups were looked for: it may bring more


def _use(rest: str) -> bool:
    """What follows the name of a user is a use and not a surname."""
    return rest[:1].isdigit() or rest[:1].islower()


def _new_names() -> None:
    """Profiles of setups that have another name now (renamed.py). The old ones stay as they are."""
    global _rounds
    if _rounds == users.rounds():
        return
    _rounds, root = users.rounds(), users.LOCAL
    try:
        found = renamed.carry_profiles(root, users.names(root))
    except (OSError, UnicodeDecodeError) as error:
        journal.write("WARN", f"The profiles of a renamed setup could not be carried over: {error}")
        return
    data = users.last(root)
    if renamed.carry_choices(data):
        users.remember(root, data)
    if found:
        users.changed()
        journal.write("INFO", "Profiles of renamed setups carried over: " + ", ".join(found))


def carry_over(cfg_path=None) -> None:
    """Profiles were in profiles/<name>.yaml of each setup. Copy them to users/; the old files stay as they are.
    The name was mostly that of the user. "Anna opto" and "Anna 2" become profiles of Anna if there is an Anna, too, on any setup;
    "Anna Meier" is somebody else."""
    own = Path(cfg_path or DEFAULT_CONFIG_PATH)
    paths = [own]
    if users.folder(own) == users.LOCAL:
        _new_names()
        paths = [*(REPO_ROOT / "rigs").glob("*/rig.yaml"), *(REPO_ROOT / "rigs").glob("*/*/rig.yaml")]
    paths = [p for p in paths if (old := p.with_name("profiles")) not in _looked and old.is_dir()]
    if not paths:
        return
    old = {p: {f.stem: f for f in sorted(p.with_name("profiles").glob("*.yaml"))} for p in paths}
    root = users.folder(own)
    known = {*users.names(root), *(n for files in old.values() for n in files)}
    data = users.last(root)
    for path, files in old.items():
        _looked.add(path.with_name("profiles"))
        setup, new = users.setup_name(path), {}
        done = data["carried"].setdefault(setup, [])
        for name, file in files.items():
            if name in done:
                continue
            user = min((k for k in known if name.startswith(k + " ") and _use(name[len(k) + 1:])), key=len, default=name)
            full = full_name(user, name[len(user) + 1:] or MAIN)
            try:
                to = _file(full, path)
                if not to.exists():
                    users.write_text_file(to, file.read_text(encoding="utf-8"))
                new[name] = full
            except (OSError, ValueError) as error:
                journal.write("WARN", f"The old profile {file} could not be carried over: {error}")
        if not new:
            continue
        try:
            last = (path.with_name("profiles") / "last.txt").read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            last = ""
        if last in new:
            data["open"].setdefault(setup, new[last])
            data["profiles"].setdefault(setup, {}).setdefault(split(new[last])[0], new[last])
        done += new
        journal.write("INFO", f"Profiles of {setup} carried over: " + ", ".join(f"{a} -> {title(b)}" for a, b in new.items()))
    users.remember(root, data)
