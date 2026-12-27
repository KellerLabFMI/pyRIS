"""Detectors on analog inputs of the NI board that moves two galvos or a MEMS mirror (drivers/scanner/ni_galvos.py, ni_mems.py).

The inputs run without a pause, a whole number of samples per pixel, from the same clock of the board as the galvos, and their start
starts these. Frame n begins n frames after the first sample, and later by the start delay, because the mirrors follow late. The samples of
a pixel are averaged; those of the turns at the end of the lines are dropped. A MEMS mirror is not equally fast everywhere, so there the pixels
have different numbers of samples (mems.edges).

With digitizer.clock at laser there is one sample for each pulse of the laser instead, on the ticks that drivers/ni_laser_clock.py makes of them for the inputs
and the galvos. The scanner starts them once both are ready (go). All inputs have to be read at the same time then, so a board that goes from one input to the
next can only have one detector.

The numbers of the pixels are those of the board (16 bit, input_range_v is 32767), not volts. Nothing is lost silently: a buffer that
overflows ends the scan.

Not tried on hardware. CHECK on the first setup: the sign of the signal (digitizer.polarity), and that the amplifiers of the detectors are as
fast as a pixel. With the pulses of the laser they have to be slow enough that the board meets the light of a pulse, and fast enough that it is gone
before the next one.
"""

import time

import numpy as np

from ...engine.device import Wire
from ...engine.twophoton.devices import Digitizer, turn_lines
from ...engine.twophoton import mems
from ...engine.twophoton.scan import BOARD, GALVOS, LASER, MEMS, by_laser, edges
from .. import devices, ni_laser_clock
from ..scanner.ni_galvos import same_rate


def _any_rate(cfg):
    """The device in devices/ does not say it."""
    device = devices("digitizer").get(cfg["hardware"].get("digitizer"))
    return not _by_laser(cfg) and (device is None or "input_rate_mhz" not in device.settings.get("digitizer", {}))


def _two_galvos(cfg):
    return cfg["scan"]["mirrors"] == GALVOS


def _by_laser(cfg):
    return _two_galvos(cfg) and by_laser(cfg)


