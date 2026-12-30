"""The folder of a mouse, on the server and on this computer.

  <folder>/<user>/<mouse>/pyRIS/...      the same below the folder on the server and below the one of this computer

Which user a mouse belongs to is said by the folders themselves: the user in whose folder there is one with its name. Only a mouse
that has none yet is asked about. Its ID begins with the first and the fifth letter of the user name, which several users can
share, so the letters only suggest a user; a person says which one, and from then on the folder does.

Everything is written on this computer first and copied to the server in a thread, so nothing waits for the server and nothing is
lost while it is away. What was not used for some time is deleted here again, but only what is on the server with the same content.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .savefile import replace, write_text
from .server import help_for
from .stackid import in_time

SUB = "pyRIS"  # what is beside it in the folder of the mouse is of other programs and never touched
AGAIN_S = 30  # until the server is tried again
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.IGNORECASE)  # no file names in Windows
MOUSE = re.compile(r"([A-Za-z]{2})_(\d{6})_\d{1,4}")


def usable(name: str) -> bool:
    """As the name of a folder in Windows."""
    return bool(NAME.fullmatch(name)) and not name.endswith(".") and not RESERVED.fullmatch(name)


def check_mouse(text: str) -> tuple[str, bool]:
    """(the ID as it is written, whether it is like AB_261224_001). ValueError if it cannot be the name of a folder."""
    text = text.strip()
    if not usable(text):
        raise ValueError(f"Subject ID {text!r}: only letters, digits, _ and - are possible.")
    m = MOUSE.fullmatch(text)
    if m:
        try:
            datetime.datetime.strptime(m[2], "%y%m%d")
        except ValueError:
            return text, False
        return text[:2].upper() + text[2:], True
    return text, False


def initials(user: str) -> str:
    """First and fifth letter of the user name, as in the mouse IDs."""
    return (user[0] + user[4]).upper() if len(user) > 4 else ""


@dataclass
class Found:
    """What is known about a mouse before it is opened."""
    mouse: str
    usual: bool  # the ID is like AB_261224_001
    owners: list = field(default_factory=list)  # users that have a folder of it; more than one: ask
    candidates: list = field(default_factory=list)  # users with its initials
    last: dict = field(default_factory=dict)  # user -> their newest mouse, to tell them apart
    server: bool = True  # False: it did not answer, this is what this computer knows


def _folders(path: Path) -> list[str]:
    try:
        return sorted(e.name for e in os.scandir(path) if e.is_dir() and usable(e.name))
    except FileNotFoundError:
        return []


def _same(a: str, b: str) -> bool:
    return a.lower() == b.lower()


def search(root: Path, mouse: str, usual: bool) -> Found:
    users = _folders(root)
    out = Found(mouse, usual, [u for u in users if (root / u / mouse).is_dir()])
    if not out.owners and usual:
        out.candidates = [u for u in users if initials(u) == mouse[:2]]
        for u in out.candidates:
            mice = [m for m in _folders(root / u) if MOUSE.fullmatch(m)]
            out.last[u] = max(mice, key=lambda m: m.split("_")[1:], default="")
    return out


class MouseFolders:
    """server: None if there is none; then the files stay on this computer and are never deleted."""

    def __init__(self, server, local, keep_days: float = 30, say=lambda text, level="INFO": None):
        self.server, self.local = None if server is None else Path(server), Path(local)
        self.keep_days, self.say = float(keep_days), say
        self.open: tuple | None = None  # (user, mouse) in use: nothing of it is deleted
        self.error = ""  # why the files here are not on the server
        self._index = self.local / "on_server.json"  # the server, and file -> [size, time] when it was copied there
        self._lock = threading.RLock()  # of the index
        self._copying = threading.Lock()
        self._wake, self._end = threading.Event(), threading.Event()
        self._thread = None
        try:
            known = json.loads(self._index.read_text(encoding="utf-8"))
            self._sent = known["files"] if known["server"] == str(self.server) else {}  # another server has none of them yet
        except (OSError, ValueError, KeyError, TypeError):
            self._sent = {}  # everything is copied once more

    # ------------------------------------------------------------------ which user?
    def _answer(self, do):
        return in_time(do, what="The folder of the subjects on the server")

    def _root(self) -> Path:
        if not self.server.is_dir():  # never made here: a wrong path would become a new empty folder
            raise RuntimeError(f"The folder of the subjects cannot be reached: {self.server}{help_for(self.server)}")
        return self.server

    def look(self, text: str) -> Found:
        """Whose mouse is it? If the server does not answer, what is on this computer counts."""
        mouse, usual = check_mouse(text)
        here = search(self.local, mouse, usual)
        if self.server is None:
            return here
        try:
            found = self._answer(lambda: search(self._root(), mouse, usual))
        except (OSError, RuntimeError):
            here.server = False
            return here
        if not found.owners and here.owners:  # made while the server was away
            found.owners = here.owners
        return found

    def make(self, found: Found, user: str) -> None:
        """The folder of a new mouse. user: one of the users, or a new one."""
        user = user.strip()
        if not usable(user):
            raise ValueError(f"User name {user!r}: only letters, digits, _ and - are possible.")
        if found.usual and initials(user) != found.mouse[:2]:
            raise ValueError(f"{found.mouse} begins with {found.mouse[:2]}, but the first and the fifth letter of {user} are "
                             f"{initials(user) or 'missing'}. Check the subject ID and the user name.")
        if self.server is not None and found.server:
            def do():
                root = self._root()
                known = next((u for u in _folders(root) if _same(u, user)), user)
                other = [u for u in search(root, found.mouse, found.usual).owners if not _same(u, user)]
                if other:
                    raise RuntimeError(f"{found.mouse} has a folder of {other[0]} since a moment ago.")
                (root / known / found.mouse).mkdir(parents=True, exist_ok=True)
                return known
            user = self._answer(do)
        (self.local / user / found.mouse / SUB).mkdir(parents=True, exist_ok=True)
        found.owners = [user]

    # ------------------------------------------------------------------ files. rel: <user>/<mouse>/pyRIS/<name>
    def folder(self, user: str, mouse: str) -> Path:
        """On this computer."""
        return self.local / user / mouse / SUB

    def rel(self, path: Path) -> str:
        return Path(path).relative_to(self.local).as_posix()

    def names(self, user: str, mouse: str) -> tuple[set, set]:
        """Files of the mouse (without its images): on the server and on this computer. The server may not answer: RuntimeError."""
        def files(root):
            try:
                return {e.name for e in os.scandir(root / user / mouse / SUB) if e.is_file() and not e.name.endswith(".tmp")}
            except FileNotFoundError:
                return set()
        there = set() if self.server is None else self._answer(lambda: self._root() and files(self.server))
        return there, files(self.local)

    def fetch(self, rel: str, newest: bool = False) -> Path:
        """The file on this computer; from the server if it is not here, or (newest) if it is another one there. What waits here to
        be copied is never replaced."""
        path = self.local / rel
        if self.server is None or (path.exists() and (not newest or not self._is_sent(rel))):
            return path
        try:
            data = self._answer((self.server / rel).read_bytes)
        except (OSError, RuntimeError):
            if path.exists():
                return path
            raise
        if not path.exists() or path.read_bytes() != data:
            self._put(path, data)
        else:
            os.utime(path)  # used today
        self._mark(rel)
        return path

    @staticmethod
    def _put(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        new = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
        new.write_bytes(data)
        replace(new, path)

    @staticmethod
    def _state(path: Path) -> list:
        s = path.stat()
        return [s.st_size, s.st_mtime_ns]

    def _is_sent(self, rel: str) -> bool:
        return self._sent.get(rel) == self._state(self.local / rel)

    def _mark(self, rel: str, state=None) -> None:
        with self._lock:
            self._sent[rel] = state or self._state(self.local / rel)
            self._write_index()

    def _write_index(self) -> None:
        self.local.mkdir(parents=True, exist_ok=True)
        write_text(self._index, json.dumps({"server": str(self.server), "files": self._sent}, indent=0), safe=False)

    def _files(self) -> list[str]:
        out = []
        for user in _folders(self.local):
            for mouse in _folders(self.local / user):
                out += [self.rel(p) for p in (self.local / user / mouse / SUB).rglob("*") if p.is_file() and p.suffix != ".tmp"]
        return sorted(out, key=lambda rel: (not rel.endswith(".png"), rel))  # the images first: then what names them is complete

    def waiting(self) -> list[str]:
        """Files that are not on the server yet."""
        if self.server is None:
            return []
        out = []
        for rel in self._files():
            try:
                if not self._is_sent(rel):
                    out.append(rel)
            except FileNotFoundError:
                pass  # deleted meanwhile
        return out

    # ------------------------------------------------------------------ to the server
    def start(self) -> None:
        if self.server is not None and self._thread is None:
            self._thread = threading.Thread(target=self._run, name="mouse folder", daemon=True)
            self._thread.start()

    def changed(self) -> None:
        """Something was written here."""
        self._wake.set()

    def _run(self) -> None:
        self._wake.set()
        cleared = None
        while not self._end.is_set():
            self._wake.wait(AGAIN_S if self.error else 3600)
            if self._end.is_set():
                return
            self._wake.clear()
            self.send()
            if not self.error and cleared != datetime.date.today():
                cleared = datetime.date.today()
                try:
                    self.clear()
                except OSError:
                    pass  # tomorrow again; what waits to be copied must not wait for this

    def send(self) -> bool:
        """Copy what waits. True: all of it is on the server."""
        with self._copying:
            before, owners, wrong = self.error, {}, ""
            try:
                for rel in self.waiting():
                    user, mouse = rel.split("/")[:2]
                    if (user, mouse) not in owners:
                        owners[user, mouse] = [] if (self._root() / user / mouse).is_dir() else [
                            u for u in _folders(self.server) if (self.server / u / mouse).is_dir()]
                    if owners[user, mouse]:  # made here while the server was away, and there by somebody else
                        wrong = (f"{mouse} is a subject of {owners[user, mouse][0]} on the server, but was entered as one of {user} here. "
                                 f"Its files are not copied: {self.local / user / mouse}")
                        continue
                    try:
                        state, data = self._state(self.local / rel), (self.local / rel).read_bytes()
                    except FileNotFoundError:
                        continue  # deleted meanwhile
                    except OSError as error:  # held by another program: the others do not wait for it
                        wrong = wrong or f"{self.local / rel} cannot be read: {error}"
                        continue
                    self._put(self.server / rel, data)
                    self._mark(rel, state)
                self.error = wrong
            except Exception as error:
                self.error = str(error) or type(error).__name__
            if self.error and self.error != before:
                self.say(f"Subject folder on the server: {self.error}" + ("" if wrong else ". The files are safe on this computer and are "
                                                                       "copied as soon as possible."), "WARN")
            elif before and not self.error:
                self.say("Subject folder: all files are on the server again")
            return not self.error

    def clear(self) -> int:
        """Delete here what was not used for keep_days and is on the server with the same content."""
        if self.server is None:
            return 0
        n, old = 0, time.time() - self.keep_days * 86400
        for rel in self._files():
            path = self.local / rel
            try:
                if self.open == tuple(rel.split("/")[:2]) or path.stat().st_mtime > old or not self._is_sent(rel) \
                        or (self.server / rel).read_bytes() != path.read_bytes():
                    continue
                path.unlink()
            except OSError:
                continue
            n += 1
            with self._lock:
                self._sent.pop(rel, None)
            for folder in list(path.parents)[:4]:  # images, pyRIS, mouse, user
                if folder == self.local:
                    break
                try:
                    folder.rmdir()
                except OSError:
                    break  # not empty
        if n:
            with self._lock:
                self._write_index()
            self.say(f"Subject folder: {n} files not used for {self.keep_days:g} days were deleted on this computer; they are on the server")
        return n

    def close(self, seconds: float = 10) -> int:
        """At the end of the program: how many files are still only here. They are copied at the next start."""
        if self.server is None:
            return 0
        end = time.monotonic() + seconds
        self._wake.set()
        while self.waiting() and not self.error and self._thread is not None and time.monotonic() < end:
            time.sleep(0.05)
        self._end.set()
        self._wake.set()
        return len(self.waiting())
