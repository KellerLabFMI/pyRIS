"""The setups of the lab: one folder per setup in rigs/, with rig.yaml (what the setup is made of) and TODO.md. Those of the Keller lab come with pyRIS in keller-lab-setups/rigs, and are
used as if they were in rigs/ (config.shipped). They are also examples: on a computer that is not theirs they open with simulated devices.

At the start the program looks which setups name this computer (`computers:` in their rig.yaml in the lab's private settings). If none does, it offers all
of them, with simulated devices. The last choice is kept in rigs/this_computer.yaml, which git ignores, and so are the
settings, profiles and calibration made on the setup, in its own folder.

Several setups that share one computer and one program are the units of a setup: folders in its folder, each with a
rig.yaml that says only what is different (rigs/rig1-wf-1c-4x/A). Each unit has its own engine: own processes, board,
settings, recordings and stack IDs.

The computer beside an imaging setup is one setup too, <setup>-aux. What its rig.yaml says is the auxiliary recorder; the VR controller and the virtual
reality, which run on the same computer, are its parts: folders vrcontrol and vr in its folder, each with settings of its own. They open as a page of
the recorder, or alone (--rig "rig4-2p-aux vrcontrol"), and the start window does not list them. Where the inputs of the recorder are not known yet,
the rig.yaml of the setup is that of the VR controller. The behaviour camera is a part too: folder behaviour. The EEG on the computer of an imaging setup is a part of that one: folder eeg, its page
Electrophysiology. A setup on a single computer has no -aux: its VR controller, virtual reality and photometry are parts of it (rig1-wf-optostim, rig1-wf-1c-4x)."""

from __future__ import annotations

import os
import socket
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .engine import aliases, config, enforced, labformats, shared
from .engine.config import (
    REPO_ROOT, _merge, around_part, kind_of, on_computer_of, part_files, private_file, private_missing, read_private, read_rig, read_yaml, setup_id,
    unknown_parts)

RIG_FOLDER = REPO_ROOT / "rigs"

# engine: what a setup needs to acquire, as (engine class, window class); None: not written yet
ENGINES = {
    "widefield": ("pyris.engine.engine:Engine", "pyris.gui.main_window:MainWindow"),
    "twophoton": ("pyris.engine.twophoton.engine:TwoPhotonEngine", "pyris.gui.twophoton.window:TwoPhotonWindow"),
    "auxrec": ("pyris.engine.auxrec.engine:AuxRecEngine", "pyris.gui.auxrec.window:AuxRecWindow"),
    "vrcontrol": ("pyris.engine.vrcontrol.process:VRControlProcess", "pyris.gui.vrcontrol.window:VRControlWindow"),
    "ephys": ("pyris.engine.ephys.engine:EphysEngine", "pyris.gui.ephys.window:EphysWindow"),  # patch clamp
    "electrodes": ("pyris.engine.ephys.engine:EphysEngine", "pyris.gui.ephys.window:EphysWindow"),  # EEG, LFP: the same, with headstages
    "vr": ("pyris.engine.vr.engine:VREngine", "pyris.gui.vr.window:VRWindow"),
    "fiber": ("pyris.engine.fiber.engine:FiberEngine", "pyris.gui.fiber.window:FiberWindow"),
    "miniscope": ("pyris.engine.miniscope.engine:MiniscopeEngine", "pyris.gui.miniscope.window:MiniscopeWindow"),
    "photometry": ("pyris.engine.photometry.engine:PhotometryEngine", "pyris.gui.photometry.window:PhotometryWindow"),
    "behaviour": ("pyris.engine.behaviour.engine:BehaviourEngine", "pyris.gui.behaviour.window:BehaviourWindow"),
}
ENGINE_NAMES = {"widefield": "widefield", "twophoton": "two-photon", "auxrec": "auxiliary recorder",
                "vrcontrol": "VR controller", "vr": "virtual reality", "photometry": "fibre photometry with a detector",
                "ephys": "patch clamp", "electrodes": "EEG, LFP and other electrodes",
                "fiber": "fibre photometry", "miniscope": "miniscope", "behaviour": "behaviour camera"}


LINKS = ("ephys", "auxrec", "vr", "behaviour")  # sections of a rig file that name other setups: engine/streams.py


