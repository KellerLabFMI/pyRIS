"""PicoQuant PicoHarp 330: a box on USB 3 with 1 to 4 inputs, in steps of 1 ps. Its sync input has to
stay below 81 million pulses per second.

Each input has two kinds of trigger; the one at an edge is used here. CHECK with the unit: its flags (GetFlags), taken to be those of the MultiHarp.
"""

from ...engine.twophoton.flim.device import wires
from ..picoquant import PicoQuantUnit
from .multiharp150 import SLOPES


class PicoHarp330(PicoQuantUnit):
    driver, title = "picoharp330", "PicoQuant PicoHarp 330"
    prefix, names = "PH330", ("PH330Lib.dll", "libph330.so")
    most_sync_mhz = 81.0
    wiring = wires(*SLOPES)

    def _levels(self, used):
        self._call("SetSyncTrgMode", 0)  # 0: edge, 1: constant fraction
        for n in used:
            self._call("SetInputTrgMode", n, 0)
        super()._levels(used)
