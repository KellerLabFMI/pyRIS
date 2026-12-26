"""Analog inputs of an NI board (nidaqmx), read whenever a picture is drawn, or all the time for several setups (engine/vr/inputs.py).
The board is never reset: other programs use it too.

Not yet run on a board. CHECK there: the auxiliary recorder may sample inputs of the same board on its clock at the same time. A board
gives its analog inputs to one task only; then the visual flow needs an input of the other board. How long does one reading of four inputs take?
"""

from __future__ import annotations

from ...engine.device import Wire
from ...engine.vr.device import PositionInput


class NiPosition(PositionInput):
    driver, title = "ni", "NI board"
    wiring = (Wire("position.input", "Visual flow from the VR controller", "ai", full=True, hint="Not on a board whose inputs another program reads"),
              Wire("tunnel_2d.turn_input", "Turning, for the 2D tunnel", "ai", needed=False, full=True, hint="On the same board"),
              Wire("lfm.trigger_input", "Which patch stands still, for the LFM tunnel", "ai", needed=False, full=True, hint="On the same board"))
    task = None

    def open(self) -> str:
        if not self.lines[0][0]:
            raise RuntimeError("the input is not entered (position.input).")
        import nidaqmx.system
        from nidaqmx.constants import TerminalConfiguration
        product = nidaqmx.system.Device(self.lines[0][0].strip("/").split("/")[0]).product_type
        self.check_identity(product)
        self.task = nidaqmx.Task()
        for line, terminal in self.lines:
            self.task.ai_channels.add_ai_voltage_chan(line, min_val=-10.0, max_val=10.0, terminal_config=TerminalConfiguration[terminal])
        self.task.start()
        self.read_all()  # another program may have the input
        self.label = f"NI {product}" + (f" ({self.lines[0][0]})" if len(self.lines) == 1 else "")
        return self.label

    def read(self) -> float:
        return self.read_all()[0]

    def read_all(self) -> list[float]:
        values = self.task.read()  # one number for one input
        return [float(v) for v in values] if isinstance(values, list) else [float(values)]

    def close(self) -> None:
        task, self.task = self.task, None
        if task is not None:
            task.close()
