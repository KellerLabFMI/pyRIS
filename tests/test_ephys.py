"""The ephys engine: detectors, spike sorting, closed loop, protocols, files and recordings, with made-up signals and the simulated cell."""

import copy
import csv
import json
import os
import signal
import sys
import time
import types

import numpy as np
import pytest

from pyris.engine import stackid
from pyris.engine.ephys import detectors, oefile, protocol
from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.ephys.loop import Loop
from pyris.engine.ephys.settings import EPHYS, check
from pyris.engine.ephys.sorting import Sorter, fit

RATE = 20000.0


def settings(**changes) -> dict:
    cfg = copy.deepcopy(EPHYS)
    cfg["_simulated"] = True
    cfg.update(changes)
    return cfg


def feed(d: dict, x: np.ndarray, sizes, rate=RATE):
    """All events when x comes in blocks of these sizes, again and again."""
    detector, out, i, k = detectors.make(d, rate), [], 0, 0
    x = x if x.ndim == 2 else x[:, None]
    while i < len(x):
        n = sizes[k % len(sizes)]
        out += detector.feed(x[i:i + n], i)
        i, k = i + n, k + 1
    return out


# ------------------------------------------------------------------ detectors
def test_a_crossing_is_found_at_its_sample_whatever_the_blocks_are():
    x = np.zeros(20000)
    x[1000:3000] = x[5000:5005] = x[8000:9000] = 5
    for sizes in ([100], [7, 2000], [20000], [1000]):
        assert [s for s, _ in feed({"kind": "crossing", "threshold": 2.0}, x, sizes)] == [1000, 5000, 8000]
        assert [s for s, _ in feed({"kind": "crossing", "threshold": 2.0, "direction": "both"}, x, sizes)] == [1000, 3000, 5000, 5005, 8000, 9000]
        assert [s for s, _ in feed({"kind": "crossing", "threshold": 2.0, "stay_ms": 1.0}, x, sizes)] == [1020, 8020]
        assert [s for s, _ in feed({"kind": "crossing", "threshold": 2.0, "timeout_ms": 250.0}, x, sizes)] == [1000, 8000]
        assert [s for s, _ in feed({"kind": "crossing", "threshold": -2.0, "direction": "falling"}, -x, sizes)] == [1000, 5000, 8000]


def test_what_is_high_already_at_the_start_is_no_crossing():
    x = np.zeros(3000)
    x[:1000] = x[2000:] = 5
    assert [s for s, _ in feed({"kind": "crossing", "threshold": 2.0}, x, [100])] == [2000]


def test_a_threshold_in_units_of_the_noise():
    x = np.random.default_rng(0).normal(10, 2, 60000)
    x[40000:40010] += 40
    found = feed({"kind": "crossing", "threshold": 8.0, "unit": "noise"}, x, [100])
    assert len(found) == 1 and 40000 <= found[0][0] < 40010


def test_a_burst_of_a_band_is_found_soon_after_its_start():
    t = np.arange(round(16 * RATE)) / RATE
    x = np.random.default_rng(1).normal(0, 20, len(t))
    for start in (12, 14):
        m = (t > start) & (t < start + 0.08)
        x[m] += 100 * np.sin(2 * np.pi * 180 * t[m])
    one, other = (feed({"kind": "band", "learn_s": 5.0}, x, sizes) for sizes in ([100], [33, 999]))
    assert [s for s, _ in one] == [s for s, _ in other]
    assert len(one) == 2 and all(0.010 <= s / RATE - at < 0.025 for (s, _), at in zip(one, (12, 14)))


@pytest.mark.parametrize("hz", [6.5, 8.0, 10.0])
@pytest.mark.parametrize("wanted", [0, 90, 180, 270])
def test_the_phase_of_an_oscillation(hz, wanted):
    t = np.arange(round(8 * RATE)) / RATE
    x = 300 * np.cos(2 * np.pi * hz * t) + 500
    found = np.array([s for s, _ in feed({"kind": "phase", "phase_deg": wanted, "learn_s": 2.0}, x, [100])])
    phase = 360 * hz * found / RATE
    off = np.degrees(np.angle(np.exp(1j * np.radians(phase - wanted))))
    assert len(found) >= 4 * hz and np.abs(off).max() < 8


def spikes(n, count, seed=0):
    """Two cells on two electrodes: (signal, samples of the spikes, which cell)."""
    rng = np.random.default_rng(seed)
    k = np.arange(30)
    big = -150 * np.exp(-((k - 8) / 3.0) ** 2) + 50 * np.exp(-((k - 18) / 5.0) ** 2)
    small = -80 * np.exp(-((k - 8) / 2.0) ** 2)
    y = rng.normal(0, 10, (n, 2))
    at = np.sort(rng.choice(np.arange(round(2.5 * RATE), n - 100, 80), count, replace=False))
    cell = rng.integers(0, 2, count)
    for s, c in zip(at, cell):
        y[s - 8:s + 22] += np.stack([big, 0.2 * big] if c else [0.3 * small, small], axis=1)
    return y, at, cell


