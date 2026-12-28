"""UCLA 2P Miniscope: its lens on an NI USB-845x, which also switches the amplifier of the mirror, its silicon detectors, and the fast inputs that
the fast mirror of MINI2P needs. All on models of the devices."""

import copy
import ctypes
import os
import sys
import threading
import time
import types

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_twophoton_mems import Board, miniscope, opened, run  # noqa: E402

from pyris import drivers  # noqa: E402
from pyris.drivers import ni845x  # noqa: E402
from pyris.drivers.detector import hamamatsu_c11204 as c11204  # noqa: E402
from pyris.engine.twophoton import lens, mems  # noqa: E402
from pyris.engine.twophoton.devices import WORLD  # noqa: E402
from pyris.engine.twophoton.scan import make_plan  # noqa: E402
from pyris.engine.twophoton.settings import TWOPHOTON  # noqa: E402


@pytest.fixture
def cfg():
    c = copy.deepcopy(TWOPHOTON)
    c["hardware"].update(scanner="ucla-mems", digitizer="ni-analog-pmts", stage="varioptic-lens", detector="sipm-c11204")
    for kind in ("scanner", "digitizer", "stage", "detector"):
        drivers.apply(c, c["hardware"][kind])
    c["lens"].update(resource="USB0::0x3923::0x7166::0123::RAW", curve=[[30, 150], [45, 60], [58, 0]], slow_ms=60)
    c["scanner"]["piezo"] = ""
    return miniscope(c, frequency_hz=1650.0, min_hz=1600, max_hz=1700, enable_line="")


# ------------------------------------------------------------------ the lens and the amplifier
class Adapter:
    """ni845x.dll with a MAX14574 behind it."""

    def __init__(self, monkeypatch):
        self.registers, self.lines, self.outputs, self.log, self.gone, self.open = {}, {0: 0}, 0, [], False, 0
        monkeypatch.setattr(ni845x, "_library", lambda: self)

    def __getattr__(self, name):
        def call(*args):
            values = [a.value if isinstance(a, ctypes._SimpleCData) else a for a in args]
            return -301700 if self.gone else getattr(self, f"_{name[6:]}", lambda *a: 0)(*values)
        if not name.startswith("ni845x"):
            raise AttributeError(name)
        return call

    def ni845xStatusToString(self, status, size, words):
        words.value = b"The device is gone."
        return 0

    def ni845xSetIoVoltageLevel(self, *a):
        return -301714  # what an old one says

    ni845xI2cSetPullupEnable = ni845xSetIoVoltageLevel  # nor has it resistors

    def _Open(self, name, handle):
        assert name.startswith(b"USB0")
        handle._obj.value, self.open = 2 ** 40 + 7, 1  # a handle of a 64 bit program is not cut
        return 0

    def _Close(self, handle):
        assert handle == 2 ** 40 + 7
        self.open = 0
        return 0

    def _I2cConfigurationOpen(self, handle):
        handle._obj.value = 5
        return 0

    def _I2cConfigurationSetAddress(self, handle, address):
        assert (handle, address) == (5, 0x77)
        return 0

    def _I2cWrite(self, device, config, n, data):
        register, value = data
        self.registers[register] = value
        if (register, value) == (9, 2):
            self.shown = [self.registers.get(5 + k, 0) << 2 | self.registers.get(4, 0) >> 2 * k & 3 for k in range(4)]
        return 0

    def _DioSetPortLineDirectionMap(self, device, port, lines):
        self.outputs = lines
        return 0

    def _DioWriteLine(self, device, port, line, level):
        self.lines[line] = level
        self.log.append(level)
        return 0

    def _DioReadLine(self, device, port, line, level):
        level._obj.value = self.lines[line]
        return 0


def connect_lens(cfg, world):
    return drivers.connect(cfg, "stage", world=world)[0]


def said(world, name):
    return bool(world[WORLD.index(name)])


