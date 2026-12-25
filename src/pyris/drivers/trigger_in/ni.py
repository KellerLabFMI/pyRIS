"""The start signal on a digital input of an NI board (nidaqmx), read on demand, as the LabVIEW program eye_monitor did.

Not yet run on a board. Written for the eye tracker (pull request 42). Reading a line on demand takes no clock of the board, so
the auxiliary recorder can use the same board at the same time.
"""

from __future__ import annotations

from ...engine.auxrec.settings import START_IN
from ...engine.behaviour.device import TriggerIn
from ...engine.device import Wire


class NiTriggerIn(TriggerIn):
    driver, title = "ni", "NI board"
    wiring = (Wire("trigger.device", "Board, name in NI MAX", "board"), Wire("trigger.line", f"Digital input with {START_IN}", "di"))
    task = None

    def open(self) -> str:
        import nidaqmx
        import nidaqmx.system
        t = self.cfg["trigger"]
        product = nidaqmx.system.Device(str(t["device"])).product_type
        self.check_identity(product)
        self.task = nidaqmx.Task()
        try:
            self.task.di_channels.add_di_chan(f"{t['device']}/{t['line']}")
            self.task.start()
            self.task.read()  # an error of the line shows here
        except Exception:
            self.close()
            raise
        self.label = f"NI {product} ({t['device']}/{t['line']})"
        return self.label

    def read(self) -> bool:
        return bool(self.task.read())

    def close(self) -> None:
        task, self.task = self.task, None
        if task is not None:
            task.close()
