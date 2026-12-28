"""EEG files of all common amplifiers and programs, read with MNE-Python (engine/human/eeg.py). They have signals and markers, and no images."""

from __future__ import annotations

from pathlib import Path

from .other import File


def open_file(path) -> File:
    from ..human.eeg import check
    check(path)
    return File(path).ready()


def signals_of(path, zero: float = 0.0) -> tuple[list, list]:
    from ..human.eeg import Eeg
    return [Eeg(Path(path))], []
