"""Coherent Chameleon Discovery and Discovery NX over RS-232 or USB (a COM port). The laser is never switched on or off from here.

Commands: Coherent's operator's manual of the Discovery NX (1412963), tables 7-4 and 7-5. They are those of the Chameleon, but it tells only whether it is on
(?L), not whether it is mode-locked. The laser has a second beam of a fixed wavelength (1040 nm) with a shutter of its own. pyRIS does not open that one; it says if it is open, and
closes it too when the program closes. ACQ4 (acq4/drivers/Coherent) runs a Chameleon with the same commands and the same question ?VW, and waits longer for
an answer than chameleon.py does, so here it is 2 s.

Not yet run with a laser.
"""

from .chameleon import Chameleon


class Discovery(Chameleon):
    driver, title = "discovery", "Coherent Chameleon Discovery"

    def open(self):
        super().open()
        self.port.timeout = 2
        self.label = f"{self.title} ({self.d['com_port']})"

    def _state(self):
        return "Tuning" if self._number("?TS") else "Ready" if self._number("?L") else "Off"

    def status(self):
        out = super().status()
        if self._number("?SFIXED"):
            out["text"] += ", beam of the fixed wavelength open"
        return out

    def close(self):
        try:
            if self.connected:
                self._ask("SFIXED=0")
        finally:
            super().close()
