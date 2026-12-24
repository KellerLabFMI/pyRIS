"""Analog inputs of an NI board (nidaqmx), sampled continuously on the clock of the board.

Not yet run on a board. If the program does not fetch the samples in time, the driver reports an error instead of leaving
some out (its default for a continuous task, set here all the same).
"""

from __future__ import annotations

import numpy as np

from ...engine.auxrec.device import AnalogIn
from ...engine.device import Wire
from ...engine.sampling import InputLimits


class NiAnalogIn(AnalogIn):
    driver, title = "ni", "NI board"
    wiring = (Wire("analog_in.device", "Name in NI MAX", "board"), Wire("channels.*.input", "Input", "ai"))
    task = None

    def open(self) -> str:
        import nidaqmx.system
        dev = str(self.cfg["analog_in"]["device"])
        board = nidaqmx.system.Device(dev)
        product = board.product_type
        self.check_identity(product)
        wiring = self.cfg["analog_in"]["terminal"]
        self.inputs = tuple(c.name.split("/")[-1] for c in board.ai_physical_chans
                            if wiring == "DEFAULT" or wiring in [t.name for t in c.ai_term_cfgs])
        self.label = f"NI {product} ({dev})"
        try:
            self.limits = InputLimits(self.label, float(board.ai_max_single_chan_rate), float(board.ai_max_multi_chan_rate), bool(board.ai_simultaneous_sampling_supported))
        except Exception:  # only for the tip about short steps: recording does without it
            self.limits = None
        return self.label

    def start(self) -> None:
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, OverwriteMode, TerminalConfiguration
        from nidaqmx.stream_readers import AnalogMultiChannelReader
        a = self.cfg["analog_in"]
        limit = float(a["range_v"])
        self.task = nidaqmx.Task()
        try:
            for c in self.cfg["channels"]:
                self.task.ai_channels.add_ai_voltage_chan(f"{a['device']}/{c['input']}", min_val=-limit, max_val=limit,
                                                          terminal_config=TerminalConfiguration[a["terminal"]])
            size = max(10 * self.block, round(self.rate * float(a["buffer_s"])))
            self.task.timing.cfg_samp_clk_timing(self.rate, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=size)
            self.task.in_stream.input_buf_size = size
            self.task.in_stream.over_write = OverwriteMode.DO_NOT_OVERWRITE_UNREAD_SAMPLES
            self.rate = float(self.task.timing.samp_clk_rate)
            self._reader = AnalogMultiChannelReader(self.task.in_stream)
            self.task.start()
        except Exception:
            self.stop()
            raise

    def read(self) -> np.ndarray:
        data = np.empty((len(self.cfg["channels"]), self.block))
        n = self._reader.read_many_sample(data, self.block, timeout=10.0 + self.block / self.rate)
        return data[:, :n].T

    def stop(self) -> None:
        task, self.task = self.task, None
        if task is not None:
            task.close()
