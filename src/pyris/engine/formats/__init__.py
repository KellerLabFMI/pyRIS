"""Files that were not made by pyRIS, for the data viewer: images of other microscopes, TIFF of any kind, NWB, recordings of electrodes and cells, and fMRI, EEG and videos of people. Read only, no Qt.

    movies = movies_of("mouse 3.czi", layer=0)    # one for each channel, used as every other playback.Movie
    movies[0].layer_names                         # positions, scenes, or depths with a time series each: what the choice of the layer offers

A module for each kind of file has a class made from other.File, which says what is in the file (other.Part) and reads one image of it. It is loaded, with
the package that knows the format, when the first such file is opened: nothing of it is needed to start the program or to record.

One file has several channels. Where only text goes on, to another process or into a plan, a channel is `source`: the path, "|" and its number. No path on
Windows can have a "|" in it.
"""

from __future__ import annotations

import glob
import os
import re
import threading
import weakref
from importlib import import_module
from pathlib import Path

from .. import foreign

KINDS = {".czi": ("Zeiss CZI", "zeiss"), ".lsm": ("Zeiss LSM", "tiff"), ".nd2": ("Nikon ND2", "nikon"), ".lif": ("Leica LIF", "leica"),
         ".lof": ("Leica LOF", "leica"), ".oib": ("Olympus OIB", "olympus"), ".oif": ("Olympus OIF", "olympus"), ".ims": ("Imaris", "imaris"),
         ".mesc": ("Femtonics MESc", "femtonics"), ".mes": ("Femtonics MES", "femtonics_mes"),
         ".stk": ("MetaMorph STK", "tiff"), ".tif": ("TIFF", "tiff"), ".tiff": ("TIFF", "tiff"), ".btf": ("TIFF", "tiff"), ".nwb": ("NWB", "nwb"), ".xml": ("Bruker Prairie View", "bruker"),
         ".rec": ("Trodes", "trodes"), ".ptu": ("PicoQuant PTU", "ptu"), ".sdt": ("Becker & Hickl SDT", "sdt"), ".flim": ("FLIMage", "flimage"),
         ".nii": ("NIfTI", "nifti"), ".gz": ("NIfTI", "nifti"), ".hdr": ("Analyze", "nifti"), ".mgz": ("FreeSurfer MGZ", "nifti"), ".mgh": ("FreeSurfer MGH", "nifti"),
         ".mnc": ("MINC", "nifti"), ".head": ("AFNI", "nifti"), ".par": ("Philips PAR/REC", "nifti"),
         ".vhdr": ("EEG, BrainVision", "human_eeg"), ".edf": ("EEG, EDF", "human_eeg"), ".bdf": ("EEG, BDF", "human_eeg"), ".gdf": ("EEG, GDF", "human_eeg"),
         ".set": ("EEG, EEGLAB", "human_eeg"), ".cnt": ("EEG, Neuroscan", "human_eeg"), ".fif": ("EEG, FIF", "human_eeg"), ".nxe": ("EEG, eXimia", "human_eeg"),
         ".lay": ("EEG, Persyst", "human_eeg"), ".eeg": ("EEG, Nihon Kohden", "human_eeg"),
         ".meta": ("SpikeGLX", "spikeglx"), ".rhd": ("Intan RHD", "recordings"), ".rhs": ("Intan RHS", "recordings"), ".continuous": ("Open Ephys", "recordings"),
         ".abf": ("Axon ABF", "recordings"), ".tsq": ("TDT", "recordings"), ".ncs": ("Neuralynx", "recordings"), ".plx": ("Plexon PLX", "recordings"), ".pl2": ("Plexon PL2", "recordings"),
         ".smr": ("Spike2", "recordings"), ".smrx": ("Spike2", "recordings"), ".nev": ("Blackrock", "recordings"), **{f".ns{k}": ("Blackrock", "recordings") for k in range(1, 10)},
         ".isxd": ("Inscopix", "inscopix"), ".sbx": ("Scanbox", "scanbox"), ".zarr": ("OME-Zarr", "omezarr"), ".doric": ("Doric", "doric"),
         ".oir": ("Olympus OIR", "oir"), ".dcm": ("DICOM", "dicom"), ".ima": ("DICOM", "dicom"), ".xdf": ("Lab Streaming Layer", "xdf"), ".snirf": ("fNIRS", "snirf"),
         ".mp4": ("Video", "video"), ".mov": ("Video", "video"), ".mkv": ("Video", "video"), ".m4v": ("Video", "video")}