class NiAnalog(Digitizer):
    driver, title = "ni_analog", "Detectors on analog inputs of an NI board"
    mirrors = (GALVOS, MEMS)
    wiring = (
        Wire("digitizer.inputs.*", "Analog input of the detector", "ai", hint="On the board that moves the mirrors"),
        Wire("digitizer.polarity", "More light gives", "choice", options=((1, "a higher voltage"), (-1, "a lower voltage"))),
        Wire("digitizer.input_range_v", "Range of the inputs (± V)", "number", start=True),
        Wire("digitizer.input_rate_mhz", "Samples of each input (MS/s)", "number", start=True, applies=_any_rate,
             hint="As many as the board can do. A pixel has a whole number of them, which are averaged"),
        Wire("digitizer.clock", "The inputs are read", "choice", start=True, applies=_two_galvos,
             options=((BOARD, "all the time"), (LASER, "once for each pulse of the laser")),
             hint="With each pulse for lasers of a few MHz or less, as for three photons"),
        Wire("digitizer.clock_in", "Pulses of the laser", "terminal", full=True, applies=_by_laser,
             hint="A TTL output of the laser with one pulse for each pulse of light, also while its shutter is closed"),
        Wire("digitizer.clock_counters.*", "Free counter for the pulses of the laser", "counter", applies=_by_laser),
        Wire("digitizer.clock_delay_us", "From such a pulse to the sample (µs)", "number", start=True, applies=_by_laser, hint="Where the image is brightest"),
        Wire("imaging_laser.pulse_mhz", "Pulses of light at the sample (MHz)", "number", applies=_by_laser, hint="Behind the pulse picker. 1 MHz is one per µs"),
        Wire("power.max_pulse_nj", "Highest energy of a pulse at the surface of the sample (nJ)", "number", applies=_by_laser,
             hint="mW divided by MHz. Choose it for the shallowest depth that you image: there most of it reaches the focus"),
    )

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d, self.device, self.task = cfg["digitizer"], cfg["scanner"]["device"], None
        self.per_line = None  # samples; known once a scan has started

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
        self.plan, self.edges, limit = plan, None, float(self.d["input_range_v"])
        room_s, setting = float(self.d["buffer_s"]), "scan.pixel_us"
        if plan.mirrors == MEMS:
            self.edges, self.per_line, rate = mems.edges(plan), plan.line_samples, mems.rate_hz(self.cfg)
            self.swept = self.per_line
            room_s, setting = room_s + float(self.cfg["mems"]["ramp_ms"]) / 1000, "digitizer.input_rate_mhz"  # nobody reads until the mirror swings
        else:
            self.per_pixel = int(self.d["samples_per_pixel"])
            self.per_line = plan.line_px * self.per_pixel
            self.swept = plan.sweep_px * self.per_pixel
            if plan.edge_px:
                self.edges = edges(plan, self.per_pixel)
            rate = self.per_pixel * 1e6 / plan.pixel_us
        self.latest = (1 + (plan.mirrors == MEMS)) * self.per_line  # a MEMS mirror can be late by a whole period
        self.per_frame = self.per_line * plan.roi[3]
        self.set_line_offset(self.line_offset)
        self.n, self.filled = 0, 0  # the next frame; samples of it that are here
        self.samples = np.empty((plan.channels, self.per_frame + self.latest), np.int16)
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

    def set_line_offset(self, samples):
        """Also while it runs: from the next frame on."""
        late = int(self.d["start_delay"]) + int(samples)
        if late < 0 or (self.per_line is not None and late > self.latest):
            raise ValueError("The line offset has to leave the first pixel between the start of its line and that of the next one.")
        super().set_line_offset(samples)

    def read(self, timeout_s):
        late = min(int(self.d["start_delay"]) + self.line_offset, self.latest)
        missing = self.per_frame + late - self.filled
        end = time.monotonic() + timeout_s
        while self.task.in_stream.avail_samp_per_chan < missing:  # a read that times out would lose what it has
            if time.monotonic() > end:
                return None
            time.sleep(0.001)
        c, (h, w) = self.plan.channels, self.plan.shape
        if missing > 0:
            new = self.room[:c * missing].reshape(c, missing)
            self.reader.read_int16(new, number_of_samples_per_channel=missing, timeout=1.0)
            self.samples[:, self.filled:self.filled + missing] = new
            self.filled += missing
        lines = self.samples[:, late:late + self.per_frame].reshape(c, h, self.per_line)
        if self.edges is None:
            mean = lines[:, :, :w * self.per_pixel].reshape(c, h, w, self.per_pixel).sum(axis=3, dtype=np.int32) / np.float32(self.per_pixel)
        else:
            mean, first = np.empty((c, h, w), np.float32), self.n * h % 2  # is the first line one of those that go back?
            for k, e in ((first, self.edges), (1 - first, self.swept - self.edges[::-1])):  # there and back
                mean[:, k::2] = np.add.reduceat(lines[:, k::2, :e[-1]], e[:-1], axis=2, dtype=np.int32) / np.diff(e).astype(np.float32)
        out = np.clip(np.rint(int(self.d["polarity"]) * mean), -32768, 32767).astype(np.int16)
        self.filled -= self.per_frame
        self.samples[:, :self.filled] = self.samples[:, self.per_frame:self.per_frame + self.filled].copy()
        i, self.n = self.n, self.n + 1
        return i, turn_lines(out, i * h)

    def waiting(self):
        return 0 if self.task is None else int(self.task.in_stream.avail_samp_per_chan) // self.per_frame

    def stop(self):
        task, self.task = self.task, None
        if task is not None:
            task.close()
