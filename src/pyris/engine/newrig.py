"""A new setup, put together from the devices that pyRIS supports, and its files: rigs/<name>/rig.yaml and TODO.md.

The settings start as the defaults of the engine without any line, port or serial number (catalogue.blank): what nobody has entered is
empty in the rig file, is shown as not set and is not driven. `rig.made_in_pyris` marks these setups. Only they can be changed in the
window for setups; the rig files that were written by hand, with their comments, are never touched.

The hardware of a setup is used only when everything that its devices need has been entered and a person has said that it was
checked (`rig.ready`). Computer names are private: they go into the lab's private settings (config.private_file), not here.
"""

from __future__ import annotations

import copy
import os
import re
import socket
import time
from pathlib import Path

import yaml

from . import computer
from ..drivers import NONE, SIMULATED, catalogue
from . import lab_shared, labformats, lightpath, profiles, users
from .config import DEFAULT_CONFIG_PATH, LAB_KEYS, LAB_REPO, _merge, camera_timed, complete, defaults, installed_cameras, kind_of, lab_wide, load_config, private_file, read_rig, read_yaml, setup_id, shared_lab, shipped
from .ephys.device import usual_channels
from .ephys.settings import of_person
from .savefile import read_bytes, write_text

IMAGING = ("widefield", "twophoton", "fiber", "miniscope")
RECORDERS = ("auxrec", "photometry")
FOLLOWERS = ("ephys", "electrodes", "behaviour", "vr", "vrcontrol")  # pages in the window of the imaging or of the auxiliary recorder
AGAIN = (*IMAGING, *RECORDERS, "ephys", "electrodes", "behaviour")  # a setup can have several of these; one VR page has all screens
COUNTERS = 4  # of an X Series board, for the exposure outputs of cameras
MOST_CAMERAS = MOST_LIGHTS = 8  # offered here for one optical path, each with a line of port0; the engine has no limit of its own
_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
BEGIN, END = "<!-- pyRIS writes this part anew: begin -->", "<!-- end -->"


def host() -> str:
    return socket.gethostname()


def check_name(name: str, folder: Path) -> str:
    """What is wrong with the name of a new setup, or an empty text."""
    if not name:
        return "Enter a name, for example rig5-wf-1c."
    if not _NAME.fullmatch(name) or len(name) > 40:
        return "Use small letters, digits and single hyphens (at most 40), for example rig5-wf-1c."
    if users.check_name(name):  # it is a folder in users/ too, and Windows does not allow every name
        return users.check_name(name)
    if (Path(folder) / name).exists() or shipped(Path(folder) / name).exists():
        return f"There is already a setup {name}."
    return check_public(name)


def check_public(text: str) -> str:
    if host() and host().lower() in text.lower():
        return "This contains the name of this computer, and the setups of pyRIS are public. Choose another one."
    return ""


def placing(main: str, kinds, recorder: bool = False) -> dict:
    """How further kinds of devices go with a setup whose own engine is main: kind -> ("page", imaging | aux), a page in its window that follows its
    recordings, or ("beside", shared | separate), a window beside it with recordings of its own. recorder: it has an auxiliary recorder as a page."""
    out = {}
    for name in kinds:
        kind = kind_of(name)
        if kind in FOLLOWERS and main in IMAGING + RECORDERS:
            out[name] = "page", "imaging" if main in IMAGING else "aux"
        elif kind in RECORDERS and main in IMAGING and not recorder:
            out[name], recorder = ("page", "imaging"), True
        else:  # of two kinds of imaging it is safe to say that they share the path, until somebody says something else
            out[name] = "beside", lightpath.SHARED if kind in IMAGING and main in IMAGING else lightpath.SEPARATE
    return out


