"""The virtual reality of several setups on one computer in one window (rigs/<setup>/A, B, ...), see together_window.py.

Each is drawn in a process of its own (engine/vr/display.py), so that none can delay the pictures of another one.
"""

from __future__ import annotations

from ...engine.vr.engine import VREngine
from ..together_window import Tile, TogetherWindow
from .window import Picture, VRWindow


class _Tile(Tile):
    NUMBERS = ("Pictures", "Late", "Longest delay", "Shown")

    def make_view(self, engine):
        return Picture(engine)


class VRSceneUnitsWindow(TogetherWindow):
    TILE = _Tile
    BUTTONS = (("rec_btn", "Show", "play", "In every ticked setup that shows nothing: the stimulus that is chosen on its page"),
               ("stop_btn", "Stop", "stop", "Grey screens and marker outputs at 0 V in every ticked setup"))
    CLOSING = ("Virtual reality", "The screens then turn black.")

    def new_page(self, name: str, cfg: dict) -> VRWindow:
        return VRWindow(VREngine(cfg))
