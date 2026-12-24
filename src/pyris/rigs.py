"""The setups of the lab: one folder per setup in rigs/, with rig.yaml (what the setup is made of) and TODO.md.

At the start the program looks which setups name this computer (`computers:` in their rig.yaml in the lab's private settings). If none does, it offers all
of them, with simulated devices. The last choice is kept in rigs/this_computer.yaml, which git ignores, and so are the
settings, profiles and calibration made on the setup, in its own folder.

Several setups that share one computer and one program are the units of a setup: folders in its folder, each with a
rig.yaml that says only what is different (rigs/rig1-wf-1c-4x/A). Each unit has its own engine: own processes, board,
settings, recordings and stack IDs."""

from __future__ import annotations

import socket
from dataclasses import dataclass
from pathlib import Path

import yaml

from .engine.config import REPO_ROOT, _merge, private_file, private_missing, read_rig, read_yaml

RIG_FOLDER = REPO_ROOT / "rigs"

# engine: what a setup needs to acquire, as (engine class, window class); None: not written yet
ENGINES = {
    "widefield": ("pyris.engine.engine:Engine", "pyris.gui.main_window:MainWindow"),
    "twophoton": ("pyris.engine.twophoton.engine:TwoPhotonEngine", "pyris.gui.twophoton.window:TwoPhotonWindow"),
    "auxrec": ("pyris.engine.auxrec.engine:AuxRecEngine", "pyris.gui.auxrec.window:AuxRecWindow"),
    "vrcontrol": ("pyris.engine.vrcontrol.engine:VRControlEngine", "pyris.gui.vrcontrol.window:VRControlWindow"),
    "ephys": ("pyris.engine.ephys.engine:EphysEngine", "pyris.gui.ephys.window:EphysWindow"),  # patch clamp
    "electrodes": ("pyris.engine.ephys.engine:EphysEngine", "pyris.gui.ephys.window:EphysWindow"),  # EEG, LFP: the same, with headstages
    "vr": ("pyris.engine.vr.engine:VREngine", "pyris.gui.vr.window:VRWindow"),
    "fiber": ("pyris.engine.fiber.engine:FiberEngine", "pyris.gui.fiber.window:FiberWindow"),
    "photometry": ("pyris.engine.photometry.engine:PhotometryEngine", "pyris.gui.photometry.window:PhotometryWindow"),
}
ENGINE_NAMES = {"widefield": "widefield", "twophoton": "two-photon", "auxrec": "auxiliary recorder",
                "vrcontrol": "VR controller", "vr": "virtual reality", "photometry": "fibre photometry with a detector",
                "ephys": "patch clamp", "electrodes": "EEG, LFP and other electrodes",
                "fiber": "fibre photometry"}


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
    made: bool = False  # in the start window, where it can be changed (engine/newrig.py)
    missing: str = ""  # its private settings are not on this computer: what to do about it. Then no hardware either

    @property
    def units(self) -> dict:
        """Name -> rig file of the units, empty for a usual setup."""
        return {p.parent.name: p for p in sorted(self.path.parent.glob("*/rig.yaml"))}

    @property
    def available(self) -> bool:
        return ENGINES[self.engine] is not None


def read(path: Path) -> Rig:
    whole = _merge(read_yaml(path), read_yaml(private_file(path)))
    data = whole.get("rig") or {}
    engine = data.get("engine", "widefield")
    if engine not in ENGINES:
        raise ValueError(f"{path}: there is no engine {engine!r}.")
    made = bool(data.get("made_in_pyris"))
    return Rig(id=path.parent.name, path=path, title=data.get("title", ""), engine=engine,
               computers=tuple(str(c).lower() for c in data.get("computers") or ()), made=made,
               auxrec=tuple((whole.get("auxrec") or {}).items()), vr=tuple((whole.get("vr") or {}).items()),
               ready=bool(data.get("ready")) and not (made and _incomplete(path)), missing=private_missing(path))


def _incomplete(path: Path) -> bool:
    """Something that a device of this setup needs is not entered, whatever its file says about `ready`."""
    from .engine.newrig import not_ready
    try:
        return bool(not_ready(read_rig(path)))
    except ValueError:  # for example a device that is no longer in devices/
        return True


def rigs(folder: Path | None = None) -> dict:
    return {p.parent.name: read(p) for p in sorted(Path(folder or RIG_FOLDER).glob("*/rig.yaml"))}


def for_computer(known: dict, computer: str | None = None) -> list[Rig]:
    """Setups that name this computer."""
    computer = (computer or socket.gethostname()).lower()
    return [r for r in known.values() if computer in r.computers]


def last_choice(folder: Path | None = None) -> dict:
    """{'rig': id, 'simulate': bool} of the last start on this computer, or {}."""
    try:
        data = yaml.safe_load((Path(folder or RIG_FOLDER) / "this_computer.yaml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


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
    offered = own + [r for r in known.values() if r.made and r not in own] if own else list(known.values())
    last = last_choice(folder)
    ids = [r.id for r in offered]
    rig = last.get("rig") if last.get("rig") in ids else next((r.id for r in offered if r.available), "")
    simulate = bool(last.get("simulate", True)) if rig not in [r.id for r in own] else False
    return offered, rig, simulate or not (rig and known[rig].ready)


def why_not(rig: Rig) -> str:
    """Why this setup cannot be started, or an empty text."""
    return "" if rig.available else (f"{rig.id} needs the {ENGINE_NAMES[rig.engine]} engine, which is not written yet. "
                                     f"What is missing is in rigs/{rig.id}/TODO.md.")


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


def modules(rig: Rig) -> list[str]:
    """What load_class and the window of this setup need, to be loaded in advance (loader.py)."""
    return [name.split(":")[0] for name in ENGINES[rig.engine]] + (["pyris.gui.units_window"] if rig.units else [])


def load_class(engine: str, window: bool = False):
    """The engine (or window) class of a setup. Imported only when it is used."""
    import importlib
    module, name = ENGINES[engine][int(window)].split(":")
    return getattr(importlib.import_module(module), name)
