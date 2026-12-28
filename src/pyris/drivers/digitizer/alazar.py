"""AlazarTech digitizers (ATS cards with PCI Express) for the detectors of a two-photon microscope with a resonant mirror.

The card only takes samples. The line clock, which the FPGA program makes in the other setups, comes from a counter of the scanner's NI board: with
every pulse of the resonant scanner it gives two ticks, half a period apart. They move the y galvo (scanner.line_clock_in), and a cable takes them to
the trigger input of the card. The first tick starts a record that holds both lines of the period; the card ignores the second one, because it is still
busy. The pixels are cut out of the record here, so the line offset can be changed while it runs. The counter starts when the card is armed, therefore
the first record and the first sample of the galvo belong together.

Records come through "NPT AutoDMA" of the maker's library ATSApi: the card writes into buffers of this computer by itself, one buffer per frame. If they
are not emptied in time, the card first fills its own memory, then it stops with an error. A trigger that comes while the card is not ready is lost
without a word, and from then on the image would stand a line pair too low. So the driver refuses to start if a record, and the time that the card
needs after it (alazar.rearm_samples, in its data sheet), do not fit into the period.

The numbers of the pixels: 32767 is digitizer.input_range_v, whatever the resolution of the card.

Written from the ATS-SDK Guide of AlazarTech. Not tried on a card. CHECK on the first setup:
  - the edge and the level of the trigger, with an oscilloscope at the cable: one record per period, none lost in a long recording (a slide that
    does not move has to stay at the same line from the first frame to the last)
  - which line of the image is the first one, and that the galvo moves with it (scanner.line_clock_in is the counter's own output)
  - the layout of two channels in a buffer: a signal on one input only has to be in one channel only
  - the sign (digitizer.polarity), and that the end of digitizer.input_range_v is not reached
  - the pulses of the opto laser in the turn-round: the second tick comes 0.5 % of a period early
"""

import ctypes
import math
import mmap
import sys

import numpy as np

from ...engine.device import Need, Wire
from ...engine.twophoton.devices import Digitizer, do_all, turn_lines
from ...engine.twophoton.scan import RESONANT, make_plan
from ..scanner.ni_resonant import ticks

SUCCESS, TIMEOUT = 512, 579  # return codes
U32 = ctypes.c_uint32
RATES = {1: 0x14, 2: 0x18, 5: 0x1A, 10: 0x1C, 20: 0x1E, 25: 0x21, 50: 0x22, 100: 0x24, 125: 0x25, 160: 0x26, 180: 0x27, 200: 0x28, 250: 0x2B,
         400: 0x2D, 500: 0x30, 800: 0x32, 1000: 0x35, 1200: 0x37, 1500: 0x3A, 1600: 0x3B, 1800: 0x3D, 2000: 0x3F}  # MS/s
RANGES = {0.04: 0x2, 0.05: 0x3, 0.08: 0x4, 0.1: 0x5, 0.2: 0x6, 0.4: 0x7, 0.5: 0x8, 0.8: 0x9, 1.0: 0xA, 2.0: 0xB, 4.0: 0xC, 5.0: 0xD, 8.0: 0xE,
          10.0: 0xF, 16.0: 0x12, 20.0: 0x10, 40.0: 0x11, 1.25: 0x21, 2.5: 0x25, 0.125: 0x28, 0.25: 0x30}  # plus and minus, V
TRIGGER_RANGES = {"5 V": (0, 5.0), "1 V": (1, 1.0), "2.5 V": (3, 2.5), "TTL": (2, 3.3)}
COUPLINGS, IMPEDANCES = {"AC": 1, "DC": 2}, {50: 2, 1_000_000: 1}
CLOCKS = {"internal": 1, "external": 2, "external slow": 4}
OWN_RATE = 0x40  # with an external clock
ATS9462 = 11
KINDS = {11: "ATS9462", 13: "ATS9870", 14: "ATS9350", 15: "ATS9325", 16: "ATS9440", 17: "ATS9410", 18: "ATS9351", 19: "ATS9310", 21: "ATS9850",
         22: "ATS9625", 24: "ATS9626", 25: "ATS9360", 27: "ATS9370", 29: "ATS9373", 30: "ATS9416"}
