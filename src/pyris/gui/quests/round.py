"""Spine by me: what is around a mark in 3D, to turn with the mouse. The scene is made and drawn in a thread; the page stays quick."""

from __future__ import annotations

import numpy as np
from PySide6 import QtCore

from ...engine.quests import look
from ...engine.twophoton import render
from ..twophoton.stack_window import View, _Painter
from .board import SPAN

CLOSE = 1.3  # zoom at the start: what is seen is round, and the picture wider than high
TILT = -40.0  # degrees at the start: seen from above and in front, with the dendrite from left to right


class RoundView(View):
    """Asked for with `show_place`; it paints itself as soon as there is a picture."""

    failed = QtCore.Signal(str)
    _first = None  # how it is turned at first

    def __init__(self, contrast):
        super().__init__()
        self.setMinimumSize(1, 1)
        self.setToolTip("Drag: turn. Right button: move. Wheel: zoom. Double click: back to the first view")
        self.contrast = contrast
        self.painter = _Painter(loads=lambda key, make: (key, *make()), draws=lambda loaded, turn, **how: (render.draw(loaded[1], turn, {}, **how), loaded))
        self._made = self._at = None  # what the scene is made of; z, y, x of the mark in µm
        self.plain = False  # without the four lines
        self._stale = False
        self.turned.connect(self.draw_again)
        contrast.changed.connect(self.draw_again)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self._tick)

    def show_place(self, key, make, angle: float, at_um) -> None:
        """key: another one means another scene, which `make` gives in the thread. angle: of the dendrite in the images. at_um: of the mark."""
        if self._made is None or key[0] != self._made[0]:  # another mark. After another choice for the same one it stays turned as it is
            c, s = np.cos(angle), np.sin(angle)
            self._first = render.turned(0, TILT) @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])
            self.reset()
            self.clear()
        self._at = np.array(at_um)
        if key != self._made:
            self._made = key
            self.painter.load(key, make)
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

    def _table(self) -> np.ndarray:
        """The colours and the contrast of all pictures of the page."""
        low, high = (float(v) for v in self.contrast.levels())
        colors = np.asarray(self.contrast.hist.getLookupTable(None, 256, False))[:, :3]
        share = np.clip((np.linspace(0, SPAN * look.WHITE, 256) - low) / max(high - low, 1), 0, 1)
        return colors[np.rint(share * (len(colors) - 1)).astype(int)].astype(np.uint8)

    def _tick(self) -> None:
        if self._stale and self._made is not None:
            self._stale = False
            self.painter.draw(self.turn.copy(), table=self._table())
        if self.painter.error:
            self.failed.emit(self.painter.error)
            self.painter.error = ""
        got = self.painter.take()
        if got is None or got[0][1][0] != self._made:  # of the mark before
            return
        picture, (_, scene, corner) = got[0]
        self.um_per_px, self.extent, self.z_drawn = scene.cube_um, (scene.extent_um[2], scene.extent_um[1]), scene.z_drawn
        self.place = None if self.plain else render.place_of(scene, *(self._at - corner))
        self.set_picture(picture, got[1])

    def close_painter(self) -> None:
        self.timer.stop()
        self.painter.close()