NAMES = {"structure.oebin": ("Open Ephys", "openephys")}  # files that always have the same name. Their ending is also one of pyRIS
OF_FOLDERS = (".zgroup", ".zattrs", "zarr.json")  # files at the top of a folder that is one recording (.zarr)
SCANS = ("nifti",)  # modules of files that a scanner has made of a person
NO_IMAGES = {".nwb": "Everything of the session, NWB", ".rec": "Electrodes and other inputs, Trodes", ".meta": "Electrodes and other inputs, SpikeGLX", ".doric": "Signals and images, Doric", ".xdf": "Signals and markers, Lab Streaming Layer", ".snirf": "fNIRS", ".abf": "Patch clamp, Axon",
             **{ending: f"Electrodes and other inputs, {words}" for ending, (words, module) in KINDS.items() if module == "recordings" and ending != ".abf"}}  # what the file is, where "Images" would be wrong
RECORDED = re.compile(r"([a-z0-9-]*[a-z-]\d+)_([^_.]+)(_\d+)?\.nwb", re.I)  # name of images that pyRIS has recorded straight into NWB (nwbmovie.py), see is_recorded
WITH_SIGNALS = ("nwb", "bruker", "trodes", "femtonics", "human_eeg", "video", "spikeglx", "openephys", "recordings", "inscopix", "scanbox", "doric", "xdf", "snirf")  # modules that have signals_of(path, zero)
SEVERAL = ("spikeglx", "recordings", "dicom")  # modules for which several files can be one recording: main_in(folder, name, names) is the one that is listed
OF_PYRIS = re.compile(r"_[^_.]+\.(wid|bin|oebin|nwb)$|\.lvd$|_config\.h5$")  # what the viewer lists of pyRIS. Without them its NWB file is listed
OF_FIBERS = ("_config.h5", "_aux.h5")  # beside the .tif of a fiber recording, which is not one of these
_NUMBER = re.compile(r"\d+(?=\D*$)")  # the last one in a name

PHOTONS = re.compile(r"(.+)_photons(_\d+)?\.ptu", re.I)  # beside the images of a recording of pyRIS with lifetimes (twophoton/flim/)

_BRUKER = re.compile(r"(.+)_Cycle\d+_")  # any file of a cycle; the .xml of the recording has the name before that

_open: weakref.WeakValueDictionary = weakref.WeakValueDictionary()  # (path, when it was written): File
_lock = threading.Lock()
_ours: dict[tuple, bool] = {}  # (path, when it was written): see is_recorded
_combined: dict[tuple, bool] = {}  # the same for is_combined


def is_recorded(path) -> bool:
    """Images that pyRIS has recorded straight into NWB (nwbmovie.py). Files of other programs can have such a name too (sub-01_ophys.nwb), so with a prefix
    that is not the usual one a look into the file decides."""
    path = Path(path)
    if not RECORDED.fullmatch(path.name):
        return False
    if re.match(r"S\d+-T\d", path.name, re.I):
        return True
    try:
        key = str(path), path.stat().st_mtime_ns
        if key not in _ours:
            with foreign.open_h5(path) as f:
                _ours[key] = "general/pyris/settings" in f
    except (OSError, ValueError):
        return False
    return _ours[key]


def is_combined(path) -> bool:
    """All files of a recording in one .h5 (combine.py), which is called as the recording. With a prefix that is not the usual one a look into the file decides."""
    path = Path(path)
    if path.suffix != ".h5" or not re.fullmatch(r"[A-Za-z0-9-]*[A-Za-z-]\d+", path.stem):
        return False
    if re.match(r"S\d+-T\d", path.name):
        return True
    try:
        key = str(path), path.stat().st_mtime_ns
        if key not in _combined:
            import h5py
            with h5py.File(path, "r") as f:
                _combined[key] = "general/pyris/originals" in f
    except OSError:
        return False
    return _combined[key]


