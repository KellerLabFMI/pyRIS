"""Settings that no user can change: what a lab-config has under `enforce`, in pyris/rigs/lab.yaml for all setups or in the rig.yaml of one setup. No Qt.

    enforce:
      laser: {max_power_mw: 50}          written like the settings themselves
      storage: {limit_file: true, max_file_min: 5}
      leds: {0: {current_percent: 60}}   of the first LED. Cameras, LEDs and detectors have numbers, every other list is entered as a whole

They are entered last (config.apply_lab), over the saved settings, the profile and the last session. Their inputs are locked (labformats.fixed) and no profile keeps
them. `allow` stops every other way of changing one. A setup comes before lab.yaml. Without `enforce` nothing is different."""

from __future__ import annotations

import copy
import math

from . import labformats
from .labformats import get, put

KEY = "enforce"
BY_NUMBER = ("cameras", "leds", "detectors")  # their number is that of the hardware: a user cannot add or remove one
# What a user works with in the windows, for each recording or animal, or how something is shown. A lock on it would leave a button that does nothing.
CHOSEN = frozenset((
    "acquisition", "zseries", "display", "session_info", "brain", "psf", "calibration", "stim", "seal", "protocol", "event_detectors", "closed_loop", "recorder", "file_ending",
    "reference", "tetrode_drive", "person_stimuli", "lick_training", "behaviour_events", "fiber", "miniscope", "photometry", "started_by", "follows",
    "feedback", "perturbation", "flow_gain", "playback",  # the VR controller
    "stimulus", "stimulus_file", "screen", "position", "tunnel", "tunnel_2d", "lfm", "gratings", "patches", "wall_patches", "sparse_noise", "stripes", "screen_gratings", "own_gratings",
    "tracking", "training", "save", "exposure_ms",  # the behaviour camera; its file format is under formats
    "cells", "stack3d", "hologram", "saved_lifetimes", "fret", "frap", "focus_finder", "focus.shown", "command.mode", "command.holding_pa", "command.holding_mv",
    "mems.grid_um", "mems.grid_channel", "power_meter.sensor_nm", "slm.half_range_um",
    "galvo.grid", "galvo.half_range_v", "galvo.mark_ms", "galvo.mark_power_mw", "galvo.mark_average",
    "camera_folders", "save_folders",  # they go with save_folder
    "rig", "simulation", *("stack_id_folder", "current_stack_id_file", "mouse_folder", "file_prefix")))  # the last four are locked as soon as a lab-config has them
OWN_FOLDERS = {"save_folders": {}, "camera_folders": []}  # with an enforced save_folder no source and no camera has another one


def _is_chosen(setting: str) -> bool:
    parts = setting.split(".")
    return any(".".join(parts[:n]) in CHOSEN for n in range(1, len(parts) + 1))


def _numbers(value) -> dict | None:
    """{0: ..., 1: ...} of a list of cameras, LEDs or detectors, or as it is entered."""
    if isinstance(value, list):
        value = dict(enumerate(value))
    return {int(k): v for k, v in value.items()} if isinstance(value, dict) and all(str(k).isdigit() for k in value) else None


def _flat(entry: dict, cfg: dict, usual: dict, above: tuple = ()):
    """(setting with dots, value) of what is entered. usual: the defaults of the program. A section that is empty there is entered as a whole."""
    for key, value in entry.items():
        path = (*above, key)
        name = ".".join(map(str, path))
        if value is None:  # nothing is entered behind it
            continue
        if not above and key in BY_NUMBER and isinstance(cfg.get(key), list):
            entries = _numbers(value)
            if entries is None or not all(isinstance(v, dict) for v in entries.values()):
                raise ValueError(f"{KEY}: {name} needs the number of each and its settings: {name}: {{0: {{...}}}}.")
            for i, settings in entries.items():
                if i < len(cfg[key]):
                    yield from _flat(settings, cfg, usual, (key, i))
                else:
                    yield f"{name}.{i}", settings
            continue
        now, default = get(cfg, path), get(usual, path)
        if isinstance(value, dict) and isinstance(now, dict) and default != {}:
            yield from _flat(value, cfg, usual, path)
        else:
            yield name, value


