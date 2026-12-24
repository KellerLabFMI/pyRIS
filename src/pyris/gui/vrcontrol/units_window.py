"""The VR controllers of several setups on one computer in one window (rigs/<setup>/A, B, ...), see together_window.py.

Each controller runs in a process of its own (engine/vrcontrol/process.py), so that none can disturb another one.
"""

from __future__ import annotations

from ...engine.vrcontrol.process import VRControlProcess
from .. import theme
from ..together_window import Tile, TogetherWindow
from .window import Signals, VRControlWindow


class _Tile(Tile):
    NUMBERS = ("Forward", "Perturbations", "Longest delay", "Playback")

    def __init__(self, name: str):
        super().__init__(name)
        self.animal = theme.Status()
        self.head.addWidget(self.animal)

    def make_view(self, engine):
        return Signals(engine, ("running", "visual_flow", "perturbation"))

    def update_from(self, win) -> None:
        super().update_from(win)
        self.animal.set(*win.animal_shown())


class VRUnitsWindow(TogetherWindow):
    TILE = _Tile
    BUTTONS = (("rec_btn", "Feedback", "arrow-clockwise", "In every ticked setup that is idle, what its animal runs moves its virtual reality.\n"
                                                          "Each has its own settings, on its page. Nothing is saved here."),
               ("live_btn", "Arm playback", "play", "Get the recording that is chosen on the page of each ticked setup ready. Each waits for its "
                                                    "own trigger"),
               ("stop_btn", "Stop", "stop", "The outputs of every ticked setup go to 0 V"))
    CLOSING = ("VR controller", "The virtual reality then stands still.")

    def new_page(self, name: str, cfg: dict) -> VRControlWindow:
        return VRControlWindow(VRControlProcess(cfg))
