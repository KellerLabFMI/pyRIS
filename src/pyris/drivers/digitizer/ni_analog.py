"""Detectors on analog inputs of the NI board that moves two galvos or a MEMS mirror (drivers/scanner/ni_galvos.py, ni_mems.py).

The inputs run without a pause, a whole number of samples per pixel, from the same clock of the board as the galvos, and their start
starts these. How the samples become frames: drivers/samples.py.

With digitizer.clock at laser there is one sample for each pulse of the laser instead, on the ticks that drivers/ni_laser_clock.py makes of them for the inputs
and the galvos. The scanner starts them once both are ready (go). All inputs have to be read at the same time then, so a board that goes from one input to the
next can only have one detector.

The numbers of the pixels are those of the board (16 bit, input_range_v is 32767), not volts. Nothing is lost silently: a buffer that
overflows ends the scan. With a clock from outside, the first two samples of a PXIe-6386 are not valid (NI): they are in the first frame, before the shutter opens.

Not tried on hardware. CHECK on the first setup: the sign of the signal (digitizer.polarity), and that the amplifiers of the detectors are as
fast as a pixel. With the pulses of the laser they have to be slow enough that the board meets the light of a pulse, and fast enough that it is gone
before the next one.
"""

import time

import numpy as np

from ...engine.device import Wire
from ...engine.twophoton import mems
from ...engine.twophoton.scan import BOARD, GALVOS, LASER, MEMS, by_laser
from .. import devices, ni_laser_clock
from ..samples import Samples
from ..scanner.ni_galvos import same_rate


def _any_rate(cfg):
    """The device in devices/ does not say it."""
    device = devices("digitizer").get(cfg["hardware"].get("digitizer"))
    return not ni_laser_clock.applies(cfg) and (device is None or "input_rate_mhz" not in device.settings.get("digitizer", {}))


def _two_galvos(cfg):
    return cfg["scan"]["mirrors"] == GALVOS


class NiAnalog(Samples):
    driver, title = "ni_analog", "Detectors on analog inputs of an NI board"
    mirrors = (GALVOS, MEMS)
    reads_pulses = True
    wiring = (
        Wire("digitizer.inputs.*", "Analog input of the detector", "ai", hint="On the board that moves the mirrors"),
        Wire("digitizer.polarity", "More light gives", "choice", options=((1, "a higher voltage"), (-1, "a lower voltage"))),
        Wire("digitizer.input_range_v", "Range of the inputs (± V)", "number", start=True),
        Wire("digitizer.input_rate_mhz", "Samples of each input (MS/s)", "number", start=True, applies=_any_rate,
             hint="As many as the board can do. A pixel has a whole number of them, which are averaged"),
        Wire("digitizer.clock", "The inputs are read", "choice", start=True, applies=_two_galvos,
             options=((BOARD, "all the time"), (LASER, "once for each pulse of the laser")),
             hint="With each pulse for lasers of a few MHz or less, as for three photons"),
        *ni_laser_clock.wires(),
    )

    task = None

    def open(self):
        self.check_mirrors()
        self.need(self.cfg["scanner"], "scanner", "device")
        self.need(self.d, "digitizer", "polarity", "input_range_v", *(["input_rate_mhz"] if not by_laser(self.cfg) else []))
        self.inputs = [str(v or "") for v in self.d["inputs"]][:len(self.cfg["channels"])]
        if len(self.inputs) < len(self.cfg["channels"]) or not all(self.inputs):
            raise RuntimeError("not entered in the rig file: digitizer.inputs, one for each detector")
        if self.d["polarity"] not in (1, -1):
            raise RuntimeError("digitizer.polarity has to be 1 or -1.")
        import nidaqmx.system
        board = nidaqmx.system.Device(self.device)
        product = board.product_type
        self.check_identity(product)
        if by_laser(self.cfg):
            if ni_laser_clock.missing(self.cfg):
                raise RuntimeError(f"not entered in the rig file: {', '.join(ni_laser_clock.missing(self.cfg))}")
            if len(self.inputs) > 1 and not board.ai_simultaneous_sampling_supported:
                raise RuntimeError(f"NI {product} reads one input after the other, so only one of them would meet the light of a pulse. With digitizer.clock at "
                                   "laser it can have one detector; two need a board that reads all inputs at once.")
        self.label = f"NI {product} ({self.device}), {', '.join(self.inputs)}"
        self.connected = True

    def start(self, plan):
        import nidaqmx
        from nidaqmx.constants import AcquisitionType
        from nidaqmx.stream_readers import AnalogUnscaledReader
        self.stop()
        self._prepare(plan)
        limit, room_s, setting = float(self.d["input_range_v"]), float(self.d["buffer_s"]), "scan.pixel_us"
        if plan.mirrors == MEMS:
            rate = mems.rate_hz(self.cfg)
            room_s, setting = room_s + float(self.cfg["mems"]["ramp_ms"]) / 1000, "digitizer.input_rate_mhz"  # nobody reads until the mirror swings
        else:
            rate = self.per_pixel * 1e6 / plan.pixel_us
        self.room = np.empty(self.samples.size, np.int16)
        t = self.task = nidaqmx.Task()
        for name in self.inputs[:plan.channels]:
            t.ai_channels.add_ai_voltage_chan(f"{self.device}/{name}", min_val=-limit, max_val=limit)
        room = int(max(rate * room_s, 3 * self.per_frame))
        if by_laser(self.cfg):
            t.timing.cfg_samp_clk_timing(rate * 1.05, source=ni_laser_clock.output(self.cfg), sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=room)
        else:
            t.timing.cfg_samp_clk_timing(rate, sample_mode=AcquisitionType.CONTINUOUS, samps_per_chan=room)
            same_rate(t, rate, setting)
        self.reader = AnalogUnscaledReader(t.in_stream)
        t.start()  # and with it the mirrors, if the board itself is the clock

    def read(self, timeout_s):
        missing = self._missing()
        end = time.monotonic() + timeout_s
        while self.task.in_stream.avail_samp_per_chan < missing:  # a read that times out would lose what it has
            if time.monotonic() > end:
                return None
            time.sleep(0.001)
        if missing > 0:
            c = self.plan.channels
            new = self.room[:c * missing].reshape(c, missing)
            self.reader.read_int16(new, number_of_samples_per_channel=missing, timeout=1.0)
            self.samples[:, self.filled:self.filled + missing] = new
            self.filled += missing
        return self._frame()

    def waiting(self):
        return 0 if self.task is None else int(self.task.in_stream.avail_samp_per_chan) // self.per_frame

    def stop(self):
        task, self.task = self.task, None
        if task is not None:
            task.close()
