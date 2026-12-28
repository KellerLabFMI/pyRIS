"""One computer, several Windows accounts, each perhaps with a pyRIS of its own: what every pyRIS there has to know of the others.

The temporary folder belongs to one account, so this is in a folder that all accounts share: which pyRIS records now (helpers.py), which recording goes on
although its program has gone (alone.py), and which setup is open with its devices. Each writes files of its own there and reads those of the others,
as Windows allows it for every account. Nothing here may stop or delay anything: if the folder cannot be used, the others are not known.
"""

from __future__ import annotations

import getpass
import json
import os
import sys
import tempfile
import time
from pathlib import Path

SAY_S, GONE_S = 10.0, 40.0  # how often an open setup is marked, and how long a mark counts
_told: dict[str, float] = {}  # setups of this program: when they were marked


def common() -> Path:
    if sys.platform != "win32":
        return Path(tempfile.gettempdir())
    folder = Path(os.environ.get("ProgramData") or r"C:\ProgramData") / "pyRIS"
    try:
        folder.mkdir(exist_ok=True)
        return folder
    except OSError:
        return Path(tempfile.gettempdir())


def _folder() -> Path:
    return common() / "pyris_open"


def _file(setup: str) -> Path:
    return _folder() / f"{os.getpid()} {setup}.json"


def say_open(setup: str) -> None:
    """Called as often as one likes, while this setup is open with its devices."""
    now = time.monotonic()
    if now - _told.get(setup, -SAY_S) < SAY_S:
        return
    _told[setup] = now
    try:
        _folder().mkdir(exist_ok=True)
        _file(setup).write_text(json.dumps({"setup": setup, "account": getpass.getuser()}), encoding="utf-8")
    except (OSError, KeyError, ImportError):
        pass


def say_closed(setup: str) -> None:
    if _told.pop(setup, None) is not None:
        try:
            _file(setup).unlink(missing_ok=True)
        except OSError:
            pass


def open_elsewhere(setup: str) -> str:
    """Whether another pyRIS on this computer has this setup open, in words, or an empty text."""
    try:
        for file in _folder().glob("*.json"):
            if file.name.startswith(f"{os.getpid()} ") or time.time() - file.stat().st_mtime > GONE_S:
                continue
            at = json.loads(file.read_text(encoding="utf-8"))
            if at["setup"] == setup:
                where = "in another window" if at["account"] == getpass.getuser() else f"in the Windows account {at['account']}"
                return f"{setup} is open {where} on this computer, which has its devices. Close it there first."
    except (OSError, ValueError, KeyError, TypeError, ImportError):
        pass
    return ""
