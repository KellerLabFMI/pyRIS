"""What a user chooses in the data viewer: the same on every setup and without one (Data viewer in the start window). No Qt.

  users/<user>/viewer/choices.yaml     copied to the NAS like the profiles of the user (users.py)
  users/.viewer/choices.yaml           without a user, on this computer only

take() puts the choices into the settings of the program that shows the page, and keep() writes what was changed since. Several programs may be open: each
writes only what was changed in it, and the sizes of a pixel that another one has found meanwhile are taken over. The profiles do not hold these settings.
"""

from __future__ import annotations

import copy
from pathlib import Path

from . import journal, users
from .config import REPO_ROOT, _merge, read_yaml
from .twophoton.settings import TWOPHOTON

SECTIONS = ("stack3d", "hologram", "cells")
DISPLAY = ("event_trace", "signals_keep_percent", "ephys_traces", "responses")  # of the section display
SIZES = ("um_per_px", "um_by_zoom")  # of stack3d: sizes of a pixel, see zlayout.um_for
KEPT = REPO_ROOT / "data" / "viewer"  # choices of the program without a setup, one file per user (viewer.py)
NOBODY = "no user"


def _user(cfg: dict) -> str:
    return str(cfg.get("_profile") or "").partition("/")[0]


def _root(cfg: dict) -> Path:
    """The folder of all users. _users: another one than usual (tests)."""
    return Path(cfg["_users"]) if cfg.get("_users") else users.folder(cfg.get("_path"))


def file_of(cfg: dict) -> Path:
    user = _user(cfg)
    return _root(cfg) / (Path(user) / "viewer" if user else ".viewer") / "choices.yaml"


def _chosen(cfg: dict) -> dict:
    out = {k: cfg[k] for k in SECTIONS}
    out["display"] = {k: cfg["display"][k] for k in DISPLAY if k in cfg["display"]}
    return copy.deepcopy(out)


def _fits(known: dict, usual: dict) -> dict:
    """Without what a hand edit has given another form."""
    return {k: _fits(v, usual[k]) if isinstance(v, dict) and usual[k] else v for k, v in known.items()
            if k in usual and (type(v) is type(usual[k]) or isinstance(v, (int, float)) and isinstance(usual[k], (int, float)))}


def take(cfg: dict) -> None:
    """Puts the choices of the user of these settings into them."""
    own = cfg.get("stack3d") or {}
    for k in SECTIONS:
        cfg[k] = copy.deepcopy(TWOPHOTON[k])
    file = file_of(cfg)
    try:
        known = read_yaml(file)
        before = _from_before(cfg, own) if not known else _program_without_setup(cfg)
    except (OSError, ValueError) as error:
        journal.write("WARN", f"The choices for the data viewer cannot be read: {error}")
        known = before = {}
    there = known.get("stack3d") if isinstance(known.get("stack3d"), dict) else {}
    known = known or before
    for k in SECTIONS:
        if isinstance(known.get(k), dict):
            cfg[k] = _merge(cfg[k], _fits(known[k], cfg[k]))
    display = known.get("display")
    for k in DISPLAY:
        if isinstance(display, dict) and k in display and type(display[k]) is type(cfg["display"].get(k, display[k])):
            cfg["display"][k] = display[k]
    cfg["_viewing"] = _chosen(cfg)
    if known is not before and (before.get("stack3d") or {}).get("um_by_zoom"):  # that program has kept sizes on this computer that are not in the file yet
        sizes: dict = {}
        _add_sizes(sizes, before["stack3d"])
        _add_sizes(sizes, there)
        cfg["stack3d"].update(sizes)


def _program_without_setup(cfg: dict) -> dict:
    root = _root(cfg)
    known = read_yaml((KEPT if root == users.LOCAL else root.with_name("viewer")) / f"{_user(cfg) or NOBODY}.yaml")
    return {k: v for k, v in known.items() if k in SECTIONS and isinstance(v, dict)}


