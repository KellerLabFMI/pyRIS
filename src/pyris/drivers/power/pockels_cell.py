"""Pockels cell driven by an analog output of an NI board. power.zero_v is the voltage with the least light, power.full_v
that with the most. Not yet run on a rig."""

from ...engine.device import Need, Wire
from ...engine.twophoton.devices import Power
from ..needs import free_output


class PockelsCell(Power):
    driver, title = "pockels_cell", "Pockels cell on an NI board"
    needs = (Need("An analog output on another NI board: both outputs of the board that moves the mirrors are used by them.", free_output),)
    wiring = (Wire("power.analog_line", "Control voltage of the Pockels cell", "ao", full=True),
              Wire("power.zero_v", "Voltage with the least light (V)", "number"), Wire("power.full_v", "Voltage with the most light (V)", "number"))

    def open(self):
        self.need(self.d, "power", "analog_line", "zero_v", "full_v")
        self.zero, self.full = float(self.d["zero_v"]), float(self.d["full_v"])
        self.lo, self.hi = (float(v) for v in self.d["limit_v"])
        if not all(self.lo <= v <= self.hi for v in (self.zero, self.full)):
            raise RuntimeError("power.zero_v or power.full_v is outside power.limit_v.")
        self.label = f"Pockels cell ({self.d['analog_line']})"
        self.connected = True
        self.set_percent(0.0)

    def _write(self, fraction):
        import nidaqmx
        with nidaqmx.Task() as t:
            t.ao_channels.add_ao_voltage_chan(self.d["analog_line"], min_val=min(self.lo, 0.0), max_val=self.hi)
            t.write(self.zero + (self.full - self.zero) * self.phase(fraction), auto_start=True)
