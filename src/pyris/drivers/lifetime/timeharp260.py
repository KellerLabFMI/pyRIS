"""PicoQuant TimeHarp 260: a PCIe card in this computer. The P (PICO) times in steps of 25 ps, the N (NANO) in 250 ps.

Its sync input has to stay below 40 million pulses per second, so a laser with 80 MHz is divided by four, as the maker's manual says. pyRIS folds the times into
one laser period. The P is blind for 25 ns after each photon of an input, two pulses of such a laser. Markers need the version DUAL.
"""

from ...engine.device import Wire
from ...engine.twophoton.flim.device import wires
from ..picoquant import PicoQuantUnit


class TimeHarp260(PicoQuantUnit):
    driver, title = "timeharp260", "PicoQuant TimeHarp 260"
    prefix, names = "TH260", ("th260lib64.dll", "libth260.so")
    most_units, block, asks_size, clock_source, dropped, most_sync_mhz = 4, 131072, True, False, 0x0008, 40.0
    note = "Markers, and so images, need the version DUAL of the card"
    wiring = wires(Wire("lifetime.zero_cross_mv", "TimeHarp 260 P: zero cross level (mV)", "number", start=True, hint="Of its constant fraction triggers; -10 in the maker's examples"))

    def _levels(self, used):
        self.record_type = 0x00010306 if self.model.endswith("P") else 0x00010305
        if not self.model.endswith("P"):
            return super()._levels(used)
        zero, sync, light = (int(self.d[k]) for k in ("zero_cross_mv", "sync_level_mv", "input_level_mv"))
        if sync > 0 or light > 0:
            raise RuntimeError("the TimeHarp 260 P takes only negative pulses: its trigger levels have to be below 0 mV")
        self._call("SetSyncCFD", sync, zero)
        for n in used:
            self._call("SetInputCFD", n, light, zero)
