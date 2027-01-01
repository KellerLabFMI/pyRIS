"""The folder of the Main that its Listeners share: all that they need to know is there, so a Listener is told only where it is. No Qt.

  data/shared/                              on the Main, shared once in Windows, by hand, under the name pyRIS
    <setup of the Main>/                    <setup>/A for one unit of several
      current_stackid.json                  the stack IDs of the running recording (stackid.py). current_stackid-<part>.json: of a second imaging program
                                            of the setup that can record at the same time (lightpath.py)
      current_stackid_computers/            who saves where, and who records now (linked.py)
      setups/<setup>.yaml                   what the rig file of each machine says of its room, modules and computers

It is this folder and not all of pyRIS, because the Listeners write into it too, and nobody else should change the program of the Main.

Where a Listener looks for it, the first of these that is known:
  1. what was entered on this computer: rigs/shared_folders.yaml, which git ignores
  2. `rig: {shared_folder: ...}` in the private settings of the Main, for all its Listeners
  3. \\\\<computer of the Main>\\pyRIS, if the private settings name that computer (`rig.computers`)

stack_id_file is worked out from it when the settings are loaded (config.apply_lab), without asking a disk or a server. A path that a rig file or the
private settings have for current_stack_id_file comes before it. An imaging program always has the folder on its own computer."""

from __future__ import annotations

import json
import os
import socket
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import config, machines
from .savefile import read_bytes, write_text

SHARE = "pyRIS"  # its name in Windows, as the Listeners look for it
STACK_ID_FILE = "current_stackid.json"
IMAGING = ("widefield", "twophoton", "fiber", "miniscope")


# ------------------------------------------------------------------ what was entered on this computer
def _file() -> Path:
    return config.REPO_ROOT / "rigs" / "shared_folders.yaml"


def _read() -> dict:
    """{folders: {Main: folder}, mains: {setup: Main}, saves: {setup: its save folder, as this computer reaches it}}"""
    try:
        data = config.read_yaml(_file())
    except (OSError, ValueError):  # spoiled by hand
        data = {}
    return {k: dict(data[k]) if isinstance(data.get(k), dict) else {} for k in ("folders", "mains", "saves")}


def enter(main: str, folder: str, setup: str = "") -> None:
    """Where the folder of this Main is. Empty: it is looked for by the name of its computer. setup: belongs to this Main, if no rig file says so."""
    data = _read()
    data["folders"].pop(main, None)
    if folder.strip():
        data["folders"][main] = folder.strip()
    if setup:
        data["mains"][setup] = main
    write_text(_file(), yaml.safe_dump(data, allow_unicode=True))


_saves: tuple = (None, {})  # (the state of the file, the answer of saves())


def saves() -> dict:
    """setup -> where it saves, as it was entered on this computer for linked.py, which asks several times a second."""
    global _saves
    try:
        st = _file().stat()
    except OSError:
        return {}
    state = _file(), st.st_mtime_ns, st.st_size
    if _saves[0] != state:
        _saves = state, {str(k): str(v) for k, v in _read()["saves"].items() if v}
    return dict(_saves[1])


def enter_saves(setup: str, folder: str) -> None:
    """Empty: what that computer says itself counts again."""
    data = _read()
    data["saves"].pop(setup, None)
    if folder:
        data["saves"][setup] = folder
    write_text(_file(), yaml.safe_dump(data, allow_unicode=True))


# ------------------------------------------------------------------ whose folder, and where
def here() -> Path:
    """That of this computer, if it is a Main."""
    return config.REPO_ROOT / "data" / "shared"


@dataclass(frozen=True)
class Place:
    """The shared folder for one program."""
    main: str  # setup of the Main. Empty: not known
    unit: str  # A, if the setup has several units
    root: str  # the shared folder, as it is reached from here. Empty: not known
    own: bool  # it is on this computer
    entered: bool = False  # by a user, on this computer
    says: bool = False  # the rig files say which Main it is

    @property
    def folder(self) -> Path | None:
        return Path(self.root, self.main, self.unit) if self.root and self.main else None

    @property
    def stack_id_file(self) -> str:
        return str(self.folder / STACK_ID_FILE) if self.folder else ""


