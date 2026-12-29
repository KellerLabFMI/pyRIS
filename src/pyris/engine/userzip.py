"""All data of a user as one zip file: to keep, to mail, to share, and to bring into pyRIS on another computer or after a reset.

  pyris-user.yaml               that it is such a file, and whose
  user.yaml                     theme, own themes, kind of checksum. Never the PIN that an older version has left there
  viewer/choices.yaml           choices for the data viewer
  <setup>/<profile>.yaml        the profiles, as in users/<user>/ (users.py)

The file may come from a stranger. So only these names are read, up to a size, and nothing is unpacked to the disk. A value is taken only if the program has a
setting of this name and this form.

An import NEVER changes the wiring or the devices of a setup, or a limit of a laser, a stage or anything else, also not after a question (Shreyas, 2026-12-28).
A profile is therefore made anew: it begins as that of a new user on the setup here, and takes over from the file only what is named in FREE, and in WIRED if the file
was made with the same wiring. What is in neither list stays as it is here, also a setting that a later version adds. Plan.left says in words what was left out.
"""

from __future__ import annotations

import io
import math
import re
import sys
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import checksums, profiles, rights, users, viewing
from .config import YAML_LOADER, load_config, prefix_problem
from .savefile import write_bytes

ABOUT, VIEWER = "pyris-user.yaml", "viewer/choices.yaml"
MOST_FILES, MOST_FILE, MOST_ALL = 300, 1_000_000, 20_000_000  # bytes, unpacked
DEEP, LONG, MANY = 30, 2000, 5000  # nested levels, letters of a text, entries of a list

# what says how data are taken, shown and saved. Nothing of it moves, lights or drives anything
FREE = ("display", "session_info", "psf", "recorder", "brain", "storage", "tracking", "training", "save", "cells", "saved_lifetimes", "stack3d", "nwb", "reference",
        "save_folder", "save_folders", "camera_folders")
# what names lines, channels and cameras of the setup, or sends out light, currents and pulses: only for the same wiring. The limits are those of the setup here
WIRED = ("file_prefix", "acquisition", "zseries", "exposure_ms", "fiber", "photometry", "stim", "protocol", "seal", "command", "closed_loop", "event_detectors", "feedback", "perturbation",
         "playback", "lick_training", "behaviour_events", "own_events", "own_signals", "gratings", "own_gratings", "screen_gratings", "stimulus", "stripes", "tunnel",
         "tunnel_2d", "marker", "patches", "wall_patches", "sparse_noise", "lfm", "person_stimuli")
# inside WIRED: limits, calibrations and outputs belong to the setup
_OF_SETUP = re.compile(r"(^|_)(limit|limits|offered|calibration|port|output)(_|$)|^most_|^max_(power|ma|mw|mv|pa|v|step)|_per_v$|^full_v$|^[xy][12]_v$|^piezo_.*_v$")
_LIMIT = re.compile(r"\b(limit|limits|max|min|most|highest|lowest)\b")  # in the words of profiles.differences
STARTS = {("closed_loop", "on"), ("lick_training", "while_on"), ("perturbation", "on")}  # would drive something without being switched on here
UNSAFE = {("storage", "delete_raw_after_verify")}  # may delete raw data
OPEN = {("display", "channel_colors"), ("display", "flips"), ("photometry", "power_mw")}  # their keys are names of channels
_PLACE = re.compile(r"(^|_)(folder|folders|file|files|path|model)(_|$)")
_PATH = re.compile(r"[\\/]|[A-Za-z]:[\\/]|~|file:", re.IGNORECASE)
WORDS = {"optics": "filters and dyes of the Optics page", "stim": "settings of the Stim page", "acquisition": "exposure, frame rate and region", "zseries": "z series",
         "fiber": "fibre imaging", "protocol": "protocol of the patch clamp", "own_signals": "own signals", "own_events": "own events", "event_detectors": "event detectors",
         "closed_loop": "closed loop", "lick_training": "licking training", "perturbation": "perturbations", "behaviour_events": "behaviour events",
         "person_stimuli": "stimuli for human EEG"}


@dataclass
class Found:
    """A profile in the file."""
    setup: str
    name: str  # Standard, or its own
    data: dict

    @property
    def engine(self) -> str:
        rig = self.data["config"].get("rig")
        return str(rig.get("engine", "widefield")) if isinstance(rig, dict) else "widefield"


