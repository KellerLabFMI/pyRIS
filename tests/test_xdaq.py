"""The driver of the XDAQ, with an imitation of the maker's package pyxdaq."""

import copy
import dataclasses
import enum
import sys
import threading
import time
import types

import numpy as np
import pytest

from pyris.drivers.stim_sequencer import registers
from pyris.engine.ephys.electrical import program
from pyris.engine.ephys.settings import ELECTRODES


def site(electrode, back="", **values):
    return program("dbs", {"electrode": electrode, "back": back, "current_ua": 100.0, "phase_us": 100.0, "start_delay_s": 0.0, **values}, 30000.0,
                   ELECTRODES["stimulator"])


class Rate(enum.Enum):
    A = 20000
    B = 30000

    @property
    def rate(self):
        return self.value


Register = enum.Enum("Register", {f"R{k}": k for k in range(14)})  # StimRegister


class Step(enum.Enum):  # StimStepSize
    A = 100
    B = 1000

    @property
    def nA(self):
        return self.value


class Chip:
    def __init__(self):
        self.set = {}
        self.controller = types.SimpleNamespace(set=self.set.__setitem__)

    def set_lower_bandwidth_a(self, hz):
        assert hz == 1000

    def setStimStepSize(self, size):
        self.set["step"] = size.nA

    def createCommandListRegisterConfig(self, update_stim, readonly):
        assert update_stim != readonly
        return Commands(None if readonly else {k: v for k, v in self.set.items() if "Current" in k or k == "step"})

    def set_lower_bandwidth_b(self, hz):
        return hz * 0.95

    def set_upper_bandwidth(self, hz):
        return hz * 1.01

    def _get_dsp_freq_table(self, rate):
        x = 2.0 ** np.arange(1, 16)
        return rate * np.log(x / (x - 1)) / (2 * np.pi)

    def upload_commands(self, xdaq, upper_bandwidth, lower_bandwidth):
        xdaq.uploaded.append((upper_bandwidth, lower_bandwidth, dict(self.set)))


class Commands(list):
    def __init__(self, currents):
        super().__init__([0] * 128)
        self.currents = currents  # None: they are only read


class Port(types.SimpleNamespace):
    def __iter__(self):
        return iter(self.streams)


class Device(types.SimpleNamespace):
    def __exit__(self, *_):
        self.closed = True


