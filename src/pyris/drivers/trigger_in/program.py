"""The start signal of the program whose page the behaviour camera is, without a wire: for a miniscope, which nothing starts from outside.

The miniscope's program says when the first image of each file came and when the recording ended, by the clock of this computer (MiniscopeEngine.start_signal).
That is known a little later than it happens, as with the trigger channel of the auxiliary recorder: the images of the camera wait in the memory until then.
Both are times of arrival over USB, so they differ from the exposures by a delay that is not known, usually some tens of ms.
"""

from __future__ import annotations

import time
from collections import deque

from ...engine.behaviour.device import TriggerIn
from ...engine.device import Need
from ..needs import program


class ProgramTriggerIn(TriggerIn):
    driver, title = "program", "Miniscope program on this computer"
    timed = True
    needs = (Need("A miniscope on this computer: tick it on the first page, or choose another start signal.", program("miniscope")),)
    SILENT_S = 3.0  # nobody waits longer for a program that says nothing
    SILENT = "the program of the miniscope does not answer"

    def open(self) -> str:
        if not self.cfg.get("_in_a_page"):
            raise RuntimeError("The recordings of a miniscope can only be the start signal where the behaviour camera is a page of its program")
        self.start()
        return self.label

    def start(self) -> None:
        self._changes, self._known, self._told = deque(), 0.0, time.perf_counter()

    def tell(self, changes, known: float) -> None:
        """From the program. changes: (time, high, was the change seen). known: there are no others up to this time."""
        self._changes.extend(changes)
        if known > self._known:
            self._known, self._told = known, time.perf_counter()

    def look(self) -> tuple[list, float, str, bool]:
        now, out = time.perf_counter(), []
        while self._changes and self._changes[0][0] <= self._known:
            out.append(self._changes.popleft())
        silent = now - self._told > self.SILENT_S
        return out, now if silent else self._known, self.SILENT if silent else "", False
