"""The modules of the Stim page that the ePhys engine gives itself: patch clamp, by its board and the amplifier.

Lines of TTL stimulators (ECT, TMS, opto) belong to the auxiliary recorder or to the imaging computer, so there is nothing of them here.
"""

from __future__ import annotations

from ..stim.control import StimControl
from ..stim.modules import MODULES


class EphysStim(StimControl):
    here = "aux"

    def keys(self) -> list[str]:
        return ["patch"] if self.e.cell else []

    def place(self, key):
        return self.here

    def own_page(self, key):
        """A protocol is started by itself or by the next recording, without arming."""
        return key == "patch"

    def lines(self, key):
        return {}

    def rate(self):
        return self.e.rate

    def use(self, key, on):
        if key == "patch" and not on and self._protocol():
            raise RuntimeError("Stop the protocol first.")
        super().use(key, on)

    def set_lines(self, key, place, **lines):
        raise RuntimeError(f"{MODULES[key].name} has no line here.")

    def own_refused(self):
        return "The boards of this program have no line for modules of your own: make them on the auxiliary computer."

    def _protocol(self) -> str:
        now = self.e.now
        return "Runs" if now.get("protocol") else "Waits for the next recording" if now.get("armed") else ""

    def state(self, key):
        return ("active", words) if (words := self._protocol()) else super().state(key)