def test_spikes_are_found_and_sorted():
    y, at, cell = spikes(round(12 * RATE), 1000)
    d = detectors.make({"kind": "spikes", "learn_spikes": 300}, RATE)
    found = []
    for i in range(0, len(y), 100):
        d.feed(y[i:i + 100], i)
        found += d.found
        for _ in range(200):  # here the signal comes much faster than in life: wait for the learning
            if not (d.sorter._fitting and d.sorter.model is None):
                break
            time.sleep(0.02)
    when = np.array([f[0] for f in found])
    nearest = np.array([np.abs(when - s).argmin() for s in at])
    assert np.mean(np.abs(when[nearest] - at) <= 5) > 0.99
    assert len(found) - len(at) < 0.02 * len(at)
    units = np.array([found[i][2] for i in nearest])
    later = np.arange(len(at)) > 350
    assert d.sorter.view()["state"] == "2 units"
    assert np.mean(units[later & (cell == 1)] == 1) > 0.98 and np.mean(units[later & (cell == 0)] == 2) > 0.98  # the deeper one is unit 1


def test_spikes_do_not_depend_on_the_blocks():
    y, *_ = spikes(round(5 * RATE), 120)
    one, other = (feed({"kind": "spikes"}, y, sizes) for sizes in ([100], [77, 2000]))
    assert len(one) > 100 and [s for s, _ in one] == [s for s, _ in other]


def test_one_cell_is_one_unit_and_what_fits_none_gets_none():
    rng = np.random.default_rng(3)
    wave = -100 * np.exp(-((np.arange(28) - 8) / 3.0) ** 2)
    waves = wave * rng.uniform(0.8, 1.2, (400, 1)) + rng.normal(0, 6, (400, 28))  # its height changes, as in life
    assert max(g[0] for g in fit(waves, 6)[2]) == 1
    s = Sorter(400)
    s.times = list(range(400))
    s._fit(waves, s.waves)
    assert s.add(wave) == 1 and s.add(-wave) == 0
    s.learn()
    assert s.add(wave) == 0 and s.state == "learning, 1 of 400 spikes"


# ------------------------------------------------------------------ closed loop
def rule(**changes):
    return {**EPHYS["closed_loop"]["rules"][0], "wait_s": 0.0, **changes}


def test_rules_are_followed():
    fired = []

    def fire(name, event):
        fired.append((name, event))
        return 1100
    d = rule()["detector"]
    loop = Loop([rule()], RATE, fire)
    assert loop.event(d, 1000, 0, {}, True) == [("Light at the perturbation", "started", 1100)] and loop.delays_ms == [5.0]
    assert loop.event("another", 1000, 0, {}, True) == [] == loop.event(d, 2000, 0, {}, False)  # only during recordings
    assert fired == [("Light at the perturbation", 1000)]
    loop = Loop([rule(wait_s=1.0, most=2)], RATE, fire)
    assert [len(loop.event(d, s, 0, {}, True)) for s in (0, 19999, 20000, 90000)] == [1, 0, 1, 0]
    loop.new_recording()
    assert loop.event(d, 200000, 0, {}, True)
    loop = Loop([rule(gate="Running", gate_above=0.5)], RATE, fire)
    assert not loop.event(d, 0, 0, {"Running": 0.4}, True) and loop.event(d, 0, 0, {"Running": 0.6}, True)
    loop = Loop([rule(spike_unit=2)], RATE, fire)
    assert not loop.event(d, 0, 1, {}, True) and loop.event(d, 0, 2, {}, True)


def test_what_is_left_out_by_chance_is_written_down_and_so_is_a_failure():
    loop = Loop([rule(probability=0.5)], RATE, lambda name, event: 0, np.random.default_rng(0))
    told = [loop.event(rule()["detector"], s, 0, {}, True)[0][1] for s in range(400)]
    assert loop.done + loop.sham == 400 and 160 < loop.sham < 240 and told.count("sham") == loop.sham

    def busy(name, event):
        raise RuntimeError("the last pulses are still running")
    loop = Loop([rule()], RATE, busy)
    assert loop.event(rule()["detector"], 5, 0, {}, True) == [("Light at the perturbation", "failed: the last pulses are still running", 5)]


# ------------------------------------------------------------------ what is given to the cell
def test_the_command_is_never_beyond_its_limit():
    cfg = settings()
    assert np.allclose(protocol.to_volts(cfg, np.array([0, 400.0])), [0, 1])
    cfg["command"]["holding_pa"] = 700.0
    with pytest.raises(ValueError, match="would reach 1100 pA, the limit is 1000 pA"):
        protocol.to_volts(cfg, np.array([400.0]))
    cfg["command"].update(mode="voltage", holding_mv=-70.0)
    assert np.allclose(protocol.to_volts(cfg, np.array([10.0])), [-3.0])
    cfg["command"].update(limit_mv=1000.0)
    with pytest.raises(ValueError, match="the board gives 10 V"):
        protocol.to_volts(cfg, np.array([400.0]))


def test_an_unknown_amplifier_is_only_good_for_a_simulation():
    cfg = settings()
    cfg["command"]["pa_per_v"] = None
    assert protocol.command_scale(cfg)[1] == 400
    cfg["_simulated"] = False
    with pytest.raises(ValueError, match="not entered"):
        protocol.command_scale(cfg)


