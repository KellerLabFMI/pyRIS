"""Copies of the stimulation lines at digital inputs of an NI board (nidaqmx), for example through a T junction at the line that the Main
computer drives.

The board keeps the state of the inputs at every change (change detection), so that no pulse is missed, however short it is. That needs lines of
port0 of a board that can do it: X Series and M Series can, https://www.ni.com/docs/en-US/bundle/ni-daqmx/page/nonbuffchangedet.html. All others are
read whenever the program asks, and a pulse between two looks is not seen; the label says so.

It takes no clock of the board, and no analog input: the auxiliary recorder can use the same board at the same time.

Not yet run on a board. CHECK there:
  - the start signal can be read on another line of port0 meanwhile
  - a pulse of 0.1 ms is seen
  - the line still reaches its full voltage at the device that it drives: an input takes hardly any current, but a long cable does
"""

from __future__ import annotations

from ...engine.behaviour.device import PulseIn
from ...engine.device import Wire


class NiPulseIn(PulseIn):
    driver, title = "ni", "NI board"
    wiring = (Wire("stimulation.device", "Board, name in NI MAX", "board", needed=False, hint="Empty: the board with the start signal"),
              Wire("stimulation.inputs.*.line", "Digital input with a copy of the pulses", "di", needed=False))
    note = "A digital input sees a pulse as high from 2.2 V on. Pulses of a lower voltage are not seen."
    KEPT = 100_000  # changes that the board's driver keeps while the program is busy
    _look = _changes = None  # tasks
    _before = None

    def open(self) -> str:
        import nidaqmx
        import nidaqmx.system
        self._ni = nidaqmx
        self.device = str(self.cfg["stimulation"]["device"]).strip() or str(self.cfg["trigger"]["device"])
        self.product = nidaqmx.system.Device(self.device).product_type
        self.check_identity(self.product)
        self.start()  # an error of a line shows here
        self.stop()
        return self.label

    def _task(self):
        from nidaqmx.constants import LineGrouping
        task = self._ni.Task()
        try:
            task.di_channels.add_di_chan(self.lines, line_grouping=LineGrouping.CHAN_PER_LINE)
        except Exception:
            task.close()
            raise
        return task

    @property
    def lines(self) -> str:
        return ", ".join(f"{self.device}/{str(i['line']).strip()}" for i in self.inputs)

    def _now(self) -> tuple:
        got = self._look.read()
        return tuple(got) if isinstance(got, list) else (bool(got),)

    def start(self) -> None:
        self.stop()
        self._look = self._task()
        first = self._now()
        self._look.stop()  # the lines are free for the other task
        try:
            self._changes = self._detect()
            self._look.close()
            self._look = None
        except self._ni.errors.DaqError:
            self._changes = None
            self._look.start()
        self._before = None
        self._first = first
        self.label = f"NI {self.product} ({self.lines})" + ("" if self._changes else ". It misses pulses shorter than about 2 ms")

    def _detect(self):
        from nidaqmx.constants import AcquisitionType
        task = self._task()
        try:
            task.timing.cfg_change_detection_timing(self.lines, self.lines, AcquisitionType.CONTINUOUS, self.KEPT)
            task.in_stream.input_buf_size = self.KEPT
            task.start()
        except Exception:
            task.close()
            raise
        return task

    def read(self) -> list[tuple]:
        if self._changes is not None:
            from nidaqmx.constants import READ_ALL_AVAILABLE
            got = self._changes.read(READ_ALL_AVAILABLE)
            new = list(zip(*(got if len(self.inputs) > 1 else [got])))
            if self._before is None:
                new.insert(0, self._first)
        else:
            new = [self._now()]
        out = []
        for state in new:
            if state != self._before:
                self._before = state
                out.append(state)
        return out

    def stop(self) -> None:
        tasks, self._look, self._changes = (self._look, self._changes), None, None
        for task in tasks:
            if task is not None:
                task.close()
