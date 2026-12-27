"""Becker & Hickl SPC-150: a PCI card; also its kinds N, NX and NXX, and the SPC-140 and SPC-160. See ../becker_hickl.py.

Blind for 100 ns after each photon, eight pulses of an 80 MHz laser: one board counts 4 million photons per second for some time. Its memory holds 2 million photons.
"""

from ...engine.device import Wire
from ...engine.twophoton.flim.device import wires
from ..becker_hickl import SpcBoard


class Spc150(SpcBoard):
    driver, title = "spc150", "Becker & Hickl SPC-150"
    kinds = (140, 150, 151, 152, 153, 160, 161, 162)
    wiring = wires(Wire("lifetime.zero_cross_mv", "Zero cross level (mV)", "number", start=True, hint="Of its constant fraction triggers, for photons and laser: -96 to 96"))
