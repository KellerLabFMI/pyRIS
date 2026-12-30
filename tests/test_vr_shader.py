"""The translation of a shader from Python into GLSL (engine/vr/glsl.py). Its pictures are tested in test_vr.py and test_vr_flat.py."""

import re
from pathlib import Path

import numpy as np
import pytest

from pyris.engine.vr import glsl
from pyris.engine.vr.replica import NUMBERS
from test_vr import painter  # noqa: F401

SCENE = Path(glsl.__file__).with_name("scene.py")
HEAD = '"""About\nthis."""\n'


def value(painter, body, above=""):  # noqa: F811
    """What a shader with this main() gives for the red of its only pixel, 0 to 1."""
    import moderngl
    text = HEAD + above + "def main() -> vec4:\n" + "".join(f"    {line}\n" for line in body.splitlines())
    context = painter.context
    program = context.program(vertex_shader=painter.VERTEX, fragment_shader=glsl.translate(text))
    target = context.simple_framebuffer((1, 1), components=4, dtype="f4")
    target.use()
    context.vertex_array(program, []).render(moderngl.TRIANGLES, vertices=3)
    return float(np.frombuffer(target.read(components=4, dtype="f4"), np.float32)[0])


@pytest.mark.parametrize("body, expected", [
    ("return vec4(1.0 - (0.5 - 0.25))", 0.75),  # the order of the calculation is that of Python
    ("return vec4(1.0 - 0.5 - 0.25)", 0.25),
    ("return vec4(0.5 if 1.0 < 2.0 < 1.5 else 0.25)", 0.25),
    ("a: bool = True or False and False\nreturn vec4(0.5 if not (a and False) else 0.25)", 0.5),
    ("x: float = 0.0\nfor i in range(4):\n    if i == 1:\n        continue\n    if i == 3:\n        break\n    x += float(i) + 0.25\nreturn vec4(x / 4.0)", 0.625),
    ("x: float = 2.0\nif x < 1.0:\n    x = 0.1\nelif x < 3.0:\n    x = 0.2\nelse:\n    x = 0.3\nreturn vec4(x)", 0.2),
    ("x: vec2 = (vec2(0.1, 0.2), vec2(0.3, 0.4))[1]\nreturn vec4(x.y)", 0.4),
    ("v: vec2 = vec2(0.5, 0.25)\nv.x -= 0.25\nreturn vec4(v[0] * -1.0 + 1.0)", 0.75)])
def test_it_calculates_as_python_would(painter, body, expected):  # noqa: F811
    assert value(painter, body) == pytest.approx(expected, abs=1e-6)


def test_functions_and_constants(painter):  # noqa: F811
    above = 'HALF: float = 1.0 / 2.0\ndef f(a: float, n: int) -> float:\n    """Text."""\n    return a * HALF if n == 2 else 0.0\n'
    assert value(painter, "return vec4(f(0.5, 2))", above) == 0.25


@pytest.mark.parametrize("line", ["x = 2 ** 3", "x: float = 7 // 2", "x: float = 7 % 2", "while True: pass", "x: float", "a = b = 1.0", "return", "print(1, end='')",
                                  "x: list[float] = f()", "for x in y: pass", "for i in range(1, 4): pass", "x = [1.0, 2.0]", "x = v[0:2]", "pass",
                                  "x = 'text'", "def g() -> float: return 1.0"])
def test_what_it_cannot_translate_is_refused_with_its_line(line):
    with pytest.raises(SyntaxError, match=r"\(a\.py, line 5\)"):
        glsl.translate(HEAD + f"\ndef main() -> vec4:\n    {line}\n    return vec4(1.0)\n", "a.py")


@pytest.mark.parametrize("line", ["def f(a) -> float: return a", "def f(a: float): return a", "def f(a: float = 1.0) -> float: return a", "import math", "x = 1.0",
                                  "@g\ndef f() -> float: return 1.0"])
def test_what_cannot_stand_outside_a_function(line):
    with pytest.raises(SyntaxError, match=r"\(a\.py, line [34]\)"):
        glsl.translate(HEAD + line + "\n", "a.py")


def test_a_message_of_the_graphics_driver_names_the_line_of_python(painter):  # noqa: F811
    lines = glsl.translate(SCENE.read_text(encoding="utf-8")).splitlines()
    for n, line in enumerate(SCENE.read_text(encoding="utf-8").splitlines(), 1):
        if found := re.match(r"def (\w+)", line):
            assert f"{found[1]}(" in lines[n - 1]
    with pytest.raises(Exception, match=r"\b0[:(]5\b"):  # 0:5(...) of Mesa, 0(5) of NVIDIA
        value(painter, "x: float = 1.0\nreturn vec4(unknown)")


def test_the_scene_takes_what_the_program_sets_and_is_ordinary_python():
    from pyris.engine.vr import scene  # what it imports is there
    given = {name for name in scene.__annotations__ if name.islower()}
    pictures = {"dots", "stripes", "target_dashes", "blocks", "noise", "calibration"}  # made by the Painter, the noise from spots
    assert given == {*(set(NUMBERS) - {"spots"}), "size", "view", "looks", *pictures, "corner"}  # the last one only in a headset (engine/person/headset.html)
