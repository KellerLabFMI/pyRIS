"""Patch clamp with an NI board (nidaqmx): any amplifier with analog outputs and an input for an external command.

  analog inputs   continuous, on the clock of the board. If the program does not fetch the samples in time, the driver reports an error
                  instead of leaving some out
  command         one analog output. Waveforms run on the sample clock of the inputs, so both stay together to the sample. Shorter steps come from
                  the clock of the outputs, which the board makes from the same oscillator: the two do not drift apart
  pulses          one counter each, prepared beforehand and started by software
  start trigger   one digital line

Not yet run on a board. CHECK there:
  - the internal channel that reads the output back (`_ao0_vs_aognd`) exists on this board, and how much it takes over from its neighbours
  - finite pulses need two counters on boards of the M series (the other one is then not free), one on the X series
  - a prepared output, and a prepared waveform of the command, starts again after stop() without being written anew, and the command stays at the last
    value of the waveform meanwhile
  - the output keeps the last value of a waveform when its task is closed, and stays there while the next waveform is prepared (committed)
  - a waveform that the board gives up in the middle is noticed (`failed`), and the command goes to its holding value
  - how long the start of prepared pulses and of a prepared waveform takes: "Start of the output" in the panel Closed loop
  - with steps of 10 us for the command: a long protocol ends at the same sample of the recorded command as it should (no drift)
  - the closed loop with an acceptable delay of 1 ms: what "Reached" says in its panel, and whether the board allows another way of waiting while it
    samples (`_wait`). With a USB board also with a smaller `ai_usb_xfer_req_size` of the channels
"""

from __future__ import annotations

import numpy as np

from ...engine.device import Wire
from ...engine.ephys import amplifier
from ...engine.ephys.device import PatchBoard, missing
from ...engine.sampling import InputLimits
from ...engine.stim.precision import BoardLimits
from ..ni_outputs import NiOutputs, all_of, ask


INSIDE = {"PCI": True, "PCIE": True, "PXI": True, "PXIE": True, "USB": False, "COMPACT_DAQ": False, "TCPIP": False}  # BusType of nidaqmx