@dataclass(frozen=True)
class Rig:
    id: str
    path: Path
    title: str
    engine: str
    computers: tuple
    ready: bool  # False: its wiring is not entered yet, so it only runs with simulated devices
    auxrec: tuple = ()  # the auxiliary recorders that belong to it, (setup, imaging | aux): engine/streams.py
    vr: tuple = ()  # and the virtual reality and VR controller, the same way
    links: dict = field(default_factory=dict, compare=False, repr=False)  # LINKS -> {setup: imaging | aux}, those in use
    linked: tuple = ()  # all setups that its file names, for electrophysiology and the behaviour camera too
    made: bool = False  # in the start window, where it can be changed (engine/newrig.py)
    missing: str = ""  # its private settings are not on this computer: what to do about it. Then no hardware either
    about: dict = field(default_factory=dict, compare=False, repr=False)  # the section rig of its file: room, machines, modules (engine/machines.py)

    @property
    def units(self) -> dict:
        """Name -> rig file of the units, empty for a usual setup."""
        return {p.parent.name: p for p in config.rig_files(self.path.parent) if not kind_of(p.parent.name)}

    @property
    def beside(self) -> dict:
        """Name -> rig file of the parts that record by themselves beside this setup, each in a window of its own (gui/mixed_window.py)."""
        return {} if self.is_part or self.units else {
            p.parent.name: p for p in part_files(self.path.parent) if (read_yaml(p).get("rig") or {}).get("beside")}

    @property
    def programs(self) -> dict:
        """What opens side by side in one window, each with an engine of its own: the units, or the setup and what is beside it. Empty for a usual setup."""
        return self.units or ({self.engine: self.path, **self.beside} if self.beside else {})

    @property
    def setup(self) -> str:
        """Its name, for a part that of the setup that it is in."""
        whole = around_part(self.path)
        return setup_id(whole or self.path)

    @property
    def is_part(self) -> bool:
        return around_part(self.path) is not None

    @property
    def folder(self) -> str:
        """In the repository, for messages."""
        whole = config.shipped(self.path).parent
        return whole.relative_to(REPO_ROOT).as_posix() if whole.is_relative_to(REPO_ROOT) else "rigs/" + self.id.replace(" ", "/")

    @property
    def available(self) -> bool:
        return ENGINES[self.engine] is not None


def read(path: Path) -> Rig:
    whole = _merge(read_yaml(path), read_private(path))
    data = whole.get("rig") or {}
    engine = data.get("engine", "widefield")
    if engine not in ENGINES:
        raise ValueError(f"{path}: there is no engine {engine!r}.")
    made = bool(data.get("made_in_pyris"))
    if (host := on_computer_of(path)) != path and not data.get("computers"):
        # a part goes with its setup, unless it names another one: the EEG of a Main can be on its Listener
        data = {**data, "computers": (_merge(read_yaml(host), read_private(host)).get("rig") or {}).get("computers")}
    return Rig(id=setup_id(path), path=path, title=data.get("title", ""), engine=engine,
               computers=tuple(str(c).lower() for c in data.get("computers") or ()), made=made,
               auxrec=tuple((whole.get("auxrec") or {}).items()), vr=tuple((whole.get("vr") or {}).items()),
               links=(links := {key: {n: p for n, p in (whole.get(key) or {}).items() if p} for key in LINKS}),
               linked=tuple(name for named in links.values() for name in named),
               ready=bool(data.get("ready")) and not (made and _incomplete(path)), missing=private_missing(path), about=data)


def _incomplete(path: Path) -> bool:
    """Something that a device of this setup needs is not entered, whatever its file says about `ready`."""
    from .engine.newrig import not_ready
    try:
        return bool(not_ready(read_rig(path)))
    except ValueError:  # for example a device that is no longer in devices/
        return True


def _folders(folder) -> list:
    """Those in this one, sorted. Empty if it is not there."""
    try:
        with os.scandir(folder) as found:
            return sorted((d for d in found if d.is_dir()), key=lambda d: d.name)
    except OSError:
        return []


def _files(folder: Path) -> tuple:
    """(file, time, size) of every rig.yaml in the folder of all setups, or in its private counterpart. Quick: it is asked for very often."""
    found = []
    for setup in _folders(folder):
        for part in ("", *(d.name for d in _folders(setup))):
            file = os.path.join(setup, part, "rig.yaml")
            try:
                s = os.stat(file)
            except OSError:  # a folder without one
                continue
            found.append((file, s.st_mtime_ns, s.st_size))
    return tuple(found)


_known: dict = {}  # folder -> (what it was read from, the answer of rigs())


