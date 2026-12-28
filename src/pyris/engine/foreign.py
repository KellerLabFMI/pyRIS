"""What a file or another computer says, before pyRIS uses it: names of files, and words that are shown. No Qt.

A recording can come from anywhere, and what is written in it is only data. So a file that is named in another one is only looked for beside it,
and words are shown as they are: never as formatted text, in which Qt would look for pictures.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path, PureWindowsPath

_NOT_IN_A_NAME = re.compile(r'[<>:"|?*\x00-\x1f]')  # by the rules of Windows, on every system: a colon would be a drive, or a hidden part of a file
_DEVICES = re.compile(r"(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])\s*(\.|$)", re.IGNORECASE)
_TAG = re.compile(r"<(?=\s*[A-Za-z/!?])")


def is_inside(name) -> bool:
    """The name of a file that is in the same folder, or in a folder of it."""
    parts = re.split(r"[\\/]", name) if isinstance(name, str) else [""]
    return all(p.strip(" .") and not _NOT_IN_A_NAME.search(p) and not _DEVICES.match(p) for p in parts if p != ".") and parts[-1] != "."


def is_name(name) -> bool:
    """The name of a file, without a folder."""
    return is_inside(name) and "/" not in name and "\\" not in name


def beside(file, name) -> Path:
    """The file `name`, of which `file` says that it belongs to it. ValueError if it is not in the same folder."""
    if not is_inside(name):
        raise ValueError(f"{Path(file).name} names a file that is not in its folder: {name or 'without a name'}")
    return Path(file).parent.joinpath(*PureWindowsPath(name).parts)


def words(text) -> str:
    """To be shown: nothing in it is taken for a tag of HTML. Other text stays as it is."""
    return _TAG.sub("‹", str(text))


def open_h5(path):
    """An HDF5 file to read from (also .nwb, .mat, .ims, .mesc). ValueError if a part of it is in a file that is not in its folder: HDF5 would open that one."""
    import h5py
    f = h5py.File(path, "r")
    try:
        s = Path(path).stat()
        for name in _others(str(path), s.st_mtime_ns, s.st_size):
            beside(path, name)
    except BaseException:
        f.close()
        raise
    return f


@lru_cache(maxsize=64)
def _others(path: str, _changed: int, _size: int) -> tuple[str, ...]:
    """The other files that an HDF5 file names: in links, and in arrays whose numbers are elsewhere. None of them is opened."""
    import h5py
    out: dict = {}

    def link(_, to):
        if isinstance(to, h5py.ExternalLink):
            out[to.filename] = None

    def look(_, x):
        if isinstance(x, h5py.Dataset):
            out.update((str(e[0]), None) for e in x.external or ())
            if x.is_virtual:
                out.update((v.file_name, None) for v in x.virtual_sources() if v.file_name != ".")
    with h5py.File(path, "r") as f:
        f.visititems_links(link)
        f.visititems(look)
    return tuple(out)
