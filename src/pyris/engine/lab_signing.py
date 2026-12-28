"""Signatures of a lab-config: who may change it, and whether what is there is what they signed. No Qt. Optional: a lab-config without one works as before.

The file pyris/signed.json of a lab-config has two things, each as a text with its signature:

  lists   every list of admins there ever was, the oldest first. Each is signed by an admin of the one before, the first by one of its own admins.
          So a computer that trusts one list can follow all changes made since, and nobody else can add to them.
  files   the SHA-256 of every file in pyris/, signed by an admin of the last list, and a number that grows with each signature (the time in s). A computer takes
          over no lower number than it has, so an older version cannot be put back in silence.

The signature is Ed25519, from the package cryptography. The key of an admin is in a file of their own, encrypted with a key made from their password (Argon2id and Fernet,
both from the same package and used as its documentation says). Which list a computer trusts is in lab_trust.py; when it is checked, in lab_shared.py.

Everybody can read a signed lab-config: it is not encrypted, and it is no place for passwords."""

from __future__ import annotations

import base64
import dataclasses
import difflib
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

FILE = "signed.json"  # in the folder pyris/ of a lab-config
CONTEXT = b"pyRIS lab-config 1\n"  # signed with every text, so that a signature made for something else never fits
TEXTS = (".yaml", ".yml", ".md", ".csv", ".txt", ".json")  # git may give them other line ends on Windows, which changes nothing in them
LEAST = 10  # letters of a password
KDF = {"iterations": 3, "lanes": 4, "memory_cost": 2 ** 17}  # Argon2id with 128 MB: about 0.3 s for each try


class NotSigned(ValueError):
    """This lab-config is not what an admin signed. The words say why."""


@dataclasses.dataclass(frozen=True)
class Admin:
    name: str
    key: str  # the public key, base64

    @property
    def line(self) -> str:
        """What a new admin sends to one who can add them. Not secret. In the form of OpenSSH."""
        from cryptography.hazmat.primitives import serialization as s
        return public(self.key).public_bytes(s.Encoding.OpenSSH, s.PublicFormat.OpenSSH).decode() + " " + self.name


@dataclasses.dataclass(frozen=True)
class Signed:
    """A lab-config whose signature is right."""
    number: int
    by: str  # name of the admin
    admins: tuple[Admin, ...]
    admin_list: str  # the text of the last list of admins
    data: bytes  # signed.json itself
    files: dict  # name -> SHA-256

    @property
    def when(self) -> str:
        return time.strftime("%d %B %Y, %H:%M", time.localtime(self.number))


# ------------------------------------------------------------------ keys
def public(key: str):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    return Ed25519PublicKey.from_public_bytes(base64.b64decode(key, validate=True))


def wrong_name(name: str) -> str:
    """What is wrong with the name of an admin, or an empty text."""
    return "" if re.fullmatch(r"\w[\w .'-]{0,59}", name) else "Use letters, digits, spaces and . ' - for the name, at most 60."


def wrong_password(password: str) -> str:
    return "" if len(password) >= LEAST else f"Use at least {LEAST} letters for the password. A few words in a row are good."


def admin_of(line: str) -> Admin:
    """From the line that a new admin has sent (Admin.line)."""
    from cryptography.exceptions import UnsupportedAlgorithm
    from cryptography.hazmat.primitives import serialization as s
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    kind, _, rest = line.strip().partition(" ")
    key, _, name = rest.strip().partition(" ")
    name = name.strip()
    try:
        found = s.load_ssh_public_key(f"{kind} {key}".encode())
        if not isinstance(found, Ed25519PublicKey):
            raise ValueError
    except (ValueError, UnsupportedAlgorithm):
        raise ValueError("This is not the line of an admin. It begins with ssh-ed25519 and ends with the name.") from None
    if problem := wrong_name(name):
        raise ValueError(problem)
    return Admin(name, base64.b64encode(found.public_bytes(s.Encoding.Raw, s.PublicFormat.Raw)).decode())


def key_file() -> Path:
    """Where the key of the person at this computer is, in their own folder."""
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home()) / "pyRIS" / "admin-key.json"
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "pyris" / "admin-key.json"


def _lock(password: str, salt: bytes):
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
    return Fernet(base64.urlsafe_b64encode(Argon2id(salt=salt, length=32, **KDF).derive(password.encode("utf-8"))))


