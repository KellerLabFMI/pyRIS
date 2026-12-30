"""What the drivers of the virtual reality have in common: drivers/vr_screen/, vr_position/ and vr_marker/.
They are opened and used in the process that draws (display.py)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..device import Driver
from .glsl import translate
from .noise import SIDE, pixels
from .settings import analog_lines, digital_lines, inputs
from .stimuli import NOISE


def patterns() -> dict:
    """The pictures on the walls of the 2D tunnel and the LFM tunnel, out of the old programs (patterns.npz), first row at the floor, the empty one for the sparse noise,
    and the calibration image (calibration.npz, made by tools/calibration_image.py).
    name: (grey values [height x width], or [layers x height x width], (does it repeat along the width, along the height))."""
    with np.load(Path(__file__).with_name("calibration.npz")) as f:
        calibration = f["image"]
    with np.load(Path(__file__).with_name("patterns.npz")) as f:
        blocks = np.repeat(np.unpackbits(f["lfm"], axis=2), 16, axis=1) * np.uint8(255)  # sharp edges also between two rows
        return {"dots": (np.unpackbits(f["dots"], axis=1) * np.uint8(255), (True, False)), "stripes": (f["stripes"][None], (True, True)),
                "target_dashes": (np.unpackbits(f["target"], axis=1) * np.uint8(255), (True, True)), "blocks": (blocks, (False, False)), "noise": (np.zeros((SIDE, SIDE), np.uint8), (False, False)),
                "calibration": (calibration, (True, False))}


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
        self.textures = self._patterns(context)
        for unit, (name, texture) in enumerate(self.textures.items()):
            texture.use(unit)
            self.program[name].value = unit
        self._spots: tuple = ()  # what is on the picture of the sparse noise
        self._small: dict = {}  # size: framebuffer of the copies

    @staticmethod
    def _patterns(context) -> dict:
        out = {}
        for name, (p, repeats) in patterns().items():
            out[name] = t = (context.texture_array if p.ndim == 3 else context.texture)(p.shape[::-1], 1, p.tobytes(), alignment=1)
            t.repeat_x, t.repeat_y = repeats
            if name != "noise":
                t.build_mipmaps()
                t.filter = context.LINEAR_MIPMAP_LINEAR, context.LINEAR
        return out

    def draw(self, target, picture: dict) -> None:
        target.use()
        for name, value in picture.items():
            if name != "spots":
                self.program[name].value = value
            elif picture["scene"] == NOISE and value != self._spots:
                self.textures["noise"].write(pixels(value).tobytes(), alignment=1)
                self._spots = value
        self.program["size"].value = target.size
        self.triangle.render(vertices=3)

    def copy(self, picture: dict, size: tuple) -> np.ndarray:
        """[height x width], first row on top: green, which is the grey value of all that has no colour. Only for the replica: reading it back takes time."""
        if size not in self._small:
            self._small[size] = self.context.simple_framebuffer(size, components=3)
        self.draw(self._small[size], picture)
        return np.frombuffer(self._small[size].read(components=3, alignment=1), np.uint8).reshape(size[1], size[0], 3)[::-1, :, 1]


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
        """lines: [(input, terminal)], when one process reads the inputs of several setups (inputs.py). None: those of the settings."""
        self.cfg = cfg
        self.names = tuple(inputs(cfg))  # what the lines of the settings are for, see settings.inputs
        self.lines = lines or [(line, cfg["position"]["terminal"]) for line in inputs(cfg).values()]
        self.label = self.title

    def open(self) -> str:
        raise NotImplementedError

    def read(self) -> float:
        """Volts, now."""
        raise NotImplementedError

    def read_all(self) -> list[float]:
        """Volts of every line, now."""
        return [self.read()] * len(self.lines)

    def read_named(self, falling: bool = False) -> dict:
        """position, and if they are entered turn and trigger: volts, now. falling: the stimulus takes a falling voltage as forward, which only
        a simulated mouse has to know."""
        return dict(zip(self.names, self.read_all()))

    def close(self) -> None:
        """Can be called at any time."""


class Marker(Driver):
    """Analog outputs that tell what is shown, and digital ones: reward, ready for the next patch."""

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.lines, self.digital = analog_lines(cfg), digital_lines(cfg)
        self.label = self.title

    def open(self) -> str:
        """All lines to 0 V, the digital ones off."""
        raise NotImplementedError

    def write(self, volts: list[float]) -> None:
        """One value for each line."""
        raise NotImplementedError

    def switch(self, on: list[bool]) -> None:
        """One value for each digital line."""
        raise NotImplementedError

    def close(self) -> None:
        """0 V and off. Can be called at any time."""