def test_the_lens_gets_what_the_script_of_the_authors_sends(cfg, monkeypatch):
    adapter, world = Adapter(monkeypatch), np.zeros(len(WORLD))
    world[WORLD.index("mirror_zero")] = 1
    stage = connect_lens(cfg, world)
    assert adapter.registers[3] == 3 and adapter.registers[0x0A] == 2 and adapter.outputs == 1 and adapter.lines[0] == 1 and said(world, "mirror_on")
    stage.read()
    while not stage.arrived:
        stage.read()
    assert stage.read() == {"z_fine": 150.0} and adapter.shown == [round((30 - 24.4) / 45.6 * 1023)] * 4
    stage.move_to({"z_fine": 60.0})
    assert stage.read()["z_fine"] == 150.0 and adapter.shown == [round((45 - 24.4) / 45.6 * 1023)] * 4
    time.sleep(0.07)
    assert stage.read()["z_fine"] == 60.0 and stage.arrived
    with pytest.raises(ValueError, match="allowed travel"):
        stage.move_to({"z_fine": 151.0})
    stage.close()
    assert adapter.lines[0] == 0 and adapter.registers[3] == 0 and not adapter.open and not said(world, "mirror_on")


@pytest.mark.parametrize("points, words", [([[30, 150], [61, 0]], "60 V are allowed"), ([[20, 150], [50, 0]], "are allowed"), ([], "no curve yet")])
def test_voltages_that_the_lens_does_not_stand_are_refused(cfg, monkeypatch, points, words):
    adapter = Adapter(monkeypatch)
    cfg["lens"]["curve"] = points
    with pytest.raises(Exception, match=words):
        connect_lens(cfg, np.ones(len(WORLD)))
    assert not adapter.log and not adapter.open


def test_only_one_plane(cfg):
    assert make_plan(cfg).planes_um == (0,)
    cfg["acquisition"].update(layers=2, plane_um=20.0)
    with pytest.raises(ValueError, match="only one plane"):
        make_plan(cfg)


def test_the_amplifier_stays_off_without_a_scanner(cfg, monkeypatch):
    from pyris.drivers.stage.varioptic_lens import VariopticLens
    adapter, world = Adapter(monkeypatch), np.zeros(len(WORLD))
    monkeypatch.setattr(VariopticLens, "WAIT_S", 0.1)
    monkeypatch.setattr(VariopticLens, "_mirror_at_zero", lambda self, s, was=VariopticLens._mirror_at_zero: was(self, 0.1))
    with pytest.raises(RuntimeError, match="the scanner is not connected"):
        connect_lens(cfg, world)
    assert 1 not in adapter.log and not adapter.open and not said(world, "mirror_on")


def test_no_scan_without_the_amplifier(cfg, monkeypatch):
    board, adapter, world = Board(monkeypatch), Adapter(monkeypatch), np.zeros(len(WORLD))
    scanner, digitizer = opened(cfg, world)
    assert said(world, "mirror_zero") and not scanner.has_lens
    plan = make_plan(cfg)
    with pytest.raises(RuntimeError, match="amplifier of the mirror is off"):
        scanner.start(plan)
    stage = connect_lens(cfg, world)
    run(scanner, digitizer, plan)
    assert not said(world, "mirror_zero") and adapter.lines[0] == 1
    scanner.set_shutter(True)

    ended = []  # the amplifier goes off only after the scan has ended
    monkeypatch.setattr(adapter, "_DioWriteLine", lambda *a: ended.append(board.levels["Dev1/port0/line7"]) or 0, raising=False)
    closing = threading.Thread(target=stage.close)
    closing.start()
    end = time.monotonic() + 2
    while not scanner.problem:
        assert time.monotonic() < end
        time.sleep(0.01)
    assert "amplifier" in scanner.problem and not ended
    scanner.stop()
    closing.join(5)
    assert ended == [False]
    digitizer.close()
    scanner.close()


