"""Spine by me: what is around a mark in 3D, to turn with the mouse: as a hologram (`RoundView`), and beside it as solid shapes (`ModelView`), which `together` turns, zooms and
moves as one. Both are made and drawn in threads; the page stays quick."""

from __future__ import annotations

import numpy as np
from PySide6 import QtCore, QtGui

from ...engine.quests import look
from ...engine.quests.model import Model
from ...engine.twophoton import render, solid
from ...engine.twophoton.sideviews import ROUND
from .. import theme
from ..twophoton.stack_window import View, _Painter
from .board import SPAN

CLOSE = 1.1  # zoom at the start: what is seen is round
TILT = -40.0  # degrees at the start: seen from above and in front, with the dendrite from left to right


class _Round(View):
    """Asked for with `show_place`; it paints itself as soon as there is a picture."""

    failed = QtCore.Signal(str)
    _first = None  # how it is turned at first

    def __init__(self, painter):
        super().__init__()
        self.setMinimumSize(1, 1)
        self.painter = painter
        self._made = self._at = None  # what the scene is made of; z, y, x of the mark in µm
        self.plain = False  # without the four lines
        self._stale = False
        self.turned.connect(self.draw_again)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self._tick)

    def show_place(self, key, how, angle: float, at_um) -> None:
        """key: another one means another scene, which the thread loads as `how` says; its first part names the mark. angle: of the dendrite in the images. at_um: of the mark."""
        if self._made is None or key[0] != self._made[0]:  # another mark. After another choice for the same one it stays turned as it is
            c, s = np.cos(angle), np.sin(angle)
            self._first = render.turned(0, TILT) @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])
            self.reset()
            self.clear()
        self._at = np.array(at_um)
        if key != self._made:
            self._made = key
            self.painter.load(key, *how)
        self.draw_again()

    def reset(self) -> None:
        super().reset()
        if self._first is not None:
            self.zoom = CLOSE
            self.look(self._first)

    def draw_again(self) -> None:
        self._stale = True

    def showEvent(self, ev) -> None:
        super().showEvent(ev)
        self.timer.start()

    def hideEvent(self, ev) -> None:
        super().hideEvent(ev)
        self.timer.stop()

    def _tick(self) -> None:
        if self._stale and self._made is not None:
            self._stale = False
            self._ask()
        if self.painter.error:
            self.failed.emit(self.painter.error)
            self.painter.error = ""
        got = self.painter.take()
        if got is not None and got[-1][0] == self._made:  # not of the mark before
            self._show(*got)

    def close_painter(self) -> None:
        self.timer.stop()
        self.painter.close()


class RoundView(_Round):
    """The images themselves, seen through."""

    def __init__(self, contrast):
        super().__init__(_Painter(loads=lambda key, make: (key, *make()), draws=lambda loaded, turn, **how: render.draw(loaded[1], turn, {}, **how)))
        self.contrast = contrast
        contrast.changed.connect(self.draw_again)

    def _table(self) -> np.ndarray:
        """The colours and the contrast of all pictures of the page."""
        low, high = (float(v) for v in self.contrast.levels())
        colors = np.asarray(self.contrast.hist.getLookupTable(None, 256, False))[:, :3]
        share = np.clip((np.linspace(0, SPAN * look.WHITE, 256) - low) / max(high - low, 1), 0, 1)
        return colors[np.rint(share * (len(colors) - 1)).astype(int)].astype(np.uint8)

    def _ask(self) -> None:
        self.painter.draw(self.turn.copy(), table=self._table())

    def _show(self, picture, turn, _how, loaded) -> None:
        _, scene, corner = loaded
        self.um_per_px, self.extent, self.z_drawn = scene.cube_um, (scene.extent_um[2], scene.extent_um[1]), scene.z_drawn
        self.place = None if self.plain else render.place_of(scene, *(self._at - corner))
        self.set_picture(picture, turn)


class ModelView(_Round):
    """Dendrites and spines as solid shapes."""

    found = QtCore.Signal(int)  # so many dendrites are shown

    def __init__(self):
        super().__init__(_Painter(loads=self._load, draws=self._draw))
        self.extent = (2 * ROUND[1], 2 * ROUND[1])  # until the first one is there
        self._model = (None, None)  # of which mark, and it: only the thread uses it
        self.chosen = 0  # number of the spine that is asked about
        self.shifted.connect(self.draw_again)  # it is drawn as finely as the screen shows it

    def _load(self, key, views, at_um, short, spines):
        if self._model[0] != key[0]:
            self._model = key[0], Model(views, at_um)
        return key, self._model[1].solid(short, spines), self._model[1]

    @staticmethod
    def _draw(loaded, turn, **how):
        got = solid.draw(loaded[1], turn, flat=False, **how)
        return None if got is None else got[0]

    def show_place(self, key, how, angle: float, at_um) -> None:
        if self._made is None or key[0] != self._made[0]:
            self.found.emit(-1)
        super().show_place(key, how, angle, at_um)

    def _ask(self) -> None:
        size, px_um, middle = self.asked()
        kinds = {k: QtGui.QColor(c).getRgb()[:3] for k, c in zip(render.SURFACES, (theme.SET2[0], theme.SET2[3])) if k == render.SURFACES[0] or not self.plain}
        self.painter.draw(self.turn.copy(), colors=kinds, size=size, px_um=px_um, middle_um=middle, chosen=self.chosen, chosen_color=QtGui.QColor(theme.current().text).getRgb()[:3],
                          background=QtGui.QColor(theme.COLOR["image_background"]).getRgb()[:3])

    def _show(self, picture, turn, how, loaded) -> None:
        key, shapes, model = loaded
        extent = (float(shapes.extent_um[2]), float(shapes.extent_um[1]))
        if extent != self.extent:  # the first one was drawn for another size
            self.extent = extent
            self.draw_again()
        self.z_drawn = render.Z_DRAWN if key[1] else 1.0
        self.place = None if self.plain else model.place(self._at, key[1])
        self.found.emit(len(model.ways))
        self.set_picture(picture, turn, 1 / how["px_um"], how["middle_um"])


def together(*views) -> None:
    """Whichever is turned, zoomed or moved: the others follow."""
    def follow(one):
        for other in views:
            if other is one:
                continue
            if other.zoom != one.zoom or other.moved != one.moved:
                other.zoom, other.moved = one.zoom, QtCore.QPointF(one.moved)
                other.draw_again()
                other.update()
            if other.turn is not one.turn:
                other.turn = one.turn
                other.draw_again()
    for one in views:
        one.turned.connect(lambda one=one: follow(one))
        one.shifted.connect(lambda one=one: follow(one))
