"""Settings that no user can change: what a lab-config has under `enforce`, in pyris/rigs/lab.yaml for all setups or in the rig.yaml of one setup. No Qt.

    enforce:
      laser: {max_power_mw: 50}          written like the settings themselves
      storage: {limit_file: true, max_file_min: 5}
      leds: {0: {current_percent: 60}}   of the first LED. Cameras, LEDs and detectors have numbers, every other list is entered as a whole

They are entered last (config.apply_lab), over the saved settings, the profile and the last session. Their inputs are locked (labformats.fixed) and no profile keeps
them. `allow` stops every other way of changing one. A setup comes before lab.yaml. Without `enforce` nothing is different.
A limit (AT_MOST, AT_LEAST, RANGES) is not locked: a stricter one can be entered, a looser one not."""

from __future__ import annotations

import copy
import math

from fnmatch import fnmatchcase

from . import labformats
from .labformats import get, put

KEY = "enforce"
BY_NUMBER = ("cameras", "leds", "detectors", "lights")  # their number is that of the hardware: a user cannot add or remove one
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
# Limits: a user, a setup and a device can always be stricter than the lab, never less strict. All other settings are locked at the value of the lab.
AT_MOST = ("laser.max_power_mw", "power.max_percent", "power.max_power_mw", "power.max_one_photon_mw", "power.max_pulse_nj", "power.max_focus_nj", "second_laser.max_power_mw",
           "second_laser.max_pulse_nj", "lights.*.max_power_mw", "slm.max_mw_per_target", "detector.max_percent", "led_limits.max_rate_hz", "galvo.limit_v", "galvo.max_step_v",
           "scanner.resonant_limit_v", "scanner.galvo_limit_v", "mems.fast_limit_v", "mems.slow_limit_v", "command.limit_pa", "command.limit_mv", "stimulator.limit_ua",
           "stimulator.limit_nc", "stage.axes.*.max", "stage.max_goto_um", "stage.max_goto_xy_um", "stage.room_*", "manipulator.fastest_um_s", "manipulator.fastest_in_um_s",
           "manipulator.deepest_um", "manipulator.longest_um")
AT_LEAST = ("led_limits.min_on_us", "led_limits.min_off_us", "laser.min_pulse_us", "stage.axes.*.min")
RANGES = ("piezo.limit_v", "power.limit_v", "laser.limit_v", "second_laser.limit_v")  # lowest and highest voltage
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


def _is_limit_value(setting: str, value) -> bool:
    numbers = value if any(fnmatchcase(setting, x) for x in RANGES) and isinstance(value, list) and len(value) == 2 else [value]
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in numbers) and (len(numbers) == 1 or numbers[0] <= numbers[1]) and (
        len(numbers) == 2 or not any(fnmatchcase(setting, x) for x in RANGES))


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
        if is_limit(setting) and not _is_limit_value(setting, value):
            raise ValueError(f"{KEY}: {setting} is a limit and cannot be {value}.")
        if setting == "stack_id_first" and (type(value) is not int or value < 1):
            raise ValueError(f"{KEY}: {setting} has to be a whole number from 1 on, not {value}.")
    if "save_folder" in wanted:
        wanted.update({k: v for k, v in OWN_FOLDERS.items() if k in cfg})
    if not wanted:
        return
    for setting, value in wanted.items():
        put(cfg, setting, copy.deepcopy(within(setting, get(cfg, setting.split(".")), value)))
    cfg["_enforced"] = wanted
    cfg["_lab_formats"] = list(dict.fromkeys([*cfg.get("_lab_formats", ()), *(s for s in wanted if not is_limit(s))]))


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


def is_limit(setting: str) -> bool:
    return any(fnmatchcase(setting, x) for x in (*AT_MOST, *AT_LEAST, *RANGES))


def within(setting: str, value, lab):
    """What counts if a user, the setup or a device has `value` and the lab enforces `lab`: of a limit the safer one of the two, otherwise always that of the lab."""
    if not is_limit(setting) or value is None or value == "":
        return lab
    try:
        if any(fnmatchcase(setting, x) for x in RANGES):
            low, high = max(value[0], lab[0]), min(value[1], lab[1])
            return value if [low, high] == list(value) else [low, max(low, high)]
        if any(fnmatchcase(setting, x) for x in AT_LEAST):
            return value if value >= lab else lab  # not max(): it would take a value that is no number
        return value if value <= lab else lab
    except (TypeError, IndexError, KeyError):
        return lab


def hold(cfg: dict, enforced: dict) -> None:
    """The limits of the lab over what a device file or the defaults have just entered."""
    for setting, lab in enforced.items():
        if is_limit(setting) and labformats.has(cfg, setting):
            put(cfg, setting, copy.deepcopy(within(setting, get(cfg, setting.split(".")), lab)))


def _breaks(setting: str, value, lab) -> bool:
    if value is None and setting.startswith("stage.axes."):
        return False  # not known: the stage is not opened, and the next start enters the limit again
    return within(setting, value, lab) != value


def allow(cfg: dict, sections: dict) -> None:
    """Before settings are changed or saved. sections: top-level key -> new value. ValueError if one of them is enforced; cfg then has the enforced value again."""
    enforced = cfg.get("_enforced")
    if not enforced:
        return
    from ..drivers import fixed_settings
    of_device = {".".join(map(str, path)) for path in fixed_settings(cfg)}  # what a device file says about its device comes before
    wrong = [s for s, lab in enforced.items() if s.split(".")[0] in sections and labformats.has(sections, s) and (is_limit(s) or s not in of_device)
             and _breaks(s, get(sections, s.split(".")), lab)]
    if not wrong:
        return
    for s in wrong:
        if labformats.has(cfg, s) and _breaks(s, now := get(cfg, s.split(".")), enforced[s]):
            put(cfg, s, copy.deepcopy(within(s, now, enforced[s])))
    from .config import LAB_REPO
    said = [f"{s} (limit {enforced[s]})" if is_limit(s) else s for s in wrong]
    raise ValueError(f"{', '.join(said)}: enforced for the lab in {LAB_REPO}, so it cannot be changed here.")
