"""PMTs whose gain is a control voltage and which are switched by a TTL line, both from an NI board (Hamamatsu H7422)."""

from ...engine.twophoton.devices import Detector


class NiPmt(Detector):
    driver, title = "ni_pmt", "PMTs on an NI board"

    def open(self):
        import nidaqmx.system
        for k, d in enumerate(self.d):
            self.need(d, f"detectors.{k}", "gain_line", "on_line")
        self.volts = float(self.cfg["detector"]["volts_at_100"]) / 100
        device = str(self.d[0]["gain_line"]).split("/")[0]
        self.label = f"NI {nidaqmx.system.Device(device).product_type} ({device})"
        self.connected = True
        for k in range(len(self.d)):
            self.set_on(k, False)
            self.set_gain(k, 0.0)

    def _write_gain(self, k, percent):
        import nidaqmx
        with nidaqmx.Task() as t:
            t.ao_channels.add_ao_voltage_chan(self.d[k]["gain_line"], min_val=0.0, max_val=1.0)
            t.write(percent * self.volts, auto_start=True)

    def _write_on(self, k, on):
        import nidaqmx
        with nidaqmx.Task() as t:
            t.do_channels.add_do_chan(self.d[k]["on_line"])
            t.write(bool(on), auto_start=True)
