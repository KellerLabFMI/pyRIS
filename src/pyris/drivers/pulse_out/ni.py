"""Stimulation lines of an NI board (nidaqmx), started by its trigger input and timed by its clock.

Digital lines of port0 and analog outputs (0 or 5 V, or the waves of the function generator) of the same board are two parts of it, which start with
the same edge. The auxiliary recorder samples its inputs on the board at the same time, so nothing here may reset the device.

The board plays from a buffer of BUFFER_S, which is full before the start trigger. A thread refills it if the pattern is longer. Nothing is ever played
twice: a board that runs dry stops and holds its last sample. The pieces end between two pulses wherever that is possible, so its lines are low then; the
thread sees it, sets them low in any case, and problem() says so. A block of current (engine/stim/current.py) is longer than a piece: there the board holds
the last volts until the thread sees it, about PIECE_S / 4. If the program itself is gone, a process of its own sets the lines low (last_resort.py).

The digital lines need a clock of their own that a trigger input can start. NI X Series boards (63xx) have one; M Series (62xx) and older ones do not,
https://www.ni.com/en/support/documentation/supplemental/16/major-differences-between-e-series--m-series--and-x-series-ni-da.html; their analog outputs do.

Not yet run on a board. CHECK there with an oscilloscope: first pulse after the start trigger, a pattern longer than BUFFER_S, all lines low after the
last pulse, after Stop, when the program is closed and when it is ended by force in the middle of a pulse. The VR controller plays with the clock of the analog outputs as well: an ao line of the same
board cannot be used while it does.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np

from ...engine.auxrec.last_resort import LastResort
from ...engine.auxrec.pulse_out import PulseOut, is_digital, split_line
from ...engine.device import Wire
from ...engine.stim.own import BOARD_V
from ...engine.stim.precision import BoardLimits


@dataclass
class Supply:
    """What one part of the board still gets."""
    task: object
    plays: list
    digital: bool
    total: int
    sent: int = 0


def set_low(lines) -> None:
    """(digital, analog) lines, by another process than the program: see last_resort.py."""
    import nidaqmx
    board = NiPulseOut.__new__(NiPulseOut)
    board._ni, board._lines = nidaqmx, lines
    board._low()


class NiPulseOut(PulseOut):
    driver, title = "ni", "NI board"
    wiring = (Wire("pulse_out.start_in", "Input of the start trigger", "terminal", full=True),)
    note = "The lines of the stimulation are entered on the Stimulation page, each with its module. They are on the board that gets the start trigger."
    BUFFER_S, PIECE_S = 20.0, 1.0

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._supplies: list[Supply] = []
        self._lines: tuple = ([], [])  # digital, analog: those that were used
        self._thread, self._halt = None, threading.Event()
        self._problem, self._given = "", 0
        self._last_resort = LastResort(__name__)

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

    def limits(self) -> BoardLimits:
        from nidaqmx.constants import TriggerUsage
        from nidaqmx.system import Device, PhysicalChannel
        name = self.start_in.strip("/").split("/")[0]
        board, port = Device(name), PhysicalChannel(f"{name}/port0")

        def ask(what, otherwise):
            try:
                return what()
            except Exception:  # the driver has no such property for a board that cannot do it
                return otherwise
        start = TriggerUsage.START
        digital = ask(lambda: port.do_samp_clk_supported and start in board.do_trig_usage, False)
        analog = ask(lambda: board.ao_samp_clk_supported and start in board.ao_trig_usage, False)
        return BoardLimits(self.label, float(ask(lambda: board.do_max_rate, 0.0)) if digital else 0.0, float(ask(lambda: board.ao_max_rate, 0.0)) if analog else 0.0,
                           int(ask(lambda: port.do_port_width, 0)), int(ask(lambda: len(board.ao_physical_chans), 0)))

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
        from nidaqmx.constants import AcquisitionType, Edge, RegenerationMode
        self.end()
        parts = {True: [p for p in plays if is_digital(p.line)], False: [p for p in plays if not is_digital(p.line)]}
        self._lines = tuple(list(dict.fromkeys([*old, *(p.line for p in parts[d])])) for old, d in zip(self._lines, (True, False)))
        self._low()
        self._last_resort.watch(self._lines)
        total = self.length(plays)
        buffer = total if at_once else min(total, round(self.BUFFER_S * self.rate))  # fire() plays the same buffer again and again
        try:
            for digital, make in ((True, self._digital), (False, self._analog)):
                its = parts[digital]
                if not its:
                    continue
                task = make([p.line for p in its])
                self._supplies.append(Supply(task, its, digital, total))
                task.timing.cfg_samp_clk_timing(self.rate, sample_mode=AcquisitionType.FINITE, samps_per_chan=total)
                if abs(float(task.timing.samp_clk_rate) - self.rate) > 1e-6 * self.rate:
                    raise RuntimeError(f"the board cannot give {self.rate:g} samples per second.")
                task.out_stream.output_buf_size = buffer
                if buffer < total:
                    task.out_stream.regen_mode = RegenerationMode.DONT_ALLOW_REGENERATION
                if not at_once:
                    task.triggers.start_trigger.cfg_dig_edge_start_trig(self.start_in, Edge.RISING)
                elif digital and parts[False]:  # started by software, the digital lines together with the analog ones
                    task.triggers.start_trigger.cfg_dig_edge_start_trig(f"/{split_line(its[0].line)[0]}/ao/StartTrigger", Edge.RISING)
            for s in self._supplies:
                while self._send(s, buffer - s.sent):
                    pass
            if not at_once:
                for s in self._supplies:
                    s.task.start()
        except Exception:
            self.end()
            raise
        if not at_once:
            self._halt = threading.Event()
            self._thread = threading.Thread(target=self._keep_supplied, args=(self._halt,), name="pulses", daemon=True)
            self._thread.start()

    def _send(self, s: Supply, room: int) -> bool:
        """Give the board the next piece. False: all is given, or there is no room for a piece."""
        left = s.total - s.sent
        n = min(left, max(2, round(self.PIECE_S * self.rate)))
        if n == 0 or room < n:
            return False
        high = self.samples(s.plays, s.sent, n)
        if n < left:
            n = self.whole(high)
        values = high[:, :n] if s.digital else np.stack([self.volts(p, n, s.sent) for p in s.plays])
        s.task.write(values if len(s.plays) > 1 else values[0], auto_start=False, timeout=10.0)
        s.sent += n
        return True

    def _keep_supplied(self, halt) -> None:
        """In a thread of its own, until the pulses are over or something fails."""
        supplies = self._supplies
        try:
            while not halt.wait(self.PIECE_S / 4):
                for s in supplies:
                    while not halt.is_set() and self._send(s, int(s.task.out_stream.space_avail)):
                        pass
                if all([s.task.is_task_done() for s in supplies]):  # raises if the board has stopped with an error
                    return
        except Exception as error:
            if halt.is_set():
                return
            self._given = min(s.sent for s in supplies)  # at most
            problem = f"the board has stopped before the pulses were over: {error}"
            try:
                self._stop()
            except Exception as again:
                problem += f" Its lines may be high: {again}. Switch the stimulator off."
            self._problem = problem

    def fire(self) -> None:
        for s in self._supplies:
            s.task.stop()  # over since the last call; the samples stay in the board's buffer
        for s in self._supplies:  # digital first: it waits for the analog one
            s.task.start()

    def problem(self) -> str:
        return self._problem

    def played(self) -> int:
        return max((int(s.task.out_stream.total_samp_per_chan_generated) for s in list(self._supplies)), default=self._given)

    def end(self) -> None:
        self._halt.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=15)
        self._problem, self._given = "", 0
        self._stop()

    def close(self) -> None:
        super().close()
        self._last_resort.close()

    def _stop(self) -> None:
        supplies, self._supplies = self._supplies, []
        failed = []
        for s in supplies:
            try:
                s.task.close()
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
