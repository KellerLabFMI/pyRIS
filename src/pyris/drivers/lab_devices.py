"""The devices that this lab has, for the window for a new setup. pyRIS is public and knows no lab's equipment: it comes from the lab-config, as

  - the list `devices` in pyris/rigs/lab.yaml, with the names of the files in devices/: for whatever is on the shelf or cannot be known from a setup
  - and the devices that a setup of the lab names in its rig file: a setup is the lab's if its computer has private settings there that are filled in.

Nothing is refused because of it."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..engine.config import on_computer_of, private_file, private_folder, read_yaml
from . import KINDS, catalogue, devices

NI = ("ni", "ni_analog")  # drivers whose devices without a `match` are any NI board with this task
NOTHING_TO_BUY = {("board", "no_board"), ("trigger_in", "recorder"), ("trigger_in", "program")}  # (kind, driver): no hardware of its own


@dataclass(frozen=True)
class Lab:
    devices: frozenset = frozenset()  # names of files in devices/. Empty: nothing is known
    problems: list = field(default_factory=list)  # in words

    def has(self, device_id: str) -> bool:
        """Also what needs nothing beyond that: signals, programs, and further tasks of the NI boards that the lab has."""
        d = devices().get(device_id)
        if d is None or device_id in self.devices or d.kind == "signal" or (d.kind, d.driver) in NOTHING_TO_BUY:
            return True
        own = [devices()[i] for i in self.devices]
        if d.match and any(o.match == d.match for o in own):  # the same board for another task
            return True
        return d.driver in NI and not d.match and any(o.driver in NI for o in own)


def of_lab() -> Lab:
    from .. import rigs
    found, problems = set(), []
    file = private_folder() / "rigs" / "lab.yaml"
    try:
        named = read_yaml(file).get("devices") or []
        if not isinstance(named, list):
            raise ValueError(f"{file}: devices has to be a list of names, such as [kinetix, obis-473]")
        found = {str(n) for n in named if str(n) in devices()}
        if unknown := [str(n) for n in named if str(n) not in devices()]:
            problems.append(f"{file}: there is no device called {', '.join(unknown)} in this version of pyRIS")
    except (OSError, ValueError) as error:
        problems.append(str(error))
    for rig in rigs.rigs().values():
        try:
            if _of_this_lab(rig.path):
                found |= _named(read_yaml(rig.path))
        except (OSError, ValueError, TypeError, AttributeError) as error:
            problems.append(f"{rig.path}: {error}")
    return Lab(frozenset(found), problems)


def _of_this_lab(path: Path) -> bool:
    file = private_file(on_computer_of(path))
    return file is not None and file.is_file() and not (read_yaml(file).get("rig") or {}).get("template")


def _named(rig: dict) -> set:
    """What a rig file names. `auto` says nothing: the usual camera counts in its place."""
    out, hardware = set(), rig.get("hardware") or {}
    for kind, name in hardware.items():
        if kind == "usual_camera" or kind in KINDS and name in devices():
            out |= {name} & set(devices())
        elif kind in KINDS:  # a driver, with the settings of the rig file: only clear if a single device has it
            same = [d.id for d in devices(kind).values() if d.driver == name]
            out |= set(same) if len(same) == 1 else set()
    return out | {light for led in rig.get("leds") or [] if (light := catalogue.light(led))}