OLDEST = 11  # those before are PCI cards, which do this in another way
PENDING_FULL = 0x10000051
NPT, START_BY_CALL, INTERLEAVED, FOR_EVER = 0x200, 0x1, 0x1000, 0x7FFFFFFF
STEP, LEAST = 128, 256  # samples of a record: a multiple of it, which fits all cards, and the shortest one
SPACING = 0.495  # of a period, between the two ticks: the counter has to be ready again before the next pulse
MOST_BYTES = 1 << 30  # of all buffers


def _library():
    name = "ATSApi.dll" if sys.platform == "win32" else "libATSApi.so"
    try:
        return ctypes.CDLL(name)
    except OSError as error:
        raise RuntimeError(f"the library of AlazarTech is not installed on this computer ({name}). It comes with the driver of the card") from error


def _choice(table, value, name):
    if value not in table:
        raise RuntimeError(f"{name} can be {', '.join(f'{k:g}' if isinstance(k, (int, float)) else k for k in sorted(table))}, not {value}.")
    return table[value]


def _line_fits(cfg) -> tuple[int, int]:
    """(samples of a line, those that fit into half a period of the scanner) with the settings as they are."""
    d, plan = cfg["digitizer"], make_plan(cfg)
    return plan.full[0] * int(d["samples_per_pixel"]), math.floor(float(d["sample_rate_mhz"]) * 1e6 / plan.line_rate_hz)


