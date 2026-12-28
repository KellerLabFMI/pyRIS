"""An AlazarTech card that records each pulse of a laser for three photons, with two galvos: against an imitated card. No real one was tried."""

import copy
import ctypes
import os
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_twophoton_alazar import Card  # noqa: E402

from pyris import drivers  # noqa: E402
from pyris.drivers import alazar_card, catalogue, needs, ni_models  # noqa: E402
from pyris.drivers.digitizer.alazar_pulses import AlazarPulses, _fit  # noqa: E402
from pyris.engine.twophoton.scan import GALVOS, LASER, make_plan, set_timing  # noqa: E402
from pyris.engine.twophoton.settings import TWOPHOTON  # noqa: E402

RATE, FROM_NS, FOR_NS, OFFSET = 1e9, 100, 60, 0.07  # the light lasts 60 ns; the detectors give 0.07 of the range without any


class PulseCard(Card):
    """Record n: the detectors after pulse n, when the mirrors are at place n. Both are late by `late` pulses at the beginning."""

    def __init__(self, scene, plan, late=0, per_pixel=1, **more):
        super().__init__(scene, 1, **{"kind": 33, "bits": 12, **more})
        lines, width = plan.roi[3], plan.roi[2]
        whole = np.full((len(scene), 2 * lines, plan.line_px), 0.9, np.float32)  # the turns are bright: nothing of them may get into the image
        for n in range(2 * lines):  # with an odd number of lines the next frame begins in the other direction
            line = scene[:, n % lines]
            whole[:, n, :width] = line[:, ::-1] if n % 2 else line
        self.stream, self.late, self.jitter = np.repeat(whole.reshape(len(scene), -1), per_pixel, axis=1), late, np.random.default_rng(3)
        self.sign, self.lost, self.peak = 1, 0, 1.0

    def do_WaitAsyncBufferComplete(self, _, place, ms):
        assert self.capturing and self.posted.pop(0) == place.value
        n = np.arange(self.records) + self.records_done - self.late + self.lost
        value = np.where(n < 0, 0, self.stream[:, n % self.stream.shape[1]])[self.inputs]  # [input, record], the mean over the light
        self.records_done += self.records
        t = np.arange(self.length) * round(1e9 / RATE) - self.jitter.integers(-10, 11, self.records)[:, None]
        light = (t >= FROM_NS + 10) & (t < FROM_NS + 10 + FOR_NS)
        volts = self.sign * (OFFSET + value[:, :, None] * light * self.peak)
        steps = 1 << self.bits - 1
        numbers = np.clip(np.rint(volts * steps) + steps, 0, 2 * steps - 1).astype(np.int64) << ((16 if self.bits > 8 else 8) - self.bits)
        if self.mixed and len(self.inputs) > 1:
            numbers = numbers.transpose(1, 2, 0)
        data = numbers.astype("<u2" if self.bits > 8 else np.uint8).tobytes()
        ctypes.memmove(place.value, data, len(data))
        return 512


SHARE = FOR_NS / (FOR_NS + 20)  # of the time that is averaged


def config(**own):
    cfg = copy.deepcopy(TWOPHOTON)
    cfg["hardware"].update(digitizer="alazar-pulses", scanner="ni-galvos")
    cfg["scan"].update(mirrors=GALVOS, mirror_types=[GALVOS], pixels=50, lines=21, min_lines=8, min_pixels=8, pixel_us=1.0, turn_us=20.0, mirror_lag_us=7.0)
    cfg["scanner"].update(device="Dev1")
    cfg["imaging_laser"]["pulse_mhz"], cfg["power"]["max_pulse_nj"] = 1.0, 100.0
    cfg["digitizer"].update(clock=LASER, clock_in="/Dev1/PFI0", clock_counters=["ctr0", "ctr1"], inputs=["A", "B"], polarity=1, input_range_v=0.4, buffer_s=0.1)
    cfg["alazar"].update(card_rate_mhz=1000.0, rearm_samples=256, signal_from_ns=100.0, signal_ns=80.0, background_ns=50.0, trigger_range="2.5 V")
    for path, value in own.items():
        section, key = path.split("__")
        cfg[section][key] = value
    set_timing(cfg)
    return cfg


def scene(lines=21, pixels=50):
    return np.random.default_rng(1).uniform(0.0, 0.8, (4, lines, pixels)).astype(np.float32)


