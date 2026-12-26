"""Analog and digital outputs of an NI board (nidaqmx), set by software just after a picture was taken. The board is never reset: the VR controller has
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
        self._switches: list = []  # the same for the digital ones

    def open(self) -> str:
        if not self.lines and not self.digital:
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
        for line in self.digital:
            product = nidaqmx.system.Device(line.strip("/").split("/")[0]).product_type
            self.check_identity(product)
            task = nidaqmx.Task()
            self._switches.append(task)
            task.do_channels.add_do_chan(line)
            task.start()
            products.append(f"NI {product} ({line})")
        self.write([0.0] * len(self.lines))
        self.switch([False] * len(self.digital))
        self.label = ", ".join(products)
        return self.label

    def write(self, volts: list[float]) -> None:
        for task, v in zip(self._tasks, volts, strict=True):
            task.write(float(v))

    def switch(self, on: list[bool]) -> None:
        for task, x in zip(self._switches, on, strict=True):
            task.write(bool(x))

    def close(self) -> None:
        try:
            try:
                self.switch([False] * len(self._switches))  # a reward first
            finally:
                self.write([0.0] * len(self._tasks))
        finally:
            tasks, self._tasks, self._switches = [*self._tasks, *self._switches], [], []
            for task in tasks:
                task.close()
