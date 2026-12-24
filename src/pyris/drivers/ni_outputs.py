"""Prepared pulses from the counters of an NI board, and the start trigger on a digital line (nidaqmx). Part of drivers of the ePhys page."""

from __future__ import annotations

from ..engine.ephys.device import Outputs, pulse_output


def all_of(*steps) -> None:
    """Do every step, also after one that failed. RuntimeError with all reasons."""
    problems = []
    for do in steps:
        try:
            do()
        except Exception as error:
            problems.append(str(error))
    if problems:
        raise RuntimeError("; ".join(problems))


def ask(what, otherwise):
    """A property of a board, or this if the package has none for a board that cannot do it."""
    try:
        return what()
    except Exception:
        return otherwise


class NiOutputs(Outputs):
    """For a class with cfg. Its open() sets _ni (the package) and dev (name of the board), and _line if there is a start trigger to give."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._ni = self._line = None
        self._pulses: dict = {}  # output: [task, was it started]

    def now(self) -> int:
        return 0

    def arm(self, output, delay_s, width_s, count, frequency_hz) -> None:
        from nidaqmx.constants import AcquisitionType, Level, TaskMode
        self._drop(output)
        o = pulse_output(self.cfg, output)
        # the counter counts its time base, for which a delay or a pause of 0 does not exist
        low = 1 / frequency_hz - width_s if count > 1 else width_s
        task = self._ni.Task()
        try:
            channel = task.co_channels.add_co_pulse_chan_time(f"{self.dev}/{o['counter']}", idle_state=Level.LOW,
                                                              initial_delay=max(delay_s, 1e-6), low_time=low, high_time=width_s)
            channel.co_pulse_term = f"/{self.dev}/{o['terminal']}"
            if count > 1:
                task.timing.cfg_implicit_timing(sample_mode=AcquisitionType.FINITE, samps_per_chan=count)
            task.control(TaskMode.TASK_COMMIT)
        except Exception:
            task.close()
            raise
        self._pulses[output] = [task, False]

    def fire(self, output) -> int:
        entry = self._pulses[output]
        task, fired = entry
        if fired:
            if not task.is_task_done():
                raise RuntimeError("the last pulses are still running")
            task.stop()
        task.start()
        entry[1] = True
        return self.now()

    def ready(self) -> None:
        for entry in self._pulses.values():
            if entry[1] and entry[0].is_task_done():
                entry[0].stop()  # back to what was prepared, so that fire() has only to start it
                entry[1] = False

    def _drop(self, output) -> None:
        entry = self._pulses.pop(output, None)
        if entry is not None:
            entry[0].close()

    def disarm(self) -> None:
        for output in list(self._pulses):
            self._drop(output)

    def start_line(self, high: bool) -> None:
        if self._line is not None:
            self._line.write(bool(high))
