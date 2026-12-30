"""What the drivers of the stimuli for a participant have in common: drivers/person_screen/ and person_sound/. They are opened and used in the process that shows (show.py)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..device import Driver


class Painter:
    """Draws the picture into a framebuffer of a ModernGL context."""

    def __init__(self, context):
        from ..vr.device import Painter as Mouse
        from ..vr.glsl import translate
        text = Path(__file__).with_name("field.py").read_text(encoding="utf-8")
        self.program = context.program(vertex_shader=Mouse.VERTEX, fragment_shader=translate(text, "field.py"))
        self.triangle = context.vertex_array(self.program, [])
        self.world = Mouse(context)  # draws the virtual reality of the mice

    def draw(self, target, picture: dict) -> None:
        if "scene" in picture:
            self.world.draw(target, picture)
            return
        target.use()
        for name, value in picture.items():
            self.program[name].value = value
        self.program["size"].value = target.size
        self.triangle.render(vertices=3)


class PersonScreen(Driver):
    """A screen that takes each picture from here: show() returns when it was taken."""

    period_s = 1 / 60
    waits = True  # False: show() does not wait for the screen, the caller has to keep the time
    by_itself = False  # True: it gets the whole plan and shows it by its own clock (RunsItself)

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.label = self.title

    def open(self) -> str:
        raise NotImplementedError

    def show(self, picture: dict) -> None:
        raise NotImplementedError

    def close(self) -> None:
        """Can be called at any time."""


class RunsItself(PersonScreen):
    """A headset: it draws by itself, gives the sounds and tells what it has shown when. All times are time.perf_counter() of this computer."""

    by_itself = True
    LEAD_S = 3.0  # it gets the plan so long before the first trial

    def words(self) -> tuple[str, str]:
        """(kind, text) for the window: is somebody there?"""
        raise NotImplementedError

    def give(self, plan, starts_at: float) -> None:
        """RuntimeError if nobody wears it."""
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    def told(self) -> list[tuple]:
        """(number of the trial, when it was shown), or (number, when, name) for the events of the virtual reality, since the last call. Each once."""
        raise NotImplementedError

    def walked(self) -> list[list[float]]:
        """Where the head was with each picture, since the last call: walk.HEAD, with the time by time.perf_counter()."""
        return []

    def look(self) -> dict | None:
        """What one eye sees of the virtual reality just now, as values of its shader."""
        return None

    def address(self) -> dict:
        """What to enter in the headset: {"addresses": [...], "port": ..., "code": ...}"""
        return {}

    def do(self, what: str) -> str:
        """"cable" or "code", as pressed in the window. Returns words for it."""
        return ""


class PersonSound(Driver):
    """Sounds at planned times."""

    rate = 48000

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.label = self.title

    def open(self) -> str:
        raise NotImplementedError

    def give(self, sounds: list[tuple[int, float, np.ndarray]]) -> None:
        """(number of the trial, when it is to be heard by time.perf_counter(), float32 [samples x 2]), in the order of their times."""
        raise NotImplementedError

    def stop(self) -> None:
        """Silence at once."""
        raise NotImplementedError

    def told(self) -> list[tuple[int, float]]:
        """(number of the trial, when it left the sound card), since the last call."""
        raise NotImplementedError

    def problem(self) -> str:
        """What has gone wrong since the last call."""
        return ""

    def close(self) -> None:
        """Silence. Can be called at any time."""


def tone(hz: float, ms: float, amplitude: float, ramp_ms: float, rate: int) -> np.ndarray:
    """float32, with a cosine at both ends."""
    n = max(1, round(ms / 1000 * rate))
    y = np.sin(2 * np.pi * hz / rate * np.arange(n))
    k = min(n // 2, round(ramp_ms / 1000 * rate))
    if k:
        edge = np.sin(np.pi / 2 * np.arange(k) / k) ** 2
        y[:k] *= edge
        y[n - k:] *= edge[::-1]
    return (amplitude * y).astype(np.float32)


def sounds_of(plan, starts_at: float, rate: int, simulated: bool = False) -> list[tuple[int, float, np.ndarray]]:
    """All sounds of a plan. ValueError if one cannot be given at its level."""
    from .settings import amplitude
    s = plan.settings["sound"]
    pulse = s["pulse"] == "right"
    made = []
    for c in plan.conditions:
        a = tone(c["tone_hz"], c["tone_ms"], amplitude(c, s, simulated), s["ramp_ms"], rate) if c["tone_hz"] else np.zeros(0, np.float32)
        n = max(len(a), round(s["pulse_ms"] / 1000 * rate) if pulse else 0)
        both = np.zeros((n, 2), np.float32)
        both[:len(a), 0] = a
        both[:, 1] = both[:, 0]
        if pulse:
            both[:, 1] = np.arange(n) < round(s["pulse_ms"] / 1000 * rate)
        made.append(both)
    return [(k, starts_at + float(plan.begins[k]), made[w]) for k, w in enumerate(plan.which) if len(made[w])]