def rigs(folder: Path | None = None) -> dict:
    """name -> Rig, each followed by its parts. The files are read again only when one of them has changed: a window asks up to 50 times
    while it opens."""
    folder = Path(folder or RIG_FOLDER)
    private = config.private_folder()
    own = config.REPO_ROOT / config.OWN_SETUPS / "rigs"
    state = config.REPO_ROOT, private, _files(folder), _files(own) if folder == config.REPO_ROOT / "rigs" else (), _files(private / "rigs")
    if folder not in _known or _known[folder][0] != state:
        _known[folder] = state, _read_all(folder)
    return dict(_known[folder][1])


def setups(folder: Path | None = None) -> dict:
    """id of the Main -> Setup with its room, machines and modules (engine/machines.py)."""
    abouts = {name: r.about for name, r in rigs(folder).items() if not r.is_part}
    joined = {} if folder else shared.joined_here()  # Listeners made on their own computer, if this one is their Main
    return aliases.named(shared.join(abouts, {n: told["rig"] for n, told in joined.items() if told["rig"].get("machine")}), abouts)


def computers_of(name: str) -> tuple:
    """The Windows names of the computers of a setup, also of a Listener that is only known from the shared folder."""
    known = rigs().get(name)
    if known is not None and known.computers:
        return known.computers
    told = shared.joined_here().get(name)
    return (told["computer"],) if told else ()


def _read_all(folder: Path) -> dict:
    out = {}
    config.lab_wide(config.DEFAULT_CONFIG_PATH)  # a wrong entry for the whole lab is told in the start window, not when a setup opens
    for p in config.rig_files(folder):
        for file in (p, *part_files(p.parent)):
            rig = read(file)
            out[rig.id] = rig
    return out


def for_computer(known: dict, computer: str | None = None) -> list[Rig]:
    """Setups that name this computer."""
    computer = (computer or socket.gethostname()).lower()
    return [r for r in known.values() if computer in r.computers and not r.is_part]


def not_used(rig: Rig) -> str:
    """Sections in the private file of this setup that no program reads, for example because of a typing mistake, or an empty text."""
    wrong = [] if on_computer_of(rig.path) != rig.path else unknown_parts(rig.path)
    said = [f"{private_file(rig.path)}: not used, because nothing with this name runs on the computer of {rig.id}: {', '.join(wrong)} (under parts)."] if wrong else []
    if new := labformats.unknown(config.read_yaml(file := config.lab_file(rig.path)), config.read_rig(rig.path)):
        said.append(f"{file}: not used, because this version of pyRIS does not know it: {', '.join(new)} (under formats).")
    from .drivers import own_devices, own_folder
    return " ".join(said + _not_enforced(rig) + own_devices(*own_folder())[1])


def _not_enforced(rig: Rig) -> list[str]:
    """The same for what is under enforce: a limit of the lab that no program follows. For lab.yaml in all programs, because it holds for all setups."""
    out = []
    for path in [rig.path, *(p for p in part_files(rig.path.parent) if p != rig.path)]:
        for file, said in config.said_enforced(path):
            cfgs = [config.defaults(e) for e in ENGINES] if file == config.lab_file(path) else [config.complete(config.read_rig(path))]
            where = "" if path == rig.path or len(cfgs) > 1 else f" for {path.parent.name}"
            missing, chosen = enforced.unknown(said, cfgs)
            if missing:
                out.append(f"{file}: not enforced{where}, because this version of pyRIS does not know it: {', '.join(missing)}.")
            if chosen:
                out.append(f"{file}: not enforced{where}, because it is chosen in the window or locked anyway: {', '.join(chosen)}.")
    return list(dict.fromkeys(out))


