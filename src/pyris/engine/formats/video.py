"""A video that no program of pyRIS has recorded, by itself: shown as one more behaviour camera (engine/human/pose.py), with the body parts of a result of DeepLabCut beside it."""

from __future__ import annotations

from pathlib import Path

from .other import File


def open_file(path) -> File:
    from ..human.pose import Movie
    Movie(path)
    return File(path).ready()


def signals_of(path, zero: float = 0.0) -> tuple[list, list]:
    from ..human.pose import Pose
    return [Pose(Path(path))], []
