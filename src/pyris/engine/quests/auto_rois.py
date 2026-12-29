"""ROIs for a widefield recording: a template of ROIs (template.py) that a network lays on the mean image, or the user by hand.

The networks come from the quests "Place a template" of the lab (own.py): what people have placed there teaches one, and from then on it can be used here. A template that
comes with pyRIS, or a file, has no network and is placed by hand.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .. import brainmap
from ..coregister import Stopped
from . import networks, own, placing, recipe, template
from .own_making import in_bytes, small_enough

AREAS = "Allen areas"
CORNER = np.array([0, 0, 0.5, 0.5, 0])  # a template counts from the middle of the first pixel, a recording (and coregister.py) from its corner


@dataclass(frozen=True)
class Choice:
    title: str
    file: Path | None = None  # with its ROIs, if it is of no quest
    quest: own.Quest | None = None
    trained: bool = False  # there is a network for it
    of_areas: bool = False  # the areas of the cortex, from the map in the lab's private settings

    def rois(self) -> template.Template:
        """ValueError, OSError: why it cannot be used."""
        if self.of_areas:
            return _areas()
        return self.quest.rois if self.quest else template.read(self.file)

    def start(self, shape) -> np.ndarray:
        """Where it lies before anybody has moved it, as found() gives it."""
        return self.rois().start(*shape, self.quest.px_um if self.quest else 0.0) + CORNER


def ready() -> list[Choice]:
    return [Choice(title, file) for title, file in recipe.ready().items()] + ([Choice(AREAS, of_areas=True)] if has_areas() else [])


def has_areas() -> bool:
    """This computer has the lab's map of the areas and their names. They are not part of pyRIS: the terms of the Allen Institute do not fit its licence."""
    folder = brainmap.map_folder()
    return all((folder / name).is_file() for name in ("cortex_outlines.csv", "regions_grid.csv"))


def _areas() -> template.Template:
    marks = [("Lambda", [(0.0, 0.0)]), *((name, [(0.0, -mm)]) for name, mm in brainmap.SECOND.values())]
    return template.made([(name, line * (1, -1)) for name, line in brainmap.named_areas().rois()] + marks, 1.0)


def of_lab(folder, here=networks.COPIES) -> list[Choice]:
    """Those of its quests, first the ones that have a network. OSError: the shared folder does not answer, so never in the thread of a window."""
    quests = [q for q in own.all_of(folder)[0].values() if q.kind == "place" and q.template]
    out = [Choice(q.title, quest=q, trained=bool(networks.newest(folder, q.game) or networks.at_hand(here, q.game))) for q in quests]
    return sorted(out, key=lambda c: (not c.trained, c.title.lower()))


def _network(folder, game: str, stop, here):
    try:
        found = networks.fetch(folder, game, here, stop) if folder else None
    except InterruptedError:
        raise Stopped("a recording has started") from None
    except OSError:  # the folder is away: the copy on this computer
        found = None
    return found[0] if found else networks.at_hand(here, game)


def find(image: np.ndarray, choice: Choice, folder, stop=lambda: False, here=networks.COPIES) -> placing.Found:
    """image: the mean of the recording. The place is given in its pixels, counted from the corner of the first one. Stopped, or RuntimeError: there is no network that can be used."""
    file = _network(folder, choice.quest.game, stop, here) if choice.quest else None
    if file is None:
        raise RuntimeError("There is no network for this template yet. Place it by hand")
    if stop():
        raise Stopped("a recording has started")
    small, by = small_enough(image)
    found = placing.Network(file, 2)(in_bytes(small))
    return placing.Found(on_recording(found.placed, by), found.off, found.good)


def on_recording(placed, by: float = 1.0) -> np.ndarray:
    """placed as in template.py, on an image in which by x by pixels were made one."""
    p = np.array(placed, float) + CORNER
    p[:4] *= by
    return p


def regions(rois: template.Template, lies) -> list:
    """Its ROIs as playback.Region, on the image of the first channel."""
    return rois.regions(np.asarray(lies, float) - CORNER)