class NiPatch(NiOutputs, PatchBoard):
    driver, title = "ni", "NI board"
    QUICK_S = 0.001
    wiring = (Wire("patch.device", "Name in NI MAX", "board"),
              Wire("channels.*.input", "Input", "ai"),
              Wire("channels.*.per_volt", "Units for 1 V, without the gain", "number", start=True, needed=lambda cfg: not amplifier.has_one(cfg)),
              Wire("command.output", "Output for the command", "ao"),
              Wire("command.pa_per_v", "Command in current clamp: pA for 1 V", "number", start=True, needed=lambda cfg: not amplifier.has_one(cfg)),
              Wire("command.mv_per_v", "Command in voltage clamp: mV for 1 V", "number", start=True, needed=lambda cfg: not amplifier.has_one(cfg)),
              Wire("pulse_outputs.*.counter", "Counter of the pulses", "counter", needed=False),
              Wire("pulse_outputs.*.terminal", "Terminal of the pulses", "terminal", needed=False, gives=True),
              Wire("patch.start_line", "pyRIS start trigger out", "do", needed=False, applies=lambda cfg: cfg["started_by"] == "here"))

    def __init__(self, cfg: dict, **_):
        super().__init__(cfg)
        self._ai = self._ao = self._next = self._made = None  # _next: the waveform that _ao is prepared for. _made: (that which it was made for, hz)
        self._limits: tuple = (None, None)
        self._quick = False

    def open(self) -> str:
        if gaps := missing(self.cfg):
            raise RuntimeError(f"Not entered yet: {', '.join(gaps)}.")
        import nidaqmx
        import nidaqmx.system
        dev = self.dev = str(self.cfg["patch"]["device"])
        device = nidaqmx.system.Device(dev)
        product = device.product_type
        self.check_identity(product)
        self._ni = nidaqmx
        name = f"NI {product}"
        self._limits = BoardLimits(name, analog_hz=float(ask(lambda: device.ao_max_rate, 0.0)), analog_lines=ask(lambda: len(device.ao_physical_chans), 0),
                                   inside=INSIDE.get(ask(lambda: device.bus_type.name, ""))), \
            ask(lambda: InputLimits(name, float(device.ai_max_single_chan_rate), float(device.ai_max_multi_chan_rate),
                                    bool(device.ai_simultaneous_sampling_supported)), None)
        self.hold(self.rest)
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
            self._reader, self._quick = AnalogMultiChannelReader(task.in_stream), False
            self._wait()
            task.start()
        except Exception:
            self.stop()
            raise

    def _wait(self) -> None:
        """How the driver waits for samples. It may look only now and then whether they are there, or wait until it is told, too late for blocks of a
        fraction of a millisecond. For these it looks again and again, which takes a processor of its own."""
        if (quick := self.block < self.QUICK_S * self.rate) == self._quick:
            return
        self._quick, stream = quick, self._ai.in_stream
        try:
            if quick:
                from nidaqmx.constants import WaitMode
                stream.wait_mode = WaitMode.YIELD
            else:
                del stream.wait_mode  # as usual on this board
        except Exception:  # not every board allows it while it samples. The delay that is reached is measured and shown in any case
            pass

    def read(self) -> np.ndarray:
        self._wait()
        n = self.due(self._ai.in_stream.avail_samp_per_chan)
        volts = np.empty((len(self.cfg["channels"]), n))
        self._reader.read_many_sample(volts, n, timeout=10.0 + n / self.rate)
        return np.clip(np.rint(volts.T / self.step), -32768, 32767).astype(np.int16)

    def now(self) -> int:
        return 0 if self._ai is None else int(self._ai.in_stream.total_samp_per_chan_acquired)

    # ------------------------------------------------------------------ command
    def _command_task(self):
        task, self._ao, self._next, self._made = self._ao, None, None, None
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

    def limits(self) -> tuple[BoardLimits | None, InputLimits | None]:
        return self._limits

    def _waveform(self, volts: np.ndarray, hz: float, again: bool, go) -> None:
        from nidaqmx.constants import AcquisitionType
        self._ao = task = self._command_task()
        try:
            clock = {"source": f"/{self.dev}/ai/SampleClock"} if hz == self.rate else {}  # otherwise that of the outputs
            task.timing.cfg_samp_clk_timing(hz, **clock, samps_per_chan=len(volts),
                                            sample_mode=AcquisitionType.CONTINUOUS if again else AcquisitionType.FINITE)
            if not clock and abs((real := float(task.timing.samp_clk_rate)) - hz) > 1e-6 * hz:
                raise RuntimeError(f"The board cannot give the command in steps of {1e6 / hz:g} \u00b5s, only of {1e6 / real:.4g} \u00b5s.")
            task.write(np.asarray(volts, dtype=float), auto_start=False)
            go(task)
        except Exception:
            self._ao = None
            task.close()
            raise

    def prepare(self, volts: np.ndarray, hz: float) -> None:
        from nidaqmx.constants import TaskMode
        made = self._made
        if made is not None and made[0] is volts and made[1] == hz:
            self._ao.stop()  # as it was before it was given: a new task takes much longer, and meanwhile nothing is read or answered
        else:
            self._waveform(volts, hz, False, lambda task: task.control(TaskMode.TASK_COMMIT))
            self._made = volts, hz
        self._next = volts

    def play(self, volts: np.ndarray, hz: float, again: bool = False) -> int:
        if self._next is volts and self._made[1] == hz and not again:
            self._next = None  # once: afterwards it is prepared anew
            self._ao.start()
        else:
            self._waveform(volts, hz, again, lambda task: task.start())
        return self.now()

    def failed(self) -> str:
        if self._ao is None or self._next is not None:
            return ""
        try:
            self._ao.is_task_done()
        except Exception as error:  # for example, its memory ran empty because the USB was busy
            return str(error)
        return ""

    # ------------------------------------------------------------------ end
    def stop(self) -> None:
        if self._ni is None:
            return

        def ai():
            task, self._ai = self._ai, None
            if task is not None:
                task.close()
        all_of(lambda: self.hold(self.rest), self.disarm, lambda: self.start_line(False), ai)

    def close(self) -> None:
        try:
            self.stop()
        finally:
            line, self._line = self._line, None
            if line is not None:
                line.close()
