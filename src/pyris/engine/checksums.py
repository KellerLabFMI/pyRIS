"""Checksums of recorded files: whether two are the same, byte for byte, and whether one is still what it was. No Qt.

  BLAKE3   the usual one: the fastest, also on old processors
  SHA-256  for those who want to check their files with other programs: Windows has it (certutil -hashfile <file> SHA256)
  both     each file has two, by two methods that have nothing in common
  BLAKE2b  of files from before 2026-12-27. Only read, never chosen

Which one is chosen by each user, for all setups (users.py). A checksum always stands under the name of its kind, in a note as in an NWB file, so every
file says how it can be checked: {"blake3": "af13..."}.
"""

from __future__ import annotations

import hashlib

USUAL = "blake3"
KINDS = {"blake3": "BLAKE3", "sha256": "SHA-256", "blake2b": "BLAKE2b"}
CHOICES = {"blake3": "BLAKE3", "sha256": "SHA-256", "both": "BLAKE3 and SHA-256"}
BOTH = ("blake3", "sha256")
PIECE = 16 * 1024 * 1024


def _blake3():
    from blake3 import blake3
    return blake3()


_NEW = {"blake3": _blake3, "sha256": hashlib.sha256, "blake2b": lambda: hashlib.blake2b(digest_size=20)}


def known(choice) -> str:
    """The choice, or the usual one if there is none such."""
    return choice if choice in CHOICES else USUAL


def kinds_of(choice) -> tuple[str, ...]:
    return BOTH if known(choice) == "both" else (known(choice),)


def new(kind: str = USUAL):
    """With update() and hexdigest()."""
    return _NEW[kind]()


class Several:
    """Of the same bytes, by several kinds at once: update(), then sums()."""

    def __init__(self, kinds):
        self._each = {kind: new(kind) for kind in kinds}

    def update(self, piece) -> None:
        for h in self._each.values():
            h.update(piece)

    def sums(self) -> dict[str, str]:
        return {kind: h.hexdigest() for kind, h in self._each.items()}


def all_of(path, kinds, between=lambda: None) -> dict[str, str]:
    """Of a file, which is read once. between: called before each piece."""
    h = Several(kinds)
    with open(path, "rb") as f:
        while True:
            between()
            piece = f.read(PIECE)
            if not piece:
                return h.sums()
            h.update(piece)


def of(path, kind: str = USUAL, between=lambda: None) -> str:
    return all_of(path, (kind,), between)[kind]


def told(about) -> dict[str, str]:
    """The checksums in a note about a file, or in the attributes of an NWB file."""
    return {kind: str(about[kind]) for kind in KINDS if about.get(kind)}


def chosen(cfg: dict) -> str:
    """By the user of these settings: one of CHOICES."""
    from . import users
    user = str(cfg.get("_profile") or "").partition("/")[0]
    return known(users.checksum(user, users.folder(cfg.get("_path"))))