def opened(monkeypatch, cfg, truth=None, **more):
    plan = make_plan(cfg)
    card = PulseCard(scene(*plan.shape) if truth is None else truth, plan, late=cfg["digitizer"]["start_delay"], per_pixel=cfg["digitizer"]["samples_per_pixel"], **more)
    monkeypatch.setattr(alazar_card, "_library", lambda: card)
    d = AlazarPulses(cfg)
    d.open()
    d.set_line_offset(0)
    return d, card, plan


@pytest.mark.parametrize("own, more", [({}, {}), ({"digitizer__inputs": ["B", "A"]}, {}), ({"scan__pixel_us": 3.0}, {}), ({}, {"kind": 14, "bits": 14}), ({}, {"kind": 13, "bits": 8})])
def test_the_scene_comes_back(monkeypatch, own, more):
    cfg = config(**own)
    d, card, plan = opened(monkeypatch, cfg, **more)
    d.start(plan)
    assert ("SetCaptureClock", [1, 0x35, 0, 0]) in card.calls and d.shape[0] <= d.per_frame
    truth = scene(*plan.shape)
    for i in range(7):  # an odd number of lines, so every second frame begins in the other direction
        number, frame = d.read(0.2)
        assert number == i and frame.shape == (2, 21, 50) and frame.dtype == np.int16
        for k, name in enumerate(cfg["digitizer"]["inputs"]):
            got = frame[k] / 32768
            assert np.abs(got - truth[ord(name) - 65] * SHARE).max() < (0.02 if card.bits == 8 else 0.002), "the light alone, without the offset, in its place"
    d.stop()
    assert not card.capturing


def test_a_small_region_and_a_long_scan(monkeypatch):
    cfg = config()
    cfg["acquisition"]["roi"] = [10, 5, 20, 10]
    d, card, plan = opened(monkeypatch, cfg)
    d.start(plan)
    x, y, w, h = plan.roi
    truth = scene(*plan.shape)
    for _ in range(40):
        assert np.abs(d.read(0.1)[1][0] / 32768 - truth[0] * SHARE).max() < 0.002
    d.set_line_offset(1)
    d.read(0.1)
    assert np.abs(d.read(0.1)[1][0] / 32768 - truth[0] * SHARE).max() > 0.1  # one pulse aside


def test_more_light_can_be_a_lower_voltage(monkeypatch):
    d, card, plan = opened(monkeypatch, config(digitizer__polarity=-1))
    card.sign = -1
    d.start(plan)
    assert np.abs(d.read(0.1)[1][0] / 32768 - scene()[0] * SHARE).max() < 0.002


@pytest.mark.parametrize("sign", [1, -1])
def test_light_beyond_the_range_is_seen(monkeypatch, sign):
    """The mean of a pulse that is cut off would look like less light."""
    d, card, plan = opened(monkeypatch, config(digitizer__polarity=sign))
    card.sign, card.peak = sign, 2.0
    d.start(plan)
    frame, over = d.read(0.1)[1][0], scene()[0] * 2 + OFFSET > 1.001
    assert over.any() and (frame[over] == 32767).all() and (frame[scene()[0] * 2 + OFFSET < 0.99] < 30000).all()


def test_without_background(monkeypatch):
    d, card, plan = opened(monkeypatch, config(alazar__background_ns=0.0))
    d.start(plan)
    assert np.abs(d.read(0.1)[1][0] / 32768 - scene()[0] * SHARE - OFFSET).max() < 0.002


def test_what_came_stays_for_the_next_call(monkeypatch):
    d, card, plan = opened(monkeypatch, config(imaging_laser__pulse_mhz=0.5, scan__pixel_us=2.0))
    d.start(plan)
    first, was = [], card.do_WaitAsyncBufferComplete

    def every_second(*a):
        first.append(1)
        return 579 if len(first) % 2 else was(*a)
    monkeypatch.setattr(PulseCard, "do_WaitAsyncBufferComplete", lambda self, *a: every_second(*a))
    got = [d.read(0.01) for _ in range(12)]
    images = [g for g in got if g]
    assert None in got and [i for i, _ in images] == list(range(len(images))) and len(images) >= 3
    assert all(np.abs(f[0] / 32768 - scene()[0] * SHARE).max() < 0.002 for _, f in images)


