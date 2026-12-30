"""Electrophysiology as a part of another program: of an imaging program or of the auxiliary recorder (its page ephys). No Qt in here.

The section `ephys` of a setup says which ephys setups belong to it (a folder of rigs/ with engine: ephys or electrodes), and on which of the two
computers the board of each one is:

    ephys: {rig2-wf-1c: imaging, rig4-ephys: aux}

A setup named there can also stand for its part: rig2-wf-1c for rig2-wf-1c eeg. Each program opens those whose board is on its own computer, and says of the others where they are. The ephys engine stays the one of the
separate program, with its own process, settings and profiles; only this is taken from the program around it (Host): the stack ID of the
running recording, the save folder where the source has none of its own, and the folder for the details.
"""

from __future__ import annotations

from pathlib import Path

from .. import profiles, streams
from ..config import load_config, private_missing
from ..files import SOURCES, records_folder


def setups() -> dict:
    """name -> Rig of all setups for electrophysiology."""
    return streams.setups("ephys")


def places(cfg: dict) -> dict:
    """name of the ephys setup -> imaging | aux. ValueError if the settings are wrong."""
    return streams.places(cfg, "ephys")


def here(cfg: dict, computer: str) -> list[str]:
    """Those whose board is on this computer. computer: imaging | aux, what the program is for."""
    known, simulate = setups(), bool(cfg.get("_simulate"))
    return [name for name, place in places(cfg).items() if streams.is_here(known.get(name), place, computer, simulate)]


EITHER = "either"  # in the setting `follows`: the page records along with whichever imaging starts


class Host:
    """What the ephys engine takes from the program around it."""

    MAX_WAITING = 6  # images: above it the imaging programs pause their own live view (workers.py, twophoton/worker.py)

    def __init__(self, engine, here: str):
        """here: imaging | aux, the computer that this program is for."""
        self.engine, self.here = engine, here  # engine: the one that is followed now
        self.programs: dict = {}  # name -> engine, if several kinds of imaging are open in one setup (gui/mixed_window.py)
        self.choice = EITHER  # or the name of the only one that is followed

    @property
    def cfg(self) -> dict:
        return self.engine.cfg

    def among(self, programs: dict, choice: str) -> None:
        """Several kinds of imaging can start this page. choice: EITHER, or the name of one of them."""
        now = next((name for name, e in self.programs.items() if e is self.engine), "")
        self.programs = dict(programs)
        if self.engine not in self.programs.values():  # opened again, with another profile
            self.engine = self.programs.get(now) or next(iter(self.programs.values()))
        self.choice = choice if choice in self.programs else EITHER
        if self.choice != EITHER:
            self.engine = self.programs[self.choice]

    def begins(self, engine) -> bool:
        """This program is about to record. False: this page does not record along, because it follows another one or is still busy with it."""
        if self.programs and engine is not self.engine:
            if self.choice != EITHER or self.recording():
                return False
            self.engine = engine
        return engine is self.engine

    def leader(self) -> dict | None:
        """Stack ID of the running recording, as stackid.read_current."""
        engine = self.engine
        if self.programs and not engine.told:  # its file is about an earlier recording, which the page may not have seen
            return None
        return engine.read_leader()

    def numbers(self) -> tuple[dict, bool] | None:
        """(settings, test) for stackid.take_next, None if this program takes none: the auxiliary recorder only follows."""
        return (self.cfg, self.engine.test_numbers) if self.here == "imaging" else None

    def recording(self) -> bool:
        return self.engine.state == "recording"

    def running(self) -> bool:
        """For simulated boards, in place of the wire with the start trigger."""
        job = getattr(self.engine, "job", None)
        return self.engine.state == "recording" and not (job and job.get("waiting_board"))

    def behind(self) -> bool:
        """Images of the running recording wait for the disk."""
        return any(e.state == "recording" and any(max(p.get("peak", 0), p.get("queue", 0)) > self.MAX_WAITING
                                                  for p in (*getattr(e, "cam_progress", ()), getattr(e, "progress", {})))
                   for e in self.programs.values() or (self.engine,))

    def folder(self, source: str) -> str:
        """As entered in the program around it, for this kind of source or for all."""
        return str((self.cfg.get("save_folders") or {}).get(source) or self.cfg["save_folder"])

    def records(self) -> Path | None:
        """For the details of the recordings. None: the program has no such folder (the auxiliary recorder), then that of the ephys setup counts."""
        return records_folder(self.cfg) if "records_folder" in self.cfg else None


class Led:
    """For an auxiliary recorder or a behaviour camera with simulated devices beside the board that starts the recordings: in place of the wire with the
    start signal and of the file with the stack ID."""

    def __init__(self, main):
        """main(): the engine of that board."""
        self._main = main

    @property
    def engine(self):
        return self._main()

    def leader(self) -> dict | None:
        return self.engine.newest

    def running(self) -> bool:
        return self.engine.runs

    recording = running

    def behind(self) -> bool:
        return False


def source_of(cfg: dict) -> str:
    """The source of raw data in files.SOURCES that this ephys setup is, or an empty text."""
    source = "patch" if cfg["rig"].get("engine") == "ephys" else str(cfg.get("file_ending", "")).lower().rstrip("0123456789")  # LFP2: another board
    return source if source in SOURCES else ""


def called(cfg: dict) -> str:
    """What this ephys setup records, in a word: EEG, Patch clamp, LFP, Tetrodes, or the ending of its files if that is another one. Also of the
    auxiliary recorder, the photometry and the behaviour camera."""
    recorder = {"auxrec": "Auxiliary recorder", "photometry": "Fibre photometry", "behaviour": "Behaviour camera"}.get(cfg["rig"].get("engine"))
    return recorder or SOURCES.get(source_of(cfg)) or str(cfg["file_ending"])


def why_not(rig, simulate: bool) -> str:
    """Why this ephys setup cannot be opened, or an empty text. Never simulated devices in the place of missing ones."""
    if simulate:
        return ""
    if rig.about.get("planned"):
        return f"{rig.title}: planned, its devices are not installed yet. With simulated devices it can be tried."
    if missing := private_missing(rig.path):
        return missing
    return "" if rig.ready else f"{rig.id} is not checked with its devices yet, see {rig.folder}/TODO.md. With simulated devices it can be tried."


def own_settings(rig, simulate: bool, profile: str = "") -> dict:
    """The settings of a setup that is opened inside another program: those of the profile with the same name as there."""
    if profile and profiles.exists(profile, rig.path):
        cfg = profiles.load(profile, rig.path)
    else:
        cfg = load_config(rig.path)
        if profile and not profiles.why_not(profile, rig.path):  # else with the settings of the setup
            profiles.save(profile, cfg, None)
            cfg["_profile"] = profile
    cfg["_simulate"] = simulate
    return cfg


def open_engine(host: Host, rig, simulate: bool, profile: str = ""):
    """The ephys engine of this setup, for the profile of the same name as in the program around it."""
    from .engine import EphysEngine
    cfg = own_settings(rig, simulate, profile)
    if host.here == "imaging":
        cfg["started_by"] = "trigger"  # also if it starts the recordings: the imaging gives the start trigger, see EphysEngine.start_first
    return EphysEngine(cfg, host)


def needs(cfg: dict, seconds: float) -> int:
    """Bytes that so long a recording takes: samples of 2 bytes, and the time of each in 8 bytes."""
    from .settings import board
    return int(float(board(cfg)["sample_rate_hz"]) * seconds * (2 * len(cfg["channels"]) + 8))