def _entries(said: dict) -> dict:
    """said: a file of the lab-config, or a section under parts."""
    entry = said.get(KEY) or {}
    if not isinstance(entry, dict):
        raise ValueError(f"{KEY} has no settings in it.")
    return entry


def settings(said: dict, cfg: dict) -> dict:
    """{setting: value} of what is entered there."""
    from .config import defaults
    return dict(_flat(_entries(said), cfg, defaults(labformats.engine_of(cfg))))


def _wrong_form(value, now) -> bool:
    if isinstance(value, float) and not math.isfinite(value):
        return True
    if now is None or now == "":  # not known: a number or a text
        return isinstance(value, dict)
    if isinstance(now, bool) or isinstance(value, bool):
        return type(value) is not type(now)
    if isinstance(now, (dict, list)) or isinstance(value, (dict, list)):
        return not isinstance(value, type(now))
    return isinstance(now, (int, float)) and now != 0 and isinstance(value, str)  # 0: a number that is not known, such as the serial number of a camera


def apply(cfg: dict, said: list[dict]) -> None:
    """Enter them into the settings of a program. said: the files that hold for it, the one that counts most last. ValueError: a value that cannot be used. It stops the
    setup, because without it a limit of the lab would be missing in silence."""
    wanted: dict = {}
    for one in said:
        wanted.update(settings(one, cfg))
    wanted = {s: v for s, v in wanted.items() if labformats.has(cfg, s) and not _is_chosen(s)}
    for setting, value in wanted.items():
        if _wrong_form(value, get(cfg, setting.split("."))):
            raise ValueError(f"{KEY}: {setting} cannot be {value}.")
    if "save_folder" in wanted:
        wanted.update({k: v for k, v in OWN_FOLDERS.items() if k in cfg})
    if not wanted:
        return
    for setting, value in wanted.items():
        put(cfg, setting, copy.deepcopy(value))
    cfg["_enforced"] = wanted
    cfg["_lab_formats"] = list(dict.fromkeys([*cfg.get("_lab_formats", ()), *wanted]))


def _leaves(entry, above: str = ""):
    for key, value in entry.items():
        if isinstance(value, dict) and value:
            yield from _leaves(value, f"{above}{key}.")
        elif value is not None:
            yield f"{above}{key}"


def unknown(said: dict, cfgs: list[dict]) -> tuple[list[str], list[str]]:
    """(entries that none of these programs has, entries that are the choice of the user). They are told, but stop nothing."""
    names = list(_leaves(_entries(said)))
    known = {s for cfg in cfgs for s in settings(said, cfg) if labformats.has(cfg, s)}
    return ([n for n in names if not _is_chosen(n) and not any(f"{n}.".startswith(f"{s}.") or s.startswith(f"{n}.") for s in known)],
            [n for n in names if _is_chosen(n)])


def is_most(setting: str) -> bool:
    """A limit upwards. If a device or a user has a lower one, that one counts too."""
    return setting.split(".")[-1].startswith("max_")


def _breaks(setting: str, new, value) -> bool:
    if is_most(setting) and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (new, value)):
        return new > value
    return new != value


def allow(cfg: dict, sections: dict) -> None:
    """Before settings are changed or saved. sections: top-level key -> new value. ValueError if one of them is enforced; cfg then has the enforced value again."""
    enforced = cfg.get("_enforced")
    if not enforced:
        return
    from ..drivers import fixed_settings
    of_device = {".".join(map(str, path)) for path in fixed_settings(cfg)}  # what a device file says about its device comes before
    wrong = [s for s, value in enforced.items()
             if s.split(".")[0] in sections and s not in of_device and labformats.has(sections, s) and _breaks(s, get(sections, s.split(".")), value)]
    if not wrong:
        return
    for s in wrong:
        if labformats.has(cfg, s) and _breaks(s, get(cfg, s.split(".")), enforced[s]):
            put(cfg, s, copy.deepcopy(enforced[s]))
    from .config import LAB_REPO
    raise ValueError(f"{', '.join(wrong)}: enforced for the lab in {LAB_REPO}, so it cannot be changed here.")
