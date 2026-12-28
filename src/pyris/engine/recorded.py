"""Every file of a finished recording, and what the data viewer shows beside its images: signals, stimulation, digital inputs, events. Read only, no Qt.

    look = Look("S1-T350012", folders, modules, cfg)      # returns at once, reads in a thread
    look.take()                                           # Found, once for each thing that was found, else None

The files of one recording can be in several folders, also on another computer: movies in the save folder, details in the records folder, electrophysiology
and the auxiliary recorder where those programs save. A folder that does not answer holds only the thread that looks there.
"""

from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import foreign, formats
from .endings import format_of
from .stim.modules import MODULES
from .stim.rows import Row, rows_of_files

CAMERA = r"_([^\W\d_][^\W_]*)"  # which behaviour camera: eye, eyeR, face

# How the names of the files go on after the stack ID, and what they are. {0}: the channel or the kind of electrodes in the name. The first that fits counts.
WHAT = [(re.compile(ending + "$", re.IGNORECASE), words) for ending, words in (
    (r"_([^_.]+)\.(?:wid|bin)", "Images, {0}"),
    (r"_photons(?:_(\d+))?\.ptu", "Photons with their arrival times"),
    (r"_config\.h5", "Fibers: settings, ROIs and trials"),
    (r"_aux\.h5", "Fibers: traces, and the time of every image"),
    (r"_([^_.]+)\.h5", "Images, {0}, compressed copy"),
    (r"_check\.log", "Checks of the file with everything of the recording"),  # nwbcheck.py
    (r"\.h5", "All files of the recording in one"),  # combine.py
    (r"\.tif", "Images of the fibers"),
    (r"_([^_.]+)\.(?:wii|ini)", "Settings of the images, {0}"),
    (r"_acq\.json", "All details of the recording"),
    (r"(?:_([^_.]+))?_frames\.csv", "Lost and blank images"),
    (r"(?:_([^_.]+))?_framelog\.csv", "Details of every image: devices, times, stimulation"),
    (r"_ref_([^_.]+)\.png", "Reference image, {0}"),
    (r"_rois\.json", "ROIs, and where the stage was"),
    (r"_brain\.json", "Regions on the brain, and where it was on the images"),
    (CAMERA + r"_stim\.csv", "Pulses at the inputs of the behaviour camera, {0}"),
    (r"_stim\.csv", "Laser pulses"),
    (r"_opto\.yaml", "Protocol of the laser pulses"),
    (r"_galvo_calibration\.yaml", "Calibration of the mirrors"),
    (r"_([^_.]+)_estim\.csv", "Pulses given with the {0}"),
    (r"_estim\.csv", "Pulses of the stimulation"),
    (r"_([^_.]+)_events\.csv", "Events and spikes, {0}"),
    (r"_([^_.]+)_units\.csv", "Firing rate and other numbers of each unit, {0}"),
    (r"_([^_.]+)_walk\.csv", "Where the participant was, and how the virtual reality moved, {0}"),
    (r"_photometry\.csv", "Fibre photometry: every pulse of light"),
    (r"_miniscope\.csv", "Miniscope: time, head orientation, light, gain and focus of every image"),
    (r"_([^_.]+)-corrected\.csv", "How far each image of the corrected copy was moved, {0}"),
    (CAMERA + r"(?:_repaired)?\.avi", "Images of the behaviour camera, {0}"),
    (r"_few\.([^\W_]+)", "A few images of the behaviour camera, {0}, uncompressed"),
    (r"\.(eye[^\W_]*)", "Images of the behaviour camera, {0}, uncompressed"),
    (CAMERA + r"_times\.csv", "Time of every image of the behaviour camera, {0}"),
    (CAMERA + r"_exposures\.csv", "Exposure of every image of the behaviour camera, {0}"),
    (CAMERA + r"_points(?:_\d+)?\.csv", "Body parts and pupil, {0}"),
    (CAMERA + r"_tracked\.csv", "Body parts and pupil, followed again after the recording, {0}"),
    (r"_([^_.]+)_ephys\.json", "Settings of the {0}"),
    (r"(?:_([^_.]+))?_DI[st]\.npy", "Digital inputs, {0}"),
    (r"_([^_.]+)\.dat", "Raw data, {0}"),
    (r"_([^_.]+)\.npy", "Time of every sample, {0}"),
    (r"_([^_.]+)\.oebin", "Channels and start trigger, {0}"),
    (r"\.lvd", "Raw data, auxiliary recorder"),
    (r"\.ach", "Channels and settings, auxiliary recorder"),
    (r"_Cycle\d+_VoltageRecording_\d+\.csv", "Voltage recording, Bruker"),
    (r"_Cycle\d+_VoltageRecording_\d+\.xml", "Inputs of the voltage recording, Bruker"),
    (CAMERA + r"\.json", "Details of the behaviour camera, {0}"),
)]
OTHER = "Another file"


