"""Neuropixels probes at a OneBox (USB 3): 1.0, and 2.0 with one or four shanks. The same library of imec and the same steps as with a PXIe basestation, see
neuropixels_pxi.py, also for what has to be checked with a real one.

"pyRIS start trigger in" goes to the SMA socket of the OneBox and is TTL1. Its twelve analog inputs are not recorded: they are sampled by another clock, at
30300.5 Hz, so they do not fit into the samples of the probe.
"""

from __future__ import annotations

from ...engine.device import Wire
from .. import neuropix as imec
from .neuropixels_pxi import NeuropixelsPxi

FIRST_SLOT = 16  # the library wants a number beyond those of a chassis for each OneBox


class NeuropixelsOneBox(NeuropixelsPxi):
    driver, title = "neuropixels_onebox", "Neuropixels, OneBox"
    source, stream = "OneBox", "Probe"
    platform, ports, what = imec.USB, 2, "OneBox"
    wiring = (Wire("neuropixels.basestation", "Serial number of the OneBox", "number", needed=False, hint="Only if there are several of them"),
              Wire("neuropixels.port", "Port of the probe at the OneBox", "number", needed=False, hint="1 or 2. Only if there are several probes"),
              Wire("neuropixels.dock", "Dock of the probe at the headstage", "number", needed=False, hint="1 or 2. Only if the headstage has two probes"))

    def _slot(self, number, others):
        if self.wish["basestation"] and str(number) != str(self.wish["basestation"]).strip():
            return None
        slot = FIRST_SLOT + others
        self.lib.call("mapBS", number, slot)
        return slot

    def _name(self, number, slot):
        return number

    def _free(self, slot):
        self.lib.call("unmapBS", slot)
