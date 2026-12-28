"""LabJack, Measurement Computing and Bpod: the drivers, with imitated boards in place of the makers' libraries and of the serial port. No real one was tried."""

import ctypes
import struct
import sys
import threading
import time
import types

import numpy as np
import pytest

from pyris import drivers
from pyris.drivers import labjack, mcc
from pyris.drivers.valves import bpod
from pyris.engine.licks.valves import line_problem


def config(kind, valves=None, analog_in=None, inputs=("ai0",), rate=1000.0, **more):
    return {kind: {"device": "", "port": "COM6"}, "hardware": {"valves": valves, "analog_in": analog_in}, "channels": [{"input": i} for i in inputs],
            "analog_in": {"device": "Dev1", "sample_rate_hz": rate, "range_v": 10.0, "terminal": "RSE", "block_ms": 50.0, "trigger_block_ms": 5.0, "buffer_s": 2.0, **more}}


# ------------------------------------------------------------------ LabJack
class LJMError(Exception):
    pass


class FakeLJM(types.ModuleType):
    LJMError = LJMError

    def __init__(self, model=7):
        super().__init__("labjack.ljm")
        self.model, self.regs, self.writes, self.closed, self.stream = model, {}, [], 0, None

    def openS(self, *_):
        return 1

    def getHandleInfo(self, _):
        return self.model, 1, 470012345, 0, 0, 1000

    def eWriteNames(self, _, n, names, values):
        for name, value in zip(names[:n], values):
            self.eWriteName(1, name, value)

    def eWriteName(self, _, name, value):
        self.regs[name] = value
        self.writes.append((name, value))

    def eReadName(self, _, name):
        return self.regs.get(name, 0)

    def writeLibraryConfigS(self, *_):
        raise AssertionError("no setting of the whole library")

    def namesToAddresses(self, n, names):
        self.names = names
        return [int(a.removeprefix("AIN")) for a in names], [0] * n

    def eStreamStart(self, _, per_read, n, addresses, rate):
        assert len(addresses) == n
        self.stream = per_read, addresses
        return rate * 1.001

    def eStreamRead(self, _):
        n, ch = self.stream
        return [float(c) for _ in range(n) for c in ch], 0, 0

    def eStreamStop(self, _):
        self.stream = None

    def close(self, _):
        self.closed += 1


@pytest.fixture
def ljm(monkeypatch):
    fake = FakeLJM()
    package = types.ModuleType("labjack")
    package.ljm = fake
    monkeypatch.setitem(sys.modules, "labjack", package)
    monkeypatch.setitem(sys.modules, "labjack.ljm", fake)
    yield fake


def test_a_labjack_gets_one_pulse_and_the_line_low_after_stop(ljm):
    v = drivers.connect(config("labjack", valves="labjack-outputs"), "valves")[0]
    v.use(["LabJack/DIO2", "LabJack/DIO3"])
    assert ljm.regs["DIO2"] == 0 and ljm.regs["DIO2_EF_INDEX"] == 2
    t = time.perf_counter()
    assert v.give("LabJack/DIO2", 50) and v.give("LabJack/DIO3", 10) and time.perf_counter() - t > 0.05  # one clock: one after the other
    counts = ljm.regs["DIO2_EF_CONFIG_A"] - ljm.regs["DIO2_EF_CONFIG_B"]
    assert counts * labjack.DIVISOR[7] / labjack.CORE_HZ[7] == pytest.approx(0.05) and ljm.regs["DIO2_EF_CONFIG_C"] == 1
    ljm.writes.clear()
    v.stop()
    assert ("DIO2", 0) in ljm.writes and ("DIO3_EF_ENABLE", 0) in ljm.writes and v.give("LabJack/DIO2", 5) is False
    with pytest.raises(ValueError, match="DIO1 of a LabJack T7 cannot time"):
        v.use(["LabJack/DIO1"])
    v.close()
    assert ljm.closed == 1 and not labjack._open