@dataclass
class Bundle:
    user: str
    own: dict  # user.yaml
    viewer: dict
    profiles: list[Found]
    ignored: list[str] = field(default_factory=list)  # files that belong to no user, or cannot be used


@dataclass
class Plan:
    """What becomes of a profile on a setup here."""
    config: dict
    optics: dict | None
    left: list[str]  # what was left out, in words


# ------------------------------------------------------------------ writing
class _Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


def export(user: str, root: Path, file: Path) -> int:
    """Everything of this user, without the PIN. Everybody can do it, as everybody can open the profiles. How many profiles are in it."""
    out, count = io.BytesIO(), 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        def put(name: str, data: dict) -> None:
            z.writestr(name, yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True))
        put(ABOUT, {"pyris_user": 1, "user": user, "made": users.now()})
        for path in [root / user / users.USER_FILE, *users.files_of(root / user)]:
            try:
                data = yaml.load(path.read_text(encoding="utf-8"), Loader=YAML_LOADER)
            except FileNotFoundError:
                continue
            except (UnicodeDecodeError, yaml.YAMLError):
                raise ValueError(f"{path.name} is damaged. Delete this profile, or put an older copy back, and try again.") from None
            name = path.relative_to(root / user).as_posix()
            put(name, {k: v for k, v in (data or {}).items() if k != "pin"} if name == users.USER_FILE else data)
            count += name not in (users.USER_FILE, VIEWER)
    write_bytes(file, out.getvalue())
    return count


# ------------------------------------------------------------------ reading
def _parse(text: bytes) -> dict:
    """ValueError if it is not a plain, small YAML file. Aliases are refused: a few of them can stand for millions of entries."""
    words, deep = text.decode("utf-8"), 0
    for event in yaml.parse(words, Loader=YAML_LOADER):
        if isinstance(event, yaml.AliasEvent):
            raise ValueError("it has aliases")
        deep += isinstance(event, yaml.CollectionStartEvent) - isinstance(event, yaml.CollectionEndEvent)
        if deep > DEEP:
            raise ValueError("it is nested too deeply")
    data = yaml.load(words, Loader=YAML_LOADER)
    if not isinstance(data, dict):
        raise ValueError("it has another form")
    return data


def _fine(name: str) -> bool:
    """A name that an export can have. Everything else is not even opened."""
    if name in (users.USER_FILE, VIEWER):
        return True
    setup, _, own = name.partition("/")
    return own.endswith(".yaml") and not users.check_name(setup) and not users.check_name(own.removesuffix(".yaml")) and setup.lower() != "viewer"


def read(file: Path) -> Bundle:
    """ValueError, in words, if it is not such a file."""
    out, seen, total = Bundle("", {}, {}, []), set(), 0
    try:
        with zipfile.ZipFile(file) as z:
            entries = z.infolist()
            if ABOUT not in z.namelist() or len(entries) > MOST_FILES:
                raise ValueError("This is not the data of a pyRIS user.")
            for entry in sorted(entries, key=lambda e: e.filename != ABOUT):
                name = entry.filename
                if name != ABOUT and not _fine(name) or name.lower() in seen or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    out.ignored.append(name[:80])
                    continue
                seen.add(name.lower())
                with z.open(entry) as f:
                    text = f.read(MOST_FILE + 1)  # what the zip says about the size may be wrong
                total += len(text)
                if len(text) > MOST_FILE or total > MOST_ALL:
                    raise ValueError("The files in it are too large for the data of a user.")
                try:
                    data = _parse(text)
                    if name not in (ABOUT, users.USER_FILE, VIEWER) and not isinstance(data.get("config"), dict):
                        raise ValueError("it is not a profile")
                except (ValueError, yaml.YAMLError, RecursionError):
                    if name == ABOUT:
                        raise ValueError("This is not the data of a pyRIS user.") from None
                    out.ignored.append(f"{name} (damaged)")
                    continue
                if name == ABOUT:
                    if "pyris_user" not in data:
                        raise ValueError("This is not the data of a pyRIS user.")
                    if data["pyris_user"] != 1:
                        raise ValueError("This file was made by a newer pyRIS. Update pyRIS here first.")
                    out.user = str(data.get("user") or "") if not users.check_name(str(data.get("user") or "")) else ""
                elif name == users.USER_FILE:
                    out.own = data
                elif name == VIEWER:
                    out.viewer = data
                else:
                    setup, _, own = name.partition("/")
                    out.profiles.append(Found(setup, own.removesuffix(".yaml"), data))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, RuntimeError, EOFError, zlib.error) as error:
        raise ValueError(f"The zip file cannot be read: {error}") from None
    out.profiles.sort(key=lambda p: (p.setup.lower(), p.name.lower() != profiles.MAIN.lower(), p.name.lower()))
    return out


