"""Outputs of an NI board (nidaqmx) for the VR controller.

Feedback sets the outputs by software, as soon as the ball has moved. Playback runs on the clock of the board and starts
with its trigger input. The auxiliary recorder samples its inputs on the same board at the same time: that is another
part of the board, so nothing here may reset the device.

Not yet run on a board. CHECK there: running is set by software while the playback uses other outputs of the same board,
as in the LabVIEW program.
"""

from __future__ import annotations

import numpy as np

from ...engine.device import Wire
from ...engine.vrcontrol.device import Outputs
from ...engine.vrcontrol.signals import LIMIT_V

SIGNALS = ("running", "visual_flow", "rotation", "perturbation", "running_playback", "gain", "light_playback")


class NiOutputs(Outputs):
    driver, title = "ni", "NI board"
    wiring = (
        Wire("outputs.running", "Running speed", "ao", full=True),
        Wire("outputs.visual_flow", "Visual flow", "ao", full=True),
        Wire("outputs.perturbation", "Perturbation", "ao", needed=False, full=True),
        Wire("outputs.rotation", "Rotation", "ao", needed=False, full=True),
        Wire("outputs.running_playback", "Running in the playback", "ao", needed=False, full=True),
        Wire("outputs.playback_trigger", "Start of the playback", "terminal", needed=False, full=True),
        Wire("outputs.gate", "Gate of the perturbations", "di", needed=False, full=True, hint="Perturbations only while it is high"),
        Wire("outputs.start", "Signal that starts a perturbation", "di", needed=False, full=True, hint="Its rising edge; high for 50 ms or longer"),
        Wire("outputs.gain", "Factor of the visual flow", "ao", needed=False, full=True, hint="1 V for the usual gain"),
        Wire("outputs.light_playback", "Light in the playback", "ao", needed=False, full=True, hint="As it was recorded"),
    )

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._tasks: list = []  # (task, its signals), one for each board
        self._inputs: dict = {}  # gate and start: their tasks
        self._play = None

    def open(self) -> str:
        import nidaqmx
        import nidaqmx.system
        self._ni = nidaqmx
        boards = dict.fromkeys(self._board(self.line(s)) for s in SIGNALS if self.line(s))
        if not boards:
            raise RuntimeError("no output line is entered (outputs).")
        products = []
        for dev in boards:
            product = nidaqmx.system.Device(dev).product_type
            self.check_identity(product)
            products.append(f"NI {product} ({dev})")
        for name in ("gate", "start"):
            if self.line(name):
                task = self._inputs[name] = nidaqmx.Task()
                task.di_channels.add_di_chan(self.line(name))
                task.start()
        self.end()  # 0 V from the start
        self.label = ", ".join(products)
        return self.label

    @staticmethod
    def _board(line: str) -> str:
        return line.strip("/").split("/")[0]

    def _task(self, signals):
        task = self._ni.Task()
        try:
            for s in signals:
                task.ao_channels.add_ao_voltage_chan(self.line(s), min_val=-LIMIT_V, max_val=LIMIT_V)
        except Exception:
            task.close()
            raise
        return task

    def begin(self, signals) -> None:
        self._close_tasks()
        for dev in dict.fromkeys(self._board(self.line(s)) for s in signals if self.line(s)):
            here = [s for s in signals if self.line(s) and self._board(self.line(s)) == dev]
            task = self._task(here)
            self._tasks.append((task, here))
            task.start()

    def write(self, volts: dict) -> None:
        for task, signals in self._tasks:
            values = [float(volts[s]) for s in signals]
            task.write(values if len(values) > 1 else values[0])

    def gate(self) -> bool:
        return bool(self._inputs["gate"].read())

    def start_level(self) -> bool:
        return bool(self._inputs["start"].read())

    def arm(self, data: np.ndarray, rate: float) -> None:
        from nidaqmx.constants import AcquisitionType, Edge
        rows = [i for i, s in enumerate(self.PLAYED) if self.line(s)]
        if not rows or not self.line("playback_trigger"):
            raise RuntimeError("playback needs its outputs and its trigger input (outputs.playback_trigger).")
        there = self._board(self.line("playback_trigger"))
        if away := [self.line(self.PLAYED[i]) for i in rows if self._board(self.line(self.PLAYED[i])) != there]:
            raise RuntimeError(f"{', '.join(away)} is not on the board of the playback's trigger ({there}), so it cannot start with it. "
                               "Leave this output empty, or wire the trigger to its board.")
        data = np.ascontiguousarray(data[rows])
        self._play = task = self._task([self.PLAYED[i] for i in rows])
        first = data[:, 0].tolist()
        task.write(first if len(first) > 1 else first[0], auto_start=True)
        task.stop()
        task.timing.cfg_samp_clk_timing(rate, sample_mode=AcquisitionType.FINITE, samps_per_chan=data.shape[1])
        task.triggers.start_trigger.cfg_dig_edge_start_trig(self.line("playback_trigger"), Edge.RISING)
        task.write(data if len(rows) > 1 else data[0], auto_start=False)
        task.start()

    def played(self) -> tuple[int, bool]:
        return int(self._play.out_stream.total_samp_per_chan_generated), bool(self._play.is_task_done())

    def _close_tasks(self) -> None:
        tasks, self._tasks = [t for t, _ in self._tasks], []
        if self._play is not None:
            tasks.append(self._play)
            self._play = None
        for task in tasks:
            task.close()

    def end(self) -> None:
        if not hasattr(self, "_ni"):
            return
        try:
            self._close_tasks()
        finally:
            self.begin(SIGNALS)
            try:
                self.write(dict.fromkeys(SIGNALS, 0.0))
            finally:
                self._close_tasks()

    def close(self) -> None:
        try:
            self.end()
        finally:
            inputs, self._inputs = self._inputs, {}
            for task in inputs.values():
                task.close()
