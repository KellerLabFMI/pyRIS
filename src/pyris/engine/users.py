"""The users of pyRIS and where their files are: on this computer, and on the NAS for all setups.

  users/<user>/user.yaml                what belongs to the user on every setup: the theme, own themes, the kind of checksum (checksums.py)
  users/<user>/<setup>/<profile>.yaml   what belongs to the user on one setup (profiles.py)
  users/<user>/.deleted, .replaced      what was deleted or replaced, to be put back by hand

The folder on the NAS has the same files. Which one it is says rigs/lab.yaml, and over it the lab's private settings; it is not a
setting of a setup, because the user is chosen before the setup. Everything is read and written on this computer. A thread keeps the
two folders the same, so nothing waits for the NAS and pyRIS opens without it.

If a file is not the same in both places, the one that was changed since they were the same wins. If both were changed, the one saved
last wins, and the other is kept in .replaced.

Everything of a user is in the folder of that user, also on the NAS. So a file server can allow each person to write only there (docs/file-server.md).
Which folders this Windows account may write is asked, and the files of the others are only taken from there.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import rights
from .config import DEFAULT_CONFIG_PATH, REPO_ROOT, private_file, read_yaml, setup_id, whole_setup
from .rights import USER_FILE
from .savefile import replace, write_bytes, write_text
from .server import help_for

LOCAL = REPO_ROOT / "users"
LAB_FILE = REPO_ROOT / "rigs" / "lab.yaml"
AGAIN_S = 30  # until a NAS that did not answer is tried again
LATER_S = 600  # until a file that it did not accept is tried again
_NAME = re.compile(r"^\w[\w .\-]{0,39}$")
_RESERVED = {"con", "prn", "aux", "nul", *(f"{d}{i}" for d in ("com", "lpt") for i in range(1, 10))}


def check_name(name: str) -> str:
    """What is wrong with the name of a user or a profile, or an empty text."""
    if not name.strip():
        return "Enter a name."
    if not _NAME.match(name) or name[-1] in " .":
        return "Use letters, digits, spaces, - _ and . (at most 40, no space or dot at the end)."
    if name.split(".")[0].strip().lower() in _RESERVED:
        return f"Windows does not allow the name {name}."
    return ""


@dataclass(frozen=True)
class NewName:
    """How the lab wants the names of new users, user_names in lab.yaml. Users that exist keep theirs."""
    called: str = "Name"
    example: str = ""
    pattern: str = ""
    help: str = ""  # what is wrong with a name that does not fit the pattern
    only: tuple = ()  # these and no others

    def wrong(self, name: str) -> str:
        """Why nobody can be called so from now on, or an empty text."""
        if problem := check_name(name):
            return problem
        if self.only:
            return "" if name in self.only else f"{name} is not in the list of the lab (user_names in lab-config)."
        if self.pattern and not re.fullmatch(self.pattern, name):
            return self.help or f"This is no {self.called}" + (f", such as {self.example}." if self.example else ".")
        return ""


def new_name() -> NewName:
    """A mistake in lab.yaml must not keep anybody from working: then every name is allowed."""
    try:
        said = {**read_yaml(LAB_FILE), **read_yaml(private_file(LAB_FILE))}.get("user_names") or {}
        re.compile(str(said.get("pattern") or ""))
        return NewName(**{k: str(said[k]) for k in ("called", "example", "pattern", "help") if said.get(k)}, only=tuple(str(n) for n in said.get("only") or ()))
    except (OSError, ValueError, TypeError, AttributeError, re.error):
        return NewName()


def folder(cfg_path=None) -> Path:
    """Of all users: one for all setups in rigs/; a settings file elsewhere has its own beside it."""
    path = Path(cfg_path or DEFAULT_CONFIG_PATH)
    if path.resolve().is_relative_to(REPO_ROOT / "rigs"):
        return LOCAL
    return (whole_setup(path) or path).with_name("users")


def setup_name(cfg_path=None) -> str:
    """The folder of a setup below that of a user: its name (config.setup_id)."""
    path = Path(cfg_path or DEFAULT_CONFIG_PATH)
    return setup_id(path) if path.name == "rig.yaml" else path.stem


# ------------------------------------------------------------------ users
def names(root: Path) -> list[str]:
    try:
        found = [p.name for p in root.iterdir() if p.is_dir() and not check_name(p.name)]
    except FileNotFoundError:
        return []
    return sorted((n for n in found if (root / n / USER_FILE).exists() or files_of(root / n)), key=str.lower)


def files_of(folder: Path) -> list[Path]:
    """The profiles and choices in the folder of a user, without user.yaml and without what was deleted or replaced."""
    return [p for p in folder.glob("*/*.yaml") if not p.parent.name.startswith(".")]


def exists(user: str, root: Path) -> bool:
    return user.lower() in (n.lower() for n in names(root))


def _of_user(user: str, root: Path, what: str) -> str:
    if not user:
        return ""
    try:
        return str(read_yaml(root / user / USER_FILE).get(what) or "")
    except (OSError, ValueError):
        return ""


def theme(user: str, root: Path) -> str:
    """The theme of a user; empty: none chosen, or the file cannot be read."""
    return _of_user(user, root, "theme")


def theme_of_lab() -> str:
    """The theme that the lab has entered for whoever has chosen none; empty: none entered, or the file cannot be read (the start window says so)."""
    try:
        return str(_of_lab().get("default_theme") or "").strip().lower()
    except (OSError, ValueError):
        return ""


def checksum(user: str, root: Path) -> str:
    """The kind of checksum that a user has chosen; empty: none."""
    return _of_user(user, root, "checksum")


def themes(user: str, root: Path) -> dict[str, dict]:
    """The themes that a user has made: {name: {"from": theme that it began with, "colors": {role: "#rrggbb"}}}. gui/theme.py checks what is in them."""
    try:
        own = read_yaml(root / user / USER_FILE).get("themes") if user else None
    except (OSError, ValueError):
        return {}
    return {str(name): t for name, t in own.items() if isinstance(t, dict)} if isinstance(own, dict) else {}


def save(user: str, theme: str | None, root: Path, checksum: str | None = None, themes: dict | None = None) -> None:
    """A new user, or another choice of one. None: as it was. themes: empty for none any more."""
    problem = check_name(user)
    if problem:
        raise ValueError(problem)
    rights.check(user, root)
    file = root / user / USER_FILE
    try:
        data = read_yaml(file)
    except (OSError, ValueError):  # it is made anew
        data = {}
    given = {"theme": theme, "checksum": checksum, "themes": themes}
    data = {"theme": "", **data, **{k: v for k, v in given.items() if v is not None}, "name": user, "saved": now()}
    write(file, {k: v for k, v in data.items() if v or k == "theme"})  # also what is not known here stays


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def write(file: Path, data: dict) -> Path:
    return write_text_file(file, yaml.safe_dump(data, sort_keys=False, allow_unicode=True))


def write_text_file(file: Path, text: str) -> Path:
    file.parent.mkdir(parents=True, exist_ok=True)
    write_text(file, text)
    changed()
    return file


def delete(file: Path, root: Path) -> Path:
    """Move a file to .deleted, here and then on the NAS."""
    rights.check(file.relative_to(root).parts[0], root)
    to = _aside(root, ".deleted", file.relative_to(root).as_posix())
    to.parent.mkdir(parents=True, exist_ok=True)
    replace(file, to)
    changed()
    return to


def put_aside(file: Path, root: Path) -> Path:
    """A copy in .replaced, before something else is written there."""
    to = _aside(root, ".replaced", file.relative_to(root).as_posix())
    return write_bytes(to, file.read_bytes())


def delete_user(user: str, root: Path) -> None:
    for file in [*files_of(root / user), root / user / USER_FILE]:
        if file.exists():
            delete(file, root)


def _aside(root: Path, where: str, rel: str) -> Path:
    user, _, own = rel.partition("/")
    file = root / user / where / own
    to = file.with_name(f"{file.stem} {time.strftime('%Y-%m-%d %H%M%S')}.yaml")
    n = 2
    while to.exists():
        to = to.with_name(f"{file.stem} {time.strftime('%Y-%m-%d %H%M%S')} {n}.yaml")
        n += 1
    return to


# ------------------------------------------------------------------ last choice on this computer, not on the NAS
def last(root: Path) -> dict:
    """{'user': name, 'open': {setup: profile}, 'profiles': {setup: {user: profile}},
    'quests': {user: [the quests that are not new to them]},
    'windows': {user: {window that belongs to no profile: its place (gui/detach.py)}}}"""
    try:
        data = json.loads((root / "this_computer.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    return {"user": str(data.get("user") or ""), **{k: dict(data.get(k) or {}) for k in ("open", "profiles", "quests", "windows")}}


def remember(root: Path, data: dict) -> None:
    try:
        root.mkdir(parents=True, exist_ok=True)
        write_text(root / "this_computer.json", json.dumps(data, indent=1, ensure_ascii=False), safe=False)
    except OSError:
        pass  # only the preselected lines of the next start


# ------------------------------------------------------------------ the NAS
def _of_lab() -> dict:
    """What holds for all setups: rigs/lab.yaml, and over it the lab's private settings."""
    return {**read_yaml(LAB_FILE), **read_yaml(private_file(LAB_FILE))}


