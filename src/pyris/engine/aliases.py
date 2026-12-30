"""Names that the users give the machines of a setup, instead of Main and Aux. No Qt in here.

They are kept in rigs/aliases.yaml on this computer, which git ignores: {setup: {main: Microscope PC, 1: Dome PC}}. For all computers the same can be said in
the lab's private settings of the Main, `rig: {aliases: {main: ..., 1: ...}}`; a name given here comes before it. Never in the public rig files."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

import yaml

from . import config, machines
from .savefile import write_text

LONGEST = 24  # characters, so that it fits in the top bar


def _file() -> Path:
    return config.REPO_ROOT / "rigs" / "aliases.yaml"


def _read() -> dict:
    try:
        data = config.read_yaml(_file())
    except (OSError, ValueError, yaml.YAMLError):  # spoiled by hand
        return {}
    return data if isinstance(data, dict) else {}


def _of(entries) -> dict:
    """number of the machine -> name"""
    entries = entries if isinstance(entries, dict) else {}
    return {machines.MAIN if k == "main" else k: str(v or "").strip() for k, v in entries.items()}


def named(setups: dict, abouts: dict) -> dict:
    """The same setups, their machines with the names given to them. abouts: setup -> section rig of its file."""
    here, out = _read(), {}
    for name, s in setups.items():
        known = {**_of((abouts.get(name) or {}).get("aliases")), **_of(here.get(name))}
        out[name] = replace(s, machines=tuple(replace(m, alias=known.get(m.number, "")) for m in s.machines)) if any(known.values()) else s
    return out


def wrong(setup, machine, alias: str) -> str:
    """Why this machine of the setup cannot have that name, or an empty text. An empty name is that of its role."""
    if len(alias) > LONGEST:
        return f"At most {LONGEST} characters."
    if re.fullmatch(r"main|(aux|listener)\s*\d*", alias, re.IGNORECASE) and alias.lower() != machine.role.lower():
        return "Main and Aux are the roles of the machines. Choose another name."
    other = next((m for m in setup.machines if m.number != machine.number and alias and m.alias.lower() == alias.lower()), None)
    return f"{other.role} has this name already." if other else ""


def give(setup, machine, alias: str) -> None:
    """Empty: none, also if the private settings have one."""
    if problem := wrong(setup, machine, alias):
        raise ValueError(problem)
    data = _read()
    own = dict(data.get(setup.id) or {})
    own["main" if machine.number == machines.MAIN else machine.number] = alias
    write_text(_file(), yaml.safe_dump({**data, setup.id: own}, allow_unicode=True))
