"""Simulated laser."""

from ...engine.laser import Laser


class SimulatedLaser(Laser):
    driver, title, simulated = "simulated", "Simulated laser", True
    label = "simulated laser"
