"""Analog outputs of an NI board (nidaqmx), set by software when a stimulus begins and ends. The board is never reset: the VR controller has
other outputs of it.

Not yet run on a board. CHECK there: outputs of one board in two programs at the same time.
"""

from __future__ import annotations

from ...engine.vr.device import Marker


class NiMarker(Marker):
    driver, title = "ni", "NI board"
    MAX_V = 5.0

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._tasks: list = []  # one for each line: they may be on different boards

    def open(self) -> str:
        if not self.lines:
            self.label = "No marker output entered"
            return self.label
        import nidaqmx.system
        products = []
        for line in self.lines:
            product = nidaqmx.system.Device(line.strip("/").split("/")[0]).product_type
            self.check_identity(product)
            task = nidaqmx.Task()
            self._tasks.append(task)
            task.ao_channels.add_ao_voltage_chan(line, min_val=0.0, max_val=self.MAX_V)
            task.start()
            products.append(f"NI {product} ({line})")
        self.write([0.0] * len(self.lines))
        self.label = ", ".join(products)
        return self.label

    def write(self, volts: list[float]) -> None:
        for task, v in zip(self._tasks, volts, strict=True):
            task.write(float(v))

    def close(self) -> None:
        try:
            self.write([0.0] * len(self._tasks))
        finally:
            tasks, self._tasks = self._tasks, []
            for task in tasks:
                task.close()
