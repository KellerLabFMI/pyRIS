"""CED 1401: the driver, with an imitated 1401 in place of the maker's library. No real one was tried."""

import ctypes
import re

import numpy as np
import pytest

from pyris import drivers
from pyris.drivers.analog_in import ced
from test_other_boards import config


class Fake1401:
    """Understands the lines of text and samples on a clock that the test moves on. Every input gives its number in volts at a range of ±5 V, plus a sawtooth."""

    def __init__(self):
        self.kind, self.memory, self.now, self.clock, self.missed = 7, 1 << 20, 0.0, 10e6, False
        self.said, self.reply, self.ring, self.closed, self.refuses = [], [], None, 0, (0, 0)

    def __getattr__(self, name):
        if not name.startswith("U14"):
            raise AttributeError(name)

        def f(*args):
            return getattr(self, "do_" + name[3:])(*args)
        self.__dict__[name] = f
        return f

    def do_Open1401(self, n):
        return 0 if n.value in (0, 1) else -501

    def do_TypeOf1401(self, _):
        return self.kind

    def do_SetTimeout(self, *_):
        pass

    def do_Ld(self, _, path, name):
        return 0

    def do_GetErrorString(self, code, words, most):
        words.value = b"1401 not connected"

    def do_GetUserMemorySize(self, _, out):
        out._obj.value = self.memory
        return 0

    def count(self):
        return int((self.now - self.begun) * self.clock / self.ticks)

    def do_SendString(self, _, words):
        words = words.decode()
        self.said.append(words)
        if m := re.fullmatch(r"ADCMEM,I,2,0,(\d+),([\d ]+),0,H,(\d+),(\d+);", words):
            self.size, self.channels = int(m[1]), [int(c) for c in m[2].split()]
            assert int(m[1]) % (4 * len(self.channels)) == 0 and all(2 <= int(m[k]) <= 65535 for k in (3, 4))
            self.ticks, self.begun, self.ring = int(m[3]) * int(m[4]), self.now, True
        elif words == "ERR;":
            self.reply = list(self.refuses)
        elif words == "ADCMEM,?;":
            self.reply = [-1 if self.missed else 1]
        elif words == "ADCMEM,P;":
            self.reply = [2 * self.count() % self.size]
        elif words == "ADCMEM,K;":
            self.ring = None
        return 0

    def do_LongsFrom1401(self, _, numbers, n):
        for k, v in enumerate(self.reply):
            numbers[k] = v
        return len(self.reply)

    def do_ToHost(self, _, to, size, at, swap):
        assert at.value + size.value <= self.size
        newest = self.count()
        places = np.arange(at.value // 2, (at.value + size.value) // 2)
        ring = self.size // 2
        numbers = places + (newest - 1 - places) // ring * ring  # the last one that was written there
        values = np.array(self.channels)[numbers % len(self.channels)] * 6553.6 + numbers // len(self.channels) % 50
        ctypes.memmove(to, values.astype("<i2").tobytes(), size.value)
        return 0

    def do_Close1401(self, _):
        self.closed += 1
        return 0


@pytest.fixture
def box(monkeypatch):
    fake = Fake1401()
    monkeypatch.setattr(ced, "_library", lambda path: fake)
    monkeypatch.setattr(ced.time, "monotonic", lambda: fake.now)

    def sleep(s):
        fake.now += s
    monkeypatch.setattr(ced.time, "sleep", sleep)
    return fake


def recorder(inputs=("ai3", "ai1"), rate=1000.0, own=None, **more):
    cfg = config("ced", analog_in="ced-inputs", inputs=inputs, rate=rate, **more)
    cfg["ced"] = {"number": 0, "input_range_v": 5.0, "inputs": None, "clock_mhz": None, "library": "", **(own or {})}
    return drivers.connect(cfg, "analog_in")[0]


def test_dividers():
    for ticks in (4, 10, 999, 5000, 65535, 65537, 10e6 / 3, 1e8):
        a, b = ced.dividers(ticks)
        assert 2 <= a <= 65535 and 2 <= b <= 65535 and abs(a * b / ticks - 1) < 1e-3
    with pytest.raises(ValueError, match="cannot count"):
        ced.dividers(3)


@pytest.mark.parametrize("memory", [1 << 20, 4000])  # the second one is so small that the ring goes round often
def test_all_samples_in_their_order(box, memory):
    box.memory = memory
    a = recorder(block_ms=20.0)
    a.start()
    assert a.rate == pytest.approx(1000) and a.label == "CED Power1401-3"
    values = np.concatenate([a.read() for _ in range(300)])  # 6 s
    steps = 5 / 32768
    assert np.allclose(values[:, 0], 3 + np.arange(len(values)) % 50 * steps, atol=1.01 * steps)
    assert np.allclose(values[:, 1], 1 + np.arange(len(values)) % 50 * steps, atol=1.01 * steps)
    a.close()
    assert box.said[-1] == "ADCMEM,K;" and box.ring is None and box.closed == 1


def test_lost_samples_end_the_listening(box):
    a = recorder()
    a.start()
    a.read()
    box.missed = True
    with pytest.raises(RuntimeError, match="missed samples"):
        a.read()
    box.missed = False
    a.start()
    a.read()
    box.now += 10  # the program stood still; the ring lasts 4 s
    with pytest.raises(RuntimeError, match="stood still"):
        a.read()


def test_another_clock_than_thought_is_noticed(box):
    box.clock = 4e6
    a = recorder()
    a.start()
    with pytest.raises(RuntimeError, match="its clock is another one"):
        for _ in range(300):
            a.read()


def test_what_it_refuses(box):
    for more, own, words in (({"terminal": "DIFF"}, {}, "against ground"), ({}, {"input_range_v": 2.0}, "5 or 10 V"), ({}, {"number": 3}, "not connected")):
        with pytest.raises((ValueError, RuntimeError), match=words):
            recorder(own=own, **more)
    with pytest.raises(ValueError, match="too fast"):
        recorder(rate=600e3).start()
    a = recorder()
    box.refuses = (12, 1)
    with pytest.raises(RuntimeError, match="refuses to sample"):
        a.start()
    a.close()
    assert box.ring is None  # stopped all the same
    box.kind = 1
    with pytest.raises(RuntimeError, match="older 1401"):
        recorder()
    box.kind, closed = 9, box.closed
    with pytest.raises(RuntimeError, match="does not know"):
        recorder()
    assert box.closed == closed + 1
    assert recorder(own={"clock_mhz": 10, "inputs": 4}).inputs == ("ai0", "ai1", "ai2", "ai3")
