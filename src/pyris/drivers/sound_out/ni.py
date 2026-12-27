"""Sound from the analog outputs of an NI board (nidaqmx), started by its trigger input and timed by its clock.

The board plays from a buffer of BUFFER_S that a thread refills. If the computer is too slow for that, the board stops with an error and the sound ends;
nothing is ever played twice.

Not yet run on a board. CHECK there with an oscilloscope and a microphone, before an animal is near the speaker: the first sound after the start trigger, the
volts, 0 V between the sounds, after the last one, after Stop and when the program is closed.
"""

from __future__ import annotations

import threading

from ...engine.auxrec.sound_out import SoundOut, split_output
from ...engine.device import Wire
from ...engine.stim.own import BOARD_V


class NiSoundOut(SoundOut):
    driver, title = "ni", "NI board"
    wiring = (Wire("sound_out.start_in", "Input of the start trigger", "terminal", full=True),)
    note = "The output of the speaker is entered on the page Sensory stimuli, with the module Sound."
    BUFFER_S, PIECE_S = 4.0, 0.5

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._task = self._thread = None
        self._halt = threading.Event()
        self._lines: list = []
        self._problem = self._name = ""
        self._called = False

    def open(self) -> str:
        import nidaqmx
        import nidaqmx.system
        self._ni = nidaqmx
        dev = self.start_in.strip("/").split("/")[0]
        if not dev:
            raise RuntimeError("the input of the start trigger is not entered (sound_out.start_in).")
        product = nidaqmx.system.Device(dev).product_type
        self.check_identity(product)
        self.label = f"NI {product} ({dev})"
        return self.label

    def _outputs(self, lines):
        task = self._ni.Task()
        try:
            for line in lines:
                task.ao_channels.add_ao_voltage_chan("/".join(split_output(line)), min_val=-BOARD_V, max_val=BOARD_V)
        except Exception:
            task.close()
            raise
        return task

    def load(self, plays, on_call=None) -> None:
        from nidaqmx.constants import AcquisitionType, Edge, RegenerationMode
        self.end()
        self._problem, self._called = "", False
        if on_call:
            (self._name, plays), = on_call.items()  # only one module uses the card
        lines = [p.line for p in plays]
        self._lines = list(dict.fromkeys([*self._lines, *lines]))
        self._silence()
        if on_call:
            self._load_whole(plays, lines)
            return
        piece, buffer = round(self.PIECE_S * self.rate), round(self.BUFFER_S * self.rate)
        total = max(buffer, self.length(plays))
        try:
            task = self._task = self._outputs(lines)
            task.timing.cfg_samp_clk_timing(self.rate, sample_mode=AcquisitionType.FINITE, samps_per_chan=total)
            if abs(float(task.timing.samp_clk_rate) - self.rate) > 1e-6 * self.rate:
                raise RuntimeError(f"the board cannot give {self.rate:g} samples per second.")
            task.out_stream.output_buf_size = buffer
            task.out_stream.regen_mode = RegenerationMode.DONT_ALLOW_REGENERATION
            task.triggers.start_trigger.cfg_dig_edge_start_trig(self.start_in, Edge.RISING)
            self._write(task, plays, 0, buffer)
            task.start()
        except Exception:
            self.end()
            raise
        self._halt = threading.Event()
        self._thread = threading.Thread(target=self._refill, args=(task, plays, buffer, total, piece, self._halt), name="sound", daemon=True)
        self._thread.start()

    def _load_whole(self, plays, lines) -> None:
        """All of it into the memory of the board, to be played again and again."""
        from nidaqmx.constants import AcquisitionType
        total = self.length(plays)
        try:
            task = self._task = self._outputs(lines)
            task.timing.cfg_samp_clk_timing(self.rate, sample_mode=AcquisitionType.FINITE, samps_per_chan=total)
            if abs(float(task.timing.samp_clk_rate) - self.rate) > 1e-6 * self.rate:
                raise RuntimeError(f"the board cannot give {self.rate:g} samples per second.")
            task.out_stream.output_buf_size = total
            self._write(task, plays, 0, total)
        except Exception:
            self.end()
            raise

    def fire(self, name) -> bool:
        assert name == self._name
        if self._called:
            if not self._task.is_task_done():
                return False
            self._task.stop()
        self._task.start()
        self._called = True
        return True

    def _write(self, task, plays, first, n, timeout=10.0):
        volts = self.chunk(plays, first, n)
        task.write(volts if len(plays) > 1 else volts[0], auto_start=False, timeout=timeout)

    def _refill(self, task, plays, first, total, piece, halt):
        try:
            while first < total and not halt.is_set():
                n = min(piece, total - first)
                room = int(task.out_stream.space_avail)
                if room < n:  # also while it waits for the start trigger
                    halt.wait(self.PIECE_S / 4)
                    continue
                self._write(task, plays, first, n)
                first += n
        except Exception as error:
            if not halt.is_set():
                self._problem = f"the sound card has stopped: {error}"

    def problem(self) -> str:
        return self._problem

    def played(self) -> int:
        return int(self._task.out_stream.total_samp_per_chan_generated) // self.factor if self._task is not None else 0

    def end(self) -> None:
        self._halt.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=10)
        task, self._task, self._problem = self._task, None, ""
        try:
            if task is not None:
                task.close()
        finally:
            self._silence()

    def _silence(self) -> None:
        if self._lines:
            with self._outputs(self._lines) as task:
                task.write([0.0] * len(self._lines) if len(self._lines) > 1 else 0.0, auto_start=True)