@pytest.mark.parametrize("shape", ["steps", "ramp", "pulses"])
def test_what_is_drawn_is_what_is_given(shape):
    cfg = settings()
    cfg["command"]["holding_pa"] = 20.0
    cfg["protocol"].update(shape=shape, sweeps=3, first=-50.0, increment=100.0, before_ms=5.0, on_ms=4.0, after_ms=3.0, pulses=4, frequency_hz=100.0, repeats=2)
    lines, seconds = protocol.outline(cfg, RATE)
    given = protocol.sweeps(cfg["protocol"], RATE)
    assert len(lines) == 3 and seconds == pytest.approx(sum(map(len, given)) / RATE)
    for (t, v), sweep in zip(lines, given):
        middle = (np.arange(len(sweep)) + 0.5) / RATE * 1000  # not at an edge
        assert np.allclose(np.interp(middle, t, v), sweep + 20, atol=0.02 * np.ptp(sweep))
    assert protocol.about(cfg).startswith("3 sweeps: ") and protocol.about(cfg).endswith("-50 to 150 pA, 2 times")
    cfg["protocol"]["first"] = 900.0
    with pytest.raises(ValueError, match="the limit is"):
        protocol.outline(cfg, RATE)


def test_protocols_to_the_sample():
    p = {**EPHYS["protocol"], "sweeps": 3, "repeats": 2, "before_ms": 1.0, "on_ms": 2.0, "after_ms": 1.0}
    out = protocol.sweeps(p, RATE)
    assert len(out) == 6 and all(len(s) == 80 for s in out)
    assert [s[20:60].tolist() == [v] * 40 for s, v in zip(out, (-100, -50, 0, -100, -50, 0))] == [True] * 6
    assert not out[0][:20].any() and not out[0][60:].any()
    train = protocol.pulse_train(RATE, 0.3, 0.3, 3, 1000)
    assert np.flatnonzero(np.diff(train, prepend=0, append=0)).tolist() == [6, 12, 26, 32, 46, 52]
    with pytest.raises(ValueError, match="do not fit a frequency"):
        protocol.pulse_train(RATE, 0, 5, 2, 200)
    cfg = settings()
    volts = protocol.protocol_volts(cfg, RATE)
    assert volts[-1] == 0 and len(volts) == 9 * 20000 + 1


def test_steps_of_the_command_that_are_shorter_than_a_sample():
    cfg = settings()
    assert protocol.command_hz(cfg, RATE) == RATE
    cfg["command"]["step_us"] = 50.0
    assert protocol.command_hz(cfg, 20000.01) == 20000.01  # on the clock of the inputs
    cfg["command"]["step_us"] = 10.0
    hz = protocol.command_hz(cfg, RATE)
    assert hz == 100000
    p = cfg["protocol"]
    p.update(shape="pulses", first=400.0, sweeps=2, increment=0.0, before_ms=1.0, on_ms=0.02, pulses=3, frequency_hz=5000.0, after_ms=0.5)
    check(cfg)
    with pytest.raises(ValueError, match=r"at least one step \(0.05 ms\)"):
        protocol.protocol_volts(cfg, RATE)
    volts = protocol.protocol_volts(cfg, hz)
    assert np.flatnonzero(np.diff(volts, prepend=0)).tolist() == [k + a for k in (0, 192) for a in (100, 102, 120, 122, 140, 142)]
    assert protocol.pulses(p, hz)[:2] == [(100, 102, 400.0), (120, 122, 400.0)]
    # the inputs take a sample for five of them: what they see is the mean
    whole = np.append(volts, np.zeros(-len(volts) % 5)).reshape(-1, 5).mean(axis=1)
    assert np.allclose(protocol.seen(volts, 5), whole) and np.allclose(protocol.seen(volts, 5, 17, 30), whole[17:47])
    assert np.allclose(protocol.seen(volts + 1, 5, 70, 20), np.append(whole, np.zeros(20))[70:90] + 1)  # the last value stays
    x = np.arange(100.0)
    assert np.allclose(protocol.seen(x, 10 / 3, 3, 3), [11.1, 14.45, 17.8], atol=0.1) and np.array_equal(protocol.seen(x, 1, 98, 4), [98, 99, 99, 99])
    p.update(before_ms=1000, repeats=200)
    with pytest.raises(ValueError, match="longer than 300 s, which is the most in steps of 10 µs"):
        protocol.protocol_volts(cfg, hz)
    for wrong in (0, -1, "short"):
        cfg["command"]["step_us"] = wrong
        with pytest.raises(ValueError, match="steps of the command"):
            check(cfg)


def test_the_seal_test_finds_the_resistances():
    cfg = settings()
    cfg["command"]["mode"] = "voltage"
    volts = protocol.seal_volts(cfg, RATE)
    mv, series, total = volts * 20, 0.02, 0.5  # GOhm
    t = np.arange(len(mv)) / RATE
    on = np.flatnonzero(volts)[0]
    pulse = mv != 0
    im = np.where(pulse, 5 / total + (5 / series - 5 / total) * np.exp(-(t - t[on]) / 0.0005), 0)
    r = protocol.seal_result("voltage", volts, mv, im, RATE)
    assert r["resistance"] == pytest.approx(500, rel=0.02) and r["series"] == pytest.approx(20, rel=0.02)
    with pytest.raises(ValueError, match="not in the recorded command"):
        protocol.seal_result("voltage", volts * 0, mv, im, RATE)


