"""One lab-config for all computers, in a folder on a file server. No Qt.

It is chosen in the start window, and this computer keeps the choice and a copy of the part for pyRIS (config.LAB_COPY). The folder on the server is the
original: what is entered in the copy is lost. Everything reads the copy, so nothing waits for the server later, least of all a recording.

The copy is brought up to date at the start of the program, before a setup is open, and never while something is recorded on this computer. If the server does
not answer, the copy stays as it is and is used. The server is only asked in a thread of its own, because an answer can take minutes.

Optional: on a computer where an administrator has switched it on (lab_trust.py), only a lab-config that is signed by an admin of the lab is taken over
(lab_signing.py), and only from the folder that the administrator has fixed: what an ordinary user can change, such as shared.json and LAB_CONFIG, does not
count then. Else the last signed version goes on being used, and the start window says so. There always is one, so this never keeps a setup from recording."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import yaml

from . import config, helpers, lab_signing, lab_trust
from .config import YAML_LOADER
from .savefile import read_bytes, write_bytes, write_text

START_S = 3.0  # as long the start of the program waits for the server
PRESSED_S = 15.0  # and somebody who has pressed a button
HOW_TO_MOVE = "To change it, enter the new folder, press Admins and then Renew on the page This computer. It needs the administrator password of the computer."
MOST_MB = 50  # of a lab-config. More: a wrong folder was chosen

_asked = None  # the _Ask of this start, until its answer is used
_state = ("", "")
_signed: lab_signing.Signed | None = None  # the version in use, if signatures are checked on this computer
_trouble = ""  # why they cannot be checked although they should


class _Ask:
    """The answer of the server, or nothing yet."""

    def __init__(self, do):
        self.answer = self.error = None
        self.done = threading.Event()
        threading.Thread(target=self._run, args=(do,), name="lab-config", daemon=True).start()

    def _run(self, do) -> None:
        try:
            self.answer = do()
        except Exception as error:  # raised where the answer is used
            self.error = error
        self.done.set()

    def result(self, seconds: float):
        if not self.done.wait(seconds):
            raise TimeoutError("The folder does not answer.")
        if self.error is not None:
            raise self.error
        return self.answer


def within(seconds: float, do):
    """do(), which may ask a server. TimeoutError if it takes longer."""
    return _Ask(do).result(seconds)


def original() -> Path:
    """The lab-config in which something is entered: that on the server, if one was chosen."""
    return config.private_source().parent


def original_file(file: Path) -> Path:
    """The file on the server whose copy this is."""
    return config.private_source() / file.relative_to(config.private_folder())


# ------------------------------------------------------------------ the copy
def _files(root: Path) -> dict:
    """Name -> (time, size) of all files in it."""
    def tell(error):
        raise error  # else a folder that cannot be read looks empty, and its copy would be deleted
    out = {}
    for folder, inside, names in os.walk(root, onerror=tell):
        inside[:] = [d for d in inside if not d.startswith(".")]
        for name in names:
            if not name.startswith(".") and not name.endswith(".tmp"):
                s = os.stat(os.path.join(folder, name))
                out[Path(folder, name).relative_to(root).as_posix()] = s.st_mtime_ns, s.st_size
    return out


def _has(folder: Path) -> bool:
    """Is it a lab-config?"""
    rigs = folder / "pyris" / "rigs"
    return (rigs / "lab.yaml").is_file() or any(rigs.glob("*/rig.yaml"))


def _read(folder: Path, known: dict) -> tuple[dict, dict]:
    """(all files, {name: content} of those that differ from the known ones). ValueError if it is no lab-config."""
    if not _has(folder):
        raise ValueError("There is no lab-config in this folder.")
    now = _files(folder / "pyris")
    if sum(size for _, size in now.values()) > MOST_MB * 1e6:
        raise ValueError(f"The folder pyris in it has more than {MOST_MB} MB. Is it the right folder?")
    return now, {name: read_bytes(folder / "pyris" / name) for name, about in now.items() if known.get(name) != about}


def _use(folder: str, now: dict, new: dict) -> None:
    """Bring the copy up to date with what was read."""
    if _signed:
        return _take(folder, new)
    copy, damaged = config.LAB_COPY / "pyris", []
    copy.mkdir(parents=True, exist_ok=True)
    for name, data in new.items():
        if name.endswith(".yaml"):
            try:
                if not isinstance(yaml.load(data.decode("utf-8"), Loader=YAML_LOADER) or {}, dict):
                    raise ValueError
            except (ValueError, yaml.YAMLError):  # half written, or spoiled: the last good one stays
                damaged.append(name)
                continue
        write_bytes(copy / name, data)
        os.utime(copy / name, ns=(now[name][0], now[name][0]))
    for name in _files(copy).keys() - now.keys():
        (copy / name).unlink()
    _remember(folder)
    if damaged:
        _tell("warning", f"lab-config: {', '.join(damaged)} cannot be read, so what it said before is used.\n{folder}")
    else:
        _tell("ok", f"lab-config is the same as in the common folder.\n{folder}")


def _remember(folder: str) -> None:
    write_text(config.LAB_COPY / "shared.json", json.dumps({"folder": folder, "read": time.time()}))
    config.shared_lab(again=True)


# ------------------------------------------------------------------ signatures, where they are switched on
def checked() -> bool:
    """Only what an admin of the lab has signed is used on this computer."""
    return _signed is not None


def signed() -> lab_signing.Signed | None:
    return _signed


def fixed() -> str:
    """The only folder of lab-config that this computer uses, where its administrator has fixed one."""
    return os.environ.get(config.FIXED, "")


def only_simulated(path: Path) -> str:
    """Why this settings file cannot be used with hardware, or an empty text. Where signatures are checked, that needs private settings, which only a setup in
    rigs/ has."""
    if not checked() or config.private_file(path) is not None:
        return ""
    return (f"This computer uses its hardware only with a lab-config that an admin has signed, and that does not speak for a settings file outside rigs/: {path}\n"
            "With --simulate it can be opened.")


def look_again() -> bool:
    """Before a setup is opened: is the signed version still as it was at the start? If not, it is put right. True: the settings may be others now. Quick,
    because only files of this computer are read, unless something has changed."""
    if not checked():
        return False
    try:
        if lab_signing.check(lab_trust.all_in(config.private_folder()), _signed.admin_list).data == _signed.data:
            return False
    except (OSError, lab_signing.NotSigned):
        pass
    start()
    return True


def _begin() -> None:
    """At the start: are signatures checked here, and what is the last signed version? Only files of this computer are read."""
    global _signed, _trouble
    os.environ.pop(config.SIGNED, None)
    os.environ.pop(config.FIXED, None)
    _signed, _trouble = None, ""
    try:
        if trust := lab_trust.read():
            _signed, folder = lab_trust.last_signed(trust)
            os.environ[config.SIGNED] = str(folder)
            if trust.folder:
                os.environ[config.FIXED] = trust.folder
    except (lab_trust.Damaged, OSError, ValueError) as error:  # no ordinary user can cause this, so it is no reason to keep a setup from recording
        _signed = None
        _trouble = ("The signature of lab-config cannot be checked on this computer, so lab-config is used unchecked. Switch the check on again: "
                    f"Choose lab-config, Admins.\n{error}")


def _take(folder: str, files: dict) -> None:
    """Use the lab-config that was read if an admin has signed it and it is not older than the present one. Else NotSigned, and all stays as it was."""
    global _signed
    new = lab_signing.check(files, _signed.admin_list)
    if new.data != _signed.data:
        if new.number <= _signed.number:
            raise lab_signing.NotSigned(f"It is an older version, of {new.when}.")
        os.environ[config.SIGNED] = str(lab_trust.keep(new, files))
        _signed = new
    if config.shared_lab() or folder != str(original()):  # not for a clone beside pyRIS, which nobody has chosen
        _remember(folder)  # also a fixed one: it is still the right one if the check is switched off
    elif fixed():
        (config.LAB_COPY / "shared.json").unlink(missing_ok=True)
    _tell("ok", f"lab-config is signed by {_signed.by}, {_signed.when}.\n{folder}")


def _not_signed(why: str) -> None:
    _tell("warning", f"lab-config was changed without the signature of an admin, so the last signed version is used: {_signed.by}, {_signed.when}.\n"
                     f"{original()}\n{why}")


def _tell(kind: str, words: str) -> None:
    global _state
    _state = kind, words


def _known() -> dict:
    copy = config.LAB_COPY / "pyris"
    return _files(copy) if copy.is_dir() else {}


# ------------------------------------------------------------------ what the program and its start window do
def start(seconds: float = START_S) -> None:
    """At the start of the program, before the setups are read. Nothing that is wrong with the server may stop it."""
    global _asked
    _asked = None
    _begin()
    folder = config.shared_lab() or (str(original()) if checked() else "")
    if not folder:
        return
    known = {} if checked() else _known()  # all of it is read, because all of it is checked
    _asked = _Ask(lambda: _read(Path(folder), known))
    _asked.done.wait(seconds)
    if not look():
        _not_reached("")


def look() -> bool:
    """Use the answer of the server if there is one by now. True: there was, so the settings may be new. Not while something is recorded."""
    global _asked
    if _asked is None or not _asked.done.is_set() or helpers.recording():
        return False
    ask, _asked = _asked, None
    try:
        if ask.error is not None:
            raise ask.error
        _use(config.shared_lab() or str(original()), *ask.answer)
    except lab_signing.NotSigned as error:
        _not_signed(str(error))
    except (OSError, ValueError) as error:
        _not_reached(str(error))
    return True


def _not_reached(why: str) -> None:
    if _signed:
        busy = helpers.recording()
        about = "the last signed version is used, because something is recorded on this computer" if busy else "it was not reached, so the last signed version is used"
        return _tell("idle" if busy else "warning", f"lab-config: {about}: {_signed.by}, {_signed.when}.\n{original()}\n{why}".strip())
    try:
        read = json.loads((config.LAB_COPY / "shared.json").read_text(encoding="utf-8"))["read"]
        when = time.strftime("%d %B %Y, %H:%M", time.localtime(read))
    except (OSError, ValueError, KeyError, TypeError):
        when = "before"
    if helpers.recording():
        return _tell("idle", f"lab-config: the copy of {when} is used, because something is recorded on this computer.\n{config.shared_lab()}")
    _tell("warning", f"lab-config was not reached: the copy of {when} is used.\n{config.shared_lab()}\n{why}".strip())


def state() -> tuple[str, str]:
    """(kind, words) for the start window."""
    if _trouble:
        return "warning", _trouble
    if checked():
        return _state if _state[0] else ("idle", f"lab-config: the last signed version is used, {_signed.by}, {_signed.when}.\n{original()}")
    if os.environ.get("LAB_CONFIG"):
        folder = config.private_folder().parent
        return ("idle", f"lab-config is in the folder that LAB_CONFIG names.\n{folder}") if config.private_folder().is_dir() else \
            ("warning", f"There is no lab-config in the folder that LAB_CONFIG names: only simulated devices.\n{folder}")
    if config.shared_lab():
        return _state if _state[0] else ("idle", f"lab-config: the copy on this computer is used.\n{config.shared_lab()}")
    if config.private_folder().is_dir():
        return "idle", f"lab-config is beside pyRIS, only for this computer.\n{config.private_folder().parent}"
    return "warning", "No lab-config yet, so only simulated devices: choose the folder of your lab, or make one."


def choose(folder: str, seconds: float = PRESSED_S) -> None:
    """Use this lab-config from now on. "": none, so again that beside pyRIS. OSError or ValueError, and all stays as it was, if there is none in it."""
    global _asked
    if helpers.recording():
        raise ValueError("Something is recorded on this computer. Try again afterwards.")
    folder = folder.strip()
    if fixed():
        if folder not in ("", fixed()) and within(seconds, lambda: lab_trust.real(Path(folder))) != Path(fixed()):
            raise ValueError(f"The folder of lab-config is fixed on this computer: {fixed()}\n{HOW_TO_MOVE}")
        folder = fixed()
    if not folder:
        (config.LAB_COPY / "shared.json").unlink(missing_ok=True)
        config.shared_lab(again=True)
        _asked = None
        _tell("", "")
        return start(seconds) if checked() else None
    if not Path(folder).is_absolute():
        raise ValueError("Enter the whole path, from the drive or the server on.")
    found = within(seconds, lambda: _read(Path(folder), {}))
    _asked = None
    try:
        _use(folder, *found)
    except lab_signing.NotSigned as error:
        raise ValueError(f"This computer uses only a lab-config that an admin has signed. {error}") from None


def write(file: Path, text: str, before: bytes | None) -> Path:
    """Write this private file (its place in the copy): the one on the server first, unless somebody has changed it since `before` was read."""
    to = original_file(file)
    if to == file:
        file.parent.mkdir(parents=True, exist_ok=True)
        return write_text(file, text)

    def put():
        if (read_bytes(to) if to.exists() else None) != before:
            raise ValueError(f"{to} was changed by somebody else at the same time. Save again.")
        write_bytes(to, text.encode("utf-8"))
        return to.stat().st_mtime_ns
    changed = within(PRESSED_S, put)
    if checked():  # the copy is the signed version, which stays as it is
        _tell("warning", f"lab-config was changed. It counts once an admin has signed it.\n{to}")
        return file
    write_bytes(file, text.encode("utf-8"))
    os.utime(file, ns=(changed, changed))
    return file
