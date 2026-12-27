"""Which computer records which kind of data. No Qt in here.

A setup can be spread over two computers: the cameras or the scanner on the imaging computer, the auxiliary inputs and the boards for
electrophysiology on that one or on the auxiliary computer. The rig file of the imaging setup says which setups belong to it and where the device
of each one is:

    ephys: {rig4-ephys: aux}
    auxrec: {rig4-2p-aux: aux}
    vr: {rig4-2p-aux: aux}
    behaviour: {behaviour-camera: aux}

A setup named there stands for its parts too (rigs.py): the VR controller and the virtual reality of rig4-2p-aux, the behaviour camera of rig2-wf-1c-aux.
The setup of an auxiliary recorder needs no such line about the images: it is found from the other side, in the rig files. If the private settings name the computers
of a setup (`rig.computers`), these count and not the word imaging or aux. The window locks the page of a stream whose device is not here, and shows
the reason (page_list.py)."""

from __future__ import annotations

import socket
from dataclasses import dataclass
from pathlib import Path

from .. import drivers, rigs
from . import machines, renamed
from .config import around_part, load_config, resolve_path, rig_name, setup_id, whole_setup
from .stim.control import PLACES


@dataclass(frozen=True)
class Stream:
    """One kind of data. page: its page in the windows (PAGES); engines: of the setups that record it."""
    page: str
    engines: tuple
    words: str
    missing_locks: bool = True  # a device that does not answer locks the page. False: the devices are opened with the page, which says so itself


STREAMS = {
    "imaging": Stream("Acquire", ("widefield", "twophoton", "fiber"), "images"),
    "ephys": Stream("ePhys", ("ephys", "electrodes"), "electrophysiology"),
    "auxrec": Stream("Record", ("auxrec", "photometry"), "auxiliary inputs"),
    "behaviour": Stream("Behaviour", ("behaviour",), "the behaviour camera"),
    "vr": Stream("VR", ("vr", "vrcontrol"), "virtual reality", False),
}
# engine -> (kind of device that takes the data, section with its name in NI MAX)
DEVICE = {"widefield": ("camera", ""), "fiber": ("camera", ""), "twophoton": ("scanner", "scanner"), "auxrec": ("analog_in", "analog_in"),
          "photometry": ("analog_in", "analog_in"), "behaviour": ("behaviour_camera", ""),
          "ephys": ("patch", "patch"), "electrodes": ("electrodes", ""), "vr": ("vr_screen", ""), "vrcontrol": ("analog_out", "")}
KIND_WORDS = {"camera": "a camera", "scanner": "a scanner", "analog_in": "a board with analog inputs", "patch": "a board for patch clamp",
              "behaviour_camera": "a behaviour camera", "electrodes": "a board for electrodes", "vr_screen": "a projector or displays for the mouse", "analog_out": "a board with analog outputs"}


def this_computer() -> str:
    return socket.gethostname()


def named(cfg: dict, stream: str) -> dict:
    """What the settings say about this kind of data, and the parts of the setup that say it themselves: `rig: {page: imaging}` in their rig file. So
    a device can be added to a setup whose own rig file stays as it is. None in the settings takes it out again."""
    own = rig_name(cfg)
    parts = {r.setup: r.about["page"] for r in rigs.rigs().values() if own and r.setup == own and r.is_part and r.about.get("page")
             and r.engine in STREAMS[stream].engines}
    return {**parts, **(cfg.get(stream) or {})}


def places(cfg: dict, stream: str) -> dict:
    """name of the setup -> imaging | aux, for each setup and part that records this. ValueError if the settings are wrong."""
    out, known = {}, rigs.rigs()
    for name, place in named(cfg, stream).items():
        if place is None:  # taken out again
            continue
        if place not in PLACES:
            raise ValueError(f"{stream}.{name}: {place!r} is not one of {', '.join(PLACES)}.")
        out.update({n: place for n in members(stream, name, known)})
    return out


def members(stream: str, name: str, known: dict) -> list[str]:
    """What a setup named in the settings stands for: itself and its parts, those that record this. The name as it is if there is none."""
    name = name if name in known else renamed.new_name(name)
    return [r.id for r in known.values() if r.engine in STREAMS[stream].engines
            and (name == r.id or name == r.setup and not r.about.get("beside"))] or [name]  # what is beside it has a window of its own