def _main_of(own: str, known: dict, setups: dict) -> tuple[str, str]:
    """(Main, imaging | aux | listener: where this setup runs) as the rig files say it. Empty if they do not, or if several name it."""
    if found := machines.find(setups, own):
        setup, machine = found
        return setup.id, "listener" if machine.number else "imaging"
    names = {}
    for r in known.values():
        if own in r.linked and r.engine in IMAGING:
            names[r.id] = next(str(r.links[k][own]) for k in r.links if r.links[k].get(own))
    return next(iter(names.items())) if len(names) == 1 else ("", "")


def led_by_a_board(setup) -> bool:
    """A setup without imaging whose board for cells or electrodes starts the recordings, with an auxiliary recorder or a camera beside it that listens to it."""
    return setup is not None and setup.engine in ("ephys", "electrodes") and bool(setup.beside) and config.read_yaml(setup.path).get("started_by") == "here"


def place(path: Path) -> Place:
    """For the program with this rig file. Only from settings, no server is asked."""
    from .. import rigs
    path = Path(path)
    known = rigs.rigs(config.REPO_ROOT / "rigs")
    above = config.whole_setup(path)
    whole, unit = above or path, path.parent.name if above else ""
    part = config.around_part(whole)
    own = config.setup_id(part or whole)
    rig = known.get(config.setup_id(whole)) or rigs.read(whole)
    if rig.engine in IMAGING:
        return Place(own, unit, str(here()), True, says=True)
    if led_by_a_board(known.get(own)):
        return Place(own, unit, str(here()), True, says=True)
    try:
        main, where = _main_of(own, known, rigs.setups(config.REPO_ROOT / "rigs"))
    except ValueError:  # a wrong rig file: the start window says so
        main, where = "", ""
    says, entered = bool(main), _read()
    if not main:
        main = str(entered["mains"].get(own) or "")
    if not main:
        return Place("", unit, "", False)
    theirs = known.get(main)
    computers = theirs.computers if theirs else ()
    if part and rig.about.get("computers_of"):  # the EEG of a Main that is on its Listener
        where = "listener"
    if computers and (socket.gethostname().lower() in computers or set(rig.computers) & set(computers)) or where == "imaging" and not (computers and rig.computers):
        return Place(main, unit, str(here()), True, says=says)
    if folder := str(entered["folders"].get(main) or ""):
        return Place(main, unit, folder, False, True, says)
    folder = str((theirs.about if theirs else {}).get("shared_folder") or "") or (f"\\\\{computers[0].upper()}\\{SHARE}" if computers else "")
    return Place(main, unit, folder, False, says=says)


def of(cfg: dict) -> Place | None:
    """None for settings outside rigs/, which name their file themselves."""
    path = Path(cfg.get("_path") or "")
    return place(path) if config.private_file(path) is not None and path.name == "rig.yaml" else None


def stack_id_file(path: Path) -> str | None:
    """For config.apply_lab. None: the settings say it themselves."""
    if config.private_file(path) is None or path.name != "rig.yaml":
        return None
    files = [p for p in (config.whole_setup(path) or config.beside(path), path) if p is not None]
    if any("current_stack_id_file" in said for p in files for said in (config.read_yaml(p), config.read_private(p))):
        return None
    try:
        where = place(path)
        file = Path(where.stack_id_file)
        return str(file.with_name(f"{file.stem}{config.own_numbers(path)}{file.suffix}")) if where.folder else ""
    except (OSError, ValueError):  # a wrong rig file is told by whoever opens it
        return None


# ------------------------------------------------------------------ these ask a disk or a server: in a thread
def look(folder: str, main: str = "") -> str:
    """The shared folder at this place, which can also be the whole pyRIS folder of the Main or the folder of one setup. ValueError with what is wrong.
    main: it must be there."""
    given = Path(folder)
    if not given.is_dir():
        raise ValueError(f"{folder} cannot be reached. Is the Main on, is its folder shared in Windows, and may your Windows user open it?")
    for root in (given, given / "data" / "shared", given.parent):
        if any((root / main / "setups").glob("*.yaml")) if main else _mains(root):
            return str(root)
    raise ValueError(f"{folder} has nothing from {main or 'a Main'}. Start pyRIS once with its setup on the Main; Settings, Main and Aux shows there "
                     "which folder has to be shared.")