def kind_of(path) -> tuple[str, str] | None:
    """(what it is in words, module that reads it), or None: it is a file of pyRIS, or no images."""
    path = Path(path)
    kind = NAMES.get(path.name) or KINDS.get(path.suffix.lower()) if not is_recorded(path) else None
    if kind and path.suffix == ".tif" and any(path.with_name(path.stem + end).exists() for end in OF_FIBERS):
        return None
    if kind and kind[1] == "bruker" and not _is_bruker(path) or kind and not _whole(path):
        return None
    return kind


def _whole(path: Path) -> bool:
    """Endings that other files have too, or that only the second file of a recording has."""
    ending, name = path.suffix.lower(), path.name.lower()
    if ending == ".meta":
        from .spikeglx import NAME
        return NAME.fullmatch(path.name) is not None
    if ending == ".nev":  # Neuralynx has them, too, beside its .ncs
        try:
            with open(path, "rb") as f:
                return f.read(8) in (b"NEURALEV", b"BREVENTS")
        except OSError:
            return False
    if ending == ".isxd":  # cells and their events are results
        from . import inscopix
        return inscopix.kind(path) not in (inscopix.CELLS, inscopix.EVENTS)
    if ending in (".dcm", ".ima"):
        try:
            with open(path, "rb") as f:
                return f.read(132)[128:] == b"DICM"
        except OSError:
            return False
    if ending == ".sbx":
        return path.with_suffix(".mat").exists()
    if ending == ".zarr":
        return is_folder(path)
    if ending == ".gz":
        return name.endswith((".nii.gz", ".mgh.gz"))
    if ending == ".hdr":
        return path.with_suffix(".img").exists()
    if ending == ".eeg":  # of BrainVision these are only the values
        return not path.with_suffix(".vhdr").exists()
    if ending == ".vhdr":  # pyRIS writes it beside its own EEG, for other programs
        return not path.with_suffix(".oebin").exists()
    return True


def is_folder(path) -> bool:
    """A folder that is one recording."""
    path = Path(path)
    return path.suffix.lower() == ".zarr" and any((path / name).is_file() for name in OF_FOLDERS)


def _is_bruker(path) -> bool:
    """Many things are .xml."""
    try:
        with open(path, "rb") as f:
            return not _BRUKER.match(Path(path).name) and b"<PVScan" in f.read(500)
    except OSError:
        return False


def main_of(path) -> Path:
    """The file that stands for the whole recording: for a file of a cycle of Bruker its .xml, for the photons of a recording of pyRIS its images, else the
    file itself."""
    path = Path(path)
    if m := PHOTONS.fullmatch(path.name):
        return next((p for p in sorted(path.parent.glob(f"{glob.escape(m[1])}_*")) if _is_image_of(m[1], p)), path)
    if (m := _BRUKER.match(path.name)) and _is_bruker(whole := path.with_name(f"{m[1]}.xml")):
        return whole
    second = _main_beside(path)
    kind = NAMES.get(second.name) or KINDS.get(second.suffix.lower())
    if second.name in NAMES:
        return second
    if kind and kind[1] in SEVERAL and _whole(second):
        try:
            names = [e.name for e in os.scandir(path.parent)]
        except OSError:
            return path
        return import_module(f".{kind[1]}", __package__).main_in(path.parent, second.name, names)
    return second


