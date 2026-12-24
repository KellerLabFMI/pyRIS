"""How exactly the pulses of a module are timed, and what that needs. The Stim page shows it, and what is not met refuses to be armed.

Two numbers are kept apart: the step, on which every edge within the pulses falls, and the delay from the start trigger or an event to the first pulse.
"""

from __future__ import annotations

from dataclasses import dataclass

FINE_US, COARSE_US = 10.0, 100.0  # steps that can be chosen where the board has a choice


@dataclass(frozen=True)
class Need:
    """One requirement."""
    words: str
    met: bool | None = None  # None: not known; the board has not been asked, or only a person can tell
    found: str = ""  # what there is, or what to do

    def __str__(self) -> str:
        return f"{self.words}: {self.found}" if self.found else f"{self.words}."


@dataclass(frozen=True)
class Precision:
    step_us: float
    choices: tuple = ()  # steps in µs that StimControl.set_step takes; empty: there is only this one
    after_start: str = ""  # delay from the start trigger to the pulses, in words
    after_event: str | None = ""  # delay from an event to the pulse, in words; empty: the module follows no events; None: not known yet
    needs: tuple[Need, ...] = ()
    limit: str = ""  # why it cannot be finer, or how it can
    tip: tuple[str, ...] = ()  # what to know about recording at such steps (engine/sampling.py)

    def refused(self) -> list[str]:
        """The requirements that are not met."""
        return [str(n) for n in self.needs if n.met is False]


@dataclass(frozen=True)
class BoardLimits:
    """What a board can do for pulses that its own clock times. 0 samples per second: not at all."""
    name: str
    digital_hz: float = 0.0  # port0, with a clock of its own that a trigger input can start
    analog_hz: float = 0.0
    digital_lines: int = 0
    analog_lines: int = 0
    inside: bool | None = None  # in a slot of the computer, and not at a cable (USB, network). None: not known


def in_words(us: float) -> str:
    """10 µs, 33.3 µs, 0.1 ms."""
    return f"{us / 1000:.3g} ms" if us >= 100 else f"{us:.3g} µs"


STIMULATOR = Need("A stimulator that follows each trigger", None, "its shortest trigger and its delay are in its manual, pyRIS does not know them.")