def _mains(root: Path) -> list[Path]:
    return [f for f in root.glob("*/setups") if any(f.glob("*.yaml"))]


def try_to_write(folder: str) -> None:
    """ValueError if this computer may only read there."""
    file = Path(folder) / f".{socket.gethostname()}-{uuid.uuid4().hex[:8]}.tmp"
    try:
        file.write_bytes(b"")
        file.unlink()
    except OSError:
        raise ValueError(f"{folder} can be read, but not written to. Allow Change for your Windows user, in the sharing and in the security settings of the "
                         "folder on the Main.") from None


def _told(folder: Path) -> dict:
    """setup -> what it has written into this folder setups, the newest first."""
    out = {}
    try:
        files = sorted(folder.glob("*.yaml"), key=lambda f: -f.stat().st_mtime)
    except OSError:
        return out
    for file in files:
        try:
            told = yaml.safe_load(read_bytes(file).decode("utf-8"))
            out[str(told["setup"])] = {"computer": str(told["computer"]), "rig": dict(told["rig"])}
        except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):  # being written
            continue
    return out


def setups_in(root: str) -> dict:
    """id -> Setup of all Mains in this shared folder, with the Listeners that have told about themselves."""
    files, joined = {}, {}
    for f in _mains(Path(root)):
        for name, told in _told(f).items():
            (joined if told["rig"].get("machine") else files)[name] = told["rig"]
    return join(files, joined)


def join(files: dict, joined: dict) -> dict:
    """machines.combine with the Listeners that have told about themselves, the newest first. One that does not fit to the others is left out: it was
    given another number or other modules since, or is not used any more. It must not stop a program."""
    out = machines.combine(files)
    for name, rig in joined.items():
        if name in files:
            continue
        try:
            out = machines.combine({**files, name: rig})
        except (ValueError, KeyError, TypeError):
            continue
        files = {**files, name: rig}
    return out


_joined: dict = {}  # folder -> (its files, the answer of joined_here)


def joined_here() -> dict:
    """setup -> {computer, rig} of all Listeners that have told this computer about themselves, if it is a Main. Quick: it is its own disk, and read again only
    after a change."""
    state = []
    for folder in sorted(here().glob("*/setups")):
        for e in os.scandir(folder):
            if e.name.endswith(".yaml") and e.name != f"{folder.parent.name}.yaml":
                try:
                    state.append((e.path, e.stat().st_mtime_ns, e.stat().st_size))
                except OSError:  # being written anew
                    continue
    state = tuple(sorted(state))
    if _joined.get(here(), (None,))[0] != state:
        found = {}
        for folder in {Path(file).parent for file, *_ in state}:
            found.update({n: told for n, told in _told(folder).items() if n != folder.parent.name})
        _joined[here()] = state, found
    return dict(_joined[here()][1])


def listeners(main: str, beside: Path | None = None) -> list[tuple[str, str]]:
    """(status kind, words) for each Listener of the Main on this computer: its computer, modules, and where it saves.
    beside: where they tell it, if that is not in the shared folder (elsewhere)."""
    from .. import rigs
    folder, saves = here() / main, {}
    for file in (*folder.glob("**/current_stackid_computers/*.json"), *(beside.glob("*.json") if beside else ())):  # linked.py
        try:
            told = json.loads(read_bytes(file).decode("utf-8"))
            saves.setdefault((str(told["computer"]).lower(), str(told["setup"])), []).extend(f for f in told["folders"] if not f["records"])
        except (OSError, ValueError, KeyError, TypeError):  # being written
            continue
    told, setup = _told(folder / "setups"), rigs.setups().get(main)
    told.pop(main, None)
    of_setup = {m.opens: m for m in (setup.machines if setup else ()) if m.number}
    rows = []
    for name in dict.fromkeys((*of_setup, *sorted(told))):
        m = of_setup.get(name)
        what = f"{m.words}, {name}" if m else name
        by_name = [c for c, setup in saves if setup == name]
        if name not in told and not by_name:
            rows.append(("idle", f"{what}: has not connected yet"))
            continue
        computer = told[name]["computer"] if name in told else by_name[0].upper()
        modules = ", ".join(machines.DEVICES[x][1] for x in m.modules) if m else ""
        places = dict.fromkeys(f["network"] or f"{f['local']} (not shared there)" for f in saves.get((computer.lower(), name), ()))
        rows.append(("ok", f"{what}: on {computer}." + (f" {modules}." if modules else "") + (f" Saves to {', '.join(places)}" if places else
                                                                                                " Its save folder comes once it runs with its hardware")))
    return rows


