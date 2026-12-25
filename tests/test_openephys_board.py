"""The driver of the Open Ephys acquisition board, with an imitation of the board: it runs the lists of commands that it gets, its chips answer."""

import copy

import numpy as np
import pytest

from pyris.drivers import oni
from pyris.drivers.electrodes import openephys
from pyris.drivers.rhd2000 import Registers
from pyris.engine.ephys.settings import ELECTRODES

# What the plugin rhythm-oni-plugin of Open Ephys writes into the registers 0, 1, 2, 4, 5 and 7 to 13 of the chip, from a run of its own code
PLUGIN = {
    (30000, 0.0938, 7603.8, 0.583): ((0.09377355, 7603.7651, 0.58287839), [222, 66, 4, 157, 64, 0, 22, 0, 23, 0, 127, 127]),  # the lab's EEG
    (20000, 1, 6000, 1): ((1.0976697, 5981.6422, 0.77721862), [222, 66, 4, 156, 64, 0, 28, 0, 30, 0, 44, 6]),
    (1000, 0.1, 300, 0.6): ((0.094529102, 299.8998, 0.62291642), [222, 96, 40, 152, 64, 0, 6, 9, 2, 11, 16, 124]),
    (25000, 300, 9000, 100): ((324.0144, 8850.0484, 126.32406), [222, 66, 4, 149, 64, 0, 19, 0, 19, 0, 15, 0]),
}


@pytest.mark.parametrize("wish", PLUGIN)
def test_the_chip_is_set_as_open_ephys_does(wish):
    rate, low, high, dsp = wish
    r = Registers(rate)
    got = (*r.set_band(low, high), r.set_dsp(dsp))
    assert got == pytest.approx(PLUGIN[wish][0], rel=1e-6)
    assert [r.values()[k] for k in (0, 1, 2, 4, 5, *range(7, 14))] == PLUGIN[wish][1]


