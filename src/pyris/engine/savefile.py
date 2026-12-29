"""Files that are written anew: as a whole or not at all.

Written beside the old one first, which then takes its place. On Windows that is refused while another program (a virus
scanner, a synchronisation, a viewer) has the old one open, and at that moment nobody can open the file. Both last for a
moment only, so it is tried for half a second.
"""

from __future__ import annotations

import os
import socket
import time
from pathlib import Path


def _insist(do):
    for last in (False,) * 24 + (True,):
        try:
            return do()
        except PermissionError:
            if last:
                raise
            time.sleep(0.02)


def replace(new, file) -> None:
    """new takes the place of file."""
    _insist(lambda: os.replace(new, file))


def read_bytes(file) -> bytes:
    """Of a file that another program or thread may be writing anew."""
    return _insist(Path(file).read_bytes)


def write_text(file, text: str, safe: bool = True, newline: str | None = None) -> Path:
    """safe: it is on the disk before the old one goes, also if the power fails at that moment; that can take a while.
    newline: as in open()."""
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)  # such as rigs/<setup>, of a setup whose files are in keller-lab-setups
    new = file.with_name(file.name + ".tmp")
    with open(new, "w", encoding="utf-8", newline=newline) as f:
        f.write(text)
        if safe:
            f.flush()
            os.fsync(f.fileno())
    replace(new, file)
    return file


def write_bytes(file, data: bytes) -> Path:
    """As a whole or not at all, also if several computers write the same file on a server."""
    file = Path(file)
    file.parent.mkdir(parents=True, exist_ok=True)
    new = file.with_name(f"{file.name}.{socket.gethostname()}-{os.getpid()}.tmp")
    try:
        new.write_bytes(data)
        replace(new, file)
    except OSError:
        new.unlink(missing_ok=True)
        raise
    return file
