"""Stimulation lines of an NI board (nidaqmx), started by its trigger input and timed by its clock.

Digital lines of port0 and analog outputs (0 or 5 V, or the waves of the function generator) of the same board are two parts of it, which start with the same edge. The auxiliary
recorder samples its inputs on the board at the same time, so nothing here may reset the device.

Not yet run on a board. CHECK there with an oscilloscope: first pulse after the start trigger, all lines low after the last pulse, after
Stop and when the program is closed. The VR controller plays with the clock of the analog outputs as well: an ao line of the same
board cannot be used while it does.
"""

from __future__ import annotations

import numpy as np

from ...engine.auxrec.pulse_out import PulseOut, split_line
from ...engine.device import Wire
from ...engine.stim.own import BOARD_V


class NiPulseOut(PulseOut):
    driver, title = "ni", "NI board"
    wiring = (Wire("pulse_out.start_in", "Input of the start trigger", "terminal", full=True),)
    note = "The lines of the stimulation are entered on the Stim page, each with its module. They are on the board that gets the start trigger."

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._tasks: list = []
        self._lines: tuple = ([], [])  # digital, analog: those that were used

    def open(self) -> str:
        import nidaqmx
        import nidaqmx.system
        self._ni = nidaqmx
        dev = self.start_in.strip("/").split("/")[0]
        if not dev:
            raise RuntimeError("the input of the start trigger is not entered (pulse_out.start_in).")
        product = nidaqmx.system.Device(dev).product_type
        self.check_identity(product)
        self.label = f"NI {product} ({dev})"
        return self.label

    def _digital(self, lines):
        from nidaqmx.constants import LineGrouping
        task = self._ni.Task()
        try:
            for line in lines:
                task.do_channels.add_do_chan(line, line_grouping=LineGrouping.CHAN_PER_LINE)
        except Exception:
            task.close()
            raise
        return task

    def _analog(self, lines):
        task = self._ni.Task()
        try:
            for line in lines:
                task.ao_channels.add_ao_voltage_chan(line, min_val=-BOARD_V, max_val=BOARD_V)  # always the same range: no step when it changes
        except Exception:
            task.close()
            raise
        return task

    def load(self, plays, at_once=False) -> None:
        from nidaqmx.constants import AcquisitionType, Edge
        self.end()
        digital = [i for i, p in enumerate(plays) if split_line(p.line)[1].startswith("port")]
        analog = [i for i in range(len(plays)) if i not in digital]
        used = [plays[i].line for i in digital], [plays[i].line for i in analog]
        self._lines = tuple(list(dict.fromkeys([*old, *new])) for old, new in zip(self._lines, used))
        self._low()
        data = self.samples(plays)
        try:
            for rows, make in ((digital, self._digital), (analog, self._analog)):
                if rows:
                    task = make([plays[i].line for i in rows])
                    self._tasks.append(task)
                    task.timing.cfg_samp_clk_timing(self.rate, sample_mode=AcquisitionType.FINITE, samps_per_chan=data.shape[1])
                    if not at_once:
                        task.triggers.start_trigger.cfg_dig_edge_start_trig(self.start_in, Edge.RISING)
                    elif rows is digital and analog:  # started by software, the digital lines together with the analog ones
                        device = split_line(plays[rows[0]].line)[0]
                        task.triggers.start_trigger.cfg_dig_edge_start_trig(f"/{device}/ao/StartTrigger", Edge.RISING)
                    values = data[rows] if rows is digital else np.stack([self.volts(plays[i], data.shape[1]) for i in rows])
                    task.write(values if len(rows) > 1 else values[0], auto_start=False)
            if any(abs(float(t.timing.samp_clk_rate) - self.rate) > 1e-6 * self.rate for t in self._tasks):
                raise RuntimeError(f"the board cannot give {self.rate:g} samples per second.")
            if not at_once:
                for task in self._tasks:
                    task.start()
        except Exception:
            self.end()
            raise

    def fire(self) -> None:
        for task in self._tasks:
            task.stop()  # over since the last call; the samples stay in the board's buffer
        for task in self._tasks:  # digital first: it waits for the analog one
            task.start()

    def played(self) -> int:
        return max((int(t.out_stream.total_samp_per_chan_generated) for t in self._tasks), default=0)

    def end(self) -> None:
        tasks, self._tasks = self._tasks, []
        failed = []
        for task in tasks:
            try:
                task.close()
            except Exception as error:
                failed.append(error)
        self._low()
        if failed:
            raise failed[0]

    def _low(self) -> None:
        """Set by software, whatever the pulses have left behind. Both kinds of lines, also if one of them fails."""
        failed = []
        for lines, make, low in zip(self._lines, (self._digital, self._analog), (False, 0.0)):
            if lines:
                try:
                    with make(lines) as task:
                        task.write([low] * len(lines) if len(lines) > 1 else low, auto_start=True)
                except Exception as error:
                    failed.append(error)
        if failed:
            raise failed[0]
