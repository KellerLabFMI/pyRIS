"""The users of pyRIS and where their files are: on this computer, and on the NAS for all setups.

  users/<user>/user.yaml                what belongs to the user on every setup: the theme, own themes, the kind of checksum (checksums.py)
  users/<user>/<setup>/<profile>.yaml   what belongs to the user on one setup (profiles.py)
  users/.deleted, users/.replaced       what was deleted or replaced, to be put back by hand

The folder on the NAS has the same files. Which one it is says rigs/lab.yaml, and over it the lab's private settings; it is not a
setting of a setup, because the user is chosen before the setup. Everything is read and written on this computer. A thread keeps the
two folders the same, so nothing waits for the NAS and pyRIS opens without it.

If a file is not the same in both places, the one that was changed since they were the same wins. If both were changed, the one saved
last wins, and the other is kept in .replaced.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path

import yaml

from .config import DEFAULT_CONFIG_PATH, REPO_ROOT, private_file, read_yaml, setup_id, whole_setup
from .savefile import replace, write_bytes, write_text

LOCAL = REPO_ROOT / "users"
LAB_FILE = REPO_ROOT / "rigs" / "lab.yaml"
USER_FILE = "user.yaml"
AGAIN_S = 30  # until a NAS that did not answer is tried again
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
    return sorted((n for n in found if (root / n / USER_FILE).exists() or any((root / n).glob("*/*.yaml"))), key=str.lower)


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
    """A new user, or another choice of one. None: as it was, and so is everything else in the file."""
    problem = check_name(user)
    if problem:
        raise ValueError(problem)
    file = root / user / USER_FILE
    try:
        data = read_yaml(file)
    except ValueError:
        data = {}  # damaged: written anew
    data.update({k: v for k, v in (("theme", theme), ("checksum", checksum), ("themes", themes)) if v is not None})
    write(file, {"name": user, "saved": now(), "theme": data.get("theme") or "",
                 **{k: v for k, v in data.items() if k not in ("name", "saved", "theme") and v not in ("", None, {})}})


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
    to = _aside(root, ".deleted", file.relative_to(root).as_posix())
    to.parent.mkdir(parents=True, exist_ok=True)
    replace(file, to)
    changed()
    return to


def delete_user(user: str, root: Path) -> None:
    for file in [*(root / user).glob("*/*.yaml"), root / user / USER_FILE]:
        if file.exists():
            delete(file, root)


def _aside(root: Path, where: str, rel: str) -> Path:
    file = root / where / rel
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
def server() -> tuple[Path | None, bool]:
    """(folder on the NAS, whether it is only a dummy). A relative path is a folder of pyRIS on this computer: a dummy until the real
    one is known. None: the files stay on this computer."""
    text = str({**read_yaml(LAB_FILE), **read_yaml(private_file(LAB_FILE))}.get("user_folder") or "").strip()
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
        self._index = self.local / "on_server.json"  # the server, and file -> its hash when both were the same
        self._lock = threading.Lock()
        self._wake, self._end, self._first, self._idle = (threading.Event() for _ in range(4))
        self._thread = None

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
            self._wake.wait(AGAIN_S if self.error else None)
            if self._end.is_set():
                return
            self._wake.clear()
            self.sync()
            self._first.set()
            if not self._wake.is_set():
                self._idle.set()

    # -------------------------------------------------------------- files
    @staticmethod
    def _files(root: Path) -> dict[str, bytes]:
        out = {}
        for user in root.iterdir() if root.is_dir() else ():
            if user.is_dir() and not check_name(user.name):
                for p in (user / USER_FILE, *user.glob("*/*.yaml")):
                    try:
                        out[p.relative_to(root).as_posix()] = p.read_bytes()
                    except FileNotFoundError:
                        pass
        return out

    @staticmethod
    def _was_deleted(root: Path, rel: str, hash_: str) -> bool:
        gone = root / ".deleted" / rel
        return any(_hash(p.read_bytes()) == hash_ for p in gone.parent.glob("*.yaml") if p.name.startswith(gone.stem + " "))

    def _load(self) -> dict:
        try:
            known = json.loads(self._index.read_text(encoding="utf-8"))
            return dict(known["files"]) if known["server"] == str(self.server) else {}
        except (OSError, ValueError, KeyError, TypeError):
            return {}  # everything is compared anew

    def sync(self) -> bool:
        """Compare all files once. True: both places have the same."""
        with self._lock:
            before, index = self.error, self._load()
            kept = dict(index)
            try:
                if self.dummy:
                    self.server.mkdir(parents=True, exist_ok=True)
                elif not self.server.is_dir():  # never made: a wrong path would look like a lab without users
                    raise RuntimeError(f"The folder {self.server} cannot be reached")
                here, there = self._files(self.local), self._files(self.server)
                for rel in sorted({*here, *there}):
                    self._one(rel, here.get(rel), there.get(rel), index)
                self.error = ""
            except Exception as error:
                self.error = str(error) or type(error).__name__
            if index != kept or not self._index.exists():
                try:
                    self.local.mkdir(parents=True, exist_ok=True)
                    write_text(self._index, json.dumps({"server": str(self.server), "files": index}, indent=0, ensure_ascii=False), safe=False)
                except OSError:
                    pass  # compared anew next time
            self.rounds += 1
            if self.error and self.error != before:
                self.say("WARN", f"User profiles on the NAS: {self.error}. They are safe on this computer and are copied as soon as possible.")
            elif before and not self.error:
                self.say("INFO", "User profiles: the NAS is there again, all are copied")
            return not self.error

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
                           "users/.replaced.")
    return "ok", "Profiles are the same as on the NAS."


def rounds() -> int:
    return _sync.rounds if _sync is not None else 0


def wait_first(seconds: float) -> None:
    if _sync is not None:
        _sync.wait_first(seconds)