def test_the_true_start_of_a_waveform_is_found():
    volts = protocol.protocol_volts(settings(), RATE)
    recorded = np.concatenate([np.zeros(777), volts, np.zeros(9223)]) + np.random.default_rng(0).normal(0, 0.005, len(volts) + 10000)
    assert protocol.locate(volts, recorded, 5000) == 777
    assert protocol.locate(volts, np.random.default_rng(0).normal(0, 0.005, len(recorded)), 5000) is None
    assert protocol.locate(np.zeros(100), recorded, 5000) is None


# ------------------------------------------------------------------ settings
@pytest.mark.parametrize("change, words", [
    (lambda c: c["channels"].append(dict(c["channels"][0], name="again")), "same input"),
    (lambda c: c["channels"][0].update(gain=0), "gain of channel Vm"),
    (lambda c: c["trigger"].update(channel="none"), "not one of the channels"),
    (lambda c: c["event_detectors"][0].update(channel="none"), "there is no channel none"),
    (lambda c: c["event_detectors"][0].update(kind="phase", low_hz=5, high_hz=20000), "upper frequency"),
    (lambda c: c["closed_loop"]["rules"][0].update(detector="none"), "there is no detector"),
    (lambda c: c["closed_loop"]["rules"][0].update(width_ms=60.0), "do not fit a frequency"),
    (lambda c: c["closed_loop"]["rules"].append(dict(c["closed_loop"]["rules"][0], name="second")), "Only one of them can be on"),
    (lambda c: c["closed_loop"]["rules"][0].update(output="Command", amplitude=2000.0), "the limit is 1000 pA"),
])
def test_unusable_settings_are_refused(change, words):
    cfg = settings()
    check(cfg)
    change(cfg)
    with pytest.raises(ValueError, match=words):
        check(cfg)


# ------------------------------------------------------------------ files
def test_the_files_are_those_of_open_ephys(tmp_path):
    data = np.random.default_rng(0).integers(-32768, 32767, (1000, 3), dtype=np.int16)
    lines = np.zeros(1000, np.uint32)
    lines[100:300] |= 1
    lines[200:] |= 4
    channels = [{"name": n, "units": "uV", "per_bit": 0.195} for n in "abc"]
    w = oefile.StreamWriter(tmp_path / "S1-T5", "EEG", 30000, channels, 500, "test", "Rhythm Data", lines=8)
    for i in range(0, 1000, 130):
        w.write(data[i:i + 130], lines[i:i + 130])
    w.close()
    assert (tmp_path / "S1-T5_EEG.dat").read_bytes() == data.astype("<i2").tobytes()
    times = np.load(tmp_path / "S1-T5_EEG.npy")
    assert times.dtype == np.float64 and np.array_equal(times, np.arange(500, 1500) / 30000)
    about = json.loads((tmp_path / "S1-T5_EEG.oebin").read_text())["continuous"][0]
    assert about["num_channels"] == 3 and about["sample_rate"] == 30000
    assert [(c["channel_name"], c["bit_volts"], c["units"]) for c in about["channels"]] == [(n, 0.195, "uV") for n in "abc"]
    assert np.load(tmp_path / "S1-T5_DIs.npy").tolist() == [1, 3, -1]
    assert np.array_equal(np.load(tmp_path / "S1-T5_DIt.npy"), np.array([600, 700, 800]) / 30000)
    assert np.array_equal(oefile.read(tmp_path / "S1-T5_EEG")["data"], data)
    with pytest.raises(FileExistsError):
        oefile.StreamWriter(tmp_path / "S1-T5", "EEG", 30000, channels, 0, "test", "EEG")


# ------------------------------------------------------------------ the whole engine with the simulated cell
@pytest.fixture
def make(tmp_path, monkeypatch):
    engines = []

    def of(process=False, **changes):
        monkeypatch.setattr(EphysEngine, "PROCESS", process)
        cfg = copy.deepcopy(EPHYS)
        cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"),
                   min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"))
        cfg["simulation"].update(first_s=1.0, high_s=3.0, period_s=5.0)
        cfg["recorder"].update(pre_s=0.5, post_s=0.25, late_ms=1e9)  # a slow computer is no fault here, see test_ephys_timing.py
        cfg.update(changes)
        e = EphysEngine(cfg)
        engines.append(e)
        e.wait_ready()
        return e
    yield of
    for e in engines:
        e.shutdown()


def until(done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.01)


def files(tmp_path):
    return sorted(str(p.relative_to(tmp_path)) for f in ("raw", "records") for p in (tmp_path / f).rglob("*") if p.is_file())


