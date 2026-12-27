"""What the drivers of photon timing units (TCSPC) have in common: drivers/lifetime/.

They run in the mode that PicoQuant calls T3: each photon is a record of 32 bits with the number of the laser pulse before it, the time after that
pulse, and its input. A pulse on a marker input is a record in the same stream, so photons and lines have one clock.
"""

from __future__ import annotations

import numpy as np

from ...device import Wire
from ..devices import Device
from ..scan import RESONANT

MARKERS = 4  # inputs for them on every unit
EDGES = (("falling", "falls"), ("rising", "rises"))


def wires(*own) -> tuple:
    """What has to be entered for every real unit, and what only this one has."""
    return (
        Wire("lifetime.laser_mhz", "Pulses of the laser (MHz)", "number", start=True, hint="As its manual says; the unit measures the exact rate"),
        Wire("lifetime.inputs.*", "Input of the unit for this detector", "number", start=True, hint="1 is the first one. 0: this detector is not connected to the unit"),
        Wire("lifetime.line_marker", "Marker input with the line pulses", "number", start=True,
             hint="1 to 4: the same pulses, one for each line, that move the y galvo"),
        Wire("lifetime.frame_marker", "Marker input with a pulse at the start of each frame", "number", start=True, hint="0: none. It corrects a line pulse that was missed"),
        Wire("lifetime.marker_edge", "A marker begins when the voltage", "choice", options=EDGES, start=True),
        Wire("lifetime.sync_level_mv", "Trigger level of the laser pulses (mV)", "number", hint="Between the baseline and the peak of its photodiode"),
        Wire("lifetime.input_level_mv", "Trigger level of the photons (mV)", "number", hint="Below zero for a PMT: between its noise and its pulses"),
        *own,
        Wire("lifetime.serial", "Serial number of the unit", "serial", needed=False, hint="Only if there are several"),
        Wire("lifetime.library", "Folder or file of the maker's library", "file", needed=False, hint="Only if Windows does not find it"),
    )


class LifetimeUnit(Device):
    """open() gives resolution_ps, inputs and record_type; it does not measure yet. All methods are called in one thread."""

    mirrors = (RESONANT,)
    record_type = 0x00010307  # of the .ptu file
    model = serial = ""
    resolution_ps = 0.0  # of the time after the pulse
    divider = 1  # only every so many laser pulses are timed
    trouble: dict = {}  # what went wrong in this scan although it goes on: {name: words}

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d = cfg["lifetime"]

    @property
    def used(self) -> list:
        """Input of each detector, counted from 0; None: not connected."""
        return [int(n) - 1 if n else None for n in (list(self.d["inputs"]) + [0] * 8)[:len(self.cfg["channels"])]]

    def check(self) -> None:
        self.check_mirrors()
        used = [n for n in self.used if n is not None]
        if not used:
            raise RuntimeError("no detector is connected to it (lifetime.inputs)")
        if len(set(used)) < len(used) or min(used) < 0:
            raise RuntimeError("lifetime.inputs: each detector needs an input of its own, from 1 on")
        line, frame = int(self.d["line_marker"]), int(self.d["frame_marker"])
        if not 1 <= line <= MARKERS or not 0 <= frame <= MARKERS or line == frame:
            raise RuntimeError(f"lifetime.line_marker has to be 1 to {MARKERS}, and lifetime.frame_marker another one, or 0")
        if self.d["marker_edge"] not in dict(EDGES):
            raise RuntimeError("lifetime.marker_edge has to be falling or rising")

    def rates(self) -> dict:
        """{"sync": laser pulses per second, "inputs": [photons per second of each input]}. Also while it measures."""
        raise NotImplementedError

    def start(self, plan) -> None:
        """From now on every pulse and photon is kept in the unit until it is read."""
        raise NotImplementedError

    def read(self) -> np.ndarray:
        """The records that have come since (uint32), at once; empty if there are none. RuntimeError if some were lost: without them nobody knows
        to which line the later ones belong."""
        raise NotImplementedError

    def warnings(self) -> str:
        """What the unit itself finds wrong with its inputs, in words."""
        return ""

    def stop(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        try:
            if self.connected:
                self.stop()
        finally:
            super().close()