def _from_before(cfg: dict, own: dict) -> dict:
    """The user has no such file yet: the choices were kept by the program without a setup, and by each setup in its profile. All sizes of a pixel are taken,
    the newest last. Other values of a profile are only the defaults of the version that has saved it."""
    found = []
    for p in (_root(cfg) / _user(cfg)).glob("*/*.yaml") if _user(cfg) else ():
        try:
            data = read_yaml(p)
            found.append((str(data.get("saved") or ""), (data.get("config") or {}).get("stack3d") or {}))
        except (OSError, ValueError, AttributeError):
            pass  # it is told when that profile is opened
    out = _program_without_setup(cfg)
    stack = dict(out.get("stack3d") or {})
    sizes: dict = {}
    for s in (own, *(s for _, s in sorted(found, key=lambda x: x[0])), stack):
        _add_sizes(sizes, s)
    return {**out, "stack3d": {**stack, **sizes}} if sizes else out


def _add_sizes(to: dict, new: dict) -> None:
    """Sizes of a pixel of new beside those that are there, or in their place for the same zoom."""
    known = [list(v) for v in new.get("um_by_zoom") or [] if isinstance(v, (list, tuple)) and len(v) == 6]
    if known:
        to["um_by_zoom"] = [v for v in to.get("um_by_zoom") or [] if v[:4] not in [k[:4] for k in known]] + known
    if any(new.get("um_per_px") or ()):
        to["um_per_px"] = list(new["um_per_px"])


def _changed(before: dict, now: dict) -> dict:
    out = {}
    for k, v in now.items():
        if k not in before or before[k] != v:
            out[k] = _changed(before[k], v) if isinstance(v, dict) and isinstance(before.get(k), dict) and k in (*SECTIONS, "display") else v
    return out


def keep(cfg: dict) -> None:
    """Writes what was changed here since take() or the last keep(), and takes the sizes of a pixel that another program has written meanwhile."""
    before = cfg.get("_viewing")
    if before is None:
        return
    now, file = _chosen(cfg), file_of(cfg)
    try:
        known = {k: v for k, v in read_yaml(file).items() if k in (*SECTIONS, "display") and isinstance(v, dict)}
    except ValueError:  # it was told when it was read
        known = {}
    changed = _changed(before, now)
    if not known and any(now[k] != TWOPHOTON[k] for k in SECTIONS):  # what was kept elsewhere before
        changed = now
    mine = changed.get("stack3d", {})
    old, new = before["stack3d"]["um_by_zoom"], now["stack3d"]["um_by_zoom"]
    zooms = [v[:4] for v in new]
    gone = [v[:4] for v in old if v[:4] not in zooms]
    there = [v for v in (known.get("stack3d") or {}).get("um_by_zoom") or [] if v[:4] not in gone]
    sizes = {"um_by_zoom": there, "um_per_px": (known.get("stack3d") or {}).get("um_per_px") or now["stack3d"]["um_per_px"]}
    _add_sizes(sizes, {"um_by_zoom": [v for v in new if v not in old] if known else new, "um_per_px": mine.get("um_per_px")})
    if changed:
        out = _merge(known or before, {k: v for k, v in changed.items() if k != "display"})
        out["display"] = {**(known or before).get("display", {}), **changed.get("display", {})}
        out.setdefault("stack3d", {}).update(sizes)
        users.write(file, {"saved": users.now(), **copy.deepcopy(out)})
    cfg["stack3d"].update(sizes)
    cfg["_viewing"] = _chosen(cfg)


def keep_or_say(cfg: dict) -> None:
    try:
        keep(cfg)
    except OSError as error:
        journal.write("WARN", f"The choices for the data viewer could not be kept: {error}")


def without(settings: dict, cfg: dict) -> dict:
    """The settings for a profile: those of the data viewer belong to the user on all setups. cfg: of the program; if it has no data viewer, all stay."""
    if "_viewing" in cfg:
        for k in SECTIONS:
            settings.pop(k, None)
        for k in DISPLAY:
            settings.get("display", {}).pop(k, None)
    return settings
