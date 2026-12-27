"""Pockels cell or AOM driven by an analog output of an NI board. power.zero_v is the voltage with the least light, power.full_v that with the most.

Steady (power.timed false): the voltage is written once and stays. Switched together with the mirrors (true): the driver of the scanner plays it, sample by
sample (engine/twophoton/beam.py), and holds it at no light between the scans; here is only the power that is wanted. A steady write would be refused by the
board meanwhile, because one task has all its outputs.

An output of an NI multifunction board gives 5 mA at most, so it cannot drive an input of 50 ohm to more than 0.25 V: such a modulator needs its input at 1 kohm
(a switch on Conoptics' 302RM) or an amplifier in between. Not yet run on a rig."""

from ...engine.device import Wire
from ...engine.twophoton.beam import modulator_volts
from ...engine.twophoton.devices import WORLD, Power

TIMED = ((False, "no, it stays the same during a scan"), (True, "yes: dark in the turns, stimulation with the same beam, two lasers"))
CURVES = (("sine", "as a squared sine (Pockels cell, AOM)"), ("line", "in proportion"))


def switched(cfg):
    return bool(cfg["power"]["timed"])


def switched_by_line(cfg):
    return switched(cfg) and cfg["scan"]["mirrors"] != "galvo_galvo"


def two(cfg):
    return bool(cfg["second_laser"]["present"])


class PockelsCell(Power):
    driver, title = "pockels_cell", "Pockels cell or AOM on an NI board"
    with_mirrors = True
    wiring = (Wire("power.analog_line", "Control voltage of the modulator", "ao", full=True,
                   hint="An output gives 5 mA at most: too little for an input of 50 ohm. Set the input to 1 kohm, or use an amplifier"),
              Wire("power.zero_v", "Voltage with the least light (V)", "number"), Wire("power.full_v", "Voltage with the most light (V)", "number"),
              Wire("power.curve", "The light follows the voltage", "choice", options=CURVES, start=True),
              Wire("power.timed", "The board switches it together with the mirrors", "choice", options=TIMED, start=True,
                   hint="With two galvos on an output of the board that moves them, with a resonant mirror on a second board"),
              Wire("power.clock_in", "Line pulse of the scanner on the board of the modulator", "terminal", full=True, applies=switched_by_line),
              Wire("second_laser.analog_line", "Second laser: control voltage of its modulator", "ao", full=True, applies=two),
              Wire("second_laser.zero_v", "Second laser: voltage with the least light (V)", "number", applies=two),
              Wire("second_laser.full_v", "Second laser: voltage with the most light (V)", "number", applies=two),
              Wire("second_laser.nm", "Second laser: wavelength (nm)", "number", applies=two),
              Wire("second_laser.mw_at_full", "Second laser: power at the sample with the most light (mW)", "number", applies=two,
                   hint="Measured with a power meter"))

    def open(self):
        self.need(self.d, "power", "analog_line", "zero_v", "full_v")
        self.timed = switched(self.cfg)
        self.lo, self.hi = (float(v) for v in self.d["limit_v"])
        modulator_volts(self.d, [0, 1])  # refused now if they are outside the limits
        self.label = f"Modulator ({self.d['analog_line']})" + (", switched with the mirrors" if self.timed else "")
        self.connected = True
        self.set_percent(0.0)

    def _write(self, fraction):
        if self.timed and self.world is not None:
            self._tell(power=100 * fraction)
            return
        import nidaqmx
        with nidaqmx.Task() as t:
            t.ao_channels.add_ao_voltage_chan(self.d["analog_line"], min_val=min(self.lo, 0.0), max_val=self.hi)
            t.write(float(modulator_volts(self.d, fraction)), auto_start=True)

    def arrived(self):
        """While a scan runs a new power comes some time later, when the samples that were given to the board before are out."""
        if not self.timed or self.world is None or not self.world[WORLD.index("power_live")]:
            return True
        return abs(self.world[WORLD.index("power_at")] - self.percent) < 1e-6