def choices(stream: str) -> dict:
    """name -> Rig of the setups that can be named in the settings: without the parts, they go with their setup."""
    known = rigs.rigs()
    return {name: known[name] for name in dict.fromkeys(r.setup for r in known.values() if r.engine in STREAMS[stream].engines)}


def offered(stream: str, cfg: dict) -> dict:
    """The choices that make sense for these settings. The behaviour camera in the folder of another setup is on the computer of that one, so it is
    left out, and a setup that uses its own needs no other. What the settings name is always there, so that it can be taken out again."""
    found, named = choices(stream), cfg.get(stream) or {}
    if stream != "behaviour":
        return found
    own = any(place and name in found and found[name].engine != stream for name, place in named.items())
    return {name: r for name, r in found.items() if name in named or (r.engine == stream and not own)}


def title(stream: str, name: str) -> str:
    """What a setup named in the settings stands for here, in words: a widefield setup whose part is the EEG is that EEG."""
    known = rigs.rigs()
    return known[name].title if known[name].engine in STREAMS[stream].engines else "\n".join(known[n].title for n in members(stream, name, known))


def setups(stream: str) -> dict:
    """name -> Rig of all setups that record this."""
    return {name: r for name, r in rigs.rigs().items() if r.engine in STREAMS[stream].engines}


def device_words(cfg: dict) -> str:
    """The device that takes the data of this setup, as far as its settings say: NI board Dev2, pco.edge 4.2 CL."""
    kind, section = DEVICE[cfg["rig"].get("engine", "widefield")]
    choice, known = drivers.expected(cfg, kind), drivers.devices(kind)
    if choice in known:
        words = known[choice].name
    elif choice in drivers.drivers(kind) and choice != drivers.SIMULATED:
        words = drivers.title(kind, choice)
    else:
        words = KIND_WORDS[kind]
    name = str((cfg.get(section) or {}).get("device") or "") if section else ""
    return f"{words} {name}".strip()


def is_here(rig, place: str, here: str, simulate: bool, computer: str = "") -> bool:
    """Is the device of this setup on this computer? here: imaging | aux, what the program is for."""
    if rig is not None and rig.computers and not simulate:
        return (computer or this_computer()).lower() in rig.computers
    return place == here


def _computer(place: str, names=()) -> str:
    return PLACES[place] + (f" {' or '.join(n.upper() for n in names)}" if names else "")


def _device_of(rig) -> str:
    try:
        return device_words(load_config(rig.path))
    except (OSError, ValueError, KeyError):  # a page must not fail because the file of another setup is wrong
        return "the device"


def _with_device(there: str, found) -> str:
    return f"{there} Its device: {', '.join(_device_of(r) for r in found)}." if there else ""


def elsewhere(rig, place: str, here: str) -> str:
    """What the locked page says of a setup that belongs to no room: which device it expects, and where the user is."""
    device = _device_of(rig)
    if place == here:  # the names of the computers say something else than the place
        there = f"the computer {' or '.join(n.upper() for n in rig.computers)}"
    else:
        there = _computer(place, rig.computers)
    return f"Expects {device} of {rig.setup}, on {there}. You are on {_computer(here, (this_computer(),))}."


def lock_reasons(cfg: dict, here: str) -> dict:
    """page -> why the program for this computer (here: imaging | aux) cannot show it, or an empty text. Only from the settings; if the device answers
    is another question."""
    known = rigs.rigs()
    path = Path(cfg.get("_path") or "")
    own = setup_id(whole_setup(path) or path) if rig_name(cfg) else ""
    there = machines.lock_reasons(rigs.setups(), own, lambda opens: known[opens].computers if opens in known else ())
    return {**there, **{s.page: _lock_reason(cfg, stream, here, known, there.get(s.page, "")) for stream, s in STREAMS.items()}}


