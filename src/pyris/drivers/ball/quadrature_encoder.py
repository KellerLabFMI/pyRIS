"""An incremental rotary encoder (signals A and B) at the axis of the wheel or ball, counted by a counter of an NI board.

The counter of the board counts every edge by itself, so no way is lost while nobody asks. pyRIS reads it every few milliseconds
and reports the difference. With decoding X4 an encoder of 1024 pulses gives 4096 counts for one turn. There is no rotation.

NI-DAQmx gives the position as an angle, computed from the pulses in one turn. Here it is told as many as make one count one
degree, so the angle is the count: how many NI's unit "ticks" stand for with X2 and X4 is not said in its manual. Rigbox reads the
Kübler encoders of its wheels in the same way: X4, on demand, and with a counter that starts again after 2^32.

Not yet run with an encoder. CHECK there: a running animal counts forward (else: reversed), and one turn gives pulses x decoding.
"""

from __future__ import annotations

import time

from ...engine.device import Wire
from ...engine.vrcontrol.device import Ball

DECODING = {"X1": ("X_1", 1), "X2": ("X_2", 2), "X4": ("X_4", 4),  # NI's name, counts for one pulse of the encoder
            "two_pulses": ("TWO_PULSE_COUNTING", 1)}  # an encoder that pulses on A forward and on B backward
PERIOD = 2 ** 32  # the counters of all boards that NI-DAQmx supports have 32 bits


class QuadratureEncoder(Ball):
    driver, title = "quadrature_encoder", "Rotary encoder (A and B at a counter)"
    note = ("Power the encoder with 5 V only: with 24 V many encoders put out 24 V, which destroys the inputs of the board. "
            "The board needs a counter for encoders, which a USB-6001 or USB-6008 does not have.")
    wiring = (Wire("ball.encoder.counter", "Counter for the encoder", "counter", full=True,
                   hint="Not one that another program of this computer uses"),
              Wire("ball.encoder.a_terminal", "Input of signal A", "terminal", full=True, needed=False, hint="Empty: the usual one of the counter"),
              Wire("ball.encoder.b_terminal", "Input of signal B", "terminal", full=True, needed=False, hint="Empty: the usual one of the counter"))
    LARGEST, GLITCHES = 0, False  # the counter counts each edge, whatever the speed: no jumps that would have to be halved
    REPORT_S = 0.004
    task = None

    def open(self) -> str:
        import nidaqmx
        from nidaqmx import constants
        from nidaqmx.system import PhysicalChannel
        e = self.cfg["ball"]["encoder"]
        counter = str(e["counter"] or "").strip().lstrip("/")
        if not counter:
            raise RuntimeError("the counter of the encoder is not entered (ball.encoder.counter).")
        name, per_pulse = DECODING[e["decoding"]]
        if constants.UsageTypeCI.POSITION_ANGULAR_ENCODER not in PhysicalChannel(counter).ci_meas_types:
            raise RuntimeError(f"{counter} cannot count an encoder with the signals A and B. It needs another board, for example of the X series.")
        self.task = nidaqmx.Task()
        try:
            ch = self.task.ci_channels.add_ci_ang_encoder_chan(
                counter, decoding_type=getattr(constants.EncoderType, name), zidx_enable=False, units=constants.AngleUnits.DEGREES,
                pulses_per_rev=360 // per_pulse, initial_angle=0.0)
            for key, terminal in (("a", e["a_terminal"]), ("b", e["b_terminal"])):
                if terminal:
                    setattr(ch, f"ci_encoder_{key}_input_term", str(terminal))
                if float(e["filter_us"]):
                    setattr(ch, f"ci_encoder_{key}_input_dig_fltr_min_pulse_width", float(e["filter_us"]) * 1e-6)
                    setattr(ch, f"ci_encoder_{key}_input_dig_fltr_enable", True)
            self.task.start()
            self._last, self._asked = self._position(), time.perf_counter()
            self.label = f"Encoder on {counter} (A: {ch.ci_encoder_a_input_term}, B: {ch.ci_encoder_b_input_term})"
        except Exception:
            self.close()
            raise
        return self.label

    def _position(self) -> int:
        return round(self.task.read())

    def start(self) -> None:
        self._last = self._position()

    def read(self, timeout_s: float) -> list[tuple[float, float]]:
        end = time.perf_counter() + timeout_s
        while True:
            time.sleep(max(0.0, min(self._asked + self.REPORT_S, end) - time.perf_counter()))
            self._asked = time.perf_counter()
            now = self._position()
            moved = (now - self._last + PERIOD // 2) % PERIOD - PERIOD // 2  # also right where the counter starts again
            self._last = now
            if moved:
                return [(float(moved if self.cfg["ball"]["encoder"]["reversed"] else -moved), 0.0)]  # forward is negative, as with the mouse
            if self._asked >= end:
                return []

    def close(self) -> None:
        task, self.task = self.task, None
        if task is not None:
            task.close()
