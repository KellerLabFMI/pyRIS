"""A flat screen or a projector in front of a person: a window without a frame over the whole screen (GLFW), drawn with OpenGL 3.3 (ModernGL).

It keeps the resolution and the rate that the system has set for this screen. Not yet run on a screen in front of a person. CHECK there with a light sensor: how long after its
marker a picture is really there, and that this is always equally long.
"""

from __future__ import annotations

from ...engine.device import Wire
from ...engine.person.device import Painter, PersonScreen
from ..vr_screen.projector import Projector


class FlatScreen(Projector, PersonScreen):
    driver, title, simulated = "screen", "Flat screen or projector", False
    PAINTER = Painter
    wiring = (
        Wire("person_stimuli.screen.monitor", "Number of its screen", "number", hint="1 is the first screen of the PC. Not the one with the window of pyRIS"),
        Wire("person_stimuli.screen.width_cm", "Width of the picture (cm)", "number", hint="Measured on the screen"),
        Wire("person_stimuli.screen.height_cm", "Height of the picture (cm)", "number", hint="Measured on the screen"),
        Wire("person_stimuli.screen.distance_cm", "Viewing distance (cm)", "number", hint="From the eyes to the screen"),
    )

    def open(self) -> str:
        number = int(self.cfg["person_stimuli"]["screen"]["monitor"] or 0)
        if number < 1:
            raise RuntimeError("the number of the screen for the participant is not entered (Settings, Stimuli for a participant).")
        return self._whole(number)