def tell_boards_apart(cfgs: dict, new) -> None:
    """The boards for cells and electrodes of a setup: each gets an ending for its files that no other one has, because all record the same stack ID into the same
    folders. Without imaging or an auxiliary recorder the first one starts the recordings of the others. new: the names of those that are not saved yet."""
    boards = {k: c for k, c in cfgs.items() if c["rig"].get("engine") in ("ephys", "electrodes")}
    taken = {str(c["file_ending"]).lower() for k, c in boards.items() if k not in new}
    for k, cfg in boards.items():
        if k not in new:
            continue
        own = "EEG" if cfg["hardware"].get("electrodes") == "openephys-board" and cfg["file_ending"] == "LFP" else str(cfg["file_ending"])
        plain = own.rstrip("0123456789")
        cfg["file_ending"] = next(e for e in (own, *(f"{plain}{n}" for n in range(2, 20))) if e.lower() not in taken)
        taken.add(cfg["file_ending"].lower())
    first = next(iter(cfgs), "")
    if first in new and len(boards) > 1 and first in boards and not cfgs[first]["rig"].get("machine"):
        cfgs[first]["started_by"] = "here"


# ------------------------------------------------------------------ the settings
def empty(engine: str) -> dict:
    """The settings of a setup with nothing chosen and nothing entered."""
    cfg = complete(copy.deepcopy(defaults(engine)))
    catalogue.blank(cfg)
    cfg["rig"] = {"title": "", "engine": engine, "computers": [], "ready": False, "made_in_pyris": True}
    if "nwb" in cfg:
        cfg["nwb"] = True  # the standard. The setups of the lab, whose files are written by hand, keep their present files
    if "record_nwb" in cfg.get("storage", {}) and engine != "fiber":
        cfg["storage"]["record_nwb"] = True
    if "frame_details" in cfg.get("storage", {}):
        cfg["storage"]["frame_details"] = True
    for kind in catalogue.engine_kinds(engine):
        cfg["hardware"][kind] = not_chosen(engine, kind)
    if "opto" in cfg["hardware"]:
        cfg["hardware"]["opto"] = False
    if "leds" in cfg and engine != "miniscope":  # a miniscope has its own light
        cfg["leds"] = []
    if engine == "widefield":
        set_cameras(cfg, 1)
    return cfg


def read(path: Path) -> dict:
    """The settings of a setup that was made here, to change them: from its public file, and its lines also from the Settings page. Nothing
    of the lab's private settings, because what is changed here is written into the public file."""
    data = read_yaml(path)
    base = empty(data["rig"]["engine"])
    for new in ("record_nwb", "frame_details"):  # one from before there were these settings keeps its files
        if new in base.get("storage", {}):
            base["storage"][new] = False
    cfg = _merge(base, data)
    if data["rig"]["engine"] == "twophoton":
        from .twophoton.settings import ask_for_piezo
        ask_for_piezo(cfg, data)
    own = complete(_merge(cfg, read_yaml(path.with_name("settings.yaml"))))
    if cfg["hardware"].get("piezo") == "":
        cfg["hardware"]["piezo"] = own["hardware"]["piezo"]
    for p in catalogue.places(cfg):
        value = p.value(own)
        if value is not None:
            _put(cfg, p.path, value)
    return complete(cfg)


def wiring(cfg: dict) -> dict:
    """The devices and all that was entered for them: if it is another one, somebody has to check it again."""
    return {"devices": {k: cfg["hardware"][k] for k in catalogue.present(cfg)}, **{p.path: p.value(cfg) for p in catalogue.places(cfg)}}


def _put(cfg: dict, path: tuple, value) -> None:
    at = cfg
    for key in path[:-1]:
        at = at[key] if isinstance(at, list) else at.setdefault(key, {})
    at[path[-1]] = value


def not_chosen(engine: str, kind: str) -> str:
    """For what a setup of this kind usually does not have: none. A simulated one beside real devices would tell what is not true."""
    return NONE if defaults(engine)["hardware"][kind] == NONE else SIMULATED