def _main_beside(path: Path) -> Path:
    """For a file with the values of a recording that somebody chose: the one with which it is opened."""
    ending = path.suffix.lower()
    if path.name in OF_FOLDERS:
        return next((p for p in reversed(path.parents) if is_folder(p)), path)
    if ending == ".mat" and path.with_suffix(".sbx").exists():
        return path.with_suffix(".sbx")
    if path.name == "continuous.dat":  # Open Ephys: recording1/continuous/<device>/continuous.dat
        about = path.parent.parent.parent / "structure.oebin"
        return about if about.exists() else path
    if ending == ".nev" and not _whole(path) or ending in (".nse", ".ntt", ".nst"):
        return next((p for p in sorted(path.parent.glob("*")) if p.suffix.lower() == ".ncs"), path)
    if ending == ".dat" and (info := next((p for p in (path.with_name("info.rhd"), path.with_name("info.rhs")) if p.exists()), None)):
        return info
    if ending in (".tev", ".tbk", ".tdx", ".sev"):  # a .sev has the name of the block, and more
        blocks = [p for p in path.parent.glob("*") if p.suffix.lower() == ".tsq" and path.name.startswith(p.stem)]
        return max(blocks, key=lambda p: len(p.name), default=path)
    if ending in (".bin", ".cbin") and (about := path.with_suffix(".meta")).exists() and _whole(about):
        return about
    return path


def part_of(name: str, beside) -> str:
    """What a file is that belongs to one of several kinds, in words. Empty: it is none. beside: the names of the files around it."""
    ending = os.path.splitext(name)[1].lower()
    if ending in (".bin", ".cbin") and f"{name[:-len(ending)]}.meta" in beside:
        return "Raw data, SpikeGLX"
    if name == "continuous.dat":
        return "Raw data, Open Ephys"
    if ending == ".mat" and f"{name[:-4]}.sbx" in beside:
        return "About the images, Scanbox"
    if ending == ".dat" and any(n in beside for n in ("info.rhd", "info.rhs")):
        return "Raw data, Intan"
    return {".tev": "Raw data, TDT", ".sev": "Raw data, TDT", ".tbk": "Channels, TDT", ".tdx": "Channels, TDT", ".nse": "Spikes, Neuralynx", ".ntt": "Spikes, Neuralynx",
            ".nst": "Spikes, Neuralynx"}.get(ending, "")


def files_of(path) -> list[Path]:
    """All files of the recording, where several of one kind belong together."""
    path, kind = Path(path), kind_of(path)
    if not kind or kind[1] not in (*SEVERAL, "openephys"):
        return [path]
    return import_module(f".{kind[1]}", __package__).files_of(path)


def _is_image_of(base: str, path, names=None) -> bool:
    """Of this recording of pyRIS. names: of all files in its folder, if they are known."""
    from ..endings import format_of  # which needs KINDS
    path = Path(path)
    return path.stem.rpartition("_")[0] == base and format_of(path, names) in (".bin", ".h5", ".nwb")


def with_lifetimes(path) -> bool:
    """A file whose photons were timed (lifetimes.py)."""
    from .lifetimes import LifetimeFile
    return isinstance(open_file(path), LifetimeFile)


def beside(name: str) -> tuple:
    """How the names of the other files of this recording begin: those of Bruker."""
    return (f"{name[:-4]}_Cycle", f"{name[:-4]}.") if name.lower().endswith(".xml") else ()


def split(source) -> tuple[Path, int]:
    """(path, number of the channel) of a `source`."""
    path, bar, channel = str(source).rpartition("|")
    return (Path(path), int(channel)) if bar and channel.isdecimal() else (Path(source), 0)


def stem_of(source) -> str:
    """For the name of a file that is made from a channel."""
    path, channel = split(source)
    return f"{path.name}_{channel + 1}" if "|" in str(source) else path.stem


def open_file(path):
    """The other.File, the same one for all that use it. It is closed when nobody does any more. OSError or ValueError if it cannot be read."""
    path = Path(path)
    kind = kind_of(path)
    if kind is None:
        raise ValueError(f"{path.name} is no file that this can read.")
    key = str(path), path.stat().st_mtime_ns
    with _lock:
        file = _open.get(key)
        if file is None:
            module = import_module(f".{kind[1]}", __package__)
            try:
                file = module.open_file(path)
            except (OSError, ValueError) as error:
                other = Path(str(error.filename)).name if isinstance(error, FileNotFoundError) and error.filename else path.name
                if other != path.name:  # formats of two files, such as .hdr with .img
                    raise ValueError(f"{path.name} needs {other} beside it") from error
                raise
            except Exception as error:  # the packages raise what comes up: a damaged file must not end the thread that opens it
                raise ValueError(f"{path.name} cannot be read: {type(error).__name__} {error}") from error
            _open[key] = file
        return file


