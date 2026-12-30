"""Which admins this computer trusts with the lab-config, and the signed versions that it keeps (lab_signing.py). No Qt.

It is switched on once per computer, by somebody with the administrator password of the computer: then a file is where only an administrator can write,
and everybody can read (place()). It has the list of admins, the folder of lab-config, which is the only one that this computer uses from then on, and a whole
signed lab-config, so that there is always one to go on with. Without this file nothing is checked, and pyRIS is as it is without signatures.

Newer signed versions are in data/lab-config/signed/<number>, where pyRIS writes as an ordinary user. They need no protection of their own: each is checked again
at every start, and one that was changed is not used.

What this cannot do: who may change the files of pyRIS itself, or is an administrator of the computer, can get around it (docs/file-server.md)."""

from __future__ import annotations

import base64
import dataclasses
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import accounts, config, lab_signing
from .lab_signing import NotSigned, Signed
from .savefile import read_bytes

NAME = "lab-trust.json"
KEEP = 3  # signed versions on this computer, and all that a program may still be using:
UNUSED_S = 30 * 86400  # not opened since


class Damaged(Exception):
    """The file is there but cannot be read. Only an administrator, or a broken disk, can have done that."""


class Declined(Exception):
    """The administrator password was not entered."""


@dataclasses.dataclass(frozen=True)
class Trust:
    admin_list: str  # the text of the list of admins
    files: dict  # a signed lab-config: name -> content
    folder: str = ""  # of lab-config. Empty: not fixed, in a file that was written before there was this line


# ------------------------------------------------------------------ the file that only an administrator can write
def place() -> Path:
    if sys.platform != "win32":
        return Path("/etc/pyris") / NAME
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion") as key:  # not the environment, which every user can change
        return Path(winreg.QueryValueEx(key, "ProgramFilesDir")[0]) / "pyRIS lab-config" / NAME


def read() -> Trust | None:
    """None: nothing is checked on this computer."""
    try:
        data = json.loads(place().read_bytes())
        trust = Trust(data["admin_list"], {str(n): base64.b64decode(d) for n, d in data["files"].items()}, str(data.get("folder") or ""))
        lab_signing.list_of(trust.admin_list)
        return trust
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise Damaged(str(error)) from error


def real(folder: Path) -> Path:
    """The folder without the names that each user of the computer can give it: a link, or the letter of a drive of the server on Windows. May ask a server."""
    try:
        return Path(os.path.realpath(folder, strict=True))
    except OSError:  # some drives cannot tell
        return Path(os.path.abspath(folder))


def content(signed: Signed, files: dict, folder: Path) -> bytes:
    return json.dumps({"what": "The admins of the lab-config that pyRIS trusts on this computer, and a version that they signed",
                       "folder": str(folder), "admin_list": signed.admin_list, "files": {n: base64.b64encode(d).decode() for n, d in files.items()}}).encode()


def commands(new: Path | None) -> str:
    """What an administrator has to do, as one line for a command line. new: the prepared file; None: take the present one away."""
    to = place()
    if sys.platform == "win32":
        return f'del /f "{to}"' if new is None else f'mkdir "{to.parent}" 2>nul & copy /y /b "{new}" "{to}"'
    if new is None:
        return f"rm -f {shlex.quote(str(to))}"
    return f"install -d -m 755 {shlex.quote(str(to.parent))} && install -m 644 {shlex.quote(str(new))} {shlex.quote(str(to))}"


def by_hand(new: Path | None) -> str:
    """The same for somebody who types it."""
    return commands(new) if sys.platform == "win32" else f"sudo sh -c {shlex.quote(commands(new))}"


def prepare(signed: Signed, files: dict, folder: Path) -> Path:
    """The new file, in a folder that every account of this computer can read."""
    new = accounts.common() / f"{os.getpid()}-{NAME}"
    new.write_bytes(content(signed, files, folder))
    new.chmod(0o644)
    return new


def install(new: Path | None) -> None:
    """Asks for the administrator password and waits for it. Declined if it was not entered, OSError if it did not work."""
    want = None if new is None else new.read_bytes()
    _as_administrator(commands(new))
    if not installed(want):
        raise OSError(f"The file could not be {'taken away' if want is None else 'written'}: {place()}")


def installed(want: bytes | None) -> bool:
    """Is the file there as it was prepared? None: is it gone?"""
    try:
        return place().read_bytes() == want
    except FileNotFoundError:
        return want is None


