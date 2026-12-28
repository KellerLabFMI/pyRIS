"""Detectors with a supply of their own, which a person switches and sets by hand, or in the program of their maker: hybrid detectors, PMT modules and silicon
detectors that pyRIS has no driver for. pyRIS records their signals as those of any others.

It cannot see whether they are on, so it cannot protect them: it says when they have to be switched off. What is set at the supply can be entered in the
settings (detectors.*.by_hand), and stands in the files.
"""

from ...engine.device import Wire
from ...engine.twophoton.devices import Detector


class ByHand(Detector):
    driver, title = "by_hand", "Detectors that are set by hand"
    by_hand = True
    wiring = (Wire("detectors.*.by_hand", "What is set at its supply", "text", needed=False, hint="For example 7 kV, 300 V. Written into the files; pyRIS does not set it"),)

    def open(self):
        self.gain, self.on = [], []
        self.label = "detectors that are set by hand"
        self.connected = True
