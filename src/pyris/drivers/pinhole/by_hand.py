"""A pinhole that is changed by hand. Its size is said in pyRIS, so that it is saved with the recordings."""

from ...engine.confocal.pinhole import SIZES, Pinhole
from ...engine.follows import NOTHING_MOVES


class ByHand(Pinhole):
    driver, title = "by_hand", "Pinhole that is changed by hand"
    position_is = NOTHING_MOVES
    wiring = SIZES
    at = None

    def open(self):
        self.need(self.d, "pinhole", "sizes_um")
        self.label = "pinhole changed by hand"
        self.connected = True

    def _choose(self, k):
        self.at = k

    def position(self):
        return self.at
