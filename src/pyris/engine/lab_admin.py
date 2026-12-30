"""What an admin of the lab does with a lab-config: look at what has changed, sign it, add and remove admins, and have this computer check it. No Qt.
The window is gui/lab_admin_dialog.py; on a command line it is `pyris --sign-lab-config FOLDER` and `pyris --check-lab-config FOLDER`, for a clone from GitHub."""

from __future__ import annotations

import dataclasses
from pathlib import Path

from . import config, lab_shared, lab_signing, lab_trust, rights
from .lab_signing import FILE, Admin, NotSigned, Signed
from .savefile import write_bytes


@dataclasses.dataclass(frozen=True)
class Look:
    """A lab-config as it was at one moment. Exactly this is signed, not what the files say later."""
    folder: Path
    files: dict  # name -> content
    before: Signed | None  # the last signature that is right
    changes: dict  # name -> what has changed since then
    problem: str  # why it is not signed as it is; empty: it is

    @property
    def admins(self) -> tuple[Admin, ...]:
        return self.before.admins if self.before else ()


def look(folder: Path, alone: bool = False) -> Look:
    """alone: what it says by itself, whatever this computer knows of its admins. May ask a server: call it in a thread, or with lab_shared.within."""
    folder = Path(folder)
    _, files = lab_shared._read(folder, {})
    if alone:
        signed = lab_signing.check(files, None)
        return Look(folder, files, signed, {}, "")
    try:
        trust = lab_trust.read()
    except lab_trust.Damaged:
        trust = None
    kept = [files_ for _, files_ in lab_trust.versions(lab_trust.USED, lab_trust.SIGNED_HERE)]
    admin_list = trust.admin_list if trust else None
    before = lab_signing.newest(files, [*kept, trust.files] if trust else kept, admin_list)
    try:
        problem = "" if lab_signing.check(files, before.admin_list if before else admin_list).data == before.data else "It is an older version."
    except NotSigned as error:
        problem = str(error)
    if trust:
        kept.append(trust.files)
    return Look(folder, files, before, lab_signing.changes(files, before, kept), problem)


def sign(seen: Look, password: str, admins: tuple[Admin, ...] | None = None, anew: bool = False, key_file: Path | None = None) -> Signed:
    """Sign what was seen. Only signed.json is written. ValueError if the password or the admin is a wrong one, or if a file was changed meanwhile."""
    me = lab_signing.my_admin(key_file)
    if me is None:
        raise ValueError("There is no key of an admin on this computer.")
    data = lab_signing.sign(seen.files, None if anew else seen.before, lab_signing.open_key(password, key_file), me, admins)
    write_bytes(seen.folder / "pyris" / FILE, data)
    files = {**seen.files, FILE: data}
    signed = lab_signing.check(files, None)
    lab_trust.keep(signed, files, lab_trust.SIGNED_HERE)
    if lab_shared._read(seen.folder, {})[1] != files:
        raise ValueError("A file was changed by somebody else at the same time. Look at the changes and sign again.")
    return signed


def to_trust(folder: Path) -> Look:
    """The lab-config that this computer is to trust from now on, and to take from this folder only. Whoever switches it on compares the fingerprint of its admins with that of another computer."""
    try:
        return look(lab_trust.real(folder), alone=True)
    except NotSigned as error:
        raise ValueError(f"An admin has to sign lab-config first. {error}") from None


def rights_there(folder: Path) -> tuple[str, str]:
    """(kind, words): who can write in the folder of lab-config, as far as this computer can see. May ask a server."""
    file = next((f for f in (folder / "pyris" / FILE, folder / "pyris" / "rigs" / "lab.yaml") if f.is_file()), None)
    try:
        who = rights.everybody_writes(folder / "pyris")
    except OSError as error:
        return "idle", f"The rights of the folder cannot be read from here: {error}"
    if who:
        return "warning", f"{who} can write in the folder of lab-config. Let only the admins write there."
    if file is not None and rights.may_write(file):
        return "idle", "Your account can write in the folder of lab-config. That is right only for an admin."
    return "ok", "Your account can only read the folder of lab-config."


# ------------------------------------------------------------------ on the command line
def _folder(given: str) -> Path:
    return Path(given) if given else config.private_source().parent


def check_here(given: str, say=print) -> int:
    """0: signed as it is; 1: not. For a person, or a check on GitHub, which knows no list of admins of its own and so shows the fingerprint."""
    try:
        seen = look(_folder(given))
    except (OSError, ValueError) as error:
        say(str(error))
        return 1
    if seen.problem:
        say(f"Not signed as it is: {seen.problem}")
        for name in seen.changes:
            say(f"  {name}")
        return 1
    say(f"Signed by {seen.before.by}, {seen.before.when}. Admins: {', '.join(a.name for a in seen.admins)}. Fingerprint: {lab_signing.fingerprint(seen.before.admin_list)}")
    return 0


def sign_here(given: str, say=print, ask=None) -> int:
    """Shows all that has changed, then asks for the password. Nothing can answer in place of a person."""
    import getpass
    import sys
    ask = ask or getpass.getpass
    try:
        seen = look(_folder(given))
        if not seen.problem:
            return check_here(given, say)
        me = lab_signing.my_admin()
        if me is None:
            say("There is no key of an admin on this computer. Make one in pyRIS: Choose lab-config, Admins.")
            return 1
        for name, words in seen.changes.items():
            say(f"\n=== {name}\n{words}")
        if ask is getpass.getpass and not sys.stdin.isatty():
            say("\nThe password has to be typed by the admin.")
            return 1
        password = ask(f"\nTo sign all of this as {me.name}, type the password of your key (nothing: leave it unsigned): ")
        if not password:
            say("Nothing was signed.")
            return 1
        signed = sign(seen, password)
    except (OSError, ValueError, EOFError) as error:
        say(str(error) or "Nothing was signed.")
        return 1
    say(f"Signed as {me.name}, {signed.when}. For a clone: commit and push pyris/{FILE}.")
    return 0