@pytest.mark.parametrize("own, words", [
    ({"digitizer__clock": "board"}, "digitizer.clock: laser"), ({"digitizer__clock_in": ""}, "clock_in"), ({"digitizer__clock_counters": ["ctr0", ""]}, "clock_counters"),
    ({"alazar__card_rate_mhz": None}, "alazar.card_rate_mhz"), ({"alazar__card_rate_mhz": 130.0}, "alazar.card_rate_mhz can be"), ({"alazar__rearm_samples": None}, "alazar.rearm_samples"),
    ({"alazar__background_ns": 150.0}, "begin after the trigger"), ({"alazar__signal_ns": 0.0}, "begin after the trigger"), ({"scan__mirrors": "resonant_galvo", "scan__mirror_types": ["resonant_galvo"]}, "it is for")])
def test_what_it_refuses_when_opened(monkeypatch, own, words):
    cfg = config()
    for path, value in own.items():
        section, key = path.split("__")
        cfg[section][key] = value
    monkeypatch.setattr(alazar_card, "_library", lambda: PulseCard(scene(), make_plan(config())))
    with pytest.raises(RuntimeError, match=words):
        AlazarPulses(cfg).open()


def test_a_record_has_to_fit_between_two_pulses(monkeypatch):
    for own, fits in (({}, True), ({"alazar__card_rate_mhz": 500.0}, False), ({"alazar__card_rate_mhz": 500.0, "imaging_laser__pulse_mhz": 0.9}, True), ({"alazar__rearm_samples": 800}, False),
                      ({"alazar__signal_ns": 700.0}, False), ({"imaging_laser__pulse_mhz": 2.0}, False)):
        cfg = config(**own)
        d, card, plan = opened(monkeypatch, cfg)
        length, room = _fit(cfg)
        assert (length <= room) == fits and length % 128 == 0 and length >= 256
        need = AlazarPulses.needs[1]
        assert need.applies(cfg) and need.met(cfg, ()) == fits
        if fits:
            d.start(plan)
            d.stop()
        else:
            with pytest.raises(RuntimeError, match="would get lost"):
                d.start(plan)
            assert not card.capturing


def test_an_error_of_the_card_ends_the_scan(monkeypatch):
    d, card, plan = opened(monkeypatch, config())
    d.start(plan)
    card.fails["WaitAsyncBufferComplete"] = 582
    with pytest.raises(RuntimeError, match="too slow"):
        d.read(0.01)
    d.stop()


def test_it_is_fast_enough(monkeypatch):
    """1 million pulses per second at 1 GS/s on two inputs may take only a part of the time in which they come."""
    cfg = config(scan__pixels=512, scan__lines=256)
    d, card, plan = opened(monkeypatch, cfg, truth=np.zeros((2, 256, 512), np.float32))
    d.start(plan)
    buffer = d.buffers[0]
    times = []
    for _ in range(5):
        t = time.perf_counter()
        d._numbers(buffer)
        times.append(time.perf_counter() - t)
    assert min(times) < 0.6 * d.shape[0] / 1e6, (times, d.shape)


# ------------------------------------------------------------------ a new setup
def test_a_setup_for_three_photons_takes_it():
    cfg = config()
    assert needs._clock_could(cfg) and needs._reads_pulses(cfg)
    paths = {p.path for p in catalogue.places(cfg, "digitizer")}
    assert {("digitizer", "clock_in"), ("alazar", "card_rate_mhz"), ("power", "max_pulse_nj")} <= paths and ("alazar", "sync_in") not in paths
    assert any("trigger input" in n for n in catalogue.notes(cfg, "digitizer"))
    assert drivers.as_chosen(config(digitizer__clock="board"))["digitizer"]["clock"] == LASER  # the device brings it


def test_the_board_of_the_galvos_needs_no_inputs():
    """Boards whose inputs are too slow, or are read one after the other, can move the galvos for it."""
    board = ni_models.known("PCIe-6363")
    cfg = config()
    mine = ni_models.against(board, "scanner", "ni_galvos", cfg)
    assert not mine.cannot, mine
    cfg["hardware"]["digitizer"] = "ni-analog-pmts"
    assert ni_models.against(board, "scanner", "ni_galvos", cfg).cannot


def test_its_settings_are_shown_only_with_it():
    from PySide6 import QtWidgets

    from pyris.gui.twophoton.settings import _digitizer
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert app
    fields = _digitizer(config())
    paths = [f.path for f in fields]
    assert ("alazar", "signal_ns") in paths and ("digitizer", "clock_in") in paths and ("alazar", "counter") not in paths and ("digitizer", "clock") not in paths
    assert len(set(paths)) == len(paths) and all(f.path[1] in TWOPHOTON[f.path[0]] for f in fields)