def make_key(name: str, password: str, file: Path | None = None) -> Admin:
    """A new key in its file. An existing file is never replaced: without its key, nobody could sign as that admin any more."""
    from cryptography.hazmat.primitives import serialization as s
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    if problem := wrong_name(name) or wrong_password(password):
        raise ValueError(problem)
    file, key, salt = Path(file or key_file()), Ed25519PrivateKey.generate(), os.urandom(16)
    admin = Admin(name, base64.b64encode(key.public_key().public_bytes(s.Encoding.Raw, s.PublicFormat.Raw)).decode())
    encrypted_key = _lock(password, salt).encrypt(key.private_bytes(s.Encoding.Raw, s.PrivateFormat.Raw, s.NoEncryption()))
    text = json.dumps({"what": "Key of an admin of a pyRIS lab-config. Keep it to yourself, with a copy in a safe place.",
                       "name": name, "public": admin.key, "salt": base64.b64encode(salt).decode(), "key": encrypted_key.decode()}, indent=1, ensure_ascii=False)
    file.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            f.write(text)
    except FileExistsError:
        raise ValueError(f"There is already a key: {file}") from None
    return admin


def _key_data(file: Path | None) -> dict:
    file = Path(file or key_file())
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        if not all(isinstance(data[k], str) for k in ("name", "public", "salt", "key")):
            raise TypeError
        return data
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"This file is not the key of an admin: {file}") from None


def my_admin(file: Path | None = None) -> Admin | None:
    """Whose key is on this computer, without the password. None: there is none."""
    if not Path(file or key_file()).is_file():
        return None
    data = _key_data(file)
    return Admin(data["name"], data["public"])


def open_key(password: str, file: Path | None = None):
    """The key itself. ValueError if the password is another one."""
    from cryptography.fernet import InvalidToken
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    data = _key_data(file)
    try:
        return Ed25519PrivateKey.from_private_bytes(_lock(password, base64.b64decode(data["salt"])).decrypt(data["key"].encode()))
    except InvalidToken:
        raise ValueError("This is not the password of the key.") from None


# ------------------------------------------------------------------ checking
def digest(name: str, data: bytes) -> str:
    return hashlib.sha256(data.replace(b"\r\n", b"\n") if name.lower().endswith(TEXTS) else data).hexdigest()


def fingerprint(admin_list: str) -> str:
    """Of a list of admins, short enough to be compared by eye: the same on every computer that trusts this list."""
    text = hashlib.sha256(admin_list.encode()).hexdigest()[:20].upper()
    return " ".join(text[k:k + 4] for k in range(0, 20, 4))


def _text(doc: dict, admins: tuple[Admin, ...]) -> tuple[dict, str]:
    """(what is in this signed text, name of the admin who signed it)."""
    from cryptography.exceptions import InvalidSignature
    who = next((a for a in admins if a.key == doc["by"]), None)
    if who is None:
        raise NotSigned("It was signed by somebody who is not an admin.")
    try:
        public(who.key).verify(base64.b64decode(doc["signature"], validate=True), CONTEXT + doc["text"].encode("utf-8"))
    except InvalidSignature:
        raise NotSigned("Its signature is wrong.") from None
    return json.loads(doc["text"]), who.name


def _admins(text: str) -> tuple[int, tuple[Admin, ...]]:
    data = json.loads(text)
    admins = tuple(Admin(str(a["name"]), str(a["key"])) for a in data["admins"])
    if data["kind"] != "admins" or not admins:
        raise ValueError
    return int(data["version"]), admins


def list_of(admin_list: str) -> tuple[Admin, ...]:
    return _admins(admin_list)[1]


def statement(data: bytes, admin_list: str | None) -> Signed:
    """What signed.json says, with all its signatures checked, but not whether the files are still like that. admin_list: the list of admins that counts here;
    None: the first one in it, whoever made it."""
    try:
        return _statement(data, admin_list)
    except NotSigned:
        raise
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError):
        raise NotSigned("Its signature cannot be read.") from None


def _statement(data: bytes, admin_list: str | None) -> Signed:
    all_ = json.loads(data.decode("utf-8"))
    lists = all_["lists"]
    if admin_list is None:
        _text(lists[0], _admins(lists[0]["text"])[1])
        admin_list = lists[0]["text"]
    at = next((k for k, doc in enumerate(lists) if doc["text"] == admin_list), None)
    if at is None:
        raise NotSigned("Its list of admins is not the one that this computer knows, or an older one.")
    version, admins = _admins(admin_list)
    for doc in lists[at + 1:]:
        _text(doc, admins)  # by an admin of the list before
        newer, admins = _admins(doc["text"])
        if newer != version + 1:
            raise NotSigned("Its lists of admins do not follow each other.")
        version, admin_list = newer, doc["text"]
    what, by = _text(all_["files"], admins)
    if what["kind"] != "files":
        raise ValueError
    return Signed(int(what["number"]), by, admins, admin_list, data, {str(name): str(sha) for name, sha in what["files"].items()})