def base_of(name: str) -> str:
    """The name of the recording (S1-T350012) from that of any of its files."""
    if m := formats.RECORDED.fullmatch(name):
        return m[1]
    for ending, _ in WHAT:
        if m := ending.search(name):
            return name[:m.start()]
    return Path(name).stem


def what_is(name: str, beside=()) -> str:
    """What a file is, in words. beside: the names of the files with which it is in a folder."""
    stem, ending = os.path.splitext(name)
    if m := formats.RECORDED.fullmatch(name):
        return f"Images and their settings, {m[2]}"
    if name in formats.NAMES:
        return f"Electrodes and other inputs, {formats.NAMES[name][0]}"
    if (kind := formats.KINDS.get(ending.lower())) and ending != ".xml" and not formats.PHOTONS.fullmatch(name) and not (ending == ".tif" and (not beside or any(stem + end in beside for end in formats.OF_FIBERS))):
        return formats.NO_IMAGES.get(ending.lower()) or (kind[0] if kind[1] in ("human_eeg", "video") else f"Images, {kind[0]}")
    if ending == ".xml" and any(n.startswith(f"{stem}_Cycle") for n in beside):
        return "All details of the recording, Bruker Prairie View"
    for ending, words in WHAT:
        if m := ending.search(name):
            return words.format(*(g or "EEG" for g in m.groups()))
    if words := formats.part_of(name, beside):
        return words
    stem, _, word = name.rpartition(".")
    return f"Images of the behaviour camera, {word}, uncompressed" if f"{stem}_{word}.json" in beside else OTHER  # it can have any word: .eye, .face


def files_of(base: str, folders) -> list[Path]:
    """All files of a recording in these folders and in the subfolders of its stack ID, in the order of WHAT."""
    from .ephys.trace import places_of
    out: dict = {}
    others = formats.beside(base)
    for folder in places_of(base, folders):
        try:
            names = [e.name for e in os.scandir(folder) if not (others and e.name.endswith(".tif")) and  # one file for each image: there can be 100,000
                     ( e.name.startswith((f"{base}_", f"{base}.", *others)) or e.name == base)]
        except OSError:
            continue
        for name in names:
            if name == base or others and name.startswith(others) or base_of(name) == base or what_is(name) == OTHER:
                out.setdefault(folder / name)
        if base in names:
            out |= dict.fromkeys(formats.files_of(folder / base))
    names = {path: path.stem + format_of(path) for path in out}
    return sorted(out, key=lambda path: (next((k for k, (ending, _) in enumerate(WHAT) if ending.search(names[path])), len(WHAT)), path.name))


