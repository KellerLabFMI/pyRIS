"""Networks that were trained with the answers: <folder>/<game>/networks/<date>.onnx, and <date>.json with how good it is.

The computer that trains puts a network there only if it does better than the one before, in recordings that were kept out of the training
(tools/quests/). Its .json comes last: from then on it counts. Other files with the same name belong to it, as the .pth for the next training of
the cells.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

FOLDER = "networks"


def _about(file: Path) -> dict:
    try:
        got = json.loads(file.read_text(encoding="utf-8"))
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def all_of(folder, game: str, view: str = "") -> list[tuple[Path, dict]]:
    """[(network, what is known about it)], the newest last. view: of the body parts, one for each view of a camera."""
    try:
        files = sorted((Path(folder) / game / view / FOLDER).glob("*.json"), key=lambda f: f.name)
    except OSError:
        return []
    return [(f.with_suffix(".onnx"), about) for f in files if (about := _about(f)) and f.with_suffix(".onnx").is_file()]


def newest(folder, game: str, view: str = "") -> tuple[Path, dict] | None:
    found = all_of(folder, game, view)
    return found[-1] if found else None


def fetch(folder, game: str, to, view: str = "") -> tuple[Path, dict] | None:
    """The newest one, copied to this computer: a server that is away then stops nothing. May take long, so not in the thread of a window."""
    found = newest(folder, game, view)
    if found is None:
        return None
    file, about = found
    own = Path(to) / game / view / file.name
    if not own.is_file() or own.stat().st_size != file.stat().st_size:
        own.parent.mkdir(parents=True, exist_ok=True)
        part = own.with_name(own.name + ".tmp")
        shutil.copyfile(file, part)
        part.replace(own)
    return own, about


def here(to, game: str, view: str = "") -> Path | None:
    """The newest one that was copied to this computer."""
    files = sorted((Path(to) / game / view).glob("*.onnx"), key=lambda f: f.name)
    return files[-1] if files else None