@pytest.mark.parametrize("process", [False, True])
def test_a_recording_follows_the_start_trigger(make, tmp_path, process):
    e = make(process, simulation={**EPHYS["simulation"], "first_s": 1.0, "high_s": 3.0, "period_s": 50.0, "speed": 1.0 if process else 2.5})
    assert e.state == "idle" and e.label == "Simulated cell"
    e.listen()
    e.start_protocol()
    until(lambda: e.state == "recording" and e.current_name() == "S1-T1")
    until(lambda: e.recordings)
    e.stop()
    e.settle()
    assert e.recordings[0]["status"] == "Saved", e.recordings
    assert files(tmp_path) == [os.path.join(*p.split("/")) for p in (
        "raw/S1-T1_patch.dat", "raw/S1-T1_patch.npy", "raw/S1-T1_patch.oebin", "records/0/S1-T1_patch_ephys.json", "records/0/S1-T1_patch_estim.csv",
        "records/0/S1-T1_patch_events.csv")]
    r = oefile.read(tmp_path / "raw" / "S1-T1_patch")
    assert r["data"].shape == (75000, 8) and r["times"][0] == 0.5 and np.allclose(np.diff(r["times"]), 1 / RATE)
    volts = r["data"] * [c["bit_volts"] for c in r["channels"]]
    high = volts[:, 3] > 2
    assert np.flatnonzero(np.diff(high)).tolist() == [9999, 69999]
    assert -80 < np.median(volts[:, 0]) < -60  # mV: the cell rests
    about = json.loads((tmp_path / "records/0/S1-T1_patch_ephys.json").read_text(encoding="utf-8"))
    assert about["stack_id"] == 1 and about["problems"] == [] and about["start_trigger_at_sample"] == 10000
    assert e.shutdown().failed == []


def test_started_here_with_everything_going_on(make, tmp_path):
    e = make(started_by="here")
    cfg = e.cfg
    with pytest.raises(RuntimeError, match="Listen first"):
        e.record()
    e.listen()
    with pytest.raises(ValueError, match="Stop listening first"):
        e.apply({"channels": cfg["channels"][:-1]})
    e.set_seal(True)
    until(lambda: (e.now.get("seal") or {}).get("resistance"))
    assert 60 < e.now["seal"]["resistance"] < 200  # the simulated cell has 120 MOhm
    e.set_seal(False)
    e.apply({"protocol": {**cfg["protocol"], "sweeps": 3, "first": -100.0, "increment": 200.0, "on_ms": 200.0, "after_ms": 100.0,
                          "start": "recording", "start_after_s": 0.4}})
    e.set_loop(True)
    e.start_protocol()
    until(lambda: e.now.get("armed"))
    e.record()
    with pytest.raises(RuntimeError, match="is running"):
        e.record()
    until(lambda: e.state == "recording")
    assert e.current_name() == "S1-T1"
    with pytest.raises(ValueError, match="one file has one gain"):
        e.set_gain("Vm", 5)
    until(lambda: e.last_protocol() and len(e.last_protocol()["sweeps"]) == 3)
    e.give("Light at the perturbation")
    until(lambda: any(x["kind"] == "rule" for x in e.events), 12)  # the perturbation comes 6 s after listening has started
    time.sleep(0.6)
    sweeps = e.last_protocol()["sweeps"]
    assert [round(float(s[2][2100:5900].mean()), -1) for s in sweeps] == [-100, 100, 300]
    e.end_recording()
    until(lambda: e.recordings)
    assert e.recordings[0]["status"] == "Saved", e.recordings
    data = oefile.read(tmp_path / "raw" / "S1-T1_patch")
    volts = data["data"] * [c["bit_volts"] for c in data["channels"]]
    about = json.loads((tmp_path / "records/0/S1-T1_patch_ephys.json").read_text(encoding="utf-8"))
    p = about["protocols"][0]
    assert p["found_in_the_recorded_command"] and p["samples_per_sweep"] == 8000
    command, steps = volts[:, 2], np.flatnonzero(np.abs(np.diff(volts[:, 2])) > 0.1) + 1
    steps = steps[steps > about["start_trigger_at_sample"]]  # before it there is the end of the seal test
    assert steps.tolist() == [p["at_sample"] + s for s in (2000, 6000, 10000, 14000, 18000, 22000)]
    assert abs(command[about["start_trigger_at_sample"]]) < 0.02  # the file may begin while the last pulse of the seal test is on
    late = p["at_sample"] - about["start_trigger_at_sample"] - 8000
    assert late >= 0 and e.now["starts"]["slowest_ms"] == pytest.approx(1000 * late / RATE, abs=0.051)  # a slow computer begins it late, and knows how late
    rows = list(csv.DictReader((tmp_path / "records/0/S1-T1_patch_events.csv").open(encoding="utf-8")))
    event = next(r for r in rows if r["name"] == "Perturbation starts")
    answer = next(r for r in rows if r["kind"] == "rule")
    light = np.flatnonzero(np.diff((volts[:, 7] > 2).astype(int)) == 1) + 1
    first = light[np.searchsorted(light, int(event["sample"]))]
    assert volts[int(event["sample"]), 6] > 0.5 and answer["name"] == "Light at the perturbation" and answer["unit"] == "started" and answer["value"] == event["sample"]
    assert abs(first - int(answer["sample"])) <= 1 and 0 < first - int(event["sample"]) < 0.1 * RATE
    assert np.count_nonzero(light >= first) == 10
    assert [r["kind"] for r in rows if r["kind"] in ("by hand", "protocol")] == ["protocol", "by hand"]


def test_stop_in_the_middle_keeps_what_there_is(make, tmp_path):
    e = make()
    e.listen()
    until(lambda: e.state == "recording" and e.now.get("seconds", 0) > 0.5)
    e.stop()
    until(lambda: e.recordings)
    assert e.state == "idle" and e.recordings[0]["base"] == "S1-T1"
    assert "ended before the start trigger went low: listening was stopped" in e.recordings[0]["problems"][0]
    assert len(oefile.read(tmp_path / "raw" / "S1-T1_patch")["data"]) > 0.9 * RATE


