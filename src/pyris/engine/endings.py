"""The endings of the raw files. Each format has its usual one, and a setup can have another (raw_ending), for laboratories that want one of their own.
Only the end of the name changes, never what is in the file.

The settings file beside the raw one keeps its ending. If the raw file does not have the usual one, the settings file says which it has:

  .wid  images, widefield        .wii    Raw_ending = raw
  .bin  images, two-photon       .ini    pyris.raw_ending="raw"
  .lvd  auxiliary recorder       .ach    pyris.raw_ending = "raw"
  .dat  electrophysiology        .oebin  "raw_ending": "raw"

So a recording is read on any computer, also without the settings of the setup. With the usual endings nothing is written and no file is opened for this.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from .formats import KINDS

SETTINGS = {".wid": ".wii", ".bin": ".ini", ".lvd": ".ach", ".dat": ".oebin"}  # usual ending of the raw file: that of its settings
# These are never the ending of a raw file: files that pyRIS writes beside it, those of other microscopes, and what Windows opens or runs
TAKEN = {*SETTINGS.values(), *KINDS, ".h5", ".csv", ".json", ".yaml", ".yml", ".txt", ".png", ".npy", ".avi", ".eye", ".eyer", ".vrd", ".log", ".py", ".tmp",
         ".done", ".partial", ".zip", ".mat", ".onnx", ".exe", ".bat", ".cmd", ".com", ".lnk", ".ps1"}
_SAID = re.compile(rb'raw_ending"?[ \t]*[=:][ \t]*"?([A-Za-z0-9]+)', re.IGNORECASE)
_known: dict[tuple, str] = {}  # (settings file, when it was written): the ending that it says. Only for files that say one


def raw_ending(cfg: dict, usual: str) -> str:
    """The ending of the raw files of this setup, with its dot. ValueError if it cannot be used."""
    own = str(cfg.get("raw_ending") or "").strip().removeprefix(".")
    if not own:
        return usual
    if not re.fullmatch(r"[A-Za-z0-9]{1,16}", own):
        raise ValueError(f"The ending of the raw files can only have letters and digits, at most 16, not {own}.")
    if f".{own.lower()}" in TAKEN:
        raise ValueError(f"The raw files cannot end in .{own}: other files have this ending.")
    return usual if f".{own.lower()}" == usual else f".{own}"


def said(ending: str, usual: str) -> str:
    """What the settings file has to say about the ending. Empty: nothing, it is the usual one."""
    return "" if ending == usual else ending[1:]


def _read(settings: str) -> str:
    """The ending in this settings file, with its dot. Empty: it says none."""
    try:
        key = settings, os.stat(settings).st_mtime_ns
        if key not in _known:
            if not (found := _SAID.search(Path(settings).read_bytes())):
                return ""
            _known[key] = f".{found[1].decode()}"
    except OSError:
        return ""
    return _known[key]


def format_of(path, beside=None) -> str:
    """The usual ending of what is in this file: .wid also for a widefield movie with another ending. Of any other file its own ending.
    beside: the names of all files in its folder, if they are known."""
    stem, ending = os.path.splitext(str(path))
    if not ending or ending.lower() in TAKEN:
        return ending

    def there(settings: str) -> bool:
        return os.path.basename(stem) + settings in beside if beside is not None else os.path.exists(stem + settings)
    own = SETTINGS.get(ending)
    if own and there(own):
        return ending
    for usual, settings in SETTINGS.items():
        if settings != own and there(settings) and _read(stem + settings).lower() == ending.lower():
            return usual
    return ending


def raw_beside(settings) -> Path:
    """The raw file that belongs to this settings file (.wii, .ini, .ach, .oebin). It need not be there."""
    settings = Path(settings)
    usual = next(raw for raw, ending in SETTINGS.items() if ending == settings.suffix)
    path = settings.with_suffix(usual)
    return path if path.exists() else settings.with_suffix(_read(str(settings)) or usual)