# ------------------------------------------------------------------ what is taken over
class _No(Exception):
    """This value is not taken."""


def _there(text: str) -> bool:
    """A folder or file on a disk of this computer. Another computer is never asked: that alone would give it the name of the user here."""
    if not text or ".." in text or text.startswith(("\\\\", "//")):
        return False
    if sys.platform == "win32" and not re.match(r"[A-Za-z]:[\\/]", text):
        return False
    try:
        return Path(text).is_absolute() and Path(text).exists()
    except (OSError, ValueError):
        return False


def _plain(value, place: bool = False):
    """A value without a known form: plain, not too long, and without paths."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if not math.isfinite(value) or abs(value) > 1e12:
            raise _No
        return value
    if isinstance(value, str):
        if len(value) > LONG or (place or _PATH.match(value)) and value and not _there(value):
            raise _No
        return value
    if isinstance(value, list) and len(value) <= MANY:
        return [_plain(v, place) for v in value]
    if isinstance(value, dict) and len(value) <= MANY:
        out = {}
        for k, v in value.items():
            if not isinstance(k, (str, int)) or isinstance(k, str) and (_OF_SETUP.search(k) or len(k) > LONG):
                raise _No
            out[k] = _plain(v, place or isinstance(k, str) and bool(_PLACE.search(k)))
        return out
    raise _No


def _taken(new, here, path: tuple, left: list):
    """new, as far as it may take the place of here. left gets (path, the value that was not taken)."""
    try:
        if new == here and type(new) is type(here):
            return here
        if path in UNSAFE or path[0] in WIRED and _OF_SETUP.search(str(path[-1])):
            raise _No
        if path in STARTS:
            if new:
                raise _No
            return here
        if isinstance(here, dict) and here and path not in OPEN:
            if not isinstance(new, dict):
                raise _No
            return {k: _taken(new[k], v, (*path, k), left) if k in new else v for k, v in here.items()}  # what is not known here is of another version
        place = any(_PLACE.search(str(k)) for k in path)
        if here is not None and not isinstance(new, (int, float) if isinstance(here, (int, float)) and not isinstance(here, bool) else type(here)) \
                or isinstance(new, bool) and not isinstance(here, bool) and here is not None:
            raise _No
        if isinstance(here, list) and here and isinstance(here[0], (int, float, str)) and not all(isinstance(v, (int, float, str)) for v in new):
            raise _No
        return _plain(new, place)
    except _No:
        left.append((path, new))
        return here


def _short(value) -> str:
    text = str(value)
    return text if len(text) <= 60 else text[:57] + "..."


def plan(found: Found, cfg_path) -> Plan:
    """The profile as it would be on this setup. ValueError if it is of another kind of setup."""
    here = load_config(cfg_path, session=False)
    engine = (here.get("rig") or {}).get("engine", "widefield")
    if found.engine != engine:
        raise ValueError(f"{found.setup} is another kind of setup.")
    theirs, mine = found.data["config"], profiles.snapshot(here)
    differs = []
    for k in profiles.DEVICE_KEYS:
        if k in theirs and theirs[k] != mine.get(k):
            differs += profiles.differences(mine.get(k), theirs[k], (k,))
        elif k not in theirs and k in mine:
            differs.append((k, mine[k], None))
    wiring = [d for d in differs if not _LIMIT.search(d[0])]
    limits = [d for d in differs if d not in wiring]
    left: list = []
    for k in (*FREE, *(() if wiring else WIRED)):
        if k in theirs and k in here and k not in here.get("_lab", ()):
            here[k] = _taken(theirs[k], here[k], (k,), left)
    if "file_prefix" in here and prefix_problem(here["file_prefix"]):
        here["file_prefix"] = mine.get("file_prefix", "")
    if isinstance(here.get("session_info"), dict):
        here["session_info"].update(profiles.NOT_KEPT)
    optics = None
    if "cameras" in here or "detectors" in here:
        from .optics import load_optics
        optics = load_optics(here)
        if not wiring and isinstance(found.data.get("optics"), dict):
            optics = _optics(found.data["optics"], optics, left)
    said = [f"{key} stays {_short(old)} (in the file: {_short(new)})" for key, old, new in limits]
    if wiring:
        said.append("The file was made with other devices or another wiring: " + ", ".join(dict.fromkeys(d[0].split()[0] for d in wiring)) + ". These stay as they are here")
        without = [WORDS.get(k, k.replace("_", " ")) for k in WIRED if k in theirs and k in mine and theirs[k] != mine[k]]
        if found.data.get("optics") and optics is not None:
            without.append(WORDS["optics"])
        if without:
            said.append("So these are not taken over either, because they depend on it: " + ", ".join(without))
    said += [f"{' '.join(str(k) for k in path).replace('_', ' ')}: {_short(value)}" + (" is not on this computer" if value and isinstance(value, str) and _PATH.match(value) else "") for path, value in left]
    return Plan(here, optics, said)


def _optics(new: dict, here: dict, left: list) -> dict:
    """The microscopes with their filters, only if they have the form of those here."""
    out = {}
    for k, v in here.items():
        try:
            if k == "imported_spectra" or k not in new or type(new[k]) is not type(v):
                raise _No
            if k == "microscopes" and not (new[k] and all(isinstance(m, dict) and set(v[0]) <= set(m) for m in new[k])):
                raise _No
            out[k] = _plain(new[k])
        except _No:
            if new.get(k):
                left.append((("optics", k), "not taken"))
            out[k] = v
    if out.get("current") not in [m.get("name") for m in out.get("microscopes", [])]:
        return here
    return out


def of_user(bundle: Bundle, wrong_theme, theme_names) -> tuple[dict, list[str]]:
    """(theme, checksum and themes for users.save, what was left out). wrong_theme(name, theme): why an own theme cannot be used. theme_names: those of pyRIS."""
    left, own = [], {}
    given = bundle.own.get("themes")
    for name, t in list(given.items())[:100] if isinstance(given, dict) else ():
        try:
            why = wrong_theme(name, t) if isinstance(name, str) else "It has no name."
        except Exception:
            why = "It is not a theme."
        if why:
            left.append(f"Theme {_short(name)}: {why}")
        else:
            own[name] = t
    theme, kind = bundle.own.get("theme"), bundle.own.get("checksum")
    return {"theme": theme if isinstance(theme, str) and (theme in own or theme in theme_names) else None, "themes": own or None,
            "checksum": kind if isinstance(kind, str) and kind in checksums.CHOICES else None}, left


# ------------------------------------------------------------------ bringing it in
def bring(bundle: Bundle, user: str, root: Path, of_all: dict, plans: list[tuple[Found, Plan]]) -> int:
    """Makes the user, or adds to one that is there. What is replaced goes to .replaced of the user first. of_all: from of_user(). How many profiles were written."""
    rights.check(user, root)
    file = root / user / users.USER_FILE
    if file.exists():
        users.put_aside(file, root)
    if of_all["themes"]:
        of_all = {**of_all, "themes": {**users.themes(user, root), **of_all["themes"]}}
    users.save(user, of_all["theme"], root, of_all["checksum"], themes=of_all["themes"])
    for found, made in plans:
        name, path = profiles.full_name(user, found.name), made.config["_path"]
        there = profiles.folder(user, path) / f"{profiles.split(name)[1]}.yaml"
        if there.exists():
            users.put_aside(there, root)
        if "session_info" in made.config and made.config["session_info"].get("experimenter") == bundle.user:
            made.config["session_info"]["experimenter"] = user
        profiles.save(name, made.config, made.optics, entered=False)
    choices = _choices(bundle.viewer)
    if choices:
        file = root / user / "viewer" / "choices.yaml"
        if file.exists():
            users.put_aside(file, root)
        users.write(file, {"saved": users.now(), **choices})
    return len(plans)


def _choices(new: dict) -> dict:
    """For the data viewer. viewing.take() looks at the form again."""
    out: dict = {}
    for k in (*viewing.SECTIONS, "display"):
        if isinstance(new.get(k), dict):
            for name, value in new[k].items():
                try:
                    if isinstance(name, str) and (k != "display" or name in viewing.DISPLAY):
                        out.setdefault(k, {})[name] = _plain(value, bool(_PLACE.search(name)))
                except _No:
                    pass
    return out
