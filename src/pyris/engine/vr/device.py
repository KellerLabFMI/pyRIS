"""What the drivers of the virtual reality have in common: drivers/vr_screen/, vr_position/ and vr_marker/.
They are opened and used in the process that draws (display.py)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..device import Driver
from .glsl import translate


class Painter:
    """Draws the picture into a framebuffer of a ModernGL context."""

    VERTEX = """#version 330
void main() {  // one triangle over the whole picture
    gl_Position = vec4(gl_VertexID == 1 ? 3.0 : -1.0, gl_VertexID == 2 ? 3.0 : -1.0, 0.0, 1.0);
}"""

    def __init__(self, context):
        self.context = context
        text = Path(__file__).with_name("scene.py").read_text(encoding="utf-8")
        self.program = context.program(vertex_shader=self.VERTEX, fragment_shader=translate(text, "scene.py"))
        self.triangle = context.vertex_array(self.program, [])
        self._small: dict = {}  # size: framebuffer of the copies

    def draw(self, target, picture: dict) -> None:
        target.use()
        for name, value in picture.items():
            self.program[name].value = value
        self.program["size"].value = target.size
        self.triangle.render(vertices=3)

    def copy(self, picture: dict, size: tuple) -> np.ndarray:
        """[height x width], grey values, first row on top. Only for the replica: reading it back takes time."""
        if size not in self._small:
            self._small[size] = self.context.simple_framebuffer(size, components=3)
        self.draw(self._small[size], picture)
        return np.frombuffer(self._small[size].read(components=3, alignment=1), np.uint8).reshape(size[1], size[0], 3)[::-1, :, 0]


class Screen(Driver):
    """The projector, or two displays. show() draws a picture and returns when it is taken."""

    period_s = 1 / 60  # time from picture to picture
    waits = True  # show() waits for the projector; False: the caller has to keep the time
    strict = True  # False: pictures at another rate than the screen's are accepted, to try the picture on any screen with simulated devices

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.label = self.title

    def open(self) -> str:
        """Returns its name, with size and rate."""
        raise NotImplementedError

    def show(self, picture: dict) -> None:
        raise NotImplementedError

    def close(self) -> None:
        """Can be called at any time."""


class PositionInput(Driver):
    """The visual flow signal of the VR controller."""

    def __init__(self, cfg: dict, lines=None, **_):
        """lines: [(input, terminal)], when one process reads the inputs of several setups (inputs.py). None: that of the settings."""
        self.cfg = cfg
        self.lines = lines or [(str(cfg["position"]["input"]), cfg["position"]["terminal"])]
        self.label = self.title

    def open(self) -> str:
        raise NotImplementedError

    def read(self) -> float:
        """Volts, now."""
        raise NotImplementedError

    def read_all(self) -> list[float]:
        """Volts of every line, now."""
        return [self.read()] * len(self.lines)

    def close(self) -> None:
        """Can be called at any time."""


class Marker(Driver):
    """Analog outputs that tell which stimulus is shown."""

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.lines = [str(x) for x in cfg["marker"]["lines"]]
        self.label = self.title

    def open(self) -> str:
        """All lines to 0 V."""
        raise NotImplementedError

    def write(self, volts: list[float]) -> None:
        """One value for each line."""
        raise NotImplementedError

    def close(self) -> None:
        """0 V. Can be called at any time."""
