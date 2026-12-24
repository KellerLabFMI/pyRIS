"""Simulated laser."""

from ...engine.laser import Laser


class SimulatedLaser(Laser):
    driver, title, simulated = "simulated", "Simulated laser", True
    label = "simulated laser"
    # for tests: what it says about itself (check), and True: it does not answer any more
    problem, broken = "", False

    def _answer(self):
        if self.broken:
            raise TimeoutError("the simulated laser does not answer")

    def check(self) -> str:
        self._answer()
        return self.problem

    def read_power(self) -> float:
        self._answer()
        return self.power_mw

    def read_emission(self) -> bool:
        self._answer()
        return self.emission

    def set_power(self, mw: float) -> None:
        self._answer()
        super().set_power(mw)
