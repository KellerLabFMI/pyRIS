"""One analog input of an NI board (nidaqmx), read whenever a picture is drawn. The board is never reset: other programs use it too.

Not yet run on a board. CHECK there: the auxiliary recorder may sample inputs of the same board on its clock at the same time. A board
gives its analog inputs to one task only; then the visual flow needs an input of the other board.
"""

from __future__ import annotations

from ...engine.device import Wire
from ...engine.vr.device import PositionInput


class NiPosition(PositionInput):
    driver, title = "ni", "NI board"
    wiring = (Wire("position.input", "Visual flow from the VR controller", "ai", full=True, hint="Not on a board whose inputs another program reads"),)
    task = None

    def open(self) -> str:
        line = str(self.cfg["position"]["input"])
        if not line:
            raise RuntimeError("the input is not entered (position.input).")
        import nidaqmx.system
        from nidaqmx.constants import TerminalConfiguration
        product = nidaqmx.system.Device(line.strip("/").split("/")[0]).product_type
        self.check_identity(product)
        self.task = nidaqmx.Task()
        self.task.ai_channels.add_ai_voltage_chan(line, min_val=-10.0, max_val=10.0,
                                                  terminal_config=TerminalConfiguration[self.cfg["position"]["terminal"]])
        self.task.start()
        self.read()  # another program may have the input
        self.label = f"NI {product} ({line})"
        return self.label

    def read(self) -> float:
        return float(self.task.read())

    def close(self) -> None:
        task, self.task = self.task, None
        if task is not None:
            task.close()
