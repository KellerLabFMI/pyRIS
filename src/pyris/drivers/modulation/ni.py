"""Analog outputs of an NI board (nidaqmx) that switch the lights in turn: 0 V is dark, modulation.high_v is on.

The board repeats one round from its own memory, so the program can stand still without a change of the light. Other tasks of the
board (the recorder's inputs) go on beside it: nothing here resets the device.

Not yet run on a board. CHECK there: the board has analog outputs with a clock, and what they do if the program is ended by force.
"""

from __future__ import annotations

import numpy as np

from ...engine.device import Wire
from ...engine.photometry.device import Modulation


def _several_lasers(cfg: dict) -> bool:
    """Two lasers of the same make cannot be told apart by their port."""
    return sum(bool(light.get("device")) for light in cfg["lights"]) > 1


class NiModulation(Modulation):
    driver, title = "ni", "NI board"
    wiring = (
        Wire("modulation.device", "Name in NI MAX", "board"),
        Wire("lights.*.output", "Modulation input of the light", "ao"),
        Wire("lights.*.com_port", "COM port of the laser", "com", needed=_several_lasers, hint="Only for a laser whose power pyRIS sets"),
        Wire("lights.*.shutter_open_ms", "Opening time of its shutter (ms)", "number", needed=False, hint="Only for a light that a shutter switches"),
        Wire("lights.*.shutter_close_ms", "Closing time of its shutter (ms)", "number", needed=False, hint="Only for a light that a shutter switches"),
    )
    task = None
    found = False

    def _lines(self) -> str:
        return ",".join(f"{self.cfg['modulation']['device']}/{light['output']}" for light in self.cfg["lights"])

    def open(self) -> str:
        import nidaqmx.system
        dev = str(self.cfg["modulation"]["device"])
        product = nidaqmx.system.Device(dev).product_type
        self.check_identity(product)
        self.found = True
        self.stop()
        self.label = f"NI {product} ({dev})"
        return self.label

    def _task(self):
        import nidaqmx
        task = nidaqmx.Task()
        try:
            task.ao_channels.add_ao_voltage_chan(self._lines(), min_val=0.0, max_val=self.high)
        except Exception:
            task.close()
            raise
        return task

    def start(self, pattern) -> None:
        from nidaqmx.constants import AcquisitionType, RegenerationMode
        self.stop()
        volts = np.ascontiguousarray(pattern.table() * self.high, dtype=np.float64)
        self.task = task = self._task()
        try:
            task.timing.cfg_samp_clk_timing(self.rate, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=pattern.samples)
            task.out_stream.regen_mode = RegenerationMode.ALLOW_REGENERATION
            task.write(volts if len(volts) > 1 else volts[0], auto_start=False)
            task.start()
        except Exception:
            self.stop()
            raise

    def check(self) -> None:
        if self.task is not None and self.task.is_task_done():  # raises by itself if the board reports an error
            raise RuntimeError("the board has stopped playing the light pattern")

    def stop(self) -> None:
        if not self.found:
            return
        task, self.task = self.task, None
        try:
            if task is not None:
                task.close()
        finally:  # an output keeps its last voltage when its task ends
            dark = self._task()
            try:
                zeros = [0.0] * len(self.cfg["lights"])
                dark.write(zeros if len(zeros) > 1 else 0.0, auto_start=True)
            finally:
                dark.close()
