"""Who may change the files of a user (users.py): whoever enters the PIN, if there is one, and a Windows account that the file server allows to write there.

Everybody can open the profiles of everybody and record with them. This prevents mistakes; it is no protection against somebody who wants to do harm,
because the profiles are plain files. What the file server refuses is the only real protection (docs/file-server.md).

The PIN is entered once, when the user is chosen, and holds until another user is opened or the program ends. user.yaml has a salted hash of it.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from pathlib import Path

from .config import read_yaml

USER_FILE = "user.yaml"
ROUNDS = 200_000  # about 0.1 s for each try
_PIN = re.compile(r"[0-9]{4,12}")
_entered: set[tuple] = set()  # users whose PIN was entered, or who made it, since the start of the program
_only_read: dict[Path, frozenset] = {}  # folder of the users here: those whose folder on the file server this Windows account may not write
_seen: dict[Path, tuple] = {}  # user.yaml: (its date and size, the PIN in it), as a window asks often


class NotYours(OSError):
    """The files of this user may not be changed now. The words say why."""


def wrong(pin: str) -> str:
    """What is wrong with a new PIN, or an empty text."""
    return "" if _PIN.fullmatch(pin) else "Use 4 to 12 digits."


def hashed(pin: str) -> str:
    salt = os.urandom(16)
    return f"{ROUNDS}${salt.hex()}${hashlib.pbkdf2_hmac('sha256', pin.encode(), salt, ROUNDS).hex()}"


def _fits(pin: str, kept: str) -> bool:
    rounds, salt, want = kept.split("$")
    return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), int(rounds)).hex(), want)


def pin_of(user: str, root: Path) -> str:
    """The hash in user.yaml; empty: no PIN, or no longer one after an edit by hand."""
    file = Path(root) / user / USER_FILE
    try:
        at = file.stat()
        state = at.st_mtime_ns, at.st_size
        if file not in _seen or _seen[file][0] != state:
            kept = str(read_yaml(file).get("pin") or "")
            _seen[file] = state, kept if re.fullmatch(r"\d{1,9}\$[0-9a-f]{32}\$[0-9a-f]{64}", kept) else ""
        return _seen[file][1]
    except (OSError, ValueError):
        return ""


def _key(user: str, root: Path) -> tuple:
    return str(Path(root).resolve()), user.lower()


def asks(user: str, root: Path) -> bool:
    """There is a PIN, and it was not entered yet."""
    return bool(user) and bool(pin_of(user, root)) and _key(user, root) not in _entered


def enter(user: str, root: Path, pin: str) -> bool:
    """False: it is another one."""
    kept = pin_of(user, root)
    if kept and not _fits(pin, kept):
        return False
    known(user, root)
    return True


def known(user: str, root: Path) -> None:
    _entered.add(_key(user, root))


def only(user: str, root: Path) -> None:
    """This user is opened now: the PINs of all others have to be entered again."""
    _entered.intersection_update({_key(user, root)})


def may_only_read(root: Path, names) -> None:
    """Told by users.Sync, which asks the file server."""
    _only_read[Path(root)] = frozenset(n.lower() for n in names)


def refused(user: str, root: Path) -> bool:
    """The file server does not let this Windows account write the folder of this user."""
    return user.lower() in _only_read.get(Path(root), ())


def why_not(user: str, root: Path) -> str:
    """Why the files of this user cannot be changed now, or an empty text."""
    if user and refused(user, root):
        return f"This Windows account may only read the folder of {user} on the file server."
    return f"The profiles of {user} are protected by a PIN." if asks(user, root) else ""


def check(user: str, root: Path) -> None:
    if why := why_not(user, root):
        raise NotYours(why)