def tell(cfg_path: Path, where: Place) -> None:
    """What the rig file says of this machine, for the others. The Main makes the folder; a Listener never does: it would be another one."""
    from .. import rigs
    if where.folder is None:
        return
    whole = config.whole_setup(cfg_path) or cfg_path
    folder = Path(where.root, where.main)
    if where.own:
        where.folder.mkdir(parents=True, exist_ok=True)
        (folder / "setups").mkdir(exist_ok=True)
    elif not (folder / "setups").is_dir():
        return
    name = config.setup_id(whole)
    text = yaml.safe_dump({"setup": name, "computer": socket.gethostname(), "rig": rigs.read(whole).about}, sort_keys=False, allow_unicode=True)
    file = folder / "setups" / f"{name.replace(' ', '_')}.yaml"
    if not file.is_file() or read_bytes(file).decode("utf-8") != text:
        write_text(file, text)


def tell_at_start(cfg: dict, simulated: bool) -> threading.Thread | None:
    """A Main always, so that the Listeners can be set up before its hardware is; a Listener not with simulated devices."""
    where = of(cfg)
    return None if where is None or simulated and not where.own else tell_in_thread(Path(cfg["_path"]))


def tell_in_thread(cfg_path: Path) -> threading.Thread:
    def run():
        try:
            tell(cfg_path, place(cfg_path))
        except (OSError, ValueError):  # the Main is off, or may not be written to: Settings, Main and Aux says it
            pass
    thread = threading.Thread(target=run, name="shared folder", daemon=True)
    thread.start()
    return thread


def elsewhere(cfg: dict, where: Place | None) -> Path | None:
    """The file with the running stack ID, if the settings name one that is not in the shared folder of the Main."""
    name = str(cfg.get("current_stack_id_file") or "").strip()
    if not name:
        return None
    file = config.resolve_path(cfg, name)
    return None if where is not None and where.folder is not None and file.is_relative_to(where.folder) else file


def state(where: Place, file: Path | None = None) -> tuple[str, str]:
    """(status kind, words) for the window. file: that of elsewhere()."""
    kind, words = _state(where)
    if kind != "ok" and file is not None:
        if file.parent.is_dir():
            return "idle", f"The running stack ID and the save folders go through {file.parent}, as the settings say. The shared folder is not needed for them."
        return "error", f"{file.parent} cannot be reached. The settings say that the running stack ID is there."
    return kind, words


def _state(where: Place) -> tuple[str, str]:
    from .linked import from_outside
    if where.own:
        os.makedirs(where.root, exist_ok=True)
        if path := from_outside(where.root):
            return "ok", f"Shared. The Aux computers reach it at {path}"
        return "warning", (f"Not shared yet. Share this folder in Windows under the name {SHARE}, and let the users of the Aux computers read and change it. Without "
                           "an Aux computer nothing has to be done.")
    if not where.main:
        return "warning", "The Main is not chosen"
    if not where.root:
        return "warning", "Not known yet: enter the shared folder of the Main"
    try:
        root = look(where.root, where.main)
        try_to_write(root)
    except (OSError, ValueError) as error:
        return "error", str(error)
    return "ok", f"Connected to {where.main}"