def test_files_that_are_there_are_never_written_over(make, tmp_path):
    (tmp_path / "raw").mkdir()
    (tmp_path / "raw" / "S1-T1_patch.dat").write_bytes(b"precious")
    # 2 s long: the stack ID is looked for only until the signal falls, and on a slow disk its file comes late
    e = make(simulation={**EPHYS["simulation"], "first_s": 1.0, "high_s": 5.0, "period_s": 50.0, "speed": 2.5})
    e.listen()
    until(lambda: e.recordings)
    assert (tmp_path / "raw" / "S1-T1_patch.dat").read_bytes() == b"precious"
    assert "there are files of S1-T1_patch already" in e.recordings[0]["problems"][0] and e.recordings[0]["base"].startswith("ephys_")


def test_a_process_that_ends_unexpectedly_is_told_and_can_be_started_again(make):
    e = make(process=True)
    e._core.kill()
    until(lambda: e.device_error)
    assert "command output may still have its last value" in e.device_error and "press Connect" in e.device_error
    with pytest.raises(RuntimeError):
        e.listen()
    e.connect()
    e.wait_ready()
    e.listen()
    until(lambda: e.now)  # what happens while it listens: tests/test_patch_safe.py


@pytest.mark.skipif(not hasattr(signal, "SIGSTOP"), reason="a process cannot be made to hang here")
def test_a_process_that_hangs_is_ended_and_the_next_recording_is_there(make, monkeypatch):
    monkeypatch.setattr("pyris.engine.hangs.EVERY_S", 0.2)
    e = make(process=True)
    e.WAITS_S = (0.0,) * 3
    e.listen()
    until(lambda: e.now)
    hung = e._core
    os.kill(hung.pid, signal.SIGSTOP)
    until(lambda: not hung.is_alive() and e.listening and e._core is not hung)
    until(lambda: any("Listening again" in text for *_, text in e.log))  # it is said just after that
    assert any("does not answer" in text for *_, text in e.log)


def test_gains_change_the_units_and_nothing_is_on_at_the_start(make):
    cfg = copy.deepcopy(EPHYS)
    cfg["closed_loop"]["on"] = True
    cfg["command"]["holding_pa"] = 100.0
    e = make(closed_loop=cfg["closed_loop"], command=cfg["command"])
    assert not e.cfg["closed_loop"]["on"] and e.cfg["command"]["holding_pa"] == 0
    e.listen()
    before = e.per_bit.copy()
    e.set_gain("Vm", 10)
    assert e.per_bit[0] == pytest.approx(before[0] / 10) and e.per_bit[1:] == pytest.approx(before[1:])
    e.apply({"command": {**e.cfg["command"], "holding_pa": 200.0}})
    until(lambda: e.latest(0.1)[1][-1:, 1].sum() > 150)
    e.make_safe()
    with pytest.raises(ValueError, match="the limit is"):
        e.apply({"command": {**e.cfg["command"], "holding_pa": 200.0, "limit_pa": 100.0}})


def test_the_display_keeps_every_action_potential(make):
    e = make()
    e._ring[:] = 0
    e._ring[50000, 0] = 3000
    e._at[0] = 100000
    t, v, end = e.latest(4, points=400)
    assert len(t) <= 402 and end <= 100000 and v[:, 0].max() == pytest.approx(3000 * e.per_bit[0])
    e._at[0] = len(e._ring) + 100000  # once around
    assert e.latest(4, points=400)[1][:, 0].max() == pytest.approx(3000 * e.per_bit[0])


# ------------------------------------------------------------------ a board of NI, with its package replaced
class FakeTask:
    made: list = []

    def __init__(self):
        self.calls, self.closed, self.done = [], False, True
        FakeTask.made.append(self)
        me = self

        class Note:
            def __init__(self, path=""):
                object.__setattr__(self, "path", path)

            def __getattr__(self, name):
                return Note(f"{self.path}.{name}")

            def __setattr__(self, name, value):
                me.calls.append((f"{self.path}.{name}=", value))

            def __call__(self, *a, **k):
                me.calls.append((self.path, a, k))
                return Note(self.path)
        for name in ("ai_channels", "ao_channels", "co_channels", "do_channels", "di_channels"):
            setattr(self, name, Note(name))
        self.timing = types.SimpleNamespace(samp_clk_rate=20000.0, cfg_samp_clk_timing=self._clock,
                                            cfg_implicit_timing=lambda **k: self.calls.append(("count", (), k)))
        self.in_stream = types.SimpleNamespace(total_samp_per_chan_acquired=1234, avail_samp_per_chan=0)

    def _clock(self, rate, **k):
        """As a board that divides 100 MHz."""
        self.calls.append(("clock", (rate,), k))
        self.timing.samp_clk_rate = 1e8 / round(1e8 / rate)

    def write(self, value, auto_start=False):
        self.calls.append(("write", value, auto_start))

    def start(self):
        self.calls.append(("start",))

    def stop(self):
        self.calls.append(("stop",))

    def control(self, mode):
        self.calls.append(("control", mode))

    def is_task_done(self):
        return self.done

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class FakeReader:
    def __init__(self, stream):
        pass

    def read_many_sample(self, data, n, timeout):
        data[:] = 1.0
        return n