def test_an_adapter_that_is_unplugged_ends_the_scan(cfg, monkeypatch):
    Board(monkeypatch)
    adapter, world = Adapter(monkeypatch), np.zeros(len(WORLD))
    scanner, digitizer = opened(cfg, world)
    stage = connect_lens(cfg, world)
    run(scanner, digitizer, make_plan(cfg))
    stage.read()
    assert not scanner.problem
    adapter.gone = True
    with pytest.raises(RuntimeError, match="gone"):
        stage.read()
    end = time.monotonic() + 2
    while not scanner.problem and time.monotonic() < end:
        time.sleep(0.01)
    assert "amplifier" in scanner.problem
    scanner.stop()
    with pytest.raises(RuntimeError):
        stage.close()
    digitizer.close()
    scanner.close()


# ------------------------------------------------------------------ the silicon detectors
class Port:
    """A C11204-01. On at the start, as the real one."""

    all = {}

    def __init__(self, name, baud, bytesize, parity, stopbits, **k):
        assert (baud, bytesize, parity, stopbits) == (38400, 8, "E", 1)
        self.factor = 1034  # 54 mV per degree
        self.on, self.tripped, self.vb, self.t, self.open, self.answer, self.garbled = True, False, None, 25.0, True, b"", False
        Port.all[name] = self

    def reset_input_buffer(self):
        self.answer = b""

    def write(self, data):
        assert data[:1] == b"\x02" and data[-4:-3] == b"\x03" and data[-1:] == b"\r" and int(data[-3:-1], 16) == sum(data[:-3]) & 255
        command, more = data[1:4].decode(), data[4:-4].decode()
        temperature = round((1.035 - 5.5e-3 * self.t) / 1.907e-5)
        if command in ("HON", "HOF"):
            self.on, more = command == "HON", ""
        elif command == "HBV":
            self.vb, more = int(more, 16) * 1.812e-3, ""
        elif command == "HPO":
            more = f"{self.on + 2 * self.tripped + 8:04X}{0:04X}{0:04X}{0:04X}{temperature:04X}"
        elif command == "HRT":
            more = f"{0:04X}{0:04X}{self.factor:04X}{self.factor:04X}{0:04X}{round((1.035 - 5.5e-3 * 25) / 1.907e-5):04X}"
        body = b"\x02" + (command.lower() + more).encode() + b"\x03"
        self.answer = body + b"%02X\r" % (sum(body) & 255)

    def read_until(self, end):
        return self.answer[:-3] + b"00\r" if self.garbled else self.answer

    def close(self):
        self.open = False


@pytest.fixture
def ports(monkeypatch):
    Port.all.clear()
    monkeypatch.setitem(sys.modules, "serial", types.SimpleNamespace(Serial=Port))
    return Port.all


def connect_detectors(cfg):
    for d, port, low in zip(cfg["detectors"], ("COM5", "COM6"), (52.0, 53.0)):
        d.update(com_port=port, lowest_v=low, highest_v=low + 5)
    return drivers.connect(cfg, "detector")[0]


def test_the_example_of_the_manual():
    assert c11204.frame("HPO") == bytes([0x02, 0x48, 0x50, 0x4F, 0x03, 0x45, 0x43, 0x0D])


def test_silicon_detectors(cfg, ports):
    d = connect_detectors(cfg)
    a, b = ports["COM5"], ports["COM6"]
    assert not a.on and not b.on and a.vb == pytest.approx(52, abs=2e-3) and b.vb == pytest.approx(53, abs=2e-3)
    d.set_gain(1, 60.0)
    d.set_on(1, True)
    assert b.on and not a.on and b.vb == pytest.approx(56, abs=2e-3)
    assert d.status() == {"gain": [0.0, 60.0], "on": [False, True]}
    b.t = 30.0  # it gets warm
    d.status()
    assert b.vb == pytest.approx(56 + 5 * 0.054, abs=5e-3)
    with pytest.raises(ValueError, match="outside 0 to 100"):
        d.set_gain(1, 101.0)
    b.on, b.tripped = False, True
    assert d.status()["on"] == [False, False]
    with pytest.raises(RuntimeError, match="too much current"):
        d.set_on(1, True)
    a.on = True
    d.close()
    assert not a.on and not a.open and not b.open


