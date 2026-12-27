"""Checksums of recorded files: whether two are the same, byte for byte, and whether one is still what it was. No Qt.

  BLAKE3   the usual one: the fastest, also on old processors
  SHA-256  for those who want to check their files with other programs: Windows has it (certutil -hashfile <file> SHA256)
  BLAKE2b  of files from before 2026-12-27. Only read, never chosen

Which one is chosen by each user, for all setups (users.py). A checksum always stands under the name of its kind, in a note as in an NWB file, so every
file says how it can be checked: {"blake3": "af13..."}.
"""

from __future__ import annotations

import hashlib

USUAL = "blake3"
KINDS = {"blake3": "BLAKE3", "sha256": "SHA-256"}  # that can be chosen
PIECE = 16 * 1024 * 1024


def _blake3():
    from blake3 import blake3
    return blake3()


_NEW = {"blake3": _blake3, "sha256": hashlib.sha256, "blake2b": lambda: hashlib.blake2b(digest_size=20)}


def known(kind) -> str:
    """The kind, or the usual one if there is no such choice."""
    return kind if kind in KINDS else USUAL


def new(kind: str = USUAL):
    """With update() and hexdigest()."""
    return _NEW[kind]()


def of(path, kind: str = USUAL, between=lambda: None) -> str:
    """Of a file. between: called before each piece."""
    h = new(kind)
    with open(path, "rb") as f:
        while True:
            between()
            piece = f.read(PIECE)
            if not piece:
                return h.hexdigest()
            h.update(piece)


def told(about) -> tuple[str, str]:
    """Kind and checksum in a note about a file, or in the attributes of an NWB file. Two empty texts: there is none."""
    return next(((kind, str(about[kind])) for kind in _NEW if about.get(kind)), ("", ""))


def chosen(cfg: dict) -> str:
    """By the user of these settings."""
    from . import users
    user = str(cfg.get("_profile") or "").partition("/")[0]
    return known(users.checksum(user, users.folder(cfg.get("_path"))))