def choose(cfg: dict, kind: str, device_id: str) -> None:
    """A device for this kind; empty: not chosen yet."""
    before, cfg["hardware"][kind] = cfg["hardware"][kind], device_id or not_chosen(cfg["rig"]["engine"], kind)
    if kind == "electrodes" and cfg["channels"] == usual_channels(before):  # not changed by hand
        cfg["channels"], were = usual_channels(cfg["hardware"][kind]), of_person(cfg)
        if of_person(cfg) and not were:  # nothing comes in at such an amplifier by itself, so the recordings are started here until somebody enters it
            cfg.update(file_ending="EEG", started_by="here")
            cfg["trigger"]["channel"] = ""
        elif were and not of_person(cfg):
            cfg.update({k: defaults("electrodes")[k] for k in ("file_ending", "started_by")})
            cfg["trigger"]["channel"] = defaults("electrodes")["trigger"]["channel"]
    if kind == "camera" and "usual_camera" in cfg["hardware"]:
        cfg["hardware"]["usual_camera"] = device_id
    if kind == "imaging_laser" and cfg["hardware"][kind] != before and "photons" in cfg[kind]:  # what was entered for the one before says nothing about this one
        cfg[kind].update(fixed_nm=None, photons=defaults("twophoton")[kind]["photons"])
        cfg["power"]["max_one_photon_mw"] = None
    if kind == "piezo" and not device_id:
        cfg["piezo"].update(um_per_v=None, um_per_v_estimate=None, more_volts=None)  # of the one that was taken out: another one has to be entered anew
    if kind in ("piezo", "scanner"):
        complete(cfg)
    if kind in ("scanner", "digitizer"):
        from .twophoton.mems import start_field
        start_field(cfg, before if kind == "scanner" else None)


def set_cameras(cfg: dict, n: int) -> None:
    """More than the two of the defaults: all of the same model, on one optical path."""
    board, there = cfg["board"], max(2, n)
    for i in range(len(cfg["cameras"]), there):
        cfg["cameras"].append({**cfg["cameras"][0], "serial": 0, "led": i, "suffix": f"camera{i}"})
    del cfg["cameras"][there:]
    for key in ("camera_trigger_lines", "camera_exposure_in"):
        board[key] = [*board[key], *[""] * there][:there]
    board["exposure_counters"] = [f"ctr{i}" for i in range(min(there, COUNTERS))]  # without one, the lost frames of a camera are not seen by the board
    for i, camera in enumerate(cfg["cameras"]):
        camera["installed"] = i < n
    arrange(cfg)


def asks_wavelength(device) -> bool:
    return device.entry.get("leds", {"center_nm": 0})["center_nm"] is None


def new_entry(device, nm: int | None = None) -> tuple[str, dict]:
    """(list of the rig file, the entry of an LED or a signal). nm: wavelength of an LED whose file has none."""
    place, entry = catalogue.entry(device)
    if asks_wavelength(device):
        most = 1700 if entry.get("laser") else 1100  # of two photons
        if nm is None or not 300 <= nm <= most:
            raise ValueError(f"Enter a wavelength between 300 and {most} nm.")
        entry.update(name=f"{entry['name']} {nm}", suffix=f"{entry['suffix']}{nm}", center_nm=nm)
    return place, entry


def tell_apart(entry: dict, others: list) -> None:
    """A name and a file suffix that none of the others has: "LED 470 2"."""
    for key in ("name", "suffix"):
        taken, first, k = [e.get(key) for e in others], entry.get(key), 2
        while entry.get(key) and entry[key] in taken:
            entry[key], k = f"{first}{' ' if key == 'name' else '-'}{k}", k + 1


def add(cfg: dict, device, nm: int | None = None) -> None:
    """An LED or a signal, with a name of its own."""
    place, entry = new_entry(device, nm)
    if device.kind == "led" and len(cfg[place]) >= MOST_LIGHTS:
        raise ValueError(f"pyRIS can switch {MOST_LIGHTS} light sources.")
    tell_apart(entry, cfg[place])
    cfg[place].append(entry)
    complete(cfg)
    arrange(cfg)


def remove(cfg: dict, place: str, index: int) -> None:
    del cfg[place][index]
    arrange(cfg)


