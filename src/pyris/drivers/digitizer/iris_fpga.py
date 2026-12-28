"""NI 5772 digitizer on a PXIe FPGA card (PXIe-7965R, PXIe-7975R) with the FPGA program of the lab's present software.

The FPGA program (bitfile) turns the 800 MS/s signal into pixels: it waits for the line trigger of the scanner, sums
samples_per_pixel samples through its 80 MHz filter for each pixel, and puts the lines of both directions into a FIFO. It
also makes the line pulse that clocks the galvo. Its samples are cycles of its 200 MHz clock; in each, 4 values arrive.
It always sends both channels, also when only one is wanted. Its 32 bit numbers are divided by digitizer.data_scaling, as the present
software does; without this most of them do not fit into the 16 bit of a pixel.

The bitfile is not part of this repository (its licence has to be cleared); digitizer.bitfile is its path on the PC,
which is entered in the lab's private settings, not here.
What the bitfile does not say about itself has to be entered: how two channels share the 32 bit FIFO (digitizer.packing)
and the coefficients of the filter. They are in devices/, next to the signature of the bitfile that they belong to. Without
them the driver refuses to open.

Written from the names of its registers and the source of the present software. On the card of rig4 it took dark frames at the
expected rate (2026-12-23); an image was not yet compared with one of the present software. CHECK: still open on the rig.
"""

import ctypes
import time
from pathlib import Path, PureWindowsPath

import numpy as np

from ...engine.config import LAB_REPO
from ...engine.device import Wire
from ...engine.twophoton.devices import Digitizer, turn_lines