def can_ask() -> bool:
    """Whether this computer has a window for the administrator password. Otherwise somebody types by_hand()."""
    return sys.platform == "win32" or bool(shutil.which("pkexec") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")))


def _as_administrator(command: str) -> None:
    if sys.platform == "win32":
        return _runas(command)
    if not can_ask():
        raise Declined("This computer has no window for the administrator password.")
    code = subprocess.run(["pkexec", "/bin/sh", "-c", command], stdin=subprocess.DEVNULL, capture_output=True).returncode
    if code in (126, 127):
        raise Declined("The administrator password was not entered.")


def _runas(command: str) -> None:
    """Windows asks for the administrator, then runs only this line, with programs of Windows: nothing from a folder in which others may write."""
    import ctypes
    from ctypes import wintypes as w

    class Info(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("fMask", w.ULONG), ("hwnd", w.HWND), ("lpVerb", w.LPCWSTR), ("lpFile", w.LPCWSTR), ("lpParameters", w.LPCWSTR),
                    ("lpDirectory", w.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", w.HINSTANCE), ("lpIDList", ctypes.c_void_p), ("lpClass", w.LPCWSTR),
                    ("hkeyClass", w.HKEY), ("dwHotKey", w.DWORD), ("hIcon", w.HANDLE), ("hProcess", w.HANDLE)]
    folder = ctypes.create_unicode_buffer(260)
    ctypes.windll.kernel32.GetSystemDirectoryW(folder, 260)
    info = Info(cbSize=ctypes.sizeof(Info), fMask=0x40 | 0x100, lpVerb="runas", lpFile=str(Path(folder.value) / "cmd.exe"),  # keeps the process, and waits for the start
                lpParameters=f'/d /s /c "{command}"', lpDirectory=folder.value, nShow=0)
    shell, kernel = ctypes.WinDLL("shell32", use_last_error=True), ctypes.WinDLL("kernel32")
    shell.ShellExecuteExW.argtypes, shell.ShellExecuteExW.restype = [ctypes.POINTER(Info)], w.BOOL
    kernel.WaitForSingleObject.argtypes, kernel.CloseHandle.argtypes = [w.HANDLE, w.DWORD], [w.HANDLE]
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error()
        if error == 1223:
            raise Declined("The administrator password was not entered.")
        raise ctypes.WinError(error)
    if info.hProcess:
        kernel.WaitForSingleObject(info.hProcess, 60_000)
        kernel.CloseHandle(info.hProcess)


# ------------------------------------------------------------------ the signed versions on this computer
USED, SIGNED_HERE = "signed", "signed-here"  # versions that this computer took over, and what an admin has signed at it, to compare the next change with


def _folder(which: str) -> Path:
    """which: a name in data/lab-config, or a whole path."""
    return config.LAB_COPY / which


def all_in(folder: Path) -> dict:
    """Name -> content of all files in it, as lab_shared reads them."""
    from .lab_shared import _files
    return {name: read_bytes(folder / name) for name in _files(folder)}


def versions(*which: str) -> list[tuple[Path, dict]]:
    """(folder pyris, its files), the newest first. Not checked."""
    out = []
    for where in map(_folder, which):
        for folder in (f for f in (where.iterdir() if where.is_dir() else ()) if re.fullmatch(r"\d{1,15}", f.name)):
            try:
                out.append((folder / "pyris", all_in(folder / "pyris")))
            except OSError:
                pass  # half deleted, or it cannot be read
    return sorted(out, key=lambda v: -int(v[0].parent.name))


def keep(signed: Signed, files: dict, which: str = USED) -> Path:
    """Write a signed version, whole or not at all, and delete the oldest. Gives its folder pyris."""
    folder = _folder(which) / str(signed.number)
    new = folder.with_name(f"{folder.name}.{os.getpid()}.new")
    shutil.rmtree(new, ignore_errors=True)
    for name, data in files.items():
        file = new / "pyris" / name
        if not file.resolve().is_relative_to(new.resolve()):
            raise NotSigned(f"It has a file outside its folder: {name}")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
    if folder.exists():  # spoiled, or the same once more
        shutil.rmtree(folder, ignore_errors=True)
    try:
        os.replace(new, folder)
    except OSError:  # another program has a file of it open: then this one stays under a name of its own until the next start
        return new / "pyris"
    try:
        for old in [*sorted((f for f in folder.parent.iterdir() if f.name.isdigit()), key=lambda f: -int(f.name))[KEEP:], *folder.parent.glob("*.new")]:
            if time.time() - old.stat().st_mtime > UNUSED_S:
                shutil.rmtree(old, ignore_errors=True)
    except OSError:
        pass  # another pyRIS does the same at this moment
    return folder / "pyris"


def last_signed(trust: Trust) -> tuple[Signed, Path]:
    """The newest version on this computer that is right, and its folder pyris. NotSigned or OSError if there is none, not even the one of the administrator."""
    base = lab_signing.check(trust.files, trust.admin_list)
    try:
        here = versions(USED)
    except OSError:
        here = []
    for folder, files in here:
        try:
            signed = lab_signing.check(files, trust.admin_list)
        except NotSigned:
            continue
        if signed.number >= base.number:
            try:
                os.utime(folder.parent)  # in use, see keep()
            except OSError:
                pass
            return signed, folder
    try:
        return base, keep(base, trust.files)
    except OSError:  # nothing can be written in data/
        return base, keep(base, trust.files, tempfile.mkdtemp(prefix="pyris-lab-config-"))