def _lock_reason(cfg: dict, stream: str, here: str, known: dict, there: str) -> str:
    """there: on which machine of the setup the module is, if not on this one (machines.py). A device that the settings, or the names of the computers,
    put here opens the page all the same."""
    s, own = STREAMS[stream], rig_name(cfg) or "these settings"
    you = f"You are on {_computer(here, (this_computer(),))}."
    if stream == {"imaging": "imaging", "aux": "auxrec"}[here]:
        return ""  # what the program is for
    if stream == "imaging":
        found = {r.id: dict(r.auxrec)[own] for r in known.values() if dict(r.auxrec).get(own)}
        if not found:
            return f"Expects a camera or a scanner. No imaging setup names {own} as its auxiliary recorder (auxrec in its rig.yaml). {you}"
        if "imaging" in found.values():
            return f"The images are recorded by the program of {', '.join(found)}, on this computer too. Open that setup: this recorder is a page there."
        return _with_device(there, (known[name] for name in found)) or " ".join(elsewhere(known[name], "imaging", here) for name in found)
    try:
        wanted = places(cfg, stream)
    except ValueError as error:
        return str(error)
    if not wanted:
        return there or f"No setup for {s.words} belongs to {own} yet. Choose it in Settings, Computers. {you}"
    if missing := [name for name in wanted if name not in known]:
        return f"There is no setup {', '.join(missing)} for {s.words}."
    simulate = bool(cfg.get("_simulate"))
    if any(is_here(known[name], place, here, simulate) for name, place in wanted.items()):
        return ""
    return _with_device(there, map(known.get, wanted)) or " ".join(elsewhere(known[name], place, here) for name, place in wanted.items())


# ------------------------------------------------------------------ all setups that record together
SAVE_NOTHING = ("vr", "vrcontrol")  # engines


def setup_of(cfg: dict) -> str:
    """The setup of these settings, for a unit or a part the one that it is in. Empty for a settings file outside rigs/."""
    path = Path(cfg.get("_path") or "")
    return setup_id(whole_setup(path) or around_part(path) or path) if rig_name(cfg) else ""


def _together(cfg: dict) -> dict:
    """main setup -> all that record with it, itself included, for those that the setup of these settings belongs to. What a named setup names
    itself counts too: the behaviour camera at the auxiliary computer."""
    known, own = rigs.rigs(), setup_of(cfg)
    names = {}
    for r in known.values():
        names.setdefault(r.setup, set()).update(r.linked)
    if own:
        names[own] = {name for stream in STREAMS for name, place in (cfg.get(stream) or {}).items() if place and stream in rigs.LINKS}
    names = {n: {known[m].setup if m in known else m for m in map(renamed.new_name, linked)} for n, linked in names.items()}
    out = {n: {n, *linked, *(m for one in linked for m in names.get(one, ()))} for n, linked in names.items()}
    return {n: all_of_it for n, all_of_it in out.items() if own in all_of_it}


def linked(cfgs) -> list[str]:
    """The other setups that save files of the same recordings. cfgs: of the program in a window first, then of those that are pages of it."""
    cfgs = list(cfgs)
    save = {r.setup for r in rigs.rigs().values() if r.engine not in SAVE_NOTHING}
    return sorted((set().union(*_together(cfgs[0]).values()) & save) - {setup_of(c) for c in cfgs}) if cfgs else []


def id_folders(cfg: dict) -> list[tuple[Path, bool]]:
    """(folder with the stack IDs, whether it is the real one and not that for tests) of the main setups that this one records with, for a program that
    takes no numbers itself."""
    known, out = rigs.rigs(), []
    for name in _together(cfg):
        if name in known and name != setup_of(cfg) and known[name].engine in STREAMS["imaging"].engines:
            main = load_config(known[name].path, session=False)
            out += [(resolve_path(main, main[key]), key == "stack_id_folder") for key in ("stack_id_folder", "test_stack_id_folder") if str(main.get(key) or "").strip()]
    return list(dict.fromkeys(out))


def main_of(cfg: dict):
    """The Rig of the imaging setup that these settings of another program belong to, or None."""
    known, own = rigs.rigs(), setup_of(cfg)
    return next((known[n] for n in _together(cfg) if n != own and n in known and known[n].engine in STREAMS["imaging"].engines), None) if own else None
