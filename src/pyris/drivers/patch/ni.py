"""Patch clamp with an NI board (nidaqmx): any amplifier with analog outputs and an input for an external command.

  analog inputs   continuous, on the clock of the board. If the program does not fetch the samples in time, the driver reports an error
                  instead of leaving some out
  command         one analog output. Waveforms run on the sample clock of the inputs, so both stay together to the sample
  pulses          one counter each, prepared beforehand and started by software
  start trigger   one digital line

Not yet run on a board. CHECK there:
  - the internal channel that reads the output back (`_ao0_vs_aognd`) exists on this board, and how much it takes over from its neighbours
  - finite pulses need two counters on boards of the M series (the other one is then not free), one on the X series
  - a prepared output starts again after stop() without being written anew
  - the output keeps the last value of a waveform when its task is closed
"""

from __future__ import annotations

import numpy as np

from ...engine.ephys.device import PatchBoard, missing, pulse_output


class NiPatch(PatchBoard):
    driver, title = "ni", "NI board"

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._ai = self._ao = self._line = None
        self._pulses: dict = {}
        self._ni = None

    def open(self) -> str:
        if gaps := missing(self.cfg):
            raise RuntimeError(f"Not entered yet: {', '.join(gaps)}.")
        import nidaqmx
        import nidaqmx.system
        dev = self.dev = str(self.cfg["patch"]["device"])
        product = nidaqmx.system.Device(dev).product_type
        self.check_identity(product)
        self._ni = nidaqmx
        self.hold(0.0)
        if self.cfg["patch"]["start_line"]:
            self._line = nidaqmx.Task()
            self._line.do_channels.add_do_chan(f"{dev}/{self.cfg['patch']['start_line']}")
            self._line.write(False, auto_start=True)
        self.label = f"NI {product} ({dev})"
        return self.label

    # ------------------------------------------------------------------ inputs
    def start(self) -> None:
        from nidaqmx.constants import AcquisitionType, OverwriteMode, TerminalConfiguration
        from nidaqmx.stream_readers import AnalogMultiChannelReader
        p = self.cfg["patch"]
        limit = float(p["range_v"])
        self._ai = task = self._ni.Task()
        try:
            for c in self.cfg["channels"]:
                own = str(c["input"]).startswith("_")  # a channel inside the board has its own way of measuring
                task.ai_channels.add_ai_voltage_chan(
                    f"{self.dev}/{c['input']}", min_val=-limit, max_val=limit,
                    terminal_config=TerminalConfiguration["DEFAULT" if own else p["terminal"]])
            size = max(10 * self.block, round(self.rate * float(p["buffer_s"])))
            task.timing.cfg_samp_clk_timing(self.rate, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=size)
            task.in_stream.input_buf_size = size
            task.in_stream.over_write = OverwriteMode.DO_NOT_OVERWRITE_UNREAD_SAMPLES
            self.rate = float(task.timing.samp_clk_rate)
            self._reader = AnalogMultiChannelReader(task.in_stream)
            self._volts = np.empty((len(self.cfg["channels"]), self.block))
            task.start()
        except Exception:
            self.stop()
            raise

    def read(self) -> np.ndarray:
        n = self._reader.read_many_sample(self._volts, self.block, timeout=10.0 + self.block / self.rate)
        return np.clip(np.rint(self._volts[:, :n].T / self.step), -32768, 32767).astype(np.int16)

    def now(self) -> int:
        return int(self._ai.in_stream.total_samp_per_chan_acquired)

    # ------------------------------------------------------------------ command
    def _command_task(self):
        task, self._ao = self._ao, None
        if task is not None:
            task.close()
        task = self._ni.Task()
        try:
            task.ao_channels.add_ao_voltage_chan(f"{self.dev}/{self.cfg['command']['output']}", min_val=-10.0, max_val=10.0)
        except Exception:
            task.close()
            raise
        return task

    def hold(self, volts: float) -> None:
        with self._command_task() as task:
            task.write(float(volts), auto_start=True)

    def play(self, volts: np.ndarray, again: bool = False) -> int:
        from nidaqmx.constants import AcquisitionType
        self._ao = task = self._command_task()
        try:
            task.timing.cfg_samp_clk_timing(self.rate, source=f"/{self.dev}/ai/SampleClock", samps_per_chan=len(volts),
                                            sample_mode=AcquisitionType.CONTINUOUS if again else AcquisitionType.FINITE)
            task.write(np.asarray(volts, dtype=float), auto_start=False)
            task.start()
        except Exception:
            self._ao = None
            task.close()
            raise
        return self.now()

    # ------------------------------------------------------------------ pulses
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

    # ------------------------------------------------------------------ end
    def stop(self) -> None:
        if self._ni is None:
            return
        problems = []

        def ai():
            task, self._ai = self._ai, None
            if task is not None:
                task.close()
        for do in (lambda: self.hold(0.0), self.disarm, lambda: self.start_line(False), ai):
            try:
                do()
            except Exception as error:
                problems.append(str(error))
        if problems:
            raise RuntimeError("; ".join(problems))

    def close(self) -> None:
        try:
            self.stop()
        finally:
            line, self._line = self._line, None
            if line is not None:
                line.close()