def arrange(cfg: dict) -> None:
    """Which camera sees which light, and how they take turns, as far as it follows from their number. Can be changed in the program."""
    if cfg["rig"].get("engine", "widefield") != "widefield":
        return
    a, leds, cameras = cfg["acquisition"], cfg["leds"], installed_cameras(cfg)
    used = []
    for i, camera in enumerate(cfg["cameras"]):
        camera["led"] = min(i, max(0, len(leds) - 1))
        name = leds[camera["led"]]["suffix"] if leds else "ch525"
        camera["suffix"] = next(s for s in (name, "ch610", "ch525", *(f"{name}-{k}" for k in range(2, 100))) if s not in used)
        used.append(camera["suffix"])
    a["single"], a["multiplexed"] = {"camera": 0, "led": 0}, {"camera": 0, "leds": list(range(len(leds)))}
    a["channel_mode"] = "separate" if len(cameras) > 1 else "multiplexed" if len(leds) > 1 else "single"
    # with one light and a camera that runs by itself nothing has to be switched during the recording
    a["mode"] = "simultaneous" if a["channel_mode"] == "single" and camera_timed(cfg) else "minimal_crosstalk"


def enter(cfg: dict, place, text) -> None:
    """The value of one wire, as typed. Empty: not known. ValueError with the reason if it cannot be one."""
    wire = place.wire
    if wire.kind == "choice":
        value = text
    elif str(text).strip():
        value = wire.read(text)
    elif wire.start:
        raise ValueError("Enter a number.")
    else:
        value = None if wire.kind == "number" else 0 if place.path[0] == "cameras" else ""
    _put(cfg, place.path, value)
    if place.path == ("board", "frames_started_by"):
        arrange(cfg)


def not_ready(cfg: dict) -> list[str]:
    """Why the hardware of this setup cannot be used yet, as far as it can be seen here."""
    out = [] if cfg.get("leds") or "leds" not in cfg else ["Light source: not chosen yet"]
    return out + catalogue.missing(cfg) + catalogue.problems(cfg)


def refusal(cfg: dict) -> str:
    """Why this setup must not open its hardware with these settings, or an empty text. A user can have chosen another device in Settings
    than the one in the rig file, for which the wiring was entered and checked."""
    if cfg.get("_simulate") or not cfg["rig"].get("made_in_pyris"):
        return ""
    open_ = not_ready(cfg)
    return "" if not open_ else ("The devices of this setup cannot be used with these settings:\n- " + "\n- ".join(open_) +
                                "\nStart it with simulated devices and enter this in Settings, or choose the other device again.")


def not_checked(cfg: dict) -> list[str]:
    """Devices of the user's settings that are not those of the rig file, for which somebody has checked the wiring."""
    if cfg.get("_simulate") or not cfg["rig"].get("made_in_pyris"):
        return []
    checked = read_rig(Path(cfg["_path"]))
    if checked["hardware"].get("piezo") == "":  # from before it was a module: nobody has chosen another one
        checked["hardware"]["piezo"] = cfg["hardware"]["piezo"]
    checked = complete(checked)
    out = [catalogue.kind_name(k) for k in catalogue.present(cfg) if cfg["hardware"][k] != checked["hardware"].get(k)]
    return out + [led["name"] for led, other in zip(cfg.get("leds") or [], checked.get("leds") or [])
                  if catalogue.light(led) != catalogue.light(other)]


# ------------------------------------------------------------------ the files
def _difference(new, old):
    if isinstance(new, dict) and isinstance(old, dict):
        out = {k: _difference(v, old[k]) if k in old else v for k, v in new.items() if k not in old or v != old[k]}
        return out
    return new