class Board:
    """In place of oni.Oni."""

    CHIP = {0: 1, 4: 4}  # A1: 32 electrodes, C1: 64
    version = 0x0100
    skip: dict = {}  # number of a sample: how many are left out from there on

    def __init__(self, library=None):
        self.registers, self.options = {}, []
        self.running = self.closed = False
        self.t = 0

    def open(self):
        pass

    def close(self):
        self.closed = True

    def set_option(self, option, value):
        self.options.append((option, value))
        if option == oni.RESET_COUNTER:
            self.t, self.running = 0, True
        if option == oni.RUNNING:
            self.running = bool(value)

    def read(self, device, address):
        if device == openephys.INFO:
            return self.version if address == openephys.VERSION else 1
        return 0 if address == openephys.CLOCK_BUSY else self.registers.get((device, address), 0)

    def write(self, device, address, value):
        assert 0 <= value < 1 << 32
        self.registers[device, address] = value

    def send(self, device, words):
        assert (device, words) == (openephys.TTL_OUT, [0])

    def of(self, address):
        return self.registers.get((openephys.RHYTHM, address), 0)

    def _answer(self, slot, source, t):
        h, second = source % 8, source >= 8
        late = 1 + (self.version <= 4)
        if t < late:
            return 0
        command = self.of(openephys.COMMANDS + (slot << 14) + ((self.of(openephys.BANK + slot) >> 4 * (h // 2) & 15) << 10)
                          + (t - late) % (self.of(openephys.LENGTH + slot) + 1))
        delay = self.of(openephys.DELAY) >> 4 * (h // 2) & 15
        if command >> 14 != 3 or h not in self.CHIP or not 4 <= delay - h // 2 <= 7:
            return 0xFFFF
        r = command >> 8 & 63
        return {**dict(zip(range(40, 45), b"INTAN")), **dict(zip(range(48, 51), b"RHD")), 63: self.CHIP[h], 59: 58 if second else 53}.get(r, 0)

    def frames(self, device, count, size):
        assert self.running and device == openephys.RHYTHM
        on = self.of(openephys.STREAMS)
        sources = [self.of(openephys.SOURCE + k // 8) >> 4 * (k % 8) & 15 for k in range(16) if on >> k & 1]
        out = np.zeros((count, 4 + 4 + 2 + 36 * len(sources) + 10), "<u2")
        assert out.shape[1] * 2 == size
        for row in out:
            self.t += self.skip.get(self.t, 0)
            t = self.t
            row[4:8] = np.array([openephys.MAGIC], "<u8").view("<u2")
            row[8:10] = np.array([t], "<u4").view("<u2")
            s = len(sources)
            if t < 200:
                row[10:10 + 3 * s] = [self._answer(slot, x, t) for slot in range(3) for x in sources]
            row[10 + 3 * s:10 + 35 * s] = [(32768 + 100 * x + k + t) & 0xFFFF for k in range(32) for x in sources]
            row[10 + 36 * s:18 + 36 * s] = 35452 + 1000 * np.arange(8) + t % 7
            row[18 + 36 * s] = t // 5 % 2
            self.t += 1
        return out.view(np.uint8).reshape(count, size)


@pytest.fixture
def make(monkeypatch):
    monkeypatch.setattr(openephys.OpenEphys, "_library", lambda self: self.imitation)

    def of(inputs=(), version=0x0100, **electrodes):
        cfg = copy.deepcopy(ELECTRODES)
        cfg["electrodes"].update(electrodes)
        if inputs:
            cfg["channels"] = [{"name": n, "input": n, "units": "V" if n.startswith("ADC") else "uV"} for n in inputs]
        board = openephys.OpenEphys(cfg)
        board.imitation = Board()
        board.imitation.version = version
        return board
    return of


@pytest.mark.parametrize("version", [0x0100, 0x0004])
def test_headstages_are_found_and_the_numbers_are_those_of_open_ephys(make, version):
    b = make(version=version, low_hz=0.0938, high_hz=7603.8, dsp_hz=0.583)
    assert b.open() == f"Open Ephys acquisition board, gateware {version >> 8}.{version & 255}"
    assert b.about()["headstages"] == ["A1: 32 electrodes", "C1: 64 electrodes"] and b.about()["low_hz"] == pytest.approx(0.09377355)
    assert b.imitation.of(openephys.DELAY) == 0x0705  # the second of the delays that are right, for the ports A and C
    b.start()
    x = np.concatenate([b.read(), b.read()])
    assert x.shape == (300, 41) and x.dtype == np.int16 and b.lost == 0
    t = np.arange(300)
    assert (x[:, 0] == t).all() and (x[:, 31] == 31 + t).all()
    assert (x[:, 32:40] == 1000 * np.arange(8) + (t % 7)[:, None]).all() and (x[:, 40] == t // 5 % 2).all()
    assert b.per_bit({"units": "uV"}) == pytest.approx(0.1949999928474426, rel=1e-12) and b.per_bit({"units": "V"}) == 0.000152587890625
    assert 0 <= b.now() - 300 < 30000
    b.close()
    assert b.imitation.closed and not b.imitation.running


def test_the_largest_numbers_are_as_in_a_file_of_open_ephys(make, monkeypatch):
    b = make(["A1-1", "ADC1"])
    b.open()
    b.start()
    frames = b.imitation.frames

    def extreme(*args):
        raw = frames(*args).view("<u2")
        raw[:, 10 + 3], raw[:, 10 + 36] = 0, 0
        raw[1::2, 10 + 3], raw[1::2, 10 + 36] = 65535, 65535
        return raw.view(np.uint8)
    b.imitation.frames = extreme
    assert b.read()[:2].tolist() == [[-32767, -32767, 0], [32767, 30083, 0]]  # Open Ephys never writes -32768


def test_electrodes_of_both_halves_of_a_large_chip_in_any_order(make):
    b = make(["C1-64", "ADC8", "A1-2", "C1-1"])
    b.open()
    b.start()
    assert b.streams == [0, 4, 12]
    assert b.read()[0].tolist() == [1200 + 31, 7000, 1, 400, 0]


def test_samples_that_got_lost_are_filled_and_counted(make):
    b = make(["A1-1"])
    b.open()
    b.imitation.skip = {10: 3, 200: 5}
    b.start()
    x = np.concatenate([b.read(), b.read()])[:, 0]
    assert b.lost == 8 and len(x) == 308
    assert x[8:16].tolist() == [8, 9, 9, 9, 9, 13, 14, 15] and (np.delete(x, [*range(10, 13), *range(200, 205)]) == np.delete(
        np.arange(308), [*range(10, 13), *range(200, 205)])).all()
    b.stop()
    b.start()  # and again from 0
    assert b.read()[0, 0] == 0 and b.lost == 3


def test_what_cannot_be_used_is_refused(make):
    for board, words in ((make(["A2-1"]), "no electrode A2-1. Headstages found: A1 with 32 electrodes, C1 with 64 electrodes"),
                         (make(["A1-33"]), "no electrode A1-33"), (make(version=0x0200), "gateware 2.0, this driver knows 0.3 to 1.x"),
                         (make(sample_rate_hz=12345), "cannot take 12345 samples per second"), (make(["A1-1dc"]), "no unfiltered signal")):
        with pytest.raises(RuntimeError, match=words):
            board.open()


def test_without_the_libraries_it_says_where_they_come_from(tmp_path):
    with pytest.raises(RuntimeError, match="liboni|Open Ephys"):
        oni.find_library(str(tmp_path))