class Alazar(Digitizer):
    driver, title = "alazar", "AlazarTech digitizer"
    needs = (Need("1, 2 or 4 detectors: the card cannot record another number of inputs together.", lambda cfg, beside: len(cfg["channels"]) in (1, 2, 4), "detector"),
             Need(lambda cfg: "Fewer samples for a pixel, or a higher rate: a line takes {:,} samples and only {:,} fit into half a period of the scanner. Both are entered with the "
                              "lines.".format(*_line_fits(cfg)),
                  lambda cfg, beside: _line_fits(cfg)[0] <= _line_fits(cfg)[1], applies=lambda cfg: cfg["scan"]["mirrors"] == RESONANT))
    wiring = (
        Wire("digitizer.inputs.*", "Input of the detector on the card", "text", hint="A, B, C or D"),
        Wire("digitizer.polarity", "More light gives", "choice", options=((1, "a higher voltage"), (-1, "a lower voltage"))),
        Wire("digitizer.input_range_v", "Range of the inputs (± V)", "number", start=True),
        Wire("digitizer.sample_rate_mhz", "Samples of each input (MS/s)", "number", start=True, hint="With an external clock: its frequency"),
        Wire("digitizer.samples_per_pixel", "Samples of a pixel, which are averaged", "number", start=True, hint="More give less noise, as long as a line fits into half a period of the scanner"),
        Wire("digitizer.start_delay", "Start delay (samples)", "number", start=True, hint="Brings the two scan directions in line"),
        Wire("alazar.rearm_samples", "Samples until the card is ready for the next trigger", "number", hint="Re-arm time in its data sheet"),
        Wire("alazar.sync_in", "Pulse of the resonant scanner, on its NI board", "terminal", full=True, hint="One per period"),
        Wire("alazar.counter", "Counter that makes the line clock", "counter",
             hint="Its output, for example PFI12 of ctr0, goes to the trigger input of the card. The line pulse of the scanner is then /Dev1/Ctr0InternalOutput"),
        Wire("alazar.delay_counter", "A second counter, to delay the line clock", "counter", needed=False,
             hint="Only if the pulse does not come where the mirror turns round"),
    )

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d, self.a, self.device = cfg["digitizer"], cfg["alazar"], cfg["scanner"]["device"]
        self.dll = self.handle = self.plan = None
        self.tasks, self.buffers, self.running, self.period_s = [], [], False, None

    # ------------------------------------------------------------------ the card
    def _call(self, name, *args):
        f = getattr(self.dll, f"Alazar{name}")
        f.restype = U32
        code = f(self.handle, *args)
        if code != SUCCESS:
            raise RuntimeError(f"the AlazarTech card refuses {name}: {self._words(code)}")

    def _words(self, code):
        self.dll.AlazarErrorToText.restype = ctypes.c_char_p
        return (self.dll.AlazarErrorToText(U32(code)) or b"").decode("latin-1") or f"error {code}"

    def open(self):
        self.check_mirrors()
        self.need(self.cfg["scanner"], "scanner", "device", "line_clock_in")
        self.need(self.d, "digitizer", "polarity", "input_range_v", "sample_rate_mhz", "samples_per_pixel")
        self.need(self.a, "alazar", "sync_in", "counter", "rearm_samples")
        if self.d["polarity"] not in (1, -1):
            raise RuntimeError("digitizer.polarity has to be 1 or -1.")
        self.inputs = [str(v or "").strip().upper() for v in self.d["inputs"]][:len(self.cfg["channels"])]
        if len(self.inputs) < len(self.cfg["channels"]) or not all(len(v) == 1 and "A" <= v <= "P" for v in self.inputs):
            raise RuntimeError("digitizer.inputs has to be a letter of the card for each detector, for example A, B.")
        if len(set(self.inputs)) < len(self.inputs):
            raise RuntimeError("digitizer.inputs: two detectors cannot have the same input.")
        own = f"/{self.device}/{str(self.a['counter']).capitalize()}InternalOutput"
        if str(self.cfg["scanner"]["line_clock_in"]).lower() != own.lower():  # else the beam could stand on one line while images come
            raise RuntimeError(f"scanner.line_clock_in has to be {own}: the line clock of this digitizer comes from that counter.")
        if float(self.a["delay_us"]) and not self.a["delay_counter"]:
            raise RuntimeError("not entered in the rig file: alazar.delay_counter, the second counter that alazar.delay_us needs")
        self.dll = _library()
        f = self.dll.AlazarGetBoardBySystemID
        f.restype = ctypes.c_void_p
        handle = f(U32(int(self.a["system"])), U32(int(self.a["board"])))
        if not handle:
            raise RuntimeError("there is no AlazarTech card, or another program has it")
        self.handle = ctypes.c_void_p(handle)
        kind = self.dll.AlazarGetBoardKind(self.handle)
        self.kind = KINDS.get(kind, f"ATS card (type {kind})")
        if kind < OLDEST:
            raise RuntimeError(f"this AlazarTech card (type {kind}) is a PCI card, which pyRIS does not know. It needs one with PCI Express.")
        self.check_identity(self.kind)
        memory, bits = U32(), ctypes.c_uint8()
        self._call("GetChannelInfo", ctypes.byref(memory), ctypes.byref(bits))
        self.wide = bits.value > 8  # two bytes for a sample; the bits of the converter are the highest ones
        self.interleaved = kind != ATS9462  # the others can mix the samples of the channels, whether they have a memory or not
        self._set_up()
        self.label = f"AlazarTech {self.kind}, {', '.join(self.inputs)}"
        self.connected = True

    def _set_up(self):
        """Clock, inputs and trigger. What this card cannot do, its library refuses."""
        a, rate = self.a, float(self.d["sample_rate_mhz"])
        clock = _choice(CLOCKS, a["clock"], "alazar.clock")
        code = _choice(RATES, rate, "digitizer.sample_rate_mhz") if a["clock"] == "internal" else OWN_RATE
        self._call("SetCaptureClock", U32(clock), U32(code), U32(0), U32(0))
        volts = _choice(RANGES, float(self.d["input_range_v"]), "digitizer.input_range_v")
        coupling, ohm = _choice(COUPLINGS, a["coupling"], "alazar.coupling"), _choice(IMPEDANCES, int(a["impedance_ohm"]), "alazar.impedance_ohm")
        for name in self.inputs:
            bit = U32(1 << ord(name) - ord("A"))
            self._call("InputControlEx", bit, U32(coupling), U32(volts), U32(ohm))
            if a["bandwidth_limit"]:
                self._call("SetBWLimit", bit, U32(1))
        code, top = _choice(TRIGGER_RANGES, a["trigger_range"], "alazar.trigger_range")
        if not abs(float(a["trigger_level_v"])) <= top:
            raise RuntimeError(f"alazar.trigger_level_v is outside the range of the trigger input, ±{top:g} V.")
        level = round(128 + 127 * float(a["trigger_level_v"]) / top)
        self._call("SetExternalTrigger", U32(COUPLINGS["DC"]), U32(code))
        # first engine: rising edge of the trigger input; the second one off
        self._call("SetTriggerOperation", U32(0), U32(0), U32(2), U32(1), U32(level), U32(1), U32(3), U32(1), U32(128))
        self._call("SetTriggerDelay", U32(0))
        self._call("SetTriggerTimeOut", U32(0))  # waits for ever; it never starts by itself

    # ------------------------------------------------------------------ the line clock
    def _measure(self):
        """Seconds of a period of the resonant scanner, which swings already. A wrong terminal is found here."""
        import nidaqmx
        from nidaqmx.constants import AcquisitionType
        nominal = 1 / float(self.cfg["scan"]["resonance_hz"])
        with nidaqmx.Task() as t:
            c = t.ci_channels.add_ci_period_chan(f"{self.device}/{self.a['counter']}", min_val=nominal / 2, max_val=nominal * 2)
            c.ci_period_term = str(self.a["sync_in"])
            t.timing.cfg_implicit_timing(sample_mode=AcquisitionType.FINITE, samps_per_chan=200)
            try:
                period = float(np.median(t.read(number_of_samples_per_channel=200, timeout=2.0)))
            except nidaqmx.errors.DaqError as error:
                raise RuntimeError(f"no pulses of the resonant scanner at {self.a['sync_in']} (alazar.sync_in): {error}") from error
        if abs(period / nominal - 1) > 0.05:
            raise RuntimeError(f"{self.a['sync_in']} gives {1 / period:.0f} pulses per second instead of {1 / nominal:.0f}, one per period of the "
                               "resonant scanner (alazar.sync_in).")
        return period

    def _clock(self):
        """Two ticks per period, from the next pulse on."""
        source, delay, counter = str(self.a["sync_in"]), float(self.a["delay_us"]) * 1e-6, f"{self.device}/{self.a['counter']}"
        if delay:
            source = f"/{self.device}/{str(self.a['delay_counter']).capitalize()}InternalOutput"
        ticks(self.tasks, counter, 200e-9, SPACING * self.period_s, 2, source)
        if delay:  # last: the other one is ready by then
            ticks(self.tasks, f"{self.device}/{self.a['delay_counter']}", delay, 400e-9, 1, str(self.a["sync_in"]))

    # ------------------------------------------------------------------ a scan
    def start(self, plan):
        self.stop()
        if plan.channels not in (1, 2, 4):
            raise RuntimeError(f"The card records 1, 2 or 4 channels together, not {plan.channels}.")
        if plan.swept_lines % 2:
            raise RuntimeError("This digitizer needs an even number of lines: each record holds two of them.")
        self.period_s = self._measure()
        delay = float(self.a["delay_us"]) * 1e-6
        if not 0 <= delay <= 0.95 * self.period_s:
            raise RuntimeError(f"alazar.delay_us has to be less than one period of the scanner, {self.period_s * 1e6:.1f} µs.")
        rate = float(self.d["sample_rate_mhz"]) * 1e6
        self.plan, self.n = None, 0
        self.per_pixel = int(self.d["samples_per_pixel"])
        self.half = round(self.period_s / 2 * rate)
        line = plan.full[0] * self.per_pixel
        room = math.floor(self.period_s * rate * 0.995) - int(self.a["rearm_samples"])  # the scanner is not perfectly steady
        needed = int(self.d["start_delay"]) + self.line_offset + self.half + line
        if line > self.half:
            raise RuntimeError(f"A line of {plan.full[0]} pixels with {self.per_pixel} samples each is longer than half a period of the scanner. "
                               "Take fewer samples for a pixel (digitizer.samples_per_pixel).")
        self.length = max(LEAST, min(math.ceil((needed + line // 20) / STEP), room // STEP) * STEP)  # and something for the line offset
        if needed > self.length or self.length > room:
            raise RuntimeError(f"Both lines of a period take {needed} samples from the trigger on, but the card has only {max(0, room // STEP * STEP)} until it has to be "
                               "ready for the next trigger. The pulse has to come when the mirror turns round: enter alazar.delay_us with a second counter, "
                               "and a smaller start delay; or take fewer samples for a pixel.")
        self.plan = plan
        self.records = plan.swept_lines // 2
        mask, active = 0, plan.channels
        for name in self.inputs[:active]:
            mask |= 1 << ord(name) - ord("A")
        self.order = np.argsort(np.argsort([ord(n) for n in self.inputs[:active]]))  # the card gives them in the order of its letters
        size = self.records * self.length * active * (2 if self.wide else 1)
        flags = NPT | START_BY_CALL | (INTERLEAVED if active > 1 and self.interleaved else 0)
        self._make_buffers(size, plan.scan_rate_hz)
        self.running = True
        self._call("SetRecordSize", U32(0), U32(self.length))
        self._call("BeforeAsyncRead", U32(mask), ctypes.c_long(0), U32(self.length), U32(self.records), U32(FOR_EVER), U32(flags))
        for b in self.buffers:
            self._post(b)
        self._call("StartCapture")
        self._clock()  # last: now the galvo and the card begin with the same tick

    def _make_buffers(self, size, rate_hz):
        n = max(4, math.ceil(rate_hz * float(self.d["buffer_s"])))
        n = max(4, min(n, MOST_BYTES // size))
        if len(self.buffers) != n or len(self.buffers[0]) != size:
            self.buffers = []
            self.buffers = [np.frombuffer(mmap.mmap(-1, size), np.uint8) for _ in range(n)]  # whole pages, as the card needs them
        self.bytes = size

    def _post(self, buffer):
        self._call("PostAsyncBuffer", ctypes.c_void_p(buffer.ctypes.data), U32(self.bytes))

    def _begins(self, late):
        """Where the lines of both directions begin in a record. The way back meets the other edge of the region first."""
        x0, _, w, _ = self.plan.roi
        return late + x0 * self.per_pixel, late + self.half + (self.plan.full[0] - x0 - w) * self.per_pixel

    def set_line_offset(self, samples):
        """Also while it runs: from the next frame on."""
        late = int(self.d["start_delay"]) + int(samples)
        if late < 0 or (self.plan is not None and late + self.half + self.plan.full[0] * self.per_pixel > self.length):
            raise ValueError("The phase offset has to leave both lines inside the time that the card records.")
        super().set_line_offset(samples)

    def read(self, timeout_s):
        buffer = self.buffers[self.n % len(self.buffers)]
        f = self.dll.AlazarWaitAsyncBufferComplete
        f.restype = U32
        code = f(self.handle, ctypes.c_void_p(buffer.ctypes.data), U32(max(1, int(timeout_s * 1000))))
        if code == TIMEOUT:
            return None
        if code != SUCCESS:  # also if the buffers were full: what did not fit is gone, and all later lines would be at wrong places
            raise RuntimeError(f"the AlazarTech card stopped: {self._words(code)}. If its buffers were full, this computer was too slow")
        frame = self._pixels(buffer.view(np.uint16) if self.wide else buffer)
        self._post(buffer)
        i, self.n = self.n, self.n + 1
        return i, turn_lines(frame)

    def _pixels(self, data):
        c, w, per = self.plan.channels, self.plan.roi[2], self.per_pixel
        if self.interleaved:
            data = data.reshape(self.records, self.length, c)
        else:
            data = data.reshape(c, self.records, self.length)
        out = np.empty((c, 2 * self.records, w), np.int16)
        middle, more = (32768, 1) if self.wide else (128, 256)
        factor = np.float32(int(self.d["polarity"]) * more / per)
        for way, begin in enumerate(self._begins(int(self.d["start_delay"]) + self.line_offset)):
            for k in range(c):
                j = int(self.order[k])
                x = data[:, begin:begin + w * per, j] if self.interleaved else data[j, :, begin:begin + w * per]
                x = x.reshape(self.records, w, per)
                total = x[..., 0].astype(np.int32)
                for i in range(1, per):
                    total += x[..., i]
                out[k, way::2] = np.clip(np.rint((total - middle * per) * factor), -32768, 32767)
        return out

    def waiting(self):
        if not self.running:
            return 0
        n = ctypes.c_long()
        self._call("GetParameter", ctypes.c_uint8(0), U32(PENDING_FULL), ctypes.byref(n))
        return int(n.value)

    def _end_clock(self):
        while self.tasks:
            self.tasks.pop().close()

    def _abort(self):
        if self.running:
            self._call("AbortAsyncRead")  # if it fails, the buffers stay: the card may still write into them
            self.running = False

    def stop(self):
        do_all(self._end_clock, self._abort)
