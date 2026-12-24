"""The driver of the XDAQ, with an imitation of the maker's package pyxdaq."""

import copy
import enum
import sys
import threading
import time
import types

import numpy as np
import pytest

from pyris.engine.ephys.settings import ELECTRODES


class Rate(enum.Enum):
    A = 20000
    B = 30000

    @property
    def rate(self):
        return self.value


class Chip:
    def __init__(self):
        self.set = {}
        self.controller = types.SimpleNamespace(set=self.set.__setitem__)

    def set_lower_bandwidth_b(self, hz):
        return hz * 0.95

    def set_upper_bandwidth(self, hz):
        return hz * 1.01

    def _get_dsp_freq_table(self, rate):
        x = 2.0 ** np.arange(1, 16)
        return rate * np.log(x / (x - 1)) / (2 * np.pi)

    def upload_commands(self, xdaq, upper_bandwidth, lower_bandwidth):
        xdaq.uploaded.append((upper_bandwidth, lower_bandwidth, dict(self.set)))


class Port(types.SimpleNamespace):
    def __iter__(self):
        return iter(self.streams)


class Device(types.SimpleNamespace):
    def __exit__(self, *_):
        self.closed = True


class XDAQ:
    lose = failure = None

    def __init__(self, ports):
        self.ports = [Port(portNumber=p, streams=[types.SimpleNamespace(available=k < ports.get(p, 0), id=(p, k)) for k in range(2)]) for p in range(4)]
        self.enabled_streams = [s for p in self.ports for s in p if s.available]
        self.dev = Device(info={"XDAQ Model": "XDAQ Core", "Serial Number": "7"}, closed=False)
        self.uploaded, self.running = [], threading.Event()

    def set_sample_rate(self, rate):
        self.rate = rate.rate

    def getreg(self, rate):
        return Chip()

    def flush(self):
        pass

    def sample_size_in_bytes(self):
        return 100

    def start(self, continuous):
        self.running.set()

    def stop(self, wait):
        self.running.clear()

    def samples(self, first, n):
        i, s = np.arange(first, first + n), len(self.enabled_streams)
        amp = np.zeros((n, s, 16, 2), np.uint16)
        amp[..., 1] = 32768 - 5 + 100 * np.arange(s)[:, None] + np.arange(16) + (i % 3)[:, None, None]
        amp[..., 0] = 512 + np.arange(16)
        return types.SimpleNamespace(n=n, sample_index=(i + 1000).astype(np.uint32), amp=amp, adc=np.full((n, 8), 32768 + 3200, np.uint16),
                                     ttlin=np.full((n, 1), 0x18001, np.uint32))

    def start_receiving_samples(self, callbacks, on_error, chunk_size):
        n = chunk_size // 100
        end = threading.Event()

        def send():
            first = 0
            while not end.is_set():
                if not self.running.wait(0.01):
                    continue
                if self.failure:
                    on_error(self.failure)
                    return
                callbacks[0](self.samples(first, n))
                first += n + (self.lose if self.lose and first == 0 else 0)
                time.sleep(0.001)
        thread = threading.Thread(target=send, daemon=True)

        class Stream:
            def __enter__(s):
                thread.start()

            def __exit__(s, *_):
                end.set()
                thread.join()
        return Stream()

    def measure_impedance(self, frequency, progress):
        assert frequency.target == 1000.0 and not progress
        size = np.arange(len(self.enabled_streams) * 16, dtype=float).reshape(-1, 16) * 1e5
        size[0, 1] = np.nan
        return size, -size / 1e5


@pytest.fixture
def make(monkeypatch):
    def of(inputs, ports={0: 1, 2: 2}, **electrodes):
        device = XDAQ(ports)
        modules = {"pyxdaq": {}, "pyxdaq.constants": {"SampleRate": Rate}, "pyxdaq.xdaq": {"get_XDAQ": lambda rhs: device},
                   "pyxdaq.impedance": {"Frequency": lambda hz: types.SimpleNamespace(target=hz)}}
        for name, content in modules.items():
            m = types.ModuleType(name)
            m.__dict__.update(content)
            monkeypatch.setitem(sys.modules, name, m)
        from pyris.drivers.electrodes.xdaq import Xdaq
        cfg = copy.deepcopy(ELECTRODES)
        cfg["electrodes"].update(electrodes)
        cfg["channels"] = [{"name": f"n{n}", "input": n, "units": "V" if n[0] == "A" else "mV" if n.endswith("dc") else "uV"} for n in inputs]
        b = Xdaq(cfg)
        b.device = device
        return b
    return of


def test_samples_of_the_headstage(make):
    b = make(["1-1", "3-32", "1-3dc", "ADC1"])
    assert b.open() == "XDAQ Core 7"
    assert b.about()["headstages"] == ["1: 16 electrodes", "3: 32 electrodes"] and b.about()["low_hz"] == pytest.approx(0.095)
    assert b.about()["dsp_hz"] == pytest.approx(0.5829, rel=1e-3) and b.device.uploaded[-1][2] == {"dspEnable": 1, "dspCutoffFreq": 13}
    assert [b.per_bit(c) for c in b.cfg["channels"]] == [0.195, 0.195, 19.23, 0.0003125]
    b.device.lose = 4
    b.start()
    x = np.concatenate([b.read(), b.read()])
    assert x.shape == (304, 5) and x.dtype == np.int16 and b.lost == 4
    assert x[0].tolist() == [-5, 210, -2, 3200, -32767]  # the last one: the first 16 digital inputs, 0x8001
    assert (x[:150, 0] == -5 + np.arange(150) % 3).all()
    b.stop()
    assert not b.device.running.is_set()
    b.close()
    assert b.device.dev.closed


def test_impedances(make):
    b = make(["1-1", "1-2", "1-4", "3-17", "ADC1"])
    b.open()
    before = len(b.device.uploaded)
    assert b.impedances(1000) == {"1-1": (0.0, 0.0), "1-4": (3e5, -3.0), "3-17": (32e5, -32.0)}  # the second one could not be measured
    assert len(b.device.uploaded) == before + 1  # the filters are set again


def test_the_filter_for_the_offset_can_be_off(make):
    b = make(["1-1"], dsp_hz=0)
    b.open()
    assert b.about()["dsp_hz"] == 0 and b.device.uploaded[-1][2] == {"dspEnable": 0}


def test_what_cannot_be_used_is_refused(make):
    with pytest.raises(RuntimeError, match="no electrode 2-1. Headstages found: port 1 with 16 electrodes, port 3 with 32 electrodes"):
        make(["2-1"]).open()
    with pytest.raises(RuntimeError, match="cannot take 12345 samples"):
        make(["1-1"], sample_rate_hz=12345).open()
    b = make(["1-1"])
    b.open()
    b.cfg["channels"][0]["units"] = "V"
    with pytest.raises(RuntimeError, match="the units of 1-1 are uV"):
        b.per_bit(b.cfg["channels"][0])


def test_an_error_of_the_device_ends_the_reading(make, monkeypatch):
    from pyris.drivers.electrodes import xdaq
    b = make(["1-1"])
    b.open()
    b.device.failure = "USB gone"
    b.start()
    with pytest.raises(RuntimeError, match="USB gone"):
        b.read()
    monkeypatch.setattr(xdaq, "NO_DATA_S", 0.05)
    with pytest.raises(RuntimeError, match="sends nothing any more"):
        b.read()
    b.close()