def check(files: dict, admin_list: str | None) -> Signed:
    """files: name -> content of everything in pyris/. NotSigned if an admin has not signed exactly these files."""
    if FILE not in files:
        raise NotSigned("It is not signed.")
    signed = statement(files[FILE], admin_list)
    now = {name: digest(name, content) for name, content in files.items() if name != FILE}
    if changed := [name for name in sorted({*signed.files, *now}) if signed.files.get(name) != now.get(name)]:
        more = f" and {len(changed) - 3} more" if len(changed) > 3 else ""
        raise NotSigned(f"Changed since an admin signed it: {', '.join(changed[:3])}{more}.")
    return signed


def newest(files: dict, kept, admin_list: str | None) -> Signed | None:
    """The last signature that is right: the one in there, or one of `kept` (other versions on this computer, the newest first), if somebody has spoiled the one
    in there or put an older one back. None: there is none. What an admin signs next is compared with this, never with an unchecked one."""
    found = []
    for version in (*kept, files):  # the versions on this computer first: what they say about the admins counts for the other one
        try:
            found.append(statement(version[FILE], admin_list))
            admin_list = admin_list or json.loads(version[FILE])["lists"][0]["text"]
        except (NotSigned, KeyError):
            pass
    return max(found, key=lambda s: s.number, default=None)


# ------------------------------------------------------------------ signing
def _doc(key, by: Admin, what: dict) -> dict:
    text = json.dumps(what, ensure_ascii=False, sort_keys=True)
    return {"text": text, "by": by.key, "signature": base64.b64encode(key.sign(CONTEXT + text.encode("utf-8"))).decode()}


def sign(files: dict, before: Signed | None, key, me: Admin, admins: tuple[Admin, ...] | None = None) -> bytes:
    """signed.json for exactly these files. before: the last signature (newest). None: the first one, or a new beginning because nobody has a key of the
    present list any more; every computer then has to be told by its administrator. admins: the new list, if it changes."""
    lists, version, present = [], 0, None
    if before is not None:
        lists, present = json.loads(before.data)["lists"], before.admins
        version = _admins(before.admin_list)[0]
        if me.key not in [a.key for a in present]:
            raise ValueError(f"{me.name} is not an admin of this lab-config. One of these has to add {me.name}: {', '.join(a.name for a in present)}.")
    admins = tuple(admins or present or (me,))
    if me.key not in [a.key for a in admins]:
        raise ValueError("You cannot take yourself out: another admin has to do it.")
    if len({a.key for a in admins}) < len(admins) or len({a.name.lower() for a in admins}) < len(admins):
        raise ValueError("Each admin needs a name and a key of their own.")
    if admins != present:
        lists.append(_doc(key, me, {"kind": "admins", "version": version + 1, "admins": [dataclasses.asdict(a) for a in admins]}))
    number = max(int(time.time()), before.number + 1 if before else 0)
    what = {"kind": "files", "number": number, "files": {n: digest(n, d) for n, d in sorted(files.items()) if n != FILE}}
    data = json.dumps({"lists": lists, "files": _doc(key, me, what)}, indent=1, ensure_ascii=False).encode("utf-8")
    check({**files, FILE: data}, lists[0]["text"])
    return data


# ------------------------------------------------------------------ what differs
def changes(files: dict, before: Signed | None, kept=()) -> dict[str, str]:
    """Name -> what has changed since the last signature, line by line. kept: other versions on this computer, whose contents are compared with."""
    was, out = before.files if before else {}, {}
    for name in sorted({*was, *files} - {FILE}):
        new = files.get(name)
        if new is not None and digest(name, new) == was.get(name):
            continue
        old = next((f[name] for f in kept if name in f and digest(name, f[name]) == was.get(name)), None) if name in was else b""
        out[name] = _words(old, new, name in was)
    return out


def _words(old: bytes | None, new: bytes | None, known: bool) -> str:
    head = "New file." if not known else "The file is gone." if new is None else "Changed."
    try:
        a, b = (None if d is None else d.decode("utf-8").splitlines() for d in (old, new or b""))
    except UnicodeDecodeError:
        return f"{head} It is not a text: {len(new or b'')} bytes."
    if a is None:
        return f"{head} What it said before is not on this computer, so this is all of it now:\n\n" + "\n".join(b)
    return head + "\n\n" + "\n".join(line for line in list(difflib.unified_diff(a, b, n=2, lineterm=""))[2:])