class XDAQ:
    lose = failure = None
    steps = {100: (30 | 20 << 7, 0x77), 1000: (98 | 1 << 7, 0xAA)}  # nA: registers 34 and 35 of an RHS2116

    def __init__(self, ports):
        self.ports = [Port(portNumber=p, streams=[types.SimpleNamespace(available=k < ports.get(p, 0), sid=2 * p + k) for k in range(2)]) for p in range(4)]
        self.enabled_streams = [s for p in self.ports for s in p if s.available]
        self.dev = Device(info={"XDAQ Model": "XDAQ Core", "Serial Number": "7"}, closed=False)
        self.uploaded, self.running = [], threading.Event()
        self.registers, self.currents, self.deaf = {}, {}, set()  # of the stimulator: (chip, electrode): {}, of the chips; chips that take nothing
        self.triggers, self.to, self.commands, self.ends = {}, "all", None, 0
        self.stim = types.SimpleNamespace(program_reg=lambda chip, e, r, v: self.registers.setdefault((chip, e), {}).__setitem__(r.value, v),
                                          trigger=self.triggers.__setitem__, disable=lambda: None)

    def enable_auxcmd_on_stream(self, which):
        self.to = which

    def upload_auxcmd(self, commands, slot, bank):
        self.commands = commands

    def set_auxcmd_length(self, slot, first, last):
        assert (slot, first, last) == (0, 0, 127)

    def acquire_samples(self, n):
        chips = [s.sid for s in self.enabled_streams]
        if self.commands.currents is not None:
            for c in chips if self.to == "all" else [self.to]:
                if c not in self.deaf:
                    self.currents[c] = self.commands.currents
        aux = np.full((n, 3, len(chips), 2), 0x8000, np.uint16)
        for k, c in enumerate(chips):
            for at, way in ((85, "negative"), (101, "positive")):
                aux[at:at + 16, 0, k, 0] += np.array([self.currents.get(c, {}).get(f"{way}CurrentMagnitude{e}", 0) for e in range(16)], np.uint16)
            aux[74:76, 0, k, 0] = self.steps.get(self.currents.get(c, {}).get("step"), (0, 0))
        return types.SimpleNamespace(aux=aux)

    def resetSequencers(self):
        self.ends += 1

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
        stim, aux = np.zeros((n, 1, s), np.uint16), np.zeros((n, 3, s, 2), np.uint16)
        stim[:, 0, 0], stim[:, 0, -1], aux[:, 2, -1, 0] = 1 << 2, 1 << 3, 1 << 3  # current at electrode 3 of the first chip and 4 of the last, which is weak
        return types.SimpleNamespace(stim=stim, aux=aux, n=n, sample_index=(i + 1000).astype(np.uint32), amp=amp, adc=np.full((n, 8), 32768 + 3200, np.uint16),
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

    def send_ztest_signals(self, frequency, progress):
        """[scale, electrode with the current, chip, electrode, sample]"""
        assert frequency.target == 1000.0 and not progress
        volts = np.zeros((3, 16, len(self.enabled_streams), 16))
        for scale in range(3):
            for chip in range(volts.shape[2]):
                for e in range(16):
                    volts[scale, e, chip, e] = 10.0 ** scale * (chip * 16 + e)
        volts[:, 3, 2, 0] = 0.9 * volts[:, 3, 2, 3]  # 3-17 and 3-20 are connected
        sine = np.sin(2 * np.pi * np.arange(300) / 30)
        return np.round(32768 + volts[..., None] * sine / 0.195).astype(np.uint16)


def calculate_impedance(signals, rate, rhs, frequency):
    """As that of pyxdaq is called. The numbers are made up: 1e5 Ohm for each uV with the largest current, and one that could not be measured."""
    assert signals.shape[0] == 3 and rate == 30000 and rhs and frequency == 1000
    size = np.round((signals[2].max(axis=-1) - 32768.0) * 0.195 / 100 / np.sin(2 * np.pi * 7 / 30)) * 1e5
    size[1] = np.nan
    return size, -size / 1e5


@pytest.fixture
def make(monkeypatch):
    def of(inputs, ports={0: 1, 2: 2}, **electrodes):
        device = XDAQ(ports)
        modules = {"pyxdaq": {}, "pyxdaq.constants": {"SampleRate": Rate, "StimRegister": Register, "StimStepSize": Step}, "pyxdaq.xdaq": {"get_XDAQ": lambda rhs: device},
                   "pyxdaq.impedance": {"Frequency": lambda hz: types.SimpleNamespace(target=hz, get_actual=lambda rate: rate / round(rate / hz)),
                                        "calculate_impedance": calculate_impedance}}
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
    b = make(["1-1", "1-2", "1-4", "3-20", "3-17", "3-4", "ADC1"])
    b.open()
    before = len(b.device.uploaded)
    found, shunts = b.impedances(1000)
    assert found == {"1-1": (0.0, 0.0), "1-4": (3e5, -3.0), "3-17": (32e5, -32.0), "3-20": (35e5, -35.0), "3-4": (19e5, -19.0)}  # 1-2 could not be measured
    assert shunts == [("1-1", "ground", 1.0), ("3-20", "3-17", 0.9)]
    assert len(b.device.uploaded) == before + 1  # the filters are set again


def test_the_filter_for_the_offset_can_be_off(make):
    b = make(["1-1"], dsp_hz=0)
    b.open()
    assert b.about()["dsp_hz"] == 0 and b.device.uploaded[-1][2] == {"dspEnable": 0}


def test_what_cannot_be_used_is_refused(make):
    with pytest.raises(RuntimeError, match="no electrode 2-1. Headstages for stimulation and recording found: port 1 with 16 electrodes, port 3 with 32 electrodes"):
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


def test_the_currents_and_times_go_to_their_electrodes_and_nowhere_else(make):
    b = make(["1-1"])
    b.open()
    d = b.device
    one, pair = (dataclasses.replace(p, step_ua=1.0) for p in (site("1-7", current_ua=100.0), site("3-20", "3-4", current_ua=40.0, first="positive")))
    b.load([one, pair])
    chips = {"1": 0, "3": 4, "3b": 5}  # their numbers for the registers: two at each port
    assert d.registers == {(chips["1"], 6): registers(one, 0), (chips["3b"], 3): registers(pair, 1), (chips["3"], 3): registers(pair, 1, True)}
    assert {(c, k): v for c, all_of in d.currents.items() for k, v in all_of.items() if v} == {
        (c, k): v for c, e, n in ((0, 6, 100), (5, 3, 40), (4, 3, 40))
        for k, v in ((f"negativeCurrentMagnitude{e}", n), (f"positiveCurrentMagnitude{e}", n), ("step", 1000))}
    b.start()
    b.switch(1, True)
    b.read()
    assert {k for k, on in d.triggers.items() if on} == {1}
    ends = d.ends
    b.stop()
    assert not any(d.triggers.values()) and len(d.triggers) == 8 and d.ends > ends

    b.load([dataclasses.replace(one, step_ua=0.1, current_ua=5.0)])  # the pair is not used any more
    assert d.registers[5, 3][0] == d.registers[4, 3][0] == 0 and d.registers[0, 6] == registers(one, 0)
    assert d.currents[0]["step"] == 100 and d.currents[0]["negativeCurrentMagnitude6"] == 50 and not any(d.currents[4].values()) and not any(d.currents[5].values())
    b.load([])
    assert d.registers[0, 6][0] == 0 and not any(v for c in d.currents.values() for v in c.values())
    d.deaf = {5}
    with pytest.raises(RuntimeError, match="has not taken the currents"):
        b.load([one, pair])
    d.deaf, d.steps = set(), {100: (30 | 20 << 7, 0x77), 1000: (15, 0xFF)}  # the magnitudes are right, but each step has 10 instead of 1 uA
    with pytest.raises(RuntimeError, match="size of the steps"):
        b.load([one])


def test_the_steps_of_the_current_are_those_of_intans_data_sheet():
    from pyris.drivers.electrodes.xdaq import STEP_REGISTERS
    from pyris.engine.ephys.electrical import STEPS_UA
    assert set(STEP_REGISTERS) == set(STEPS_UA)


def test_triggers_that_a_killed_program_has_left_on_are_switched_off_first(make):
    b = make(["1-1"])
    d = b.device
    d.triggers.update(dict.fromkeys(range(8), True))
    b.open()
    assert not any(d.triggers.values()) and d.ends
    for begin in (lambda: b.load([dataclasses.replace(site("1-7"), step_ua=1.0)]), b.start):
        d.triggers[0] = True
        begin()
        assert not any(d.triggers.values())
    b.stop()
    d.start = lambda continuous: 1 / 0  # a start that fails is not half a start
    with pytest.raises(ZeroDivisionError):
        b.start()
    assert b._receiving is None and not d.running.is_set()


def test_which_site_gives_current_comes_with_the_samples(make):
    b = make(["1-1"])
    b.open()
    b.load([dataclasses.replace(p, step_ua=1.0) for p in (site("1-7"), site("1-1", "1-3"), site("3-20"))])
    b.start()
    assert b.sends == 8 and b.read().shape == (152, 2)  # few at once: a train may have to begin right after the start trigger
    assert set(b.current) == {0b110} and set(b.weak) == {0b100}  # the second one by its other electrode
    b.close()