def test_silicon_detectors_that_do_not_answer_properly(cfg, ports):
    d = connect_detectors(cfg)
    ports["COM5"].garbled = True
    with pytest.raises(RuntimeError, match="no proper answer"):
        d.status()
    ports["COM5"].garbled = False
    ports["COM5"].t = 150.0  # no sensor
    with pytest.raises(RuntimeError, match="cannot be"):
        d.set_gain(0, 10.0)
    ports["COM5"].t = 25.0
    d.close()
    cfg["detectors"][0]["highest_v"] = None
    with pytest.raises(RuntimeError, match="highest_v"):
        drivers.connect(cfg, "detector")


def test_silicon_detectors_never_get_an_unknown_or_a_senseless_voltage(cfg, ports):
    d = connect_detectors(cfg)
    a = ports["COM5"]
    a.vb, a.t, d.sent[0] = 70.0, 26.0, None  # what is stored in the supply
    d.set_on(0, True)
    assert a.on and a.vb == pytest.approx(52.054, abs=5e-3)
    d.factors[0][2] = 0xFFFF  # 3.4 V per degree
    a.t = 30.0
    with pytest.raises(RuntimeError, match="look wrong"):
        d.set_gain(0, 10.0)
    assert a.vb < 53
    d.factors[0][2] = 1034
    d.close()


# ------------------------------------------------------------------ the fast mirror of MINI2P
def fast(rate):
    c = copy.deepcopy(TWOPHOTON)
    c["hardware"].update(scanner="mini2p-mems-f", digitizer="ni-pxie-6386-pmts")
    return miniscope(c, pixels=256, lines=256, flyback=20, rate=rate, frequency_hz=5600.0, min_hz=5520, max_hz=5720)


def test_all_pixels_with_the_fast_mirror():
    c = fast(12.5)
    plan = make_plan(c)
    assert 5520 < mems.frequency(c) < 5720 and plan.frame_rate_hz == pytest.approx(43.6, abs=0.5) and np.diff(mems.edges(plan)).min() >= 2
    with pytest.raises(ValueError, match="at most 174"):
        make_plan(fast(3.5))
    with pytest.raises(ValueError, match="12.5 MS/s or less"):
        make_plan(fast(14.29))


def test_the_images_of_the_fast_mirror_are_made_in_time(monkeypatch):
    """Two channels, 25 million samples per second: averaging them may take only a part of the time in which they come."""
    from pyris.drivers.digitizer.ni_analog import NiAnalog
    c = fast(12.5)
    plan, d = make_plan(c), NiAnalog(c)
    monkeypatch.setitem(sys.modules, "nidaqmx", None)
    d.plan, d.edges, d.per_line, d.latest, d.n, d.filled = plan, mems.edges(plan), plan.line_samples, 2 * plan.line_samples, 0, 0
    d.per_frame = d.per_line * plan.roi[3]
    d.samples = np.empty((2, d.per_frame + d.latest), np.int16)
    d.room = np.empty(d.samples.size, np.int16)
    d.task = types.SimpleNamespace(in_stream=types.SimpleNamespace(avail_samp_per_chan=10 ** 9))
    d.reader = types.SimpleNamespace(read_int16=lambda out, **k: out.fill(100))
    c["digitizer"]["polarity"] = 1
    times = []
    for _ in range(12):
        t = time.perf_counter()
        assert (d.read(1)[1] == 100).all()
        times.append(time.perf_counter() - t)
    assert min(times) < 0.8 / plan.scan_rate_hz, times


def test_a_simulated_lens_stays_within_its_voltages(cfg):
    cfg["lens"]["curve"], cfg["_simulate"] = [], True
    assert lens.curve(cfg)[:, 0].min() == 24.4 and lens.curve(cfg)[:, 0].max() == 60 and lens.reach(cfg) == (0, 240)


def test_a_stage_with_motors_is_never_taken_for_a_lens(cfg):
    from pyris.drivers.stage.mcm5000 import Mcm5000
    from pyris.engine.twophoton.devices import NOT_TAKEN
    cfg["stage"]["shared_line"] = False
    assert cfg["lens"]["present"] and Mcm5000(cfg).released == NOT_TAKEN
