"""Rooms, setups, machines and modules. No Qt in here.

A room (rig1, surgery) holds setups. A setup runs on one Main machine and on any number of Listeners, numbered 1, 2, ..., which follow its start signal and are
called Aux, Aux 2, ... on the screen. A
module is a page of the program: the seven of DEVICES are each on one machine of a setup only, and locked on the others; those of EVERYWHERE are on all.

The rig file of the Main says which machine has what, and which rig file each Listener opens:

    rig:
      room: rig1
      setup: Widefield dual camera
      machines:
        main: [imaging]
        1: {opens: rig1-wf-2c-aux, modules: [stim, vr, behaviour, training, auxrec]}

A machine that was added in the start window says it in its own rig file, because that of the Main can be on another computer:

    rig:
      machine: {of: rig5-wf-1c, number: 2, modules: [ephys], room: rig5, setup: Widefield, others: {main: {opens: rig5-wf-1c, modules: [imaging]}}}

others is what was known of the other machines when it was made. It counts only while their own files are not here.

Which computer is which is told by the Windows names in the private settings (rig.computers), as for all rig files."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import config
from .config import private_folder, read_yaml

# module: (its page in the windows, its name on the screen)
DEVICES = {"imaging": ("Acquire", "Imaging"), "ephys": ("Ephys", "Electrophysiology"), "stim": ("Stim", "Stimulation"), "vr": ("VR", "VR controller"),
           "behaviour": ("Behaviour", "Behaviour"), "training": ("Training", "Training"), "auxrec": ("Record", "Auxiliary recorder")}
EVERYWHERE = ("Playback", "Recordings", "Channels", "Devices", "Settings")  # pages
MAIN = 0  # its number


@dataclass(frozen=True)
class Machine:
    number: int
    opens: str  # the setup (its folder in rigs/) that pyRIS opens there; it can be missing here
    modules: tuple
    alias: str = ""  # that the users have given it (aliases.py)

    @property
    def role(self) -> str:
        return "Main" if not self.number else "Aux" if self.number == 1 else f"Aux {self.number}"

    @property
    def words(self) -> str:
        """What it is called on the screen."""
        return self.alias or self.role

    def described(self, computers=()) -> str:
        """With what is behind its name. computers: the Windows names."""
        more = [*([self.role] if self.alias not in ("", self.role) else []), " or ".join(c.upper() for c in computers)]
        more = ", ".join(filter(None, more))
        return f"{self.words} ({more})" if more else self.words


@dataclass(frozen=True)
class Setup:
    id: str  # that of its Main, which profiles and settings use
    room: str
    title: str
    machines: tuple  # Machine, Main first

    def holder(self, module: str) -> Machine | None:
        return next((m for m in self.machines if module in m.modules), None)

    def machine(self, opens: str) -> Machine | None:
        return next((m for m in self.machines if m.opens == opens), None)

    @property
    def free(self) -> list[str]:
        """Modules that no machine has yet."""
        return [m for m in DEVICES if self.holder(m) is None]


def rooms() -> dict:
    """Room, as rig.room names it -> its name on the screen: `rooms` in keller-lab-setups/rigs/lab.yaml, then in pyris/rigs/lab.yaml of the lab-config, which can also
    rename one."""
    out = {}
    for folder in (config.REPO_ROOT / config.OWN_SETUPS, private_folder()):
        try:
            own = read_yaml(folder / "rigs" / "lab.yaml").get("rooms") or {}
        except (OSError, ValueError):  # said where the setups are read
            continue
        if isinstance(own, dict):
            out.update({str(room): str(words) for room, words in own.items()})
    return out


def room_title(room: str) -> str:
    return rooms().get(room, room)


def _modules(names, where: str) -> tuple:
    names = [names] if isinstance(names, str) else list(names or ())
    if wrong := [n for n in names if n not in DEVICES]:
        raise ValueError(f"{where}: there is no module {', '.join(map(str, wrong))}. There are {', '.join(DEVICES)}.")
    return tuple(m for m in DEVICES if m in names)


def _main(name: str, rig: dict) -> Setup | None:
    """What the rig file of a Main says about its setup. None: the file says nothing about a room."""
    if not rig.get("room"):
        return None
    return Setup(name, str(rig["room"]), str(rig.get("setup") or rig.get("title") or name), _machines(name, name, rig.get("machines") or {"main": []}))


def _machines(name: str, main: str, entries: dict) -> tuple:
    """main: what the Main opens. name: of the file, for messages."""
    found = []
    for key, entry in entries.items():
        entry = entry if isinstance(entry, dict) else {"modules": entry}
        number = MAIN if key == "main" else key
        if not isinstance(number, int) or number < MAIN or key == MAIN:
            raise ValueError(f"{name}: a machine is main or the number of an Aux computer, not {key!r}.")
        found.append(Machine(number, main if number == MAIN else str(entry.get("opens") or ""), _modules(entry.get("modules"), name)))
    return tuple(sorted(found, key=lambda m: m.number))


def read(folder: Path) -> dict[str, Setup]:
    """id -> Setup, from the rig files in this folder: that of this pyRIS, or that of the pyRIS on another machine. ValueError if two machines have the
    same module or the same number."""
    both = Path(folder).parent / config.OWN_SETUPS / "rigs", Path(folder)  # a file in rigs/ comes in place of the other
    files = {p.parent.name: read_yaml(p).get("rig") or {} for place in both for p in sorted(place.glob("*/rig.yaml"))}
    files = dict(sorted(files.items()))
    return combine(files)


def combine(files: dict) -> dict[str, Setup]:
    """files: name of a setup -> section rig of its file."""
    out = {name: s for name, rig in files.items() if (s := _main(name, rig)) is not None}
    for name, rig in files.items():
        own = rig.get("machine") or {}
        if not own:
            continue
        machine = Machine(int(own["number"]), name, _modules(own.get("modules"), name))
        main = out.get(own.get("of")) or Setup(str(own.get("of") or ""), str(own.get("room") or ""), str(own.get("setup") or own.get("of") or ""),
                                               _machines(name, str(own.get("of") or ""), own.get("others") or {}))
        others = [m for m in main.machines if m.opens != name]  # the file of the machine itself is newer than what another one says about it
        out[main.id] = Setup(main.id, main.room, main.title, tuple(sorted((*others, machine), key=lambda m: m.number)))
    for s in out.values():
        if problem := clash(s):
            raise ValueError(problem)
    return out


def clash(s: Setup) -> str:
    """What two machines of this setup have both, or an empty text."""
    seen = {}
    for m in s.machines:
        if m.number in [x.number for x in s.machines if x is not m]:
            return f"{s.title}: there are two machines {m.words}."
        for module in m.modules:
            if module in seen:
                return f"{s.title}: {DEVICES[module][1]} is on {seen[module].words} and on {m.words}. Only one machine can have it."
            seen[module] = m
    return ""


def find(setups: dict, name: str) -> tuple[Setup, Machine] | None:
    """The setup and the machine of this rig file. None for one that belongs to no room."""
    return next(((s, m) for s in setups.values() if (m := s.machine(name)) is not None), None)


def lock_reasons(setups: dict, name: str, computers=lambda opens: ()) -> dict:
    """page -> on which machine it is, for the modules that this one does not have. Empty if the rig file belongs to no room: then only streams.py
    counts. computers: the Windows names for a rig file."""
    found = find(setups, name)
    if found is None:
        return {}
    s, own = found
    out = {}
    for module, (page, words) in DEVICES.items():
        if module in own.modules:
            continue
        holder = s.holder(module)
        if holder is None:
            out[page] = f"No machine of {s.title} has {words}. You are on {own.words}."
            continue
        out[page] = f"It is on {holder.described(computers(holder.opens))} of {s.title}. You are on {own.words}."
    return out
