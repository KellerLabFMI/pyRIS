"""The computers of a setup, by the names that the user knows: Main, Listener 1, or the name that somebody gave one (engine/machines.py). No Qt in here.

The settings say where the line of a stimulation is with one word (`from`): imaging, the board of the program that images; aux, the board of the auxiliary
recorder; or the number of another Listener. Each program is one of the first two, and only that one drives lines."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..config import rig_name, setup_id, whole_setup

IMAGING, AUX = "imaging", "aux"


@dataclass(frozen=True)
class Place:
    value: str | int  # in the settings
    words: str  # in a list
    about: str = ""  # which computer that is, and what is there
    said: str = ""  # in a sentence, if not the same
    computer: str = ""  # its name alone, if words have more


def valid(value) -> bool:
    return value in (IMAGING, AUX) or isinstance(value, int) and not isinstance(value, bool) and value >= 0


class Places:
    def __init__(self, cfg: dict, here: str):
        """here: imaging | aux, what this program is."""
        self.here = here
        self.all = _of_setup(cfg, here) or (Place(IMAGING, "Main"), Place(AUX, "Listener", said="the Listener"))

    def find(self, value) -> Place:
        """Also one that this setup does not have: the settings can come from another one."""
        there = {AUX: Place(AUX, "Listener", "This setup has no Listener yet", "a Listener"), IMAGING: Place(IMAGING, "Main")}
        return next((p for p in self.all if p.value == value), None) or there.get(value) or Place(value, f"Listener {value}" if value else "Main")

    def said(self, value) -> str:
        """In a sentence: on Listener 1."""
        p = self.find(value)
        return p.said or p.words

    def computer(self, value) -> str:
        p = self.find(value)
        return p.computer or p.words

    def choices(self, chosen) -> list[tuple[str, str | int, str]]:
        """(words, value, what is behind them) of each computer, for a list, also of the chosen one if this setup does not have it."""
        listed = self.all if chosen in [p.value for p in self.all] else (*self.all, self.find(chosen))
        return [(p.words + (" (this one)" if p.value == self.here else ""), p.value, p.about) for p in listed]


def _of_setup(cfg: dict, here: str) -> tuple:
    """Nothing if the setup belongs to no room, or if this program is none of its machines."""
    from ... import rigs
    from .. import machines
    path = Path(cfg.get("_path") or "")
    found = machines.find(rigs.setups(), setup_id(whole_setup(path) or path)) if rig_name(cfg) else None
    if found is None:
        return ()
    setup, own = found
    known = rigs.rigs()
    images = setup.holder("imaging") or setup.machines[0]
    recorder = setup.holder("auxrec") or next((m for m in setup.machines if m is not images), None)
    out = []
    for m in setup.machines:
        names = [machines.DEVICES[k][1] for k in m.modules]
        about = m.described(known[m.opens].computers if m.opens in known else ()) + (f": {', '.join(names)}" if names else "")
        if m is own and m is images and m is recorder:  # one computer with both boards
            out += [Place(IMAGING, f"{m.words}, board of the imaging", about, computer=m.words), Place(AUX, f"{m.words}, board of the auxiliary recorder", about, computer=m.words)]
            continue
        value = here if m is own else IMAGING if m is images and here != IMAGING else AUX if m is recorder and here != AUX else m.number
        out.append(Place(value, m.words, about))
    return tuple(out)
