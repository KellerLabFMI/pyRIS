"""What every device driver has in common. The drivers are in pyris/drivers/."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass

WIRE_KINDS = {  # what a user enters for a device -> (an example, its form without the name of the board)
    "board": ("Dev1", r"[A-Za-z]\w*"),  # name of a board in NI MAX
    "do_timed": ("port0/line2", r"port0/line([12]?\d|3[01])"),  # played by the clock of the board, which only port0 can
    "do": ("port0/line2", r"port\d+/line\d+"),
    "di": ("port0/line0", r"port\d+/line\d+"),
    "ao": ("ao0", r"ao\d+"),
    "ai": ("ai0", r"ai\d+|_ao\d+_vs_aognd"),  # the second one: a channel inside the board, which reads an output back
    "terminal": ("PFI0", r"PFI\d+"),
    "counter": ("ctr0", r"ctr\d+"),
    "com": ("COM3", r"COM\d+|/dev/\w+"),
    "visa": ("USB0::0x046D::0xC077::NI-VISA-0::RAW", r"[^\s:]+(::[^\s:]+)+"),
    "serial": ("", r"[\w-]+"),
    "file": ("", r".+"),
    "number": ("", r""),
    "text": ("", r".+"),
    "choice": ("", r""),
}


@dataclass(frozen=True)
class Wire:
    """Something that only the person at the setup can know about a device: a line, a port, a serial number. The driver class lists
    them as `wiring`, and the window for a new setup asks for them (gui/rig_dialog.py). What is not entered stays empty; it is never guessed.

    path: its place in the rig file; * stands for every entry of a list or a section ("leds.*.do_line")
    needed: without it the setup cannot use its hardware; or a function of the settings
    applies: a function of the settings that says whether this setup has it at all
    start: the default of the engine is a sensible start value, which only has to be checked. Never for lines and ports
    full: with the name of the board (Dev1/ao0), because the driver does not add it. Without it: the line alone (ao0)
    gives: the board gives a signal at this terminal or counter. The other terminals are inputs"""

    path: str
    label: str
    kind: str
    needed: bool | Callable = True
    applies: Callable | None = None
    hint: str = ""
    options: tuple = ()  # of a choice: (value, words)
    start: bool = False
    full: bool = False
    gives: bool = False

    def __post_init__(self):
        if self.kind not in WIRE_KINDS:
            raise ValueError(f"{self.path}: there is no kind of wire called {self.kind!r}")

    @property
    def example(self) -> str:
        text = WIRE_KINDS[self.kind][0]
        return f"{'/' if self.kind == 'terminal' else ''}Dev1/{text}" if self.full else text

    def read(self, text: str):
        """The value for the rig file. ValueError with the reason if it cannot be one."""
        text = str(text).strip()
        if self.kind == "number":
            try:
                value = float(text.replace(",", "."))
            except ValueError:
                value = math.nan
            if not math.isfinite(value):
                raise ValueError(f"{text} is not a number.")
            return int(value) if value.is_integer() else value
        form = WIRE_KINDS[self.kind][1]
        if self.full:
            form = (r"/" if self.kind == "terminal" else r"/?") + r"[A-Za-z]\w*/" + form
        if not re.fullmatch(form, text, re.IGNORECASE):
            raise ValueError(f"It has the form {self.example}." if self.example else f"{text} cannot be used here.")
        return text


@dataclass(frozen=True)
class Need:
    """Something that a device needs from the rest of the setup: another device, a setting, a rate. The driver class lists them as `needs`; what all devices of a
    kind need is in drivers/needs.py. The window for a new setup shows what is missing.

    words: what is necessary, one sentence; or a function of the settings that gives it
    met: function(settings of this program, list of those of the other programs on this computer)
    kind: kind of device that would bring it, to say where to choose it
    applies: a function of the settings that says whether it is needed at all
    fix: (("board", "trigger_pulse_us"), 200, "Set 200 µs"): a setting that a button enters, and the words on the button"""

    words: str | Callable
    met: Callable
    kind: str = ""
    applies: Callable | None = None
    fix: tuple = ()


class Driver:
    driver = ""  # name used in devices/*.yaml and in the rig files
    title = ""  # name shown in the settings
    simulated = False
    wiring: tuple = ()  # of Wire: what has to be entered for this device
    needs: tuple = ()  # of Need: what other devices, settings or rates it needs, beside what its whole kind does
    note = ""  # what somebody has to know before anything is plugged in
    position_is: str | None = None  # of what moves: what its position is worth (follows.py). None: nobody has said it
    first_use = None  # engine.firstuse.Limit while pyRIS has never run a real one and its checklist is not done: what it refuses
    tell = None  # (text, level), given by the engine: what the driver finds out by itself, in any thread
    match = ""  # from the device definition: text that the device's own name must contain

    def check_identity(self, name: str) -> None:
        """To be called as soon as the device has said its name, before anything is set on it."""
        if self.match and self.match.lower() not in str(name).lower():
            raise RuntimeError(f"found {name!r}, not {self.match}")
