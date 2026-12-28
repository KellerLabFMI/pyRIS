"""What the drivers of an AlazarTech digitizer have in common (digitizer/alazar.py, digitizer/alazar_pulses.py): the card, its inputs, its clock, its trigger and the
way in which the records come: "NPT AutoDMA" of the maker's library ATSApi. The card writes into buffers of this computer by itself. If they are not emptied in time, it
first fills its own memory, then it stops with an error. A trigger that comes while the card is not ready is lost without a word, so a driver has to make sure before
a scan that a record, and the time that the card needs after it (alazar.rearm_samples, in its data sheet), fit between two triggers.

Written from the ATS-SDK Guide of AlazarTech. Not tried on a card.
"""

import ctypes
import math
import mmap
import sys

import numpy as np

from ..engine.device import Need, Wire
from ..engine.twophoton.devices import Digitizer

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
         22: "ATS9625", 24: "ATS9626", 25: "ATS9360", 27: "ATS9370", 29: "ATS9373", 30: "ATS9416", 33: "ATS9371", 35: "ATS9352"}
OLDEST = 11  # those before are PCI cards, which do this in another way
PENDING_FULL = 0x10000051
NPT, START_BY_CALL, INTERLEAVED, FOR_EVER = 0x200, 0x1, 0x1000, 0x7FFFFFFF
STEP, LEAST = 128, 256  # samples of a record: a multiple of it, which fits all cards, and the shortest one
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


INPUTS_FIT = Need("1, 2 or 4 detectors: the card cannot record another number of inputs together.", lambda cfg, beside: len(cfg["channels"]) in (1, 2, 4), "detector")
INPUTS = (
    Wire("digitizer.inputs.*", "Input of the detector on the card", "text", hint="A, B, C or D"),
    Wire("digitizer.polarity", "More light gives", "choice", options=((1, "a higher voltage"), (-1, "a lower voltage"))),
    Wire("digitizer.input_range_v", "Range of the inputs (± V)", "number", start=True),
)
REARM = Wire("alazar.rearm_samples", "Samples until the card is ready for the next trigger", "number", hint="Re-arm time in its data sheet")


class AlazarCard(Digitizer):
    dll = handle = None
    running = False
    RATE = "digitizer.sample_rate_mhz"  # where the rate of the card is entered

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d, self.a, self.device, self.buffers, self.taken = cfg["digitizer"], cfg["alazar"], cfg["scanner"]["device"], [], 0

    def _entered(self) -> None:
        """An error for what is missing in the settings beside the card and its inputs."""

    def _rate(self) -> float:
        """Samples per second of each input."""
        section, key = self.RATE.split(".")
        return float(self.cfg[section][key]) * 1e6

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
        self.need(self.cfg["scanner"], "scanner", "device")
        self.need(self.d, "digitizer", "polarity", "input_range_v")
        self.need(self.a, "alazar", "rearm_samples")
        if self.d["polarity"] not in (1, -1):
            raise RuntimeError("digitizer.polarity has to be 1 or -1.")
        self.inputs = [str(v or "").strip().upper() for v in self.d["inputs"]][:len(self.cfg["channels"])]
        if len(self.inputs) < len(self.cfg["channels"]) or not all(len(v) == 1 and "A" <= v <= "P" for v in self.inputs):
            raise RuntimeError("digitizer.inputs has to be a letter of the card for each detector, for example A, B.")
        if len(set(self.inputs)) < len(self.inputs):
            raise RuntimeError("digitizer.inputs: two detectors cannot have the same input.")
        self._entered()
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
        self.bits, self.wide = bits.value, bits.value > 8  # two bytes for a sample; the bits of the converter are the highest ones
        self.interleaved = kind != ATS9462  # the others can mix the samples of the channels, whether they have a memory or not
        self._set_up()
        self.label = f"AlazarTech {self.kind}, {', '.join(self.inputs)}"
        self.connected = True

    def _set_up(self):
        """Clock, inputs and trigger. What this card cannot do, its library refuses."""
        a, rate = self.a, round(self._rate() / 1e6, 6)
        clock = _choice(CLOCKS, a["clock"], "alazar.clock")
        code = _choice(RATES, rate, self.RATE) if a["clock"] == "internal" else OWN_RATE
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

    def _begin(self, plan, records, length, buffers_hz):
        """Armed: a record of so many samples with each trigger from now on, and a buffer for so many records."""
        mask, active = 0, plan.channels
        for name in self.inputs[:active]:
            mask |= 1 << ord(name) - ord("A")
        self.order = np.argsort(np.argsort([ord(n) for n in self.inputs[:active]]))  # the card gives them in the order of its letters
        self.mixed, self.shape = active > 1 and self.interleaved, (records, length, active)
        self._make_buffers(records * length * active * (2 if self.wide else 1), buffers_hz)
        self.running, self.taken = True, 0
        self._call("SetRecordSize", U32(0), U32(length))
        self._call("BeforeAsyncRead", U32(mask), ctypes.c_long(0), U32(length), U32(records), U32(FOR_EVER), U32(NPT | START_BY_CALL | (INTERLEAVED if self.mixed else 0)))
        for b in self.buffers:
            self._post(b)
        self._call("StartCapture")

    def _make_buffers(self, size, rate_hz):
        n = max(4, math.ceil(rate_hz * float(self.d["buffer_s"])))
        n = max(4, min(n, MOST_BYTES // size))
        if len(self.buffers) != n or len(self.buffers[0]) != size:
            self.buffers = []
            self.buffers = [np.frombuffer(mmap.mmap(-1, size), np.uint8) for _ in range(n)]  # whole pages, as the card needs them
        self.bytes = size

    def _post(self, buffer):
        self._call("PostAsyncBuffer", ctypes.c_void_p(buffer.ctypes.data), U32(self.bytes))

    def _next(self, timeout_s):
        """The buffer that is filled next, or None. It has to be given back (_post)."""
        buffer = self.buffers[self.taken % len(self.buffers)]
        f = self.dll.AlazarWaitAsyncBufferComplete
        f.restype = U32
        code = f(self.handle, ctypes.c_void_p(buffer.ctypes.data), U32(max(1, int(timeout_s * 1000))))
        if code == TIMEOUT:
            return None
        if code != SUCCESS:  # also if the buffers were full: what did not fit is gone, and all later lines would be at wrong places
            raise RuntimeError(f"the AlazarTech card stopped: {self._words(code)}. If its buffers were full, this computer was too slow")
        self.taken += 1
        return buffer

    def _of_channel(self, buffer, k):
        """[record, sample] of the k-th detector, as the card gave them."""
        data, (records, length, active), j = buffer.view(np.uint16) if self.wide else buffer, self.shape, int(self.order[k])
        return data.reshape(records, length, active)[:, :, j] if self.interleaved else data.reshape(active, records, length)[j]

    def waiting(self):
        """Buffers that are full."""
        if not self.running:
            return 0
        n = ctypes.c_long()
        self._call("GetParameter", ctypes.c_uint8(0), U32(PENDING_FULL), ctypes.byref(n))
        return int(n.value)

    def _abort(self):
        if self.running:
            self._call("AbortAsyncRead")  # if it fails, the buffers stay: the card may still write into them
            self.running = False