def rig_file(cfg: dict) -> dict:
    """What the rig file says: what is different from the defaults without lines, and every wire, also the empty ones."""
    engine = cfg["rig"]["engine"]
    base = complete(copy.deepcopy(defaults(engine)))
    catalogue.blank(base)
    of_lab = set(LAB_KEYS) - ({"file_prefix"} if not lab_wide(DEFAULT_CONFIG_PATH) else set())  # a prefix of this setup alone stays in its file
    own = copy.deepcopy({k: v for k, v in cfg.items() if k in base and k != "optics_file" and k not in of_lab})
    for setting in cfg.get("_lab_formats", ()):  # stays in lab-config
        if labformats.has(base, setting):
            labformats.put(own, setting, labformats.get(base, setting.split(".")))
    out = {"rig": {**cfg["rig"], "computers": []},
           "hardware": {k: v for k, v in cfg["hardware"].items() if k in catalogue.engine_kinds(engine) or v != base["hardware"].get(k)}}
    if "opto" in cfg["hardware"]:
        out["hardware"]["opto"] = cfg["hardware"]["opto"]
    out.update({k: copy.deepcopy(v) for k, v in _difference(own, base).items() if k not in out})
    for p in catalogue.places(cfg):
        at, whole = out, cfg
        for key in p.path[:-1]:
            whole = whole[key]
            if isinstance(at, dict) and key not in at:
                at[key] = copy.deepcopy(whole) if isinstance(whole, list) else {}
            at = at[key]
        at[p.path[-1]] = whole[p.path[-1]]
    return out


def write(path: Path, cfg: dict, whole: computer.Wanted | None = None) -> None:
    """rig.yaml and TODO.md of this setup. whole: the computer for everything on it, if that is more than this. What is different in the user's settings and profiles stays; what was the same follows."""
    new = rig_file(cfg)
    before = load_config(path) if shipped(path).exists() else None
    path.parent.mkdir(parents=True, exist_ok=True)
    name = setup_id(path)
    head = (f"# Setup {name}, made in the start window of pyRIS, which writes this file anew at every change there: no comments here.\n"
            "# Lines and ports that are '' or null (serial numbers: 0) are not entered yet, and pyRIS does not use them. See TODO.md beside this file.\n"
            "# What is not said here has the program's default. Public: no computer names and no network folders.\n")
    write_text(path, head + yaml.safe_dump(new, sort_keys=False, allow_unicode=True, width=130))
    todo = path.with_name("TODO.md")
    write_text(todo, _todo(name, cfg, todo.read_text(encoding="utf-8") if todo.exists() else "", whole))
    if before is not None:
        now = complete(_merge(before, new))
        now = {k: now[k] for k in new if k != "rig"}
        settings = path.with_name("settings.yaml")
        data = read_yaml(settings)
        if _follow(data, before, now):
            write_text(settings, yaml.safe_dump(data, sort_keys=False))
        for profile in profiles.names(path):
            try:
                data = profiles.read(profile, path)
            except ValueError:  # damaged: the start window says so when it is chosen
                continue
            if _follow(data["config"], before, now):
                profiles.rewrite(profile, data, path)


def _follow(at, before, now) -> bool:
    """Bring what was the same as in the setup, or empty, to what the setup says now. True if something changed."""
    changed = False
    if isinstance(now, list) and isinstance(at, list) and not any(isinstance(x, (dict, list)) for x in now) and isinstance(before, list) \
            and len(at) == len(before) < len(now):  # the lines of more cameras
        at += now[len(at):]
        changed = True
    keys = now if isinstance(now, dict) else range(len(now))
    for k in keys:
        try:
            mine, new = at[k], now[k]
            old = before[k]
        except (KeyError, IndexError, TypeError):
            continue
        if mine == new:
            continue
        if mine == old or mine in ("", None):
            at[k] = copy.deepcopy(new)
            changed = True
        elif isinstance(new, dict) and isinstance(mine, dict) or (isinstance(new, list) and isinstance(mine, list) and
                                                                                   (len(new) == len(mine) or not any(isinstance(x, dict) for x in new))):
            changed = _follow(mine, old, new) or changed
        elif isinstance(new, list) and any(isinstance(x, dict) for x in new):  # another number of cameras, lights or signals
            at[k] = copy.deepcopy(new)
            changed = True
    return changed


