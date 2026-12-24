"""A rotary encoder at the axis of the ball or wheel, whose decoder gives the speed as a voltage on an analog input.

One count is 1 mV for 1 s, so the sum of all counts is the way, as with the optical mouse, and cm per count x 1000 is cm/s per
volt. There is no rotation. A voltage within the dead band is taken for a ball at rest: the decoder's zero is not exactly 0 V.

The board can sample its analog inputs for only one program at a time: this input must not be on the board of the auxiliary
recorder's inputs.

Not yet run with an encoder. CHECK there: a running animal gives a positive voltage, and how far from 0 V it is at rest.
"""

from __future__ import annotations

import numpy as np

from ...engine.device import Wire
from ...engine.vrcontrol.device import Ball


class RotaryEncoder(Ball):
    driver, title = "rotary_encoder", "Rotary encoder (speed as a voltage)"
    wiring = (Wire("ball.input", "Analog input with the speed", "ai", full=True, hint="Not on the board of the auxiliary recorder's inputs"),)
    LARGEST, GLITCHES = 0, False  # a voltage has no jumps that would have to be halved
    REPORT_S = 0.004
    task = None

    def open(self) -> str:
        import nidaqmx
        from nidaqmx.constants import AcquisitionType, TerminalConfiguration
        from nidaqmx.stream_readers import AnalogSingleChannelReader
        b = self.cfg["ball"]
        line = str(b["input"] or "").strip()
        if not line:
            raise RuntimeError("the analog input of the encoder is not entered (ball.input).")
        rate = float(b["sample_rate_hz"])
        self.block = max(1, round(rate * self.REPORT_S))
        self.task = nidaqmx.Task()
        try:
            self.task.ai_channels.add_ai_voltage_chan(line, min_val=-10.0, max_val=10.0, terminal_config=TerminalConfiguration[b["terminal"]])
            self.task.timing.cfg_samp_clk_timing(rate, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=round(10 * rate))
            self.rate = float(self.task.timing.samp_clk_rate)
            self._reader = AnalogSingleChannelReader(self.task.in_stream)
        except Exception:
            self.close()
            raise
        self.label = f"Encoder on {line}"
        return self.label

    def start(self) -> None:
        self.task.stop()
        self.task.start()

    def read(self, timeout_s: float) -> list[tuple[float, float]]:
        n = max(1, min(50, self.task.in_stream.avail_samp_per_chan // self.block))
        volts = np.empty(n * self.block)
        self._reader.read_many_sample(volts, len(volts), timeout=1.0 + timeout_s)
        return [(c, 0.0) for v in volts.reshape(n, -1).mean(axis=1) if (c := self._speed_counts(float(v)))]

    def _speed_counts(self, volts: float) -> float:
        """Forward is negative, as with the mouse (signals.advance)."""
        return 0.0 if abs(volts) <= float(self.cfg["ball"]["dead_band_v"]) else -1000.0 * volts * self.block / self.rate

    def close(self) -> None:
        task, self.task = self.task, None
        if task is not None:
            task.close()