@dataclass
class Found:
    """What there is of a recording beside its images. Times are s from the start trigger."""
    sources: list = field(default_factory=list)  # of ephys/trace.py
    problems: list[str] = field(default_factory=list)
    stim: list[Row] = field(default_factory=list)
    events: list[Row] = field(default_factory=list)  # digital inputs, events, spikes
    files: list[Path] = field(default_factory=list)
    results: list = field(default_factory=list)  # of results.py
    together: list[dict] = field(default_factory=list)  # human/together.py: items()

    def span(self) -> tuple[float, float]:
        """From the first to the last of it. (0, 0): there is nothing."""
        ends = [t for s in self.sources if s.samples or s.film for t in s.span] + [t for r in self.stim if len(r.on) for t in (r.on[0], np.max(r.off))]
        return (min(0.0, *ends), max(ends)) if ends else (0.0, 0.0)

    def shown(self) -> Found:
        """The same with words that can be shown: they are from files that somebody else may have made."""
        for s in self.sources:
            s.channels = [(foreign.words(name), foreign.words(unit)) for name, unit in s.channels]
            s.label = foreign.words(s.label)
        return Found(self.sources, [foreign.words(p) for p in self.problems], *([r._replace(name=foreign.words(r.name)) for r in rows] for rows in (self.stim, self.events)), self.files, self.results, self.together)


def _same(a: Row, b: Row) -> bool:
    return a.name == b.name and len(a.on) == len(b.on) and np.allclose(a.on, b.on)


def _trials(path) -> list[Row]:
    """The stimulation of a fiber recording by its trials: from FiberQuest, which has no list of the pulses."""
    from .fiber.fiberfile import read_h5
    config = read_h5(path)
    trials, fps = (config.get("protocol") or {}).get("trials"), float(config.get("fps") or 0)
    if not trials or not fps:
        return []
    on, n = np.asarray(trials["stim_frame"], float), np.asarray(trials["stim_frames"], float)
    return [Row(MODULES["opto"].name, on / fps, (on + n) / fps)] if len(on) else []


def stimulation(base: str, folders, sources, modules=MODULES, cfg=None) -> list[Row]:
    """All pulses of the recording, whichever program gave them, by the clock of the images."""
    from .ephys.trace import Board, places_of
    out, places = [], places_of(base, folders)
    clocks = {s.path.parent: s.from_start for s in sources if s.kind == "Aux"}

    def add(rows, time=lambda seconds: seconds):
        for r in rows:
            r = r._replace(on=time(r.on), off=time(r.off))
            if not any(_same(r, other) for other in out):
                out.append(r)
    for folder in places:
        add(rows_of_files([folder], base, modules, cfg), *([clocks[folder]] if folder in clocks else []))
    for s in sources:
        for folder in places if isinstance(s, Board) else ():
            add(rows_of_files([folder], f"{base}_{s.kind}", modules, cfg), s.from_start)
    if not any(r.name == MODULES["opto"].name for r in out):
        for path in (p for f in places if (p := f / f"{base}_config.h5").exists()):
            add(_trials(path))
    return out


def _together(base: str, folders, cfg, sources, files) -> tuple[list, list[str]]:
    """The files of other devices that were lined up with this recording, or that lie beside it: EEG of fMRI, body parts with their videos."""
    from .human import together
    files = [f for f in files if f.get("how") != "result"]
    if not files:
        return [], []
    key = together.key_of(base, folders)
    tr, volumes = 0.0, 0
    try:
        if (kind := formats.kind_of(key)) and kind[1] in formats.SCANS:
            scan = formats.open_file(key)
            tr, volumes = scan.tr, scan.data.shape[3]
        return together.sources(files, sources, tr, volumes, folders)
    except (OSError, ValueError) as error:
        return [], [f"the files that belong to it cannot be shown: {error}"]


def _results(base: str, folders, cfg, sources, images) -> tuple[list[dict], list, list[str]]:
    """(all files that are shown with the recording, what other programs have found in it, what is wrong)"""
    from . import results
    from .human import together
    own = files_of(base, folders)
    key = together.key_of(base, folders)
    found = [{"path": str(p), "how": "result"} for p in results.find(folders, base, images, sources, own)]
    files, out, problems = together.items(cfg, key, found), [], []
    for path in (Path(f["path"]) for f in files if f.get("how") == "result"):
        try:
            out.append(results.open_result(path, images, sources, own))
        except (OSError, ValueError) as error:
            problems.append(f"{path.name} cannot be shown: {error}")
    if images and (kind := formats.kind_of(key)) and kind[1] == "nwb":
        from .formats import nwb
        try:
            out += nwb.results_of(key, images)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
            problems.append(f"the ROIs in the file cannot be shown: {error}")
    return files, out, problems


