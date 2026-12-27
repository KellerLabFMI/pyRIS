"""A laser that is on all the time, behind a Pockels cell or AOM: for uncaging and two-photon stimulation, mostly the second beam or the fixed beam of a femtosecond
laser. The modulator is an analog output of the board that aims (drivers/scanner/aim.py), and that plays its levels during a scan. Here is only what holds between
the scans: no light. The wavelength is set at the laser. Not tried on hardware."""

import time

from ...engine.device import Wire
from ...engine.laser import OPTO_FROM, Laser

GATES = (("ttl", "the TTL line of the opto laser, the modulator sets the power"), ("modulator", "the modulator alone"))
CURVES = (("sine", "as a squared sine (Pockels cell, AOM)"), ("line", "in proportion"))


class ModulatedLaser(Laser):
    driver, title = "modulated", "Laser behind a Pockels cell or AOM"
    BUSY_S = 2.0  # the output belongs to the scan until that has ended
    wiring = (
        OPTO_FROM,
        Wire("galvo.device", "Board of the modulator, in NI MAX", "board", hint="Not the board of the imaging scanner"),
        Wire("galvo.clock_in", "Clock of the scanner on that board", "terminal", full=True,
             hint="Its line pulse; with two galvos the pulse for each pixel (scanner.pixel_clock_out). Over a cable or RTSI"),
        Wire("laser.analog_line", "Voltage of the modulator", "ao"),
        Wire("laser.zero_v", "Its voltage with the least light (V)", "number"),
        Wire("laser.full_v", "Its voltage with the most light (V)", "number"),
        Wire("laser.mw_at_full", "Power at the sample with the most light (mW)", "number", hint="Measured with a power meter, at the wavelength that is used"),
        Wire("laser.curve", "The light follows the voltage", "choice", options=CURVES, start=True),
        Wire("laser.gate", "The pulses come from", "choice", options=GATES, start=True),
    )

    def __init__(self, cfg):
        super().__init__(cfg)
        self.whole = cfg

    def open(self):
        from ..scanner.aim import AimOutput, level_volts
        if self.cfg["power_control"] != "analog":
            raise RuntimeError("laser.power_control has to be analog for a laser behind a modulator")
        missing = AimOutput.missing(self.whole, aims=False)
        if missing:
            raise RuntimeError(f"not entered in the rig file: {', '.join(missing)}")
        level_volts(self.cfg, 0.0)
        self.line = f"{self.whole['galvo']['device']}/{self.cfg['analog_line']}"
        self._no_light()
        self.label = f"{self.cfg['name']} behind a modulator ({self.line})"
        self.connected = True

    def _no_light(self):
        import nidaqmx
        lo, hi = (float(v) for v in self.cfg["limit_v"])
        end = time.monotonic() + self.BUSY_S
        while True:
            try:
                with nidaqmx.Task() as t:
                    t.ao_channels.add_ao_voltage_chan(self.line, min_val=lo, max_val=hi)
                    t.write(float(self.cfg["zero_v"]), auto_start=True)
                return
            except Exception:
                if time.monotonic() > end:
                    raise
                time.sleep(0.05)

    def check_power(self, mw):
        super().check_power(mw)
        if mw > float(self.cfg["mw_at_full"]):
            raise ValueError(f"{mw:g} mW is more than this laser gives through its modulator: {float(self.cfg['mw_at_full']):g} mW.")

    def set_emission(self, on):
        """The laser itself stays on. Off: the modulator lets no light through."""
        if not on:
            self._no_light()
        self.emission = bool(on)
