"""AlazarTech digitizer: the driver, with an imitated card in place of the maker's library, and tasks that take only what nidaqmx has. No real card was tried."""

import copy
import ctypes

import nidaqmx
import numpy as np
import pytest

from nidaqmx_checked import Task
from pyris import drivers
from pyris.drivers import alazar_card
from pyris.drivers.digitizer import alazar
from pyris.engine.twophoton import flicker
from pyris.engine.twophoton.scan import make_plan
from pyris.engine.twophoton.settings import TWOPHOTON

PERIOD_S, RATE, DELAY = 1 / 7950, 125e6, 1500  # the scanner is never exactly at 8 kHz


class Card:
    """Takes a record of a scene with every first tick. Both directions are in it: the first pixel DELAY samples after the tick, the way back half a period later."""

    def __init__(self, scene, per_pixel, kind=16, bits=14):
        self.scene, self.per, self.kind, self.bits, self.calls = scene, per_pixel, kind, bits, []  # scene: [input, line, pixel of the full field], from -1 to 1
        self.posted, self.records_done, self.fails, self.capturing = [], 0, {}, False

    def __getattr__(self, name):
        if not name.startswith("Alazar"):
            raise AttributeError(name)
        short = name[6:]

        def f(*args):
            values = [getattr(a, "value", a) for a in args]
            self.calls.append((short, values[1:]))
            if short in self.fails:
                return self.fails[short]
            return getattr(self, "do_" + short)(*args) if hasattr(type(self), "do_" + short) else 512
        self.__dict__[name] = f
        return f

    def do_ErrorToText(self, code):
        return b"ApiBufferOverflow" if code.value == 582 else b"ApiFailed"

    def do_GetBoardBySystemID(self, system, board):
        return 1234 if (system.value, board.value) == (1, 1) else None

    def do_GetBoardKind(self, _):
        return self.kind

    def do_GetChannelInfo(self, _, memory, bits):
        memory._obj.value, bits._obj.value = 1 << 28, self.bits
        return 512

    def do_BeforeAsyncRead(self, _, mask, offset, length, records, total, flags):
        assert length.value % 128 == 0 and length.value >= 256 and offset.value == 0 and total.value == 0x7FFFFFFF and flags.value & 0x201 == 0x201
        self.inputs = [k for k in range(16) if mask.value >> k & 1]
        self.length, self.records, self.mixed, self.posted, self.records_done = length.value, records.value, bool(flags.value & 0x1000), [], 0
        return 512

    def do_PostAsyncBuffer(self, _, place, size):
        assert place.value % 4096 == 0 and size.value == self.length * self.records * len(self.inputs) * (2 if self.bits > 8 else 1)
        self.posted.append(place.value)
        return 512

    def do_StartCapture(self, _):
        self.capturing = True
        return 512

    def do_AbortAsyncRead(self, _):
        self.capturing = False
        return 512

    def do_GetParameter(self, _, channel, what, out):
        out._obj.value = 3
        return 512

    def do_WaitAsyncBufferComplete(self, _, place, ms):
        assert self.capturing and self.posted.pop(0) == place.value, "the oldest buffer first"
        half, (_, lines, pixels) = round(PERIOD_S / 2 * RATE), self.scene.shape
        volts = np.full((len(self.inputs), self.records, self.length), 0.99)  # the turns are bright: nothing of them may get into the image
        for r in range(self.records):
            line = 2 * (self.records_done + r) % lines
            for j, k in enumerate(self.inputs):
                there, back = np.repeat(self.scene[k, line], self.per), np.repeat(self.scene[k, line + 1, ::-1], self.per)
                volts[j, r, DELAY:DELAY + len(there)] = there
                volts[j, r, DELAY + half:DELAY + half + len(back)] = back[:self.length - DELAY - half]
        self.records_done += self.records
        steps = 1 << self.bits - 1
        numbers = np.clip(np.floor(volts * steps) + steps, 0, 2 * steps - 1).astype(np.int64) << ((16 if self.bits > 8 else 8) - self.bits)
        if self.mixed and len(self.inputs) > 1:
            numbers = numbers.transpose(1, 2, 0)
        data = numbers.astype("<u2" if self.bits > 8 else np.uint8).tobytes()
        ctypes.memmove(place.value, data, len(data))
        return 512


def imitated_ni(patch):
    """The board that counts the ticks of the scanner. tools/performance.py uses it too."""
    patch.setattr(nidaqmx, "Task", Task)
    Task.made, Task.happened = [], []
    patch.setattr(Task, "board", {"read": lambda task, **given: [PERIOD_S] * given["number_of_samples_per_channel"]})
    return Task