def movies_of(path, layer: int = 0) -> list:
    """All channels. Empty: the file has no images, only signals (NWB)."""
    from .other import OtherMovie
    file = open_file(path)
    return [OtherMovie(file, layer, k) for k in range(len(file.layers[min(layer, len(file.layers) - 1)][0].channels))] if file.layers else []


def movie_of(source, layer: int = 0):
    from .other import OtherMovie
    path, channel = split(source)
    return OtherMovie(open_file(path), layer, channel)


def entry_of(path) -> dict:
    """As those of playback.find_recordings. The whole name of the file is that of the recording: two that differ only in their ending are two, and a number
    at the end of the name is no stack ID."""
    path = Path(path)
    return {"base": path.name, "folder": str(path.parent), "modified": path.stat().st_mtime, "channels": {kind_of(path)[0]: str(path)}, "meta": None,
            "signals": {}}


def found_in(folder, names, stop=lambda: False) -> list[dict]:
    """Entries of the files (names, with those of folders that are a recording, see is_folder) in this folder that belong into a list of recordings. A TIFF does if it has more than one image: others are figures, or masks.
    Of files that are numbered, one image each, only the first is listed. A .ptu does if it has images. stop: asked before each TIFF that has to be opened for that."""
    from ..endings import format_of  # which needs KINDS
    folder, there, out = Path(folder), set(names), []
    pages: dict = {}  # the same of FLIMage
    numbered: dict = {}  # name with # for its number: those files, as long as each of them may have one image only
    for name in sorted(names):
        stem, ending = os.path.splitext(name)
        if ending.lower() == ".nwb" and is_recorded(folder / name):
            continue
        if ending.lower() == ".nwb" and any(n.startswith((f"{stem}_", f"{stem}.")) and OF_PYRIS.search(os.path.splitext(n)[0] + format_of(folder / n, there)) for n in there):
            continue  # made by pyRIS of the files beside it (nwb.py): they are listed themselves
        if (m := _BRUKER.match(name)) and f"{m[1]}.xml" in there or ending.lower() == ".xml" and (stop() or not _is_bruker(folder / name)):
            continue
        if name in NAMES:
            out.append(name)
            continue
        if ending.lower() not in KINDS or not _whole(folder / name) or any(stem + end in there for end in OF_FIBERS):
            continue
        if m := PHOTONS.fullmatch(name):
            if m[2] or any(n.startswith(f"{m[1]}_") and _is_image_of(m[1], folder / n, there) for n in there):
                continue  # of a recording that is listed itself, or of its second board
        if ending.lower() == ".ptu":
            from .ptu import has_images
            if stop() or not has_images(folder / name):
                continue
        if KINDS[ending.lower()][1] in SEVERAL and import_module(f".{KINDS[ending.lower()][1]}", __package__).main_in(folder, name, names, stop) != folder / name:
            continue
        if KINDS[ending.lower()][0] == "FLIMage":
            pages.setdefault(_NUMBER.sub("#", stem), []).append(name)
        elif KINDS[ending.lower()][0] == "TIFF":
            numbered.setdefault(_NUMBER.sub("#", stem) + ending, []).append(name)
        else:
            out.append(name)
    for alike in pages.values():
        from .flimage import NUMBERED, one_image
        out += alike[:1] if len(alike) >= NUMBERED and not stop() and one_image(folder / alike[0]) else alike
    for alike in numbered.values():
        from .tiff import NUMBERED, several_images
        for name in alike:
            if stop():
                break
            several, one = several_images(folder / name)
            if several or one and len(alike) >= NUMBERED:
                out.append(name)
            if one and len(alike) >= NUMBERED:
                break
    entries = []
    for name in out:
        try:
            entries.append(entry_of(folder / name))
        except OSError:  # deleted since
            continue
    return entries
