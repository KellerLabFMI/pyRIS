"""Simulated piezo. The simulated digitizer shows what it does."""

from ...engine.device import Driver


class SimulatedPiezo(Driver):
    driver, title, simulated = "simulated", "Simulated piezo", True