@pytest.fixture
def ni(monkeypatch):
    return imitated_ni(monkeypatch)


def config(**own):
    cfg = copy.deepcopy(TWOPHOTON)
    cfg["hardware"]["digitizer"] = "alazar"
    cfg["scan"].update(resonance_hz=8000, pixels=100, lines=40, flyback_lines=2, min_lines=8, min_pixels=8)
    cfg["scanner"].update(device="Dev1", line_clock_in="/Dev1/Ctr0InternalOutput")
    cfg["digitizer"].update(inputs=["A", "B"], polarity=1, input_range_v=1.0, sample_rate_mhz=125.0, samples_per_pixel=40, start_delay=DELAY, buffer_s=0.1)
    cfg["alazar"].update(sync_in="/Dev1/PFI0", counter="ctr0", rearm_samples=256)
    for path, value in own.items():
        section, key = path.split("__")
        cfg[section][key] = value
    return cfg


def scene(lines=40, pixels=100):
    return np.random.default_rng(1).uniform(-0.9, 0.9, (4, lines, pixels))


def opened(monkeypatch, cfg, card):
    monkeypatch.setattr(alazar_card, "_library", lambda: card)
    d = alazar.Alazar(cfg)
    d.open()
    return d


@pytest.mark.parametrize("inputs, kind, bits", [(["A", "B"], 16, 14), (["B", "A"], 14, 12), (["D", "B"], 16, 14), (["A", "B"], 11, 16), (["A", "B"], 13, 8)])
def test_the_scene_comes_back(ni, monkeypatch, inputs, kind, bits):
    truth, cfg = scene(), config(digitizer__inputs=inputs)
    d = opened(monkeypatch, cfg, card := Card(truth, 40, kind, bits))
    plan = make_plan(cfg)
    d.start(plan)
    assert d.waiting() == 3
    for i in range(12):  # round the buffers more than once
        number, frame = d.read(0.2)
        assert number == i and frame.shape == (2, 40, 100) and frame.dtype == np.int16
        for k, name in enumerate(inputs):
            assert np.abs(frame[k] / 32768 - truth[ord(name) - 65]).max() <= 1.01 / (1 << bits - 1)
    d.close()
    assert not card.capturing and all(t.closed for t in ni.made)


def test_the_line_clock_starts_after_the_card(ni, monkeypatch):
    d = opened(monkeypatch, config(), card := Card(scene(), 40))
    monkeypatch.setattr(ni, "start", lambda self: card.calls.append(("ticks", self.channels)))
    d.start(make_plan(d.cfg))
    names = [c[0] for c in card.calls]
    assert names.index("BeforeAsyncRead") < names.index("PostAsyncBuffer") < names.index("StartCapture") < names.index("ticks") == len(names) - 1
    clock = dict(ni.made[-1].calls)
    pulse, start = clock["co_channels.add_co_pulse_chan_time"], clock["triggers.start_trigger.cfg_dig_edge_start_trig"]
    assert pulse["counter"] == "Dev1/ctr0" and pulse["low_time"] + pulse["high_time"] == pytest.approx(0.495 * PERIOD_S)
    assert start["trigger_source"] == "/Dev1/PFI0" and clock["timing.cfg_implicit_timing"]["samps_per_chan"] == 2 and ni.made[-1].set["triggers.start_trigger.retriggerable"]


def test_a_second_counter_delays_the_line_clock(ni, monkeypatch):
    with pytest.raises(RuntimeError, match="delay_counter"):
        opened(monkeypatch, config(alazar__delay_us=20.0), Card(scene(), 40))
    d = opened(monkeypatch, config(alazar__delay_us=20.0, alazar__delay_counter="ctr1"), Card(scene(), 40))
    d.start(make_plan(d.cfg))
    clock, delay = (dict(t.calls) for t in ni.made[-2:])
    assert clock["triggers.start_trigger.cfg_dig_edge_start_trig"]["trigger_source"] == "/Dev1/Ctr1InternalOutput"
    assert delay["triggers.start_trigger.cfg_dig_edge_start_trig"]["trigger_source"] == "/Dev1/PFI0"
    assert delay["co_channels.add_co_pulse_chan_time"]["initial_delay"] == pytest.approx(20e-6)
    d.stop()
    later, now = (flicker.calculated(config(alazar__delay_us=us, digitizer__samples_per_pixel=10)) for us in (20.0, 0.0))
    assert later[0] - now[0] == 20 and later[1:] == now[1:]


