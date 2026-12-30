"""Where a template of ROIs was put on an earlier recording of the same animal, to put it there again: the blood vessels of both mean images say how one lies on the other
(coregister.py). It is for a template that has no network, or whose network is not sure: an error that
somebody made when placing it is repeated here.

Each time a template is used, the mean image and its place are kept in data/placed_templates on this computer, a small file for each recording, MOST_EACH of an animal. A place that was
only carried over is not kept again: errors would add up from day to day.
"""

from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .. import coregister
from ..config import REPO_ROOT
from ..savefile import read_bytes, write_bytes
from . import template
from .own_making import small_enough

FOLDER = REPO_ROOT / "data" / "placed_templates"
ALIKE, AHEAD = 0.55, 0.25  # one of them has to be reached, beside what coregister.find asks: 3 of 670 pairs of different mice passed that by chance, turned by more than 100 degrees, none passes this,
# and all of 199 pairs of the same mouse do
MOST_EACH, MOST = 3, 500  # files of an animal, and of all
BRAIN = template.Template(("brain",), (((-1, 1), (1, 1), (0, -1)),), (("Lambda", (0.0, 0.0)),), 2.0)  # a unit is 1 mm, from lambda: any template with a place on the brain is carried by it


@dataclass(frozen=True)
class Before:
    """placed: as in template.py, but counted from the corner of the first pixel of the image, as in coregister.py."""
    image: np.ndarray
    base: str
    mouse: str
    title: str
    placed: np.ndarray
    brain: np.ndarray | None  # where BRAIN lies. None: the template has no place on the brain

    def fits(self, title: str, rois: template.Template) -> bool:
        return self._of(title, rois) is not None

    def _of(self, title: str, rois: template.Template) -> np.ndarray | None:
        if self.brain is not None and (there := template.carried(self.brain, BRAIN, rois)) is not None:
            return there
        return self.placed if title == self.title else None

    def on(self, image: np.ndarray, title: str, rois: template.Template, stop=lambda: False, step=lambda share: None) -> np.ndarray | None:
        """Where this template belongs on another image of the animal. None: the vessels do not say so clearly. Stopped as coregister.find."""
        small, by = small_enough(image)
        try:
            found = coregister.find(self.image, small, stop, step)
        except ValueError:  # there is nothing to be seen on one of them
            return None
        return coregister.after(self._of(title, rois), found.placed) * (*[by] * 4, 1) if found.good and (found.likeness >= ALIKE or found.ahead >= AHEAD) else None


def _plain(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9-]+", "-", name)[:60]


def _files(setup: str, mouse: str) -> list[Path]:
    """The newest first."""
    return sorted(FOLDER.glob(f"{_plain(setup)}~{_plain(mouse)}~*.npz"), key=lambda p: p.stat().st_mtime, reverse=True)


def keep(setup: str, mouse: str, base: str, image: np.ndarray, title: str, rois: template.Template, placed) -> None:
    """Not without the name of the animal, see of(). OSError: it could not be written."""
    if not mouse:
        return
    small, by = small_enough(image)
    low, high = float(small.min()), float(small.max())
    placed = np.asarray(placed, float) / (*[by] * 4, 1)
    brain = template.carried(placed, rois, BRAIN)
    about = {"base": base, "mouse": mouse, "title": title, "placed": placed.tolist(), "brain": None if brain is None else brain.tolist()}
    data = io.BytesIO()
    np.savez_compressed(data, image=np.rint((small - low) * 65535 / max(high - low, 1e-6)).astype(np.uint16), about=np.frombuffer(json.dumps(about).encode(), np.uint8))
    write_bytes(FOLDER / f"{_plain(setup)}~{_plain(mouse)}~{_plain(base)}.npz", data.getvalue())
    for old in [*_files(setup, mouse)[MOST_EACH:], *sorted(FOLDER.glob("*.npz"), key=lambda p: p.stat().st_mtime, reverse=True)[MOST:]]:
        old.unlink(missing_ok=True)


def of(setup: str, mouse: str, title: str, rois: template.Template) -> list[Before]:
    """Those in which this template has a place, the newest first. None for a recording that does not name its animal: the vessels of two animals can look alike by chance, so they alone do not say that it is the same one."""
    out = []
    if not mouse:
        return out
    try:
        files = _files(setup, mouse)
    except OSError:
        return []
    for file in files[:MOST_EACH]:
        try:
            with np.load(io.BytesIO(read_bytes(file)), allow_pickle=False) as got:
                about, image = json.loads(got["about"].tobytes()), got["image"]
            b = Before(image, str(about["base"]), str(about["mouse"]), str(about["title"]), np.array(about["placed"], float), None if about["brain"] is None else np.array(about["brain"], float))
        except (OSError, ValueError, KeyError, TypeError, EOFError):  # damaged: as if it were not there
            continue
        if b.mouse == mouse and image.ndim == 2 and template.is_place(b.placed) and (b.brain is None or template.is_place(b.brain)) and b.fits(title, rois):
            out.append(b)
    return out
