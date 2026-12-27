"""The imaging laser as the laser of the stimulation: uncaging, two-photon stimulation or a bleach (FRAP) with the same beam, on a setup with two galvos and a
modulator that is switched with them (engine/twophoton/beam.py). There is nothing to connect here: the scanner plays the light. laser.max_power_mw is the
limit for a beam that stands still at a target; the power of an event becomes a voltage by the measurement of the Laser power page."""

from ...engine.laser import Laser


class ImagingBeam(Laser):
    driver, title = "imaging_beam", "The imaging laser itself"
    wiring = ()

    def open(self):
        if self.cfg.get("beam") != "imaging":
            raise RuntimeError("the beam of the stimulation is another one in the settings (laser.beam: imaging)")
        self.label, self.connected = "the imaging laser", True
