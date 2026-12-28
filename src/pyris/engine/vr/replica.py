"""The replica of what is on the projector, and of what the animal sees, for the window of pyRIS.

A process of its own draws both, small, with the same shader and the same numbers as the process that draws for the animal (display.py). That one
only writes these numbers into memory with each picture. So neither the copies nor the window can delay a picture on the projector.
The process starts when somebody looks for the first time, rests while nobody looks, and goes after everything else on a busy computer.

It also lists the screens of the computer with their numbers, which are those of the drivers in drivers/vr_screen/.
"""

from __future__ import annotations

import json
import math
import multiprocessing as mp
import time

import numpy as np

from ..shutdown import end_process
from .device import Painter
from .noise import DOTS

EVERY_S = 0.04
LOOKED_S = 1.0  # so long after the last look it rests
SCREENS_S = 1.0  # from one look at the screens of the computer to the next
TEXT = 8000
NUMBERS = {"shape": 1, "oriented": 4, "centre": 2, "ring": 2, "turn": 1, "display": 4, "vee": 2, "background": 1, "scene": 1, "blank": 1, "position": 1,
           "tunnel": 4, "grating": 4, "same_over_height": 1, "patch_at": 3, "pose": 2, "course": 4, "patch_wall": 4, "patch_along": 3,  # of the shader: how many numbers each has
           "flat_screen": 3, "eye": 3, "tangents": 4, "turned": 9, "away": 1, "gamma": 1, "fixation": 4, "sensor": 3, "sensor_on": 1,  # for a person
           "spots": 3 + 3 * DOTS}  # of the sparse noise, for the Painter (noise.packed)
WHOLE = ("shape", "scene", "same_over_height")
SIZES = {"ring": {"projector": (320, 240), "animal": (600, 180)}, "flat": {"projector": (640, 200), "animal": (480, 200)},
         "person": {"person": (480, 270)}}  # width, height
LOOKS = {"ring": (150, -45, 45), "flat": (120, -50, 50), "person": (0, 0, 0)}  # degrees to each side, lowest, highest direction


class Values:
    """What the shader got for the newest picture. Written with every picture, in some microseconds and without a lock."""

    def __init__(self, ctx):
        self._numbers = ctx.Array("d", sum(NUMBERS.values()), lock=False)
        self._count = ctx.Value("q", 0, lock=False)  # odd: being written
        self._mine = [0.0] * sum(NUMBERS.values())

    def put(self, picture: dict) -> None:
        at = 0
        for name, n in NUMBERS.items():
            if name in picture:
                self._mine[at:at + n] = [float(picture[name])] if n == 1 else map(float, picture[name])
            at += n
        self._count.value += 1
        self._numbers[:] = self._mine
        self._count.value += 1

    def get(self) -> dict | None:
        """None: there is no picture yet."""
        for _ in range(100):
            before = self._count.value
            numbers = self._numbers[:]
            if before % 2 == 0 and before == self._count.value:
                break
        if not before:
            return None
        out, at = {}, 0
        for name, n in NUMBERS.items():
            out[name] = tuple(numbers[at:at + n]) if n > 1 else int(numbers[at]) if name in WHOLE else numbers[at]
            at += n
        return out


class _Memory:
    """Written by the process of the replica, except `looked`."""

    def __init__(self, ctx, shape: str):
        self.sizes = SIZES[shape]
        self.pictures = {v: ctx.Array("B", w * h, lock=False) for v, (w, h) in self.sizes.items()}
        self.drawn = ctx.Value("q", 0, lock=False)
        self.looked = ctx.Value("d", 0.0, lock=False)
        self.end = ctx.Value("b", 0, lock=False)
        self.words = {name: ctx.Array("c", TEXT, lock=False) for name in ("screens", "problem")}

    def say(self, name: str, text: str) -> None:
        self.words[name].value = text.encode("utf-8")[:TEXT - 1]

    def said(self, name: str) -> str:
        return self.words[name].value.decode("utf-8", "replace")


def run(shape: str, values: Values, memory: _Memory) -> None:
    """The whole life of the process."""
    from ..compression import _set_low_priority  # only this process needs it, not the window
    _set_low_priority()
    parent = mp.parent_process()
    try:
        painter, looks = _painter(memory), tuple(map(math.radians, LOOKS[shape]))
        listed = -math.inf
        while not memory.end.value and (parent is None or parent.is_alive()):
            began = time.perf_counter()
            if began - memory.looked.value < LOOKED_S:
                if began - listed > SCREENS_S:
                    listed = began
                    memory.say("screens", json.dumps(screens()))
                if painter is not None and (picture := values.get()) is not None:
                    for v in memory.sizes:
                        small = painter.copy({**picture, "view": int(v == "animal"), "looks": looks}, memory.sizes[v])
                        np.frombuffer(memory.pictures[v], np.uint8)[:] = small.ravel()
                    memory.drawn.value += 1
            time.sleep(max(0.005, EVERY_S - (time.perf_counter() - began)))
    except KeyboardInterrupt:
        pass


def _painter(memory):
    try:
        import moderngl
        return Painter(moderngl.create_standalone_context(require=330))
    except Exception as error:  # the projector may still work: it has a context of its own
        memory.say("problem", f"No replica, because there is no OpenGL 3.3 for it: {error}")
        return None


def screens() -> list[dict]:
    """The screens of this computer. [] if GLFW is not installed or there is none."""
    try:
        import glfw
        if not glfw.init():
            return []
        glfw.poll_events()  # sees what was plugged in
        out = []
        for m in glfw.get_monitors():
            name, mode = glfw.get_monitor_name(m), glfw.get_video_mode(m)
            out.append({"name": name.decode(errors="replace") if isinstance(name, bytes) else name, "width": mode.size.width,
                        "height": mode.size.height, "hz": mode.refresh_rate, "at": list(glfw.get_monitor_pos(m))})
        return out
    except Exception:
        return []


class Replica:
    """The part that the engine has."""

    def __init__(self, ctx, shape: str):
        self._ctx, self._shape = ctx, shape
        self.values, self._memory = Values(ctx), _Memory(ctx, shape)
        self.process = None
        self._over = False
        self._known: list = []

    def _look(self) -> None:
        self._memory.looked.value = time.perf_counter()
        if self.process is None and not self._over:
            self.process = self._ctx.Process(target=run, args=(self._shape, self.values, self._memory), name="pyRIS replica", daemon=True)
            self.process.start()

    def picture(self, view: str) -> np.ndarray | None:
        """[height x width], grey values, first row on top; None: there is none yet."""
        self._look()
        if not self._memory.drawn.value:
            return None
        w, h = self._memory.sizes[view]
        return np.frombuffer(self._memory.pictures[view], np.uint8).reshape(h, w).copy()

    @property
    def problem(self) -> str:
        if self.process is not None and not self.process.is_alive() and not self._over:
            return "The replica has stopped. The picture on the projector does not need it."
        return self._memory.said("problem")

    def screens(self) -> list[dict]:
        self._look()
        try:
            self._known = json.loads(self._memory.said("screens") or "[]")
        except ValueError:  # it was just being written
            pass
        return self._known

    def close(self) -> None:
        self._over = True
        if self.process is not None:
            self._memory.end.value = 1
            end_process(self.process, 5)
