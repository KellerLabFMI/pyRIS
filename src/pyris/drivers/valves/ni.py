"""Valves and air puff at an NI board (nidaqmx). The board times each opening, so a program that stands still leaves no valve open.

Two kinds of lines:
  Dev1/ctr0         a counter gives the pulse, at its output terminal (PFI12 for ctr0 of many boards). Every counter works for itself.
  Dev1/port0/line8  a digital line with the sample clock of the port. One board has one such clock: openings on its port0 come one after the other, and pulses
                    of the Stimulation page on port0 of the same board cannot be armed with it. Only X Series boards (63xx) have this clock.

An output of an NI board keeps its level when the program is ended by force. Then a process of its own sets the lines low (engine/auxrec/last_resort.py).

Not yet run on a board. CHECK there with an oscilloscope, before a mouse is there: length of the pulses, all lines low after a pulse, after Stop, when the program is
closed and when it is ended by force in the middle of a pulse; and that the lines are low while the computer starts.
"""

from __future__ import annotations

import numpy as np

from ...engine.auxrec.last_resort import LastResort
from ...engine.device import Wire
from ...engine.licks.valves import Valves, is_counter, split_line

RATE = 10000.0  # steps of 0.1 ms on port0


def look(_lines) -> None:
    """What set_low() needs, see last_resort.py."""
    import nidaqmx  # noqa: F401


def set_low(lines) -> None:
    """(digital lines, counters), by another process than the program: see last_resort.py."""
    import nidaqmx
    _digital_low(nidaqmx, lines[0])
    _counters_idle(nidaqmx, lines[1])


def _digital_low(ni, lines) -> None:
    from nidaqmx.constants import LineGrouping
    failed = []
    for line in lines:  # each by itself: one that fails does not keep the others open
        try:
            with ni.Task() as task:
                task.do_channels.add_do_chan(line, line_grouping=LineGrouping.CHAN_PER_LINE)
                task.write(False, auto_start=True)
        except Exception as error:
            failed.append(error)
    if failed:
        raise failed[0]


def _counters_idle(ni, lines) -> None:
    """Taken by a task that rests low."""
    from nidaqmx.constants import Level, TaskMode
    failed = []
    for line in lines:
        try:
            with ni.Task() as task:
                task.co_channels.add_co_pulse_chan_time(line, idle_state=Level.LOW)
                task.control(TaskMode.TASK_COMMIT)
        except Exception as error:
            failed.append(error)
    if failed:
        raise failed[0]


class NiValves(Valves):
    driver, title = "ni", "NI board"
    wiring = tuple(Wire(f"valves.{key}.line", f"Line of {words}", "text", needed=False, hint="Dev1/ctr0 or Dev1/port0/line8")
                   for key, words in (("water_a", "the water valve A"), ("water_b", "the water valve B"), ("puff", "the air puff"), ("cue", "the cue")))
    note = "Only lines that are timed by the board: a counter output, or port0 of an X Series board. Measure each with an oscilloscope before an animal is there."

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._tasks: dict = {}  # counter, or name of a board for its port0 -> task
        self._rows: dict = {}  # name of a board -> its lines, in the order of its task
        self._used: tuple = ([], [])  # digital lines, counters: all that were touched
        self._last_resort = LastResort(__name__, "water and air puffs", lambda text, level: self.tell and self.tell(text, level))

    def open(self) -> str:
        import nidaqmx
        self._ni = nidaqmx
        return self.label

    @staticmethod
    def _key(line):
        return line if is_counter(line) else split_line(line)[0]

    def _prepare(self, lines):
        from nidaqmx.constants import Level, LineGrouping
        from nidaqmx.system import Device
        self._end_tasks()
        products = {name: Device(name).product_type for name in dict.fromkeys(split_line(line)[0] for line in lines)}
        for product in products.values():
            self.check_identity(product)
        self.label = ", ".join(f"NI {product} ({name})" for name, product in products.items())
        self._used = tuple(list(dict.fromkeys([*old, *(line for line in lines if is_counter(line) == counter)])) for old, counter in zip(self._used, (False, True)))
        self._low()
        self._last_resort.watch(self._used)
        try:
            for line in lines:
                key = self._key(line)
                task = self._tasks.get(key)
                if task is None:
                    task = self._tasks[key] = self._ni.Task()
                if is_counter(line):
                    task.co_channels.add_co_pulse_chan_time(line, idle_state=Level.LOW)
                else:
                    task.do_channels.add_do_chan(line, line_grouping=LineGrouping.CHAN_PER_LINE)
                    self._rows.setdefault(key, []).append(line)
            for board in self._rows:
                self._clock(self._tasks[board], 2)  # says now if this board has no clock for its digital lines
        except Exception:
            self._end_tasks()
            raise

    @staticmethod
    def _clock(task, samples):
        from nidaqmx.constants import AcquisitionType, TaskMode
        task.timing.cfg_samp_clk_timing(RATE, sample_mode=AcquisitionType.FINITE, samps_per_chan=samples)
        task.control(TaskMode.TASK_VERIFY)

    def _over(self, line):
        task = self._tasks.get(self._key(line))
        if task is None:
            raise RuntimeError(f"{line} is not one of the lines in use.")
        return bool(task.is_task_done())  # raises if the board has stopped with an error

    def _pulse(self, line, ms):
        key = self._key(line)
        task = self._tasks[key]
        task.stop()
        if is_counter(line):
            task.co_channels.all.co_pulse_high_time = ms / 1000
        else:
            rows = self._rows[key]
            samples = np.zeros((len(rows), max(1, round(ms / 1000 * RATE)) + 1), bool)
            samples[rows.index(line), :-1] = True  # the last one is low, and the board holds it
            self._clock(task, samples.shape[1])
            task.write(samples if len(rows) > 1 else samples[0], auto_start=False)
        task.start()

    def _end_tasks(self):
        tasks, self._tasks, self._rows = self._tasks, {}, {}
        for task in tasks.values():
            task.close()

    def _low(self):
        try:
            self._end_tasks()
        finally:
            try:
                _digital_low(self._ni, self._used[0])
            finally:
                _counters_idle(self._ni, self._used[1])

    def close(self):
        if any(self._used):
            super().close()
        self._last_resort.close()
