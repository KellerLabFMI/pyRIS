"""Any laser whose power is set by hand: only the board's TTL line is used."""

from ...engine.laser import OPTO_FROM, Laser


class GateOnly(Laser):
    driver, title = "gate_only", "Laser with TTL only"
    wiring = (OPTO_FROM,)
    label = "TTL only (power set on the laser)"

    def set_power(self, mw: float) -> None:
        self.check_power(mw)
        self.power_mw = float(mw)
        self.message = "Set this power on the laser by hand."

    def set_emission(self, on: bool) -> None:
        self.emission = bool(on)