@pytest.mark.parametrize("model, scanned", [(7, ["AIN5", "AIN2"]), (8, ["AIN2", "AIN3", "AIN4", "AIN5"])])
def test_the_inputs_of_a_labjack_in_the_order_of_the_channels(ljm, model, scanned):
    ljm.model = model
    a = drivers.connect(config("labjack", analog_in="labjack-inputs", inputs=("ai5", "ai2"), terminal="DIFF" if model == 8 else "RSE"), "analog_in")[0]
    a.start()
    assert ljm.names == scanned and a.rate == pytest.approx(1001)
    assert a.read().tolist()[0] == [5.0, 2.0]
    a.stop()
    a.close()
    assert ljm.stream is None and ljm.closed == 1


# ------------------------------------------------------------------ Measurement Computing
class FakeMcc(mcc._Common):
    """In place of the class for one library."""
    name, serial, board = "USB-1808X", "01ABCDEF", 0

    def __init__(self, _which=""):
        self.pulses, self.closed, self.failure, self.wrong = [], 0, "", 1.0

    def _pulse(self, timer, hz):
        self.pulses.append((timer, hz))
        return hz * self.wrong, 0.5

    def pulse_off(self, timer):
        if timer > 1:
            raise RuntimeError("there is no such timer")
        self.pulses.append((timer, 0))

    def inputs(self, differential):
        return 8

    def scan(self, low, high, differential, volts, size, hz):
        self.n, self.size, self.runs, self.count, self.volts = high - low + 1, size, True, 0, volts
        self.ring, self.low = (ctypes.c_double * size)(), low
        return hz

    def come(self, scans):
        for _ in range(scans):
            for k in range(self.n):
                self.ring[self.count % self.size] = self.low + k + (self.count // self.n) / 1e6
                self.count += 1

    def progress(self):
        count = (self.count + 2 ** 31 - 300 + 2 ** 31) % 2 ** 32 - 2 ** 31 if self.count else 0
        return self.runs, self.count if self.wrong else count, -1 if not self.count else (self.count - self.n) % self.size

    def scan_off(self):
        self.runs = False

    def close(self):
        self.closed += 1


@pytest.fixture
def board(monkeypatch):
    made = []

    def make(which):
        made.append(FakeMcc())
        return made[-1]
    monkeypatch.setattr(mcc, "_make", make)
    yield made
    assert not mcc._open


def test_a_timer_of_measurement_computing_gives_one_pulse(board):
    v = drivers.connect(config("mcc", valves="mcc-outputs"), "valves")[0]
    v.use(["MCC/TMR0", "MCC/TMR1"])
    d, = board
    assert v.give("MCC/TMR0", 40) and v.give("MCC/TMR1", 40)  # each for itself
    assert d.pulses[-2:] == [(0, 12.5), (1, 12.5)]
    v.stop()
    assert d.pulses[-2:] == [(0, 0), (1, 0)]
    v.use(["MCC/TMR0"])
    d.wrong = 2.0
    with pytest.raises(RuntimeError, match="was stopped"):
        v.give("MCC/TMR0", 40)
    assert d.pulses[-1] == (0, 0)
    with pytest.raises(RuntimeError, match="no such timer"):
        v.use(["MCC/TMR2"])
    d.pulse_off = lambda t: None
    v.close()
    assert d.closed == 1


def test_the_inputs_of_measurement_computing_round_the_ring(board):
    a = drivers.connect(config("mcc", analog_in="mcc-inputs", inputs=("ai3", "ai1")), "analog_in")[0]
    d, = board
    a.start()
    assert (d.n, d.low, d.volts, d.size) == (3, 1, 10.0, 6000)
    got = []
    for _ in range(100):  # more than twice round
        d.come(a.block)
        got.append(a.read())
    got = np.concatenate(got)
    assert got.shape == (100 * a.block, 2) and np.allclose(got[:, 0], 3 + np.arange(len(got)) / 1e6) and np.allclose(got[:, 1], 1 + np.arange(len(got)) / 1e6)
    d.come(d.size // 3 + 1)
    with pytest.raises(RuntimeError, match="were lost"):
        a.read()
    d.runs = False
    with pytest.raises(RuntimeError, match="has stopped sampling"):
        a.read()
    a.close()


def test_a_board_of_measurement_computing_refuses_what_it_cannot_do(board):
    with pytest.raises(RuntimeError, match="AI SENSE"):
        drivers.connect(config("mcc", analog_in="mcc-inputs", terminal="NRSE"), "analog_in")
    a = drivers.connect(config("mcc", analog_in="mcc-inputs", rate=300e3), "analog_in")[0]
    with pytest.raises(ValueError):
        a.start()
    a.close()


def test_which_board_of_measurement_computing():
    class D:
        def __init__(self, serial):
            self.serial = serial

    def words(d):
        return "USB-1808X", d.serial
    a, b = D("A1"), D("B2")
    assert mcc._the_one([a, b], "b2", words) is b and mcc._the_one([a], "", words) is a
    for found, which, why in (([], "", "Connected: none"), ([a, b], "", "several"), ([a], "C3", "C3 was found")):
        with pytest.raises(RuntimeError, match=why):
            mcc._the_one(found, which, words)


# ------------------------------------------------------------------ Bpod
class FakeBpod:
    """Reads the state matrix in the order in which the firmware does (loadStateMatrix)."""
    OUTPUTS = b"UUUXBBWWPPPPVVVV"

    def __init__(self, firmware=22, machine=3, timers=16):
        self.firmware, self.machine, self.timers = firmware, machine, timers
        self.out, self.into, self.timeout, self.lock = b"\xde\xde", b"", 1.0, threading.Lock()
        self.given, self.high, self.ends, self.gone, self.closed, self.greeted = [], {}, 0.0, False, False, False

    # serial port
    def write(self, raw):
        if self.gone:
            raise OSError("unplugged")
        with self.lock:
            self.into += raw
            while self.into and self._act():
                pass

    def read(self, n):
        last = time.monotonic() + self.timeout
        while True:
            with self.lock:
                self._time()
                if len(self.out) >= n or time.monotonic() > last:
                    got, self.out = self.out[:n], self.out[n:]
                    return got
            time.sleep(0.001)

    def reset_input_buffer(self):
        with self.lock:
            self._time()
            self.out = b""

    def close(self):
        self.closed = True

    # the board
    def _end(self):
        self.high, self.ends = {}, 0.0
        self.out += b"\1\1\xff" + bytes(16)

    def _time(self):
        if self.ends and time.monotonic() >= self.ends:
            self.out += b"\1\1\x60" + bytes(4)  # the event of the timer
            self._end()

    def _act(self):
        c = self.into[:1]
        if c == b"C":
            if len(self.into) < 5 or len(self.into) < 5 + struct.unpack("<H", self.into[3:5])[0]:
                return False
            asap, back, n = struct.unpack("<BBH", self.into[1:5])
            body, self.into = self.into[5:5 + n], self.into[5 + n:]
            assert (asap, back) == (1, 0)
            self._load(body)
            return True
        self.into = self.into[1:]
        if c == b"6":
            self.out += b"5"
        elif c == b"F":
            self.out += struct.pack("<HH", self.firmware, self.machine)
        elif c == b"G":
            self.out += b"\1"
        elif c == b"H":
            self.out += struct.pack("<HHB", 256, 100, 15) + (b"\5" if self.firmware >= 23 else b"") + bytes([self.timers, 8, 16, 3]) + b"UXP" + bytes([len(self.OUTPUTS)]) + self.OUTPUTS
        elif c == b"X":
            self._end()
        return True

    def _load(self, body):
        at = 0

        def take(kind="<B"):
            nonlocal at
            v, = struct.unpack_from(kind, body, at)
            at += struct.calcsize(kind)
            return v
        wide = "<H" if self.machine == 4 else "<B"
        assert [take() for _ in range(4)] == [1, 0, 0, 0] and take() == 1 and take() == 0  # one state, after its timer the end, no input
        found = [(take(wide), take(wide)) for _ in range(take(wide))]
        assert [take() for _ in range(5 + 2 * (self.machine == 4))] == [0] * (5 + 2 * (self.machine == 4))
        width = "<I" if self.timers > 16 else "<H" if self.timers > 8 else "<B"
        assert take(width) == take(width) == 0
        ticks = take("<I")
        if self.firmware >= 23:
            assert take() == 0
        assert at == len(body)
        self.given.append((found, ticks))
        self.high, self.ends = dict(found), time.monotonic() + ticks * 1e-4
        self.out += b"\1" + bytes(8)


@pytest.fixture
def machine(monkeypatch):
    made = []
    monkeypatch.setattr(bpod, "_port", lambda name: made.append(FakeBpod(*made_with)) or made[-1])
    made_with = [22, 3, 16]
    return made, made_with


@pytest.mark.parametrize("kind", [(22, 2, 8), (22, 3, 16), (23, 3, 16), (23, 4, 20)])
def test_a_bpod_opens_one_output_for_one_state(machine, kind):
    made, made_with = machine
    made_with[:] = kind
    v = drivers.connect(config("bpod", valves="bpod-outputs"), "valves")[0]
    b, = made
    v.use(["Bpod/Valve2", "Bpod/PWM1", "Bpod/BNC2"])
    t = time.perf_counter()
    assert v.give("Bpod/Valve2", 30) and v.give("Bpod/PWM1", 0.5) and v.give("Bpod/BNC2", 5000)
    assert time.perf_counter() - t > 0.03 and b.given == [([(13, 1)], 300), ([(8, 255)], 5), ([(5, 1)], 50_000)]
    v.stop()
    assert not b.high and v.give("Bpod/Valve2", 5) is False
    v.use(["Bpod/Valve2"])
    assert v.give("Bpod/Valve2", 5)
    v.close()
    assert b.closed


def test_a_bpod_that_is_gone_or_unknown(machine):
    made, made_with = machine
    v = drivers.connect(config("bpod", valves="bpod-outputs"), "valves")[0]
    v.use(["Bpod/Valve1"])
    with pytest.raises(ValueError, match="no output Valve8"):
        v.use(["Bpod/Valve8"])
    v.use(["Bpod/Valve1"])
    made[0].gone = True
    with pytest.raises(OSError):
        v.give("Bpod/Valve1", 5)
    with pytest.raises(RuntimeError, match="cannot be used"):
        v.give("Bpod/Valve1", 5)
    v.stop()
    v.use(["Bpod/Valve1"])  # it is there again
    assert len(made) == 2 and v.give("Bpod/Valve1", 5)
    v.close()
    for other in ((21, 3, 16), (22, 1, 8), (22, 4, 20)):
        made_with[:] = other
        with pytest.raises(RuntimeError, match="pyRIS knows the Bpod"):
            drivers.connect(config("bpod", valves="bpod-outputs"), "valves")
        assert made[-1].closed


def test_lines_of_the_other_boards():
    for line, board in (("LabJack/DIO2", "labjack-outputs"), ("MCC/TMR1", "mcc"), ("Bpod/Valve1", "bpod-outputs")):
        assert line_problem(line, 10, board) == "" and "not an output of the board" in line_problem(line, 10, "ni")
    assert "at most 20 s" in line_problem("MCC/TMR0", 21_000, "mcc-outputs") and "0.1 ms" in line_problem("Bpod/Valve1", 0.25, "bpod-outputs")
    assert "is not a line that" in line_problem("MCC/port0/line1", 10, "mcc-outputs")
