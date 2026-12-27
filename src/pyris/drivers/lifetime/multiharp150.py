"""PicoQuant MultiHarp 150: a box on USB 3 with 4, 8 or 16 inputs. The P times in steps of 5 ps, the N in 80 ps. Its sync input
has to stay below 78 million pulses per second: a laser with 80 MHz is divided by two."""

from ...engine.device import Wire
from ...engine.twophoton.flim.device import EDGES, wires
from ..picoquant import PicoQuantUnit

SLOPES = (Wire("lifetime.sync_edge", "Pulses of the laser: the voltage", "choice", options=EDGES, start=True),
          Wire("lifetime.input_edge", "Pulses of the detectors: the voltage", "choice", options=EDGES, start=True))


class MultiHarp150(PicoQuantUnit):
    driver, title = "multiharp150", "PicoQuant MultiHarp 150"
    prefix, names = "MH", ("mhlib64.dll", "libmh150.so")
    wiring = wires(*SLOPES)