def _todo(name: str, cfg: dict, old: str, whole: computer.Wanted | None = None) -> str:
    from ..drivers import devices
    known, lines = devices(), [BEGIN, "", "Devices:", ""]
    for kind in catalogue.present(cfg):
        d = known.get(cfg["hardware"][kind])
        lines.append(f"- {catalogue.kind_name(kind)}: " + (f"{d.name}{'' if d.tried else ' (pyRIS has not been used with a real one yet)'}" if d else "not chosen yet"))
    lines += [f"- Light source: {led['name']}" for led in cfg.get("leds") or []]
    wanted = whole or computer.wanted(cfg)
    if wanted:
        lines += ["", f"Recommended computer, for {'all devices of this computer together' if whole else 'this setup alone'}:", "", *(f"- {what}: {words}. {why}" for what, words, why in wanted.rows)]
    lines += ["", "Not entered or not right yet:", ""]
    lines += [f"- [ ] {text}" for text in not_ready(cfg)] or ["- nothing"]
    empty_ = [p.label for p in catalogue.places(cfg) if not p.needed and p.value(cfg) is None]
    if empty_:
        lines += ["", "Left empty, so not used (none of these is needed):", "", *(f"- {text}" for text in empty_)]
    check = [f"{p.label}: {p.value(cfg)}" for p in catalogue.places(cfg) if p.wire.start]
    if check:
        lines += ["", "Start values, to be checked:", "", *(f"- {text}" for text in check)]
    part = "\n".join([*lines, "", END])
    if BEGIN in old and END in old.split(BEGIN, 1)[1]:
        first, rest = old.split(BEGIN, 1)
        return first + part + rest.split(END, 1)[1]
    steps = ["Name of the PC (`hostname` in a terminal) into `rig.computers` in the lab's private settings",
             "Save folder, and `stack_id_folder` (the lab's folder on the NAS), in the lab's private settings. Without it the stack IDs are test numbers"]
    steps += [f"{catalogue.kind_name(k)}: {note}" for k in catalogue.present(cfg) for note in catalogue.notes(cfg, k)]
    steps += ["Start with simulated devices and look at every page",
              "Change setup in the start window: enter what is missing, then confirm that the wiring was checked",
              "Start with the hardware and go through the startup checklist and the tests on the Devices page",
              "First recording: compare number of frames, brightness and files with the program used until now"]
    return "\n".join([f"# {name}: to do", "", f"Made in the start window of pyRIS on {time.strftime('%d %B %Y')}.", "", part, "", "To do:", "",
                      *(f"- [ ] {s}" for s in steps), ""])


# ------------------------------------------------------------------ the private settings
def private_place(path: Path) -> tuple[Path | None, str]:
    """(private file of this setup, why it cannot be written)."""
    file = private_file(path)
    if file is None:
        return None, "This setup is outside the folder rigs/."
    if shared_lab():
        try:
            lab_shared.within(5, lambda: os.listdir(lab_shared.original()))
        except OSError:
            return file, "The common lab-config cannot be reached now, so nothing can be entered there. Save the setup, and add this computer later."
    elif not lab_shared.original_file(file).parents[3].is_dir():
        return file, ("The lab's private settings are not on this computer: choose or make a lab-config in the start window. "
                      "Until then the setup runs with simulated devices only.")
    return file, ""


def write_private(path: Path, this_computer: bool) -> Path | None:
    """Make the private file of a new setup, with the name of this computer if it belongs to the setup. An existing file is only added to,
    and only if there is something to add. None if there is no clone of the private settings."""
    file, problem = private_place(path)
    if problem:
        return None
    there = lab_shared.original_file(file)  # that on the server may be newer than the copy here
    before = lab_shared.within(lab_shared.PRESSED_S, lambda: read_bytes(there) if there.exists() else None)
    text = (before or b"").decode("utf-8")
    data = yaml.safe_load(text) or {}
    names = [str(n) for n in (data.get("rig") or {}).get("computers") or []]
    add_it = this_computer and host().lower() not in [n.lower() for n in names]
    if before is not None and not add_it:
        return file
    if any(line.lstrip().startswith("#") for line in text.splitlines()[1:]):
        raise ValueError(f"{there} has comments, which would be lost. Add {host()} under rig: computers: by hand.")
    data["rig"] = {**(data.get("rig") or {}), "computers": names + ([host()] if add_it else [])}
    return lab_shared.write(file, f"# Private settings of the setup {path.parent.name}: see the README of {LAB_REPO}. Commit it there.\n"
                            + yaml.safe_dump(data, sort_keys=False, allow_unicode=True), before)
