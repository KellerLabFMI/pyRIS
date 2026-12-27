"""Becker & Hickl SPC-180N: a PCIe card, which the maker recommends in place of the SPC-150; also its kinds NX and NXX. See ../becker_hickl.py.

It has the same records and settings as the SPC-150, by the manual of the library.
"""

from ...engine.device import Wire
from ...engine.twophoton.flim.device import wires
from ..becker_hickl import SpcBoard


class Spc180n(SpcBoard):
    driver, title = "spc180n", "Becker & Hickl SPC-180N"
    kinds = (180, 181, 182)
    wiring = wires(Wire("lifetime.zero_cross_mv", "Zero cross level (mV)", "number", start=True, hint="Of its constant fraction triggers, for photons and laser: -96 to 96"))
