"""Who may change the files of a user (users.py): a Windows account that the file server allows to write there and, in a lab that uses PINs, whoever enters that of the user.

Everybody can open the profiles of everybody and record with them. This prevents mistakes; it is no protection against somebody who wants to do harm,
because the profiles are plain files. What the file server refuses is the only real protection (docs/file-server.md).

PINs are an option of the lab, off as long as rigs/lab.yaml or its lab-config does not say `user_pin: true` (pins). While it is off, nobody sees or is asked anything about
them, and a PIN that is in user.yaml stays there and does nothing.

The PIN is entered once, when the user is chosen, and holds until another user is opened or the program ends. user.yaml has a salted hash of it.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import stat
import sys
import time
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


def pins() -> bool:
    """Whether this lab uses PINs: user_pin in lab.yaml. A file that cannot be read counts as no: the start window names it."""
    from .users import of_lab
    try:
        return of_lab().get("user_pin") is True
    except (OSError, ValueError):
        return False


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
    """The hash in user.yaml; empty: no PIN, no longer one after an edit by hand, or the lab does not use them."""
    if not user or not pins():
        return ""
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
    return bool(pin_of(user, root)) and _key(user, root) not in _entered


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


# ------------------------------------------------------------------ what a file server allows
def may_write(file: Path) -> bool:
    """Opened for writing and closed again: nothing is changed, and no other file is made."""
    for wait in (0.3, 0):
        try:
            open(file, "r+b").close()
            return True
        except PermissionError as error:
            if getattr(error, "winerror", 0) in (32, 33):  # another program has it open at this moment
                return True
            time.sleep(wait)
        except OSError:
            return True  # it has just gone, or the server has: that is noticed elsewhere
    return False


GROUPS = {"WD": "Everyone", "S-1-1-0": "Everyone", "AU": "Authenticated Users", "S-1-5-11": "Authenticated Users", "BU": "Users", "S-1-5-32-545": "Users",
          "DU": "Domain Users", "BG": "Guests", "DG": "Domain Guests", "AN": "Anonymous"}
CHANGES = {"FA", "GA", "GW", "FW", "WD", "WO", "SD"}  # full control, writing, changing the rights or the owner, deleting
BITS = 0x2 | 0x4 | 0x10000 | 0x40000 | 0x80000 | 0x40000000 | 0x10000000  # the same as numbers


def open_groups(sddl: str) -> list[str]:
    """Groups with everybody in them that may write, from the rights of a Windows folder in Microsoft's text form (SDDL)."""
    found = []
    for kind, flags, rights, _, _, who in re.findall(r"\(([^;()]*);([^;()]*);([^;()]*);([^;()]*);([^;()]*);([^;()]*)\)", sddl.partition("D:")[2].partition("S:(")[0]):
        name = GROUPS.get(who) or ("Domain Users" if re.fullmatch(r"S-1-5-21-[\d-]+-513", who) else "")
        if kind != "A" or not name:
            continue
        pairs = set() if rights.startswith("0x") else {rights[k:k + 2] for k in range(0, len(rights), 2)}
        if (int(rights, 16) & BITS if rights.startswith("0x") else pairs & (CHANGES | {"DC", "LC"})) and name not in found:  # DC, LC: add files and folders
            found.append(name)
    return found


def _sddl(folder: Path) -> str:
    import ctypes
    from ctypes import wintypes as w
    api, kernel = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.WinDLL("kernel32")
    kernel.LocalFree.argtypes, kernel.LocalFree.restype = [ctypes.c_void_p], ctypes.c_void_p
    sd, text = ctypes.c_void_p(), ctypes.c_void_p()
    api.GetNamedSecurityInfoW.argtypes = [w.LPCWSTR, ctypes.c_int, w.DWORD, *[ctypes.c_void_p] * 4, ctypes.POINTER(ctypes.c_void_p)]
    api.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [ctypes.c_void_p, w.DWORD, w.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    if code := api.GetNamedSecurityInfoW(str(folder), 1, 4, None, None, None, None, ctypes.byref(sd)):  # a file or folder, who may do what
        raise ctypes.WinError(code)
    try:
        if not api.ConvertSecurityDescriptorToStringSecurityDescriptorW(sd, 1, 4, ctypes.byref(text), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.wstring_at(text.value)
    finally:
        for p in (sd, text):
            if p.value:
                kernel.LocalFree(p)


def everybody_writes(folder: Path) -> str:
    """Who may change files in this folder although it should be only a few, or an empty text. Of a share on Windows these are the rights of the folder; the share
    itself may allow less, which cannot be seen from here."""
    if sys.platform == "win32":
        return " and ".join(open_groups(_sddl(folder)))
    mode = os.stat(folder).st_mode
    return "Everybody" if mode & stat.S_IWOTH else "The whole group of the folder" if mode & stat.S_IWGRP else ""