def everything(base: str, folders, modules=MODULES, cfg=None, seconds: float | None = None, zero: float = 0.0, tell=lambda found: None,
               line_up=lambda sources: None, with_results: bool = False, images=None) -> Found:
    """seconds: how long the images lasted, None if there are none. zero: when they began, by the clock of the signals in the same file (NWB). tell: called
    with what is there already, before the slow parts. line_up: called with the sources, for those whose files do not say when the start trigger came: lineup.py.
    with_results: also the cells and units that other programs have found in it. images: results.Images, None if there are none."""
    from .ephys.trace import find
    out = Found()
    out.sources, out.problems = find(base, folders, zero)
    leading = next((s for s in out.sources if s.high_s), None) if seconds is None else None
    for s in out.sources:
        if seconds is not None:
            s.line_up(seconds)
        elif leading is not None and s is not leading:  # without images the first board is the clock
            s.line_up(leading.high_s, f"with the {leading.kind} it was")
    line_up(out.sources)
    if with_results:
        out.together, out.results, wrong = _results(base, folders, cfg, out.sources, images)
        out.problems += wrong
    else:
        from .human import together
        out.together = together.items(cfg, together.key_of(base, folders))
    more, wrong = _together(base, folders, cfg, out.sources, out.together)
    shown = {s.film.path for s in more if s.film}
    out.sources = [s for s in out.sources if not (s.film and s.film.path in shown)] + more + [s for r in out.results for s in r.sources]  # a video that is opened itself is not shown twice
    out.problems += wrong
    try:
        out.stim = stimulation(base, folders, out.sources, modules, cfg)
    except (OSError, ValueError, KeyError) as error:
        out.problems.append(f"the stimulation cannot be read: {error}")
    tell(Found(out.sources, list(out.problems), out.stim, together=out.together))
    out.files = files_of(base, folders)
    for s in out.sources:
        try:
            out.events += s.events(folders)
        except (OSError, ValueError, IndexError) as error:
            out.problems.append(f"the events of the {s.kind} cannot be read: {error}")
    from .human import together
    try:
        out.events += together.events_beside(together.key_of(base, folders))
    except (OSError, ValueError) as error:
        out.problems.append(f"the table of events cannot be read: {error}")
    for r in out.results:
        try:
            r.regions()  # now, and not when they are wanted: many take some seconds
        except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
            out.problems.append(f"the outlines of {r.program} cannot be read: {error}")
            r.cells, r._regions = None, []
    return out


class Look:
    """everything() in a thread. Nothing is begun while busy() is True."""

    def __init__(self, *args, busy=lambda: False, **more):
        self._new: Found | None = None
        self.done = self._closed = False
        threading.Thread(target=self._run, args=(args, more, busy), name="look for signals", daemon=True).start()

    def _run(self, args, more, busy) -> None:
        while busy() and not self._closed:
            time.sleep(0.2)
        if self._closed:
            return
        try:
            self._tell(everything(*args, tell=self._tell, **more))
        except Exception as error:
            self._tell(Found(problems=[f"looking for its signals failed: {type(error).__name__} {error}"]))
        self.done = True

    def _tell(self, found: Found) -> None:
        self._new = found.shown()

    def take(self) -> Found | None:
        """What was found, once for each time that there is more."""
        found, self._new = self._new, None
        return found

    @property
    def seen(self) -> bool:
        """It has ended, and what it found was taken."""
        return self.done and self._new is None

    def close(self) -> None:
        self._closed = True