@pytest.fixture
def ni(monkeypatch):
    class Names:
        def __getattr__(self, name):
            return name

        def __getitem__(self, name):
            return name
    FakeTask.made = []
    package = types.ModuleType("nidaqmx")
    package.Task = FakeTask
    package.system = types.ModuleType("nidaqmx.system")
    package.system.Device = lambda name: types.SimpleNamespace(product_type="PCIe-6321", ao_max_rate=900000.0, ao_physical_chans=["ao0", "ao1"],
                                                               bus_type=types.SimpleNamespace(name="PCIE"))
    constants = types.ModuleType("nidaqmx.constants")
    for name in ("AcquisitionType", "OverwriteMode", "TerminalConfiguration", "Level", "TaskMode", "WaitMode"):
        setattr(constants, name, Names())
    readers = types.ModuleType("nidaqmx.stream_readers")
    readers.AnalogMultiChannelReader = FakeReader
    for module in (package, package.system, constants, readers):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    from pyris.drivers.patch.ni import NiPatch
    return NiPatch


def test_the_ni_board(ni):
    cfg = settings()
    cfg["patch"]["start_line"] = "port0/line0"
    b = ni(cfg)
    assert b.open() == "NI PCIe-6321 (Dev1)"
    first = FakeTask.made[0]
    assert first.calls[-1] == ("write", 0.0, True) and first.closed  # command at 0 V before anything else
    b.start()
    ai = FakeTask.made[-1]
    channels = [c for c in ai.calls if c[0].endswith("add_ai_voltage_chan")]
    assert channels[0][1] == ("Dev1/ai0",) and channels[0][2]["terminal_config"] == "DIFF"
    assert channels[2][1] == ("Dev1/_ao0_vs_aognd",) and channels[2][2]["terminal_config"] == "DEFAULT"
    block = b.read()
    assert block.shape == (100, 8) and block.dtype == np.int16 and (block == 3200).all()  # 1 V of 10 V are 3200 of 32000
    assert b.play(np.zeros(50), 20000.0) == 1234
    task = FakeTask.made[-1]
    clock = next(c for c in task.calls if c[0] == "clock")
    assert clock[2] == {"source": "/Dev1/ai/SampleClock", "samps_per_chan": 50, "sample_mode": "FINITE"} and task.calls[-1] == ("start",)
    b.arm("Opto", 0.0, 0.01, 10, 20.0)
    pulses = FakeTask.made[-1]
    made = next(c for c in pulses.calls if c[0].endswith("add_co_pulse_chan_time"))
    assert made[1] == ("Dev1/ctr0",) and made[2]["high_time"] == 0.01 and made[2]["low_time"] == pytest.approx(0.04)
    assert ("start",) not in pulses.calls
    b.fire("Opto")
    pulses.done = False
    with pytest.raises(RuntimeError, match="still running"):
        b.fire("Opto")
    b.close()
    assert all(t.closed for t in FakeTask.made)
    last = [t for t in FakeTask.made if any(c[0].endswith("add_ao_voltage_chan") for c in t.calls)][-1]
    assert last.calls[-1] == ("write", 0.0, True)


def test_the_ni_board_gives_shorter_steps_from_a_clock_of_its_own(ni):
    b = ni(settings())
    b.open()
    outputs, inputs = b.limits()
    assert (outputs.analog_hz, outputs.inside) == (900000.0, True) and inputs is None  # this imitation does not tell it
    b.start()
    wave = np.zeros(500)
    b.prepare(wave, 100000.0)
    clock = next(c for c in FakeTask.made[-1].calls if c[0] == "clock")
    assert clock[1:] == ((100000.0,), {"samps_per_chan": 500, "sample_mode": "FINITE"})  # no source: the board's own
    made = len(FakeTask.made)
    for _ in range(2):  # given again, it is not made again
        assert b.play(wave, 100000.0) == 1234 and len(FakeTask.made) == made and FakeTask.made[-1].calls[-1] == ("start",)
        b.prepare(wave, 100000.0)
        assert len(FakeTask.made) == made and FakeTask.made[-1].calls[-1] == ("stop",)
    b.prepare(wave, 50000.0)
    assert len(FakeTask.made) == made + 1 and FakeTask.made[-2].closed
    b.hold(0.0)
    b.prepare(wave, 50000.0)
    assert len(FakeTask.made) == made + 3
    with pytest.raises(RuntimeError, match="cannot give the command in steps of 3.3333 µs, only of 3.33 µs"):
        b.play(wave, 1e6 / 3.3333)
    assert FakeTask.made[-1].closed
    b.close()


def test_the_ni_board_tells_that_it_has_given_up_a_waveform_and_keeps_a_cell_held(ni):
    b = ni({**settings(), "_rest": -0.35})  # listening begins again after an error
    b.open()
    assert FakeTask.made[0].calls[-1] == ("write", -0.35, True)
    b.start()
    assert b.failed() == ""
    b.prepare(wave := np.zeros(50), 20000.0)
    FakeTask.made[-1].is_task_done = lambda: 1 / 0
    assert b.failed() == ""  # not started yet
    b.play(wave, 20000.0)
    assert b.failed() == "division by zero"
    b.hold(0.1)
    assert b.failed() == ""
    b.stop()
    assert FakeTask.made[-1].calls[-1] == ("write", -0.35, True)
    b.rest = 0.0
    b.close()
    assert FakeTask.made[-1].calls[-1] == ("write", 0.0, True) and all(t.closed for t in FakeTask.made)