def test_a_region_and_the_line_offset(ni, monkeypatch):
    truth, cfg = scene(), config()
    cfg["acquisition"]["roi"] = [20, 10, 30, 20]
    d = opened(monkeypatch, cfg, Card(truth[:, :20], 40))
    d.start(plan := make_plan(cfg))
    x, _, w, h = plan.roi
    assert (w, h) == (30, 20)
    assert np.abs(d.read(0.1)[1][0] / 32768 - truth[0, :20, x:x + w]).max() < 2e-4
    d.set_line_offset(40)  # one pixel, while it runs: the two directions go apart
    frame = d.read(0.1)[1][0] / 32768
    assert np.abs(frame[0::2] - truth[0, 0:20:2, x + 1:x + w + 1]).max() < 2e-4 and np.abs(frame[1::2] - truth[0, 1:20:2, x - 1:x + w - 1]).max() < 2e-4
    for wrong in (-DELAY - 1, 100000):
        with pytest.raises(ValueError, match="phase offset"):
            d.set_line_offset(wrong)
    assert d.line_offset == 40


def test_nothing_is_lost_silently(ni, monkeypatch):
    d = opened(monkeypatch, config(digitizer__polarity=-1), card := Card(truth := scene(), 40))
    d.start(make_plan(d.cfg))
    assert np.abs(d.read(0.1)[1][0] / 32768 + truth[0]).max() < 2e-4  # the sign
    card.fails["WaitAsyncBufferComplete"] = 579
    assert d.read(0.01) is None
    card.fails["WaitAsyncBufferComplete"] = 582
    with pytest.raises(RuntimeError, match="too slow"):
        d.read(0.01)
    card.fails["AbortAsyncRead"] = 513
    with pytest.raises(RuntimeError, match="AbortAsyncRead"):
        d.stop()
    assert d.buffers and ni.made[-1].closed  # the card may still write into them; the line clock is off
    card.fails.clear()
    d.stop()


@pytest.mark.parametrize("own, words", [
    ({"digitizer__inputs": ["A", ""]}, "a letter of the card"), ({"digitizer__inputs": ["A", "a"]}, "same input"), ({"digitizer__polarity": None}, "digitizer.polarity"),
    ({"alazar__rearm_samples": None}, "alazar.rearm_samples"), ({"scanner__line_clock_in": "/Dev1/PFI3"}, "/Dev1/Ctr0InternalOutput"),
    ({"digitizer__sample_rate_mhz": 130.0}, "digitizer.sample_rate_mhz can be"), ({"digitizer__input_range_v": 3.0}, "digitizer.input_range_v can be"),
    ({"alazar__trigger_level_v": 6.0}, "outside the range"), ({"alazar__board": 2}, "no AlazarTech card"), ({"scan__mirrors": "galvo_galvo"}, "it is for")])
def test_what_it_refuses_when_opened(ni, monkeypatch, own, words):
    with pytest.raises(RuntimeError, match=words):
        opened(monkeypatch, config(**own), Card(scene(), 40))


def test_what_it_refuses_at_the_start(ni, monkeypatch):
    for own, words in (({"digitizer__start_delay": 4500}, "delay_us"), ({"digitizer__samples_per_pixel": 90}, "longer than half a period"), ({"alazar__rearm_samples": 5000}, "delay_us")):
        d = opened(monkeypatch, config(**own), card := Card(scene(), 40))
        with pytest.raises(RuntimeError, match=words):
            d.start(make_plan(d.cfg))
        assert not card.capturing
    monkeypatch.setitem(Task.board, "read", lambda task, **given: [1 / 12000] * given["number_of_samples_per_channel"])
    d = opened(monkeypatch, config(), Card(scene(), 40))
    with pytest.raises(RuntimeError, match="12000 pulses per second instead of 8000"):
        d.start(make_plan(d.cfg))
    d = opened(monkeypatch, config(alazar__clock="external", digitizer__sample_rate_mhz=80.1), card := Card(scene(), 40))
    assert ("SetCaptureClock", [2, 0x40, 0, 0]) in card.calls


def test_its_settings_are_shown_only_with_it():
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.settings import _digitizer
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert app
    paths = [f.path for f in _digitizer(config())]
    assert ("alazar", "counter") in paths and ("digitizer", "bitfile") not in paths
    for f in _digitizer(config()):  # each of them exists
        assert f.path[1] in TWOPHOTON[f.path[0]]
    assert drivers.devices("digitizer")["alazar"].driver == "alazar"
