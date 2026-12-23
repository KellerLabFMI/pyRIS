"""Resonant scanner with a y galvo and a piezo on one NI board.

Galvo and piezo are played by one analog output task, one sample per line, clocked by the line pulse that the FPGA of the
digitizer makes (scanner.line_clock_in). The same samples are repeated, so nothing has to be sent while it runs. The
amplitude of the resonant scanner is a fixed voltage; it is set first, because without resonance there is no line pulse.

Not yet run on a rig. CHECK there: that the board keeps the amplitude when the task takes over its output, and that the
first line of a frame in the digitizer is the first sample here.
"""

import time

import numpy as np

from ...engine.twophoton.devices import Scanner
from ...engine.twophoton.scan import waveforms


class NiResonant(Scanner):
    driver, title = "ni_resonant", "Resonant scanner on an NI board"

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.s = cfg["scanner"]
        self.task = None
        self.piezo_at = None  # V, None: not known
        self.first_layer_v, self.layered = 0.0, False

    def _ao(self, name):
        return f"{self.s['device']}/{self.s[name]}"

    def open(self):
        self.need(self.s, "scanner", "device", "galvo_y", "resonant_amplitude", "shutter_line", "line_clock_in")
        if not 0 <= float(self.s["resonant_amplitude_v"]) <= float(self.s["resonant_limit_v"]):
            raise RuntimeError("scanner.resonant_amplitude_v is outside 0 to scanner.resonant_limit_v.")
        import nidaqmx
        import nidaqmx.system
        product = nidaqmx.system.Device(self.s["device"]).product_type
        self.check_identity(product)
        self.label = f"NI {product} ({self.s['device']})"
        self.connected = True
        self.stop()

    def _volts(self, names, values):
        import nidaqmx
        limit = max(float(self.s["galvo_limit_v"]), float(self.s["resonant_limit_v"]),
                    *(abs(float(v)) for v in self.cfg["piezo"]["limit_v"]))
        with nidaqmx.Task() as t:
            for n in names:
                t.ao_channels.add_ao_voltage_chan(self._ao(n), min_val=-limit, max_val=limit)
            t.write([float(v) for v in values], auto_start=True)

    def start(self, plan):
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, RegenerationMode
        wave = waveforms(plan, self.s, self.cfg["piezo"])
        if "piezo" in wave or plan.piezo_v[0]:
            self.need(self.s, "scanner", "piezo")
        if self.s["piezo"]:  # without layers it stands at the offset
            self._put_piezo(float(wave["piezo"][0]) if "piezo" in wave else plan.piezo_v[0])
        amplitude = float(self.s["resonant_amplitude_v"])
        self._volts(["resonant_amplitude", "galvo_y"], [amplitude, wave["galvo_y"][0]])
        names = ["galvo_y", "resonant_amplitude"] + (["piezo"] if "piezo" in wave else [])
        n = len(wave["galvo_y"])
        data = np.stack([wave.get(k, np.full(n, amplitude)) for k in names])
        if "piezo" in wave:
            self.first_layer_v, self.layered, self.piezo_at = plan.piezo_v[0], True, None
        t = self.task = nidaqmx.Task()
        for k, row in zip(names, data):
            top = max(1.0, float(np.abs(row).max()))
            t.ao_channels.add_ao_voltage_chan(self._ao(k), min_val=-top, max_val=top)
        t.timing.cfg_samp_clk_timing(plan.line_rate_hz * 1.05, source=str(self.s["line_clock_in"]),
                                     sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=n)
        t.out_stream.regen_mode = RegenerationMode.ALLOW_REGENERATION
        t.write(data, auto_start=False)
        t.start()  # moves with the first line pulse

    def _put_piezo(self, volts):
        if volts != self.piezo_at:
            self._volts(["piezo"], [volts])
            self.piezo_at = volts
            time.sleep(float(self.cfg["piezo"]["settle_ms"]) / 1000)  # before the scan; no frame is timed by this

    def set_shutter(self, is_open):
        import nidaqmx
        with nidaqmx.Task() as t:
            t.do_channels.add_do_chan(f"{self.s['device']}/{self.s['shutter_line']}")
            t.write(bool(is_open), auto_start=True)
        if is_open:  # the way of the blade; no frame is timed by this
            time.sleep(float(self.s["shutter_open_ms"]) / 1000)

    def stop(self):
        try:
            self.set_shutter(False)  # the light first
        finally:
            if self.task is not None:
                self.task.close()
                self.task = None
            self._volts(["galvo_y", "resonant_amplitude"], [float(self.s["galvo_park_v"]), 0.0])
            if self.layered:  # from somewhere between the layers back to the first one
                self.layered = False
                self._put_piezo(self.first_layer_v)