def test_the_ni_board_gives_a_pulse_by_hand_while_it_does_not_read(ni):
    b = ni(settings())
    b.open()
    b.arm("Opto", 0.0, 0.1, 1, 1.0)
    pulse = FakeTask.made[-1]
    assert b.fire("Opto") == 0 and pulse.calls[-1] == ("start",)  # no sample of the inputs that it could belong to
    b.disarm()
    assert pulse.closed
    b.close()


def test_the_ni_board_looks_again_and_again_for_short_blocks_only(ni, monkeypatch):
    b = ni(settings())
    b.open()
    b.start()
    stream = FakeTask.made[-1].in_stream
    b.read()
    assert not hasattr(stream, "wait_mode")  # as usual
    b.block = 5  # 0.25 ms
    b.read()
    assert stream.wait_mode == "YIELD"
    b.block = 100
    b.read()
    assert not hasattr(stream, "wait_mode")
    b.stop()
    b.block = 5
    b.start()  # already before the board samples
    assert FakeTask.made[-1].in_stream.wait_mode == "YIELD" and FakeTask.made[-1].calls[-1] == ("start",)

    class Refuses(types.SimpleNamespace):
        def __setattr__(self, name, value):
            raise RuntimeError("not while the task runs")
    b._ai.in_stream, b._quick = Refuses(avail_samp_per_chan=0), False
    assert b.read().shape == (5, 8)


def test_the_ni_board_is_not_opened_before_the_amplifier_is_known(ni):
    cfg = settings()
    cfg["command"]["mv_per_v"] = cfg["channels"][0]["per_volt"] = None
    with pytest.raises(RuntimeError, match="units per volt of the channel Vm, units per volt of the command"):
        ni(cfg).open()
    assert FakeTask.made == []


def test_the_lines_of_an_ni_board_beside_the_electrodes(ni):
    from pyris.drivers.lines.ni import NiLines
    from pyris.engine.ephys.settings import ELECTRODES
    cfg = copy.deepcopy(ELECTRODES)
    cfg["lines"].update(start_in="Dev1/port0/line3", sync="Dev2/port0/line0", start_line="Dev2/port0/line1", device="Dev2")
    cfg["pulse_outputs"] = [{"name": "Laser", "counter": "ctr0", "terminal": "PFI12"}]
    b = NiLines(cfg)
    assert b.open() == "NI PCIe-6321 (Dev1), NI PCIe-6321 (Dev2)"
    start_in, sync, start = FakeTask.made
    assert start_in.calls == [("di_channels.add_di_chan", ("Dev1/port0/line3",), {})]
    assert sync.calls == [("do_channels.add_do_chan", ("Dev2/port0/line0",), {}), ("write", False, True)] and start.calls[-1] == ("write", False, True)
    start_in.read = lambda: 1
    assert b.start_in() is True
    b.sync(True)
    b.start_line(True)
    assert sync.calls[-1] == start.calls[-1] == ("write", True, False)
    b.arm("Laser", 0.0, 0.005, 1, 20.0)
    assert b.fire("Laser") == 0 and FakeTask.made[3].calls[-1] == ("start",)
    b.close()
    assert sync.calls[-1] == start.calls[-1] == ("write", False, False) and all(t.closed for t in FakeTask.made)
    cfg["lines"]["device"] = ""
    with pytest.raises(RuntimeError, match="name of the NI board for the pulse outputs"):
        NiLines(cfg).open()


def test_the_stack_id_is_written_for_the_auxiliary_recorder(make, tmp_path):
    e = make(started_by="here", stack_id_folder=str(tmp_path / "nas"), current_stack_id_file=str(tmp_path / "nas" / "current.json"))
    (tmp_path / "nas").mkdir()
    e.listen()
    e.simulated = False  # from here on as with a real board
    e.record()
    assert stackid.read_current(tmp_path / "nas" / "current.json")["stack_ids"] == [350000]
    until(lambda: e.state == "recording")
    assert e.current_name() == "S1-T350000"
    e.simulated = True


def test_patch_clamp_is_a_module_of_the_stim_page(make):
    e = make(simulation={**EPHYS["simulation"], "first_s": 60.0})
    s = e.stim
    assert s.keys() == ["patch"] == s.chosen() and s.own_page("patch") and s.is_here("patch") and s.state("patch") == ("ok", "Used")
    e.listen()
    s.use("patch", False)
    assert s.state("patch") == ("idle", "Not used")
    with pytest.raises(RuntimeError, match="not used in this experiment"):
        e.start_protocol()
    s.use("patch", True)
    e.start_protocol()
    until(lambda: s.state("patch") == ("active", "Runs"))
    with pytest.raises(RuntimeError, match="Stop the protocol"):
        s.use("patch", False)
    e.stop_protocol()
    until(lambda: s.state("patch") == ("ok", "Used"))
