"""The focus lens in the head of a two-photon miniscope as fine z axis.

Its voltage comes from the board that moves the MEMS mirror, together with the samples of the scan, so this driver only says where the focus shall be
and hears when it is there (drivers/scanner/ni_mems.py, through the small array that the devices share). Nothing else moves it, and it has no play.

Not tried on hardware. CHECK on the first setup: the curve (lens.curve), with a slide with beads or a grid on a stage that is moved by known steps; and
that larger µm are deeper. A Thorlabs KPZ101 adds its external input to what is set in Kinesis: set 0 V there, and the external input on.
"""

import math
import time

from ...engine.device import Need, Wire
from ...engine.follows import ORDERED
from ...engine.twophoton import lens
from ...engine.twophoton.devices import WORLD, Stage
from ...engine.twophoton.scan import MEMS
from ..needs import free_output, moved_by


class FocusLens(Stage):
    driver, title = "focus_lens", "Focus lens of a miniscope"
    position_is = ORDERED
    can_be_lens = True
    needs = (Need("A MEMS mirror: the lens gets its voltage from the board that moves it.", moved_by(MEMS), "scanner"),
             Need("A free analog output on the board that moves the mirror. Both outputs of the chosen board are used by the mirror.", free_output, "digitizer"))
    wiring = (
        Wire("lens.lowest_v", "Lowest voltage at the input of the lens driver (V)", "number", start=True),
        Wire("lens.highest_v", "Highest voltage at the input of the lens driver (V)", "number", start=True),
    )
    WAIT_S = 20.0  # for the scanner, which is opened by another process at the same time

    def open(self):
        lo, hi = lens.reach(self.cfg)
        if self.world is None:
            raise RuntimeError("the focus lens works only together with the scanner")
        end = time.monotonic() + self.WAIT_S
        while not self._get("focus_live"):
            if time.monotonic() > end:
                raise RuntimeError("the scanner, which moves the lens, is not connected")
            time.sleep(0.05)
        self.label = f"focus lens, {lo:g} to {hi:g} µm"
        self.connected = True

    def _get(self, name):
        return float(self.world[WORLD.index(name)])

    def position(self):
        if not self._get("focus_live"):
            raise RuntimeError("the scanner, which moves the lens, is not connected")
        at = self._get("focus_at")
        end = time.monotonic() + 2
        while math.isnan(at) and time.monotonic() < end:  # a scan has just ended while it was on its way
            time.sleep(0.02)
            at = self._get("focus_at")
        return {"z_fine": at}

    def _move(self, target):
        lens.volts(self.cfg, target["z_fine"])
        self._tell(focus=target["z_fine"])

    def _stop(self):
        """A move is over before anybody could stop it: waits for its end."""
        end = time.monotonic() + 2
        while self._get("focus") != self._get("focus_at") and time.monotonic() < end:
            time.sleep(0.02)