def server() -> tuple[Path | None, bool]:
    """(folder on the NAS, whether it is only a dummy). A relative path is a folder of pyRIS on this computer: a dummy until the real
    one is known. None: the files stay on this computer."""
    text = str(_of_lab().get("user_folder") or "").strip()
    if not text:
        return None, False
    path = Path(text)
    return (path, False) if path.is_absolute() else (REPO_ROOT / path, True)


def _hash(data: bytes | None) -> str | None:
    return None if data is None else hashlib.sha256(data).hexdigest()


def _saved(data: bytes) -> str | None:
    """When this file was saved. None: it is damaged and must not replace another one."""
    try:
        got = yaml.safe_load(data.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError):
        return None
    return str(got.get("saved") or "") if isinstance(got, dict) else None


class Sync:
    """Keeps the files here and on the NAS the same."""

    def __init__(self, local: Path, server: Path, dummy: bool = False, say=lambda level, text: None):
        self.local, self.server, self.dummy, self.say = Path(local), Path(server), dummy, say
        self.error = ""  # why the NAS does not have what is here
        self.rounds = 0  # finished comparisons; more of them: the files here may have changed
        self.replaced: list[str] = []  # files that had been changed in both places
        self.taken_back: list[str] = []  # files that were changed here, but may only be read there
        self.refused: set[str] = set()  # users with files that the NAS does not accept
        self._index = self.local / "on_server.json"  # the server, and file -> its hash when both were the same
        self._lock = threading.Lock()
        self._wake, self._end, self._first, self._idle = (threading.Event() for _ in range(4))
        self._thread = None
        self._asked: set[str] = set()  # users whose folder on the NAS is known to be writable or not
        self.only_read: set[str] = set(self._kept("only_read", []))  # also while the NAS is away
        rights.may_only_read(self.local, self.only_read)

    # -------------------------------------------------------------- thread
    def start(self) -> None:
        self._wake.set()
        self._thread = threading.Thread(target=self._run, name="user profiles", daemon=True)
        self._thread.start()

    def changed(self) -> None:
        self._idle.clear()
        self._wake.set()

    def wait_first(self, seconds: float) -> bool:
        """For the first comparison after the start."""
        return self._first.wait(seconds)

    def close(self, seconds: float = 5) -> None:
        """At the end of the program. What is not on the NAS by then is copied at the next start."""
        if self._thread is not None and not self.error:
            self._idle.wait(seconds)
        self._end.set()
        self._wake.set()

    def _run(self) -> None:
        while True:
            self._wake.wait(AGAIN_S if self.error else LATER_S if self.refused else None)
            if self._end.is_set():
                return
            self._wake.clear()
            self.sync()
            self._first.set()
            if not self._wake.is_set():
                self._idle.set()

    # -------------------------------------------------------------- files
    @staticmethod
    def _files(root: Path, hidden: set | None = None) -> dict[str, bytes]:
        """hidden gets the users whose files may not even be read."""
        out = {}
        for user in root.iterdir() if root.is_dir() else ():
            try:
                if user.is_dir() and not check_name(user.name):
                    list(user.iterdir())  # glob() finds nothing in a folder that may not be read, and says nothing
                    for p in (user / USER_FILE, *files_of(user)):
                        try:
                            out[p.relative_to(root).as_posix()] = p.read_bytes()
                        except FileNotFoundError:
                            pass
            except PermissionError:
                if hidden is None:
                    raise
                hidden.add(user.name)
        return out

    _may_write = staticmethod(rights.may_write)

    def _ask(self, there: dict) -> None:
        """Which users on the NAS may this Windows account only read? Asked once, and again as long as it is so."""
        one = {rel.partition("/")[0]: rel for rel in there}
        for user, rel in one.items():
            if user not in self._asked or user in self.only_read:
                self._asked.add(user)
                (self.only_read.discard if self._may_write(self.server / rel) else self.only_read.add)(user)
        self.only_read &= set(one)
        rights.may_only_read(self.local, self.only_read)

    @staticmethod
    def _was_deleted(root: Path, rel: str, hash_: str) -> bool:
        user, _, own = rel.partition("/")
        gone = root / user / ".deleted" / own
        return any(_hash(p.read_bytes()) == hash_ for p in gone.parent.glob("*.yaml") if p.name.startswith(gone.stem + " "))

    def _kept(self, what: str, usual):
        try:
            known = json.loads(self._index.read_text(encoding="utf-8"))
            return type(usual)(known[what]) if known["server"] == str(self.server) else usual
        except (OSError, ValueError, KeyError, TypeError):
            return usual  # everything is compared anew

    def sync(self) -> bool:
        """Compare all files once. True: both places have the same."""
        with self._lock:
            before, index = self.error, self._kept("files", {})
            kept, read_before = dict(index), set(self.only_read)
            try:
                if self.dummy:
                    self.server.mkdir(parents=True, exist_ok=True)
                elif not self.server.is_dir():  # never made: a wrong path would look like a lab without users
                    raise RuntimeError(f"The folder {self.server} cannot be reached{help_for(self.server)}")
                hidden: set[str] = set()
                here, there = self._files(self.local), self._files(self.server, hidden)
                self._ask(there)
                self._each(here, there, hidden, index)
                self.error = ""
            except Exception as error:
                self.error = str(error) or type(error).__name__
            if index != kept or self.only_read != read_before or not self._index.exists():
                try:
                    self.local.mkdir(parents=True, exist_ok=True)
                    write_text(self._index, json.dumps({"server": str(self.server), "files": index, "only_read": sorted(self.only_read)}, indent=0, ensure_ascii=False), safe=False)
                except OSError:
                    pass  # compared anew next time
            self.rounds += 1
            if self.error and self.error != before:
                self.say("WARN", f"User profiles on the NAS: {self.error}. They are safe on this computer and are copied as soon as possible.")
            elif before and not self.error:
                self.say("INFO", "User profiles: the NAS is there again, all are copied")
            return not self.error

    def _each(self, here: dict, there: dict, hidden: set, index: dict) -> None:
        """What the NAS refuses for one user does not hold up the files of the others."""
        before, self.refused = self.refused, set()
        for rel in sorted({*here, *there}):
            user = rel.partition("/")[0]
            if user in hidden:
                continue
            try:
                (self._take if user in self.only_read else self._one)(rel, here.get(rel), there.get(rel), index)
            except PermissionError as error:
                if not str(error.filename or "").startswith(str(self.server)):
                    raise
                self.refused.add(user)
                self._asked.discard(user)
        if self.refused - before:
            self.say("WARN", f"User profiles: the file server does not let this Windows account write the folder of {', '.join(sorted(self.refused))}. "
                             "What is new there stays on this computer.")

    def _take(self, rel: str, here: bytes | None, there: bytes | None, index: dict) -> None:
        """Of a user whose folder on the NAS may only be read: what is there counts."""
        h, t = _hash(here), _hash(there)
        if h == t or there is None or _saved(there) is None:
            if there is None and here is not None and index.get(rel) == h and self._was_deleted(self.server, rel, h):
                self._move(self.local, rel, here)
                index.pop(rel, None)
            elif h == t:
                index[rel] = h
            return
        if here is not None and index.get(rel) != h:
            aside = _aside(self.local, ".replaced", rel)
            aside.parent.mkdir(parents=True, exist_ok=True)
            write_bytes(aside, here)
            self.taken_back.append(rel)
            self.say("WARN", f"User profiles: this Windows account may not change {rel} on the file server. What is there is used, the change is in {aside}")
        if _hash(self._read(self.local / rel)) != h:
            return self._wake.set()
        write_bytes(self.local / rel, there)
        index[rel] = t

    def _one(self, rel: str, here: bytes | None, there: bytes | None, index: dict) -> None:
        h, t, known = _hash(here), _hash(there), index.get(rel)
        if h == t:
            index[rel] = h
            return
        if here is None:
            if known == t and self._was_deleted(self.local, rel, t):  # deleted here while the NAS was away
                self._move(self.server, rel)
                index.pop(rel, None)
                return
            to_here = True
        elif there is None:
            if known == h and self._was_deleted(self.server, rel, h):  # deleted on another computer
                self._move(self.local, rel, here)
                index.pop(rel, None)
                return
            to_here = False
        else:
            to_here = known == h or (known != t and (_saved(there) or "") > (_saved(here) or ""))
        new, old, root = (there, here, self.local) if to_here else (here, there, self.server)
        if _saved(new) is None:
            if old is None or _saved(old) is None:
                return  # damaged in both places, or only there: left as it is
            new, old, root = old, new, self.server if to_here else self.local  # the good one repairs the damaged one
        if old is not None and known not in (h, t) or old is not None and _saved(old) is None:
            aside = _aside(self.local, ".replaced", rel)
            aside.parent.mkdir(parents=True, exist_ok=True)
            write_bytes(aside, old)
            self.replaced.append(rel)
            self.say("WARN", f"User profiles: {rel} was changed in two places. The one saved last is used, the other one is {aside}")
        if root is self.local and _hash(self._read(root / rel)) != h:
            return self._wake.set()  # saved here a moment ago: compared once more
        write_bytes(root / rel, new)
        index[rel] = _hash(new)

    @staticmethod
    def _read(file: Path) -> bytes | None:
        try:
            return file.read_bytes()
        except FileNotFoundError:
            return None

    def _move(self, root: Path, rel: str, as_read: bytes | None = None) -> None:
        if as_read is not None and self._read(root / rel) != as_read:
            return self._wake.set()
        to = _aside(root, ".deleted", rel)
        to.parent.mkdir(parents=True, exist_ok=True)
        replace(root / rel, to)