def last_choice(folder: Path | None = None) -> dict:
    """{'rig': id, 'simulate': bool} of the last start on this computer, or {}."""
    try:
        data = yaml.safe_load((Path(folder or RIG_FOLDER) / "this_computer.yaml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {**data, "rig": str(data.get("rig") or "")}


def remember(rig: str, simulate: bool, folder: Path | None = None) -> None:
    try:
        (Path(folder or RIG_FOLDER) / "this_computer.yaml").write_text(
            yaml.safe_dump({"rig": rig, "simulate": bool(simulate)}), encoding="utf-8")
    except OSError:
        pass  # only the preselected line of the next start


def preselect(known: dict, folder: Path | None = None, computer: str | None = None) -> tuple[list[Rig], str, bool]:
    """(setups to offer, the selected one, simulated devices). On a setup's own computer its hardware is used."""
    own = for_computer(known, computer)
    # a setup from the start window can be opened wherever it was made, also if it belongs to another computer
    offered = own + [r for r in known.values() if r.made and r not in own] if own else [r for r in known.values() if not r.is_part]
    last = last_choice(folder)
    if last.get("rig") in known:
        last["rig"] = known[last["rig"]].setup
    ids = [r.id for r in offered]
    rig = last.get("rig") if last.get("rig") in ids else next((r.id for r in offered if r.available), "")
    simulate = bool(last.get("simulate", True)) if rig not in [r.id for r in own] else False
    return offered, rig, simulate or not (rig and known[rig].ready)


def why_not(rig: Rig) -> str:
    """Why this setup cannot be started, or an empty text."""
    return "" if rig.available else (f"{rig.id} needs the {ENGINE_NAMES[rig.engine]} engine, which is not written yet. "
                                     f"What is missing is in {rig.folder}/TODO.md.")


def unit_problems(cfgs: dict) -> list[str]:
    """Why these units cannot be started with their hardware. Each opens its devices by itself, so nothing else would
    notice that two of them mean the same camera or the same board."""
    from .drivers import is_simulated
    from .engine.config import installed_cameras
    if any("analog_out" in cfg["hardware"] for cfg in cfgs.values()):
        from .engine.vrcontrol.settings import shared_by_units
        return shared_by_units(cfgs)
    if any("vr_screen" in cfg["hardware"] for cfg in cfgs.values()):
        from .engine.vr.settings import shared_by_units
        return shared_by_units(cfgs)
    out, cameras, boards = [], {}, {}
    for name, cfg in cfgs.items():
        if not is_simulated(cfg, "camera"):
            for i in installed_cameras(cfg):
                cameras.setdefault(str(cfg["cameras"][i].get("serial") or 0), []).append(name)
        if not is_simulated(cfg, "board"):
            boards.setdefault(str(cfg["board"]["device"]).lower(), []).append(name)
    if "0" in cameras:
        out.append(f"No camera serial number for {', '.join(cameras.pop('0'))}: nothing else tells the cameras apart.")
    out += [f"{' and '.join(n)} have the same camera (serial {s})." for s, n in cameras.items() if len(n) > 1]
    out += [f"{' and '.join(n)} have the same board ({b})." for b, n in boards.items() if len(n) > 1]
    return out


def program_words(name: str, about: dict | None = None) -> str:
    """A kind of recording in a setup: Widefield, and of a second one what it is called, or Widefield 2."""
    if called := str((about or {}).get("called") or "").strip():
        return called
    kind = kind_of(name) or name
    said = ENGINE_NAMES.get(kind, kind)
    return said[0].upper() + said[1:] + name.removeprefix(kind).replace("-", " ")


def beside_problems(rig: Rig) -> list[str]:
    """Why a setup and what records beside it cannot be started together with their hardware: they have the same line, port or camera."""
    from .drivers import catalogue, is_simulated
    cfgs = {program_words(name, read(path).about): config.load_config(path) for name, path in rig.programs.items()}
    out, models = catalogue.clashes(cfgs), {}
    for name, cfg in cfgs.items():
        for i in config.installed_cameras(cfg) if cfg.get("cameras") and not is_simulated(cfg, "camera") else ():
            models.setdefault(cfg["hardware"]["camera"], []).append((name, cfg["cameras"][i].get("serial") or 0))
    if "auto" in models:  # it takes whichever camera answers
        models = {"auto": [one for found in models.values() for one in found]}
    for found in models.values():
        names = list(dict.fromkeys(name for name, _ in found))
        if len(names) > 1 and (open_ := list(dict.fromkeys(name for name, serial in found if not serial))):
            out.append(f"{' and '.join(names)} choose from the same cameras. Without a serial number for {' and '.join(open_)} pyRIS cannot tell them apart.")
    return out


def modules(rig: Rig) -> list[str]:
    """What load_class and the window of this setup need, to be loaded in advance (loader.py)."""
    return [name.split(":")[0] for name in ENGINES[rig.engine]] + (["pyris.gui.units_window"] if rig.programs else []) \
        + [m.split(":")[0] for p in rig.beside.values() for m in ENGINES[read(p).engine]]


def load_class(engine: str, window: bool = False):
    """The engine (or window) class of a setup. Imported only when it is used."""
    import importlib
    module, name = ENGINES[engine][int(window)].split(":")
    return getattr(importlib.import_module(module), name)