class IrisFpga(Digitizer):
    driver, title = "iris_fpga", "NI 5772 with the FPGA program of the lab"
    wiring = (
        Wire("digitizer.resource", "Name of the card in NI MAX", "text", hint="For example PXI1Slot4"),
        Wire("digitizer.bitfile", "FPGA program", "file", hint="The .lvbitx file on this computer that belongs to this card"),
        Wire("digitizer.start_delay", "Start delay (samples)", "number", start=True, hint="Brings the two scan directions in line"),
    )
    FIFO = "FIFO 5772"
    CHANNELS = 2  # in the FIFO, whatever is recorded

    def __init__(self, cfg, world=None):
        super().__init__(cfg, world)
        self.d = cfg["digitizer"]
        self.session = None
        self.running = False
        self.room, self.asked = 0, None  # of the buffer in this computer, in numbers
        self.took = {}  # seconds of the steps of the last start, and from its end to the first frame

    def open(self):
        self.check_mirrors()
        if not self.d["bitfile"]:
            raise RuntimeError("digitizer.bitfile is not entered: the path of the FPGA program (.lvbitx) on this computer. Enter it on the "
                               "Settings page (Digitizer, Bitfile) and restart pyRIS, or for all users in pyris/rigs/<setup>/rig.yaml "
                               f"of {LAB_REPO}.")
        self.need(self.d, "digitizer", "resource", "signature", "packing", "cosine", "sine", "data_scaling")
        if self.d["packing"] not in ("interleaved", "two_int16"):
            raise RuntimeError("digitizer.packing has to be interleaved or two_int16.")
        if not self.d["data_scaling"] > 0:
            raise RuntimeError("digitizer.data_scaling has to be larger than 0.")
        if not Path(self.d["bitfile"]).exists():
            raise RuntimeError(f"There is no bitfile {self.d['bitfile']}.")
        try:
            import nifpga
        except ImportError:
            raise RuntimeError("the package nifpga is missing: uv sync --extra digitizer-ni-flexrio") from None
        bitfile = nifpga.Bitfile(self.d["bitfile"])
        if bitfile.signature != self.d["signature"]:  # another program would understand the registers differently
            raise RuntimeError(f"the bitfile has the signature {bitfile.signature}, not {self.d['signature']}.")
        self.session = nifpga.Session(bitfile, self.d["resource"], no_run=True, reset_if_last_session_on_exit=True)
        self.label = f"NI 5772 ({self.d['resource']}), {PureWindowsPath(self.d['bitfile']).stem}"
        self.connected = True

    def _write(self, name, value):
        self.session.registers[name].write(value)

    def start(self, plan):
        x0, _, width, _ = plan.roi
        if plan.channels > self.CHANNELS:
            raise RuntimeError(f"The FPGA card has {self.CHANNELS} channels, not {plan.channels}.")
        per_pixel = int(self.d["samples_per_pixel"])
        self.plan, self.n = plan, 0
        self.per_frame = plan.swept_lines * width * (1 if self.d["packing"] == "two_int16" else self.CHANNELS)
        self.left = 0
        self.took, begin = {}, time.perf_counter()

        def done(step):
            self.took[step] = time.perf_counter() - begin - sum(self.took.values())
        self.session.abort()
        self.fifo = self.session.fifos[self.FIFO]
        # The buffer is made once and kept, as in the present software: it takes long, and after the reset the card already gets ready for
        # its first frame.
        asked = int(self.per_frame * max(4, plan.scan_rate_hz * float(self.d["buffer_s"])))
        if asked != self.asked:
            self.asked = None
            self.fifo.stop()
            self.room = self.fifo.configure(asked)
            self.asked = asked
        done("buffer")
        self.session.reset()  # sets all registers to their defaults, so it comes before they are written
        done("reset")
        self._write("samps-per-pix", per_pixel)
        self._write("samps-per-line", width * per_pixel)
        # the region is cut out by waiting longer; on the way back its other edge comes first. CHECK the direction
        if x0 + x0 + width != plan.full[0]:
            raise RuntimeError("Until it is checked on the rig, the region has to be in the middle of the lines (x).")
        self.running = True
        self.set_line_offset(self.line_offset)
        if self.d["startup_delay"] is not None:
            self._write("StartupDelay", int(self.d["startup_delay"]))
        self._write("cos coeff", list(self.d["cosine"]))
        self._write("sine coeff", list(self.d["sine"]))
        self.fifo.stop()
        self.fifo.start()
        # one buffer for all frames. fifo.read() of nifpga makes a list of Python numbers: 0.6 million per frame are too slow
        self.memory = (self.fifo._ctype_type * self.per_frame)()
        self.numbers = np.frombuffer(self.memory, dtype=np.dtype(self.fifo._ctype_type))
        if self.numbers.itemsize != 4:
            raise RuntimeError(f"the FIFO has {8 * self.numbers.itemsize} bit numbers, not 32 bit.")
        self.session.run()
        done("registers and start")
        self.started = time.perf_counter()

    def set_line_offset(self, samples):
        """The register is read at every line trigger. CHECK that it may be written during a scan."""
        wait = int(self.d["start_delay"]) + int(samples)
        if wait < 0:
            raise ValueError(f"The phase offset has to be at least {-int(self.d['start_delay'])} samples.")
        super().set_line_offset(samples)
        if self.running:
            self._write("samples to wait after trigger", wait + self.plan.roi[0] * int(self.d["samples_per_pixel"]))

    def read(self, timeout_s):
        import nifpga
        try:
            left = ctypes.c_size_t()
            self.fifo._read_func(self.fifo._session, self.fifo._number, self.memory, self.per_frame, int(timeout_s * 1000), left)
        except nifpga.FifoTimeoutError:
            return None
        self.left = int(left.value)
        if self.left + self.per_frame >= self.room:  # what did not fit is gone, and all later pixels would be at wrong places
            raise RuntimeError("this computer was too slow: the buffer of the FPGA card is full")
        data = self.numbers.view(np.int32)
        h, w, c = self.plan.swept_lines, self.plan.roi[2], self.plan.channels
        if self.d["packing"] == "two_int16":
            lines = data.astype("<i4").view("<i2").reshape(h, w, 2).transpose(2, 0, 1)[:c]
        else:
            data = np.rint(data.astype(np.float32) / np.float32(self.d["data_scaling"]))  # as LabVIEW: single, half to even, limited
            lines = np.clip(data, -32768, 32767).astype(np.int16).reshape(h, w, self.CHANNELS).transpose(2, 0, 1)[:c]
        if self.n == 0:
            self.took["first frame"] = time.perf_counter() - self.started
        i, self.n = self.n, self.n + 1
        return i, turn_lines(lines, i * h)

    def waiting(self):
        return self.left // max(1, self.per_frame)

    def stop(self):
        self.running = False
        if self.session is not None and hasattr(self, "fifo"):
            self.session.abort()
            self.fifo.stop()

    def close(self):
        try:
            super().close()
        finally:
            if self.session is not None:
                self.session.close()
                self.session = self.asked = None