_sync: Sync | None = None


def start(say=lambda level, text: None) -> Sync | None:
    """Called once by the program. Nothing that is wrong with the NAS or its settings may stop it."""
    global _sync
    try:
        where, dummy = server()
    except (OSError, ValueError) as error:
        say("WARN", f"User profiles stay on this computer: {error}")
        return None
    if where is not None:
        _sync = Sync(LOCAL, where, dummy, say)
        _sync.start()
    return _sync


def changed() -> None:
    if _sync is not None:
        _sync.changed()


def finish() -> None:
    global _sync
    if _sync is not None:
        _sync.close()
        rights.may_only_read(_sync.local, ())
        _sync = None


def again(say=lambda level, text: None) -> None:
    """Another lab-config was chosen, which may name another folder."""
    finish()
    start(say)


def state() -> tuple[str, str]:
    """(kind, words) about the NAS, for the start window."""
    if _sync is None:
        return "warning", "Profiles are only on this computer: no folder on the NAS is entered."
    if _sync.error:
        return "warning", f"NAS not reached: the profiles of this computer are used and copied later. {_sync.error}"
    if _sync.dummy:
        return "warning", "Dummy folder in place of the NAS: profiles are only on this computer. The real folder is entered in lab-config."
    if not _sync.rounds:
        return "idle", "Asking the NAS for newer profiles. Those of this computer can be used meanwhile."
    if _sync.replaced:
        return "warning", (f"Changed on two computers: {', '.join(sorted(set(_sync.replaced)))}. The one saved last is used, the other one is in "
                           "the folder .replaced of the user.")
    if _sync.refused:
        return "warning", (f"Only on this computer: {', '.join(sorted(_sync.refused))}. The file server does not let this Windows account write there; "
                           "whoever looks after it can change that.")
    if _sync.taken_back:
        return "warning", (f"May only be read on the file server: {', '.join(sorted(set(_sync.taken_back)))}. What is there is used, your change is in the folder "
                           ".replaced of the user.")
    return "ok", "Profiles are the same as on the NAS."


def rounds() -> int:
    return _sync.rounds if _sync is not None else 0


def wait_first(seconds: float) -> None:
    if _sync is not None:
        _sync.wait_first(seconds)
