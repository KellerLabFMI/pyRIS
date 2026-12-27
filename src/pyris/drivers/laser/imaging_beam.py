"""The imaging laser as the laser of the stimulation: uncaging, two-photon stimulation or a bleach (FRAP) with the same beam, on a setup with two galvos and a
modulator that is switched with them (engine/twophoton/beam.py). There is nothing to connect here: the scanner plays the light. laser.max_power_mw is the
limit for a beam that stands still at a target; the power of an event becomes a voltage by the measurement of the Laser power page."""

from ...engine.device import Need
from ...engine.laser import Laser
from ...engine.twophoton.beam import timed
from ...engine.twophoton.scan import GALVOS
from ..needs import dims_with_mirrors, moved_by


class ImagingBeam(Laser):
    driver, title = "imaging_beam", "The imaging laser itself"
    wiring = ()
    needs = (Need("Two galvos: a resonant or MEMS mirror cannot stand still at a target.", moved_by(GALVOS), "scanner"),
             Need("A Pockels cell or AOM on the board that moves the galvos: it switches the light at each target.", dims_with_mirrors, "power"),
             Need("The board has to switch the Pockels cell or AOM together with the mirrors: choose this on the next page.", lambda cfg, beside: timed(cfg), "power",
                  applies=lambda cfg: dims_with_mirrors(cfg)))

    def open(self):
        if self.cfg.get("beam") != "imaging":
            raise RuntimeError("the beam of the stimulation is another one in the settings (laser.beam: imaging)")
        self.label, self.connected = "the imaging laser", True
