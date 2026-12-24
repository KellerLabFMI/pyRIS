"""Two flat displays that meet in a V ahead of the animal, drawn as one picture over both: the left half is the left display.

One picture, so that both change at the same time. They have to stand side by side on the desktop of Windows, left and right as the animal sees
them, with the same resolution, rate and height. One number is enough if the graphics card already gives both as one wide screen.

Not yet run on displays. CHECK there: both change with the same picture, without a line that runs through them. If not, let the graphics card
join them into one screen.
"""

from __future__ import annotations

from ...engine.device import Wire
from .projector import Projector


class Displays(Projector):
    driver, title = "displays", "Two flat displays"
    wiring = (
        Wire("screen.left_monitor", "Number of the left display's screen", "number", hint="1 is the first screen of the PC; left as the animal sees it"),
        Wire("screen.right_monitor", "Number of the right display's screen", "number", needed=False, hint="Empty if both are one wide screen"),
        Wire("screen.flat.width_cm", "Width of one display (cm)", "number", hint="Of its visible part"),
        Wire("screen.flat.height_cm", "Height of one display (cm)", "number", hint="Of its visible part"),
        Wire("screen.flat.angle_deg", "Angle between the two (degrees)", "number"),
        Wire("screen.flat.distance_cm", "From the eye to the edge where they meet (cm)", "number"),
        Wire("screen.flat.eye_height_cm", "Height of the eye above the lower edge (cm)", "number"),
        Wire("screen.flat.gap_cm", "Not visible where they meet (cm)", "number", hint="Both frames together"),
    )

    def open(self) -> str:
        import glfw
        s = self.cfg["screen"]
        if not s["left_monitor"]:
            raise RuntimeError("the screen numbers of the displays are not entered (screen.left_monitor, screen.right_monitor).")
        numbers = [int(n) for n in (s["left_monitor"], s["right_monitor"]) if n]
        if len(set(numbers)) < len(numbers):
            raise RuntimeError("left and right are the same screen. If it is as wide as both displays, leave the right one empty.")
        self._glfw = glfw
        found = [self._screen(n) for n in numbers]
        places = [(*glfw.get_monitor_pos(m), glfw.get_video_mode(m)) for m, _ in found]
        x, y, mode = places[0]
        width, height = mode.size.width, mode.size.height
        if len(places) == 2:
            x2, y2, mode2 = places[1]
            if (mode2.size.width, mode2.size.height, mode2.refresh_rate) != (width, height, mode.refresh_rate):
                raise RuntimeError(f"the displays differ: {width} x {height} at {mode.refresh_rate} Hz, and {mode2.size.width} x "
                                   f"{mode2.size.height} at {mode2.refresh_rate} Hz. Set both to the same in Windows.")
            if (x2, y2) != (x + width, y):
                raise RuntimeError(f"screen {numbers[1]} is not directly to the right of screen {numbers[0]} on the desktop. Arrange them so in the "
                                   "display settings of Windows, with their upper edges in line, or exchange the two numbers.")
            width *= 2
        words = " and ".join(f"screen {n}" for n in numbers)
        one = found[0][0] if len(found) == 1 else None
        rate = self._window((width, height), mode, words, one, (x, y))
        self.label = f"{', '.join(name for _, name in found)}, {words}, {width} x {height} together at {rate:.1f} Hz"
        return self.label
