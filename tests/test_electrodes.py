"""The ephys engine with electrodes (EEG, LFP): settings, files, start trigger, sync pulse, reference and impedances, with simulated electrodes."""

import copy
import json
import os
import time

import numpy as np
import pytest
from test_notes import noted
from test_recorded import found_of

from pyris import rigs
from pyris.engine.config import load_config
from pyris.engine.ephys import oefile
from pyris.engine.ephys.engine import EphysEngine
from pyris.engine.ephys.settings import ELECTRODES, check, input_of, reference
from pyris.engine.ephys.spectrum import spectrum
from pyris.engine.ephys.sync import RandomPulses


def until(done, seconds=20):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.01)


@pytest.fixture
def make(tmp_path, monkeypatch):
    engines = []

    def of(process=False, cfg=None, **changes):
        monkeypatch.setattr(EphysEngine, "PROCESS", process)
        cfg = copy.deepcopy(cfg or ELECTRODES)
        cfg.update(save_folder=str(tmp_path / "raw"), records_folder=str(tmp_path / "records"), test_stack_id_folder=str(tmp_path / "ids"),
                   min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"), _simulate=True)
        cfg["hardware"]["lines"] = "simulated"
        cfg["simulation"].update(first_s=1.0, high_s=3.0, period_s=50.0)
        cfg["recorder"].update(pre_s=0.5, post_s=0.25, late_ms=1e9)  # a slow computer is no fault here, see test_ephys_timing.py
        for k, v in changes.items():
            cfg[k] = {**cfg[k], **v} if isinstance(v, dict) else v
        e = EphysEngine(cfg)
        engines.append(e)
        e.wait_ready()
        return e
    yield of
    for e in engines:
        e.shutdown()


@pytest.mark.parametrize("change, words", [
    (lambda c: c["channels"][0].update(input="ai0"), "'ai0' is no input"),
    (lambda c: c["channels"][0].update(input="A1-0"), "counted from 1"),
    (lambda c: c["channels"][0].update(input="A1-2"), "same input"),
    (lambda c: c.update(reference="CH1, none"), "none is not one of the electrodes"),
    (lambda c: c.update(reference="ADC1"), "ADC1 is not one of the electrodes"),
    (lambda c: c["trigger"].update(channel=""), "not entered where the start trigger comes in"),
    (lambda c: c["lines"].update(sync="PFI3"), "PFI3 is not a line"),
    (lambda c: c["lines"].update(sync="Dev1/port0/line1"), "no NI board is chosen"),
    (lambda c: (c["hardware"].update(lines="ni"), c["lines"].update(sync="Dev1/port0/line1", start_in="dev1/port0/line1")), "same line"),
    (lambda c: c["electrodes"].update(high_hz=50.0), "upper end of the band"),
    (lambda c: c["sync"].update(longest_s=0.1), "longest time of the sync pulse"),
])
def test_unusable_settings_are_refused(change, words):
    cfg = copy.deepcopy(ELECTRODES)
    check(cfg)
    change(cfg)
    with pytest.raises(ValueError, match=words):
        check(cfg)


def test_names_of_the_inputs():
    of = [input_of({"name": "x", "input": i}) for i in ("A1-7", "b2-64", "1-16", "3-2dc", "ADC8")]
    assert of == [("amp", "A1", 7), ("amp", "B2", 64), ("amp", "1", 16), ("dc", "3", 2), ("adc", "", 8)]
    cfg = copy.deepcopy(ELECTRODES)
    assert reference(cfg) == [] and len(reference({**cfg, "reference": "all"})) == 32 and reference({**cfg, "reference": "CH2, CH3"}) == ["CH2", "CH3"]


def test_the_sync_pulse_is_random_within_its_times():
    p, changes, t = RandomPulses({"shortest_s": 0.5, "longest_s": 1.0}, np.random.default_rng(0)), [], 100.0
    while len(changes) < 400:
        if (high := p.due(t)) is not None:
            changes.append((t, high))
        t += 0.005
    assert [h for _, h in changes] == [True, False] * 200
    lengths = np.diff([t for t, _ in changes])
    assert 0.5 <= lengths.min() < 0.52 and 0.98 < lengths.max() <= 1.01 and lengths.mean() == pytest.approx(0.75, abs=0.03)


def rises(x, level):
    return np.flatnonzero(np.diff((x > level).astype(int)) == 1) + 1


@pytest.mark.parametrize("process", [False, True])
def test_an_eeg_recording_as_it_was_with_open_ephys(make, tmp_path, process):
    e = make(process, load_config(rigs.rigs()["rig2-wf-1c eeg"].path), simulation={"first_s": 5.0})  # late, as in the next test
    assert e.label == "Simulated electrodes, Simulated lines" and not e.cell
    e.measure_impedances()
    e.listen()
    until(lambda: e.state == "recording" and e.current_name() == "S1-T1")
    until(lambda: e.recordings)
    e.stop()
    e.settle()
    assert e.recordings[0]["status"] == "Saved", e.recordings
    found = sorted(str(p.relative_to(tmp_path)) for f in ("raw", "records") for p in (tmp_path / f).rglob("*") if p.is_file())
    assert found == [os.path.join(*p.split("/")) for p in (
        "raw/S1-T1_DIs.npy", "raw/S1-T1_DIt.npy", "raw/S1-T1_EEG.dat", "raw/S1-T1_EEG.npy", "raw/S1-T1_EEG.oebin", "records/0/S1-T1_EEG_ephys.json",
        "records/0/S1-T1_EEG_events.csv")]
    noted(e, "S1-T1", tmp_path / "raw", tmp_path / "records")
    assert [s.kind for s in found_of("S1-T1", tmp_path / "raw", tmp_path / "records").sources] == ["EEG"]
    r = oefile.read(tmp_path / "raw" / "S1-T1_EEG")
    assert [c["channel_name"] for c in r["channels"]] == [f"CH{k}" for k in range(1, 33)] + [f"ADC{k}" for k in range(1, 9)]
    assert [c["units"] for c in r["channels"]] == ["uV"] * 32 + ["V"] * 8 and r["rate"] == 30000
    volts = r["data"] * np.array([c["bit_volts"] for c in r["channels"]])
    # The trigger is read by the program, once for a block of 5 ms: so exactly it is known
    first, high = round(r["times"][0] * 30000), volts[:, 33] > 2
    assert abs(first - 135000) <= 300 and abs(len(high) - 112500) <= 300 and abs(int(high.sum()) - 90000) <= 1
    sync = rises(volts[:, 32], 1.0) / 30000  # load_EEG.m of calliope: channel 33, above 1 V
    # 1 to 2 s from one to the next, by chance: two of them, or only one if it is near the middle. The program sets the line, so a busy computer
    # gives a pulse late (2.08 s seen on GitHub); both recordings get the same line, so that does not matter
    assert len(sync) and (np.diff(sync) > 0.99).all() and (np.diff([0, *sync, len(volts) / 30000]) < 2.5).all()
    about = json.loads((tmp_path / "records/0/S1-T1_EEG_ephys.json").read_text(encoding="utf-8"))
    assert about["stack_id"] == 1 and about["problems"] == [] and about["board"]["headstages"] == ["A1: 32 electrodes"]
    assert about["settings"]["sync"] == {"shortest_s": 0.5, "longest_s": 1.0}
    assert len(about["impedances"]) == 32 and about["shunts"] == [["CH9", "CH10", 0.994]]
    assert e.shutdown().failed == []


def test_the_start_trigger_at_a_digital_input_is_exact(make, tmp_path):
    e = make(cfg=load_config(rigs.rigs()["xdaq-lfp"].path), simulation={"first_s": 5.0, "high_s": 4.0})
    # late: before it, the stack ID of the main program has to be read once. Long: the new one is read while it is high, also if the computer is held up
    assert e.label == "Simulated electrodes"  # no NI board is opened without a line for it
    e.listen()
    until(lambda: e.recordings)
    e.stop()
    e.settle()
    assert e.recordings[0]["problems"] == []
    r = oefile.read(tmp_path / "raw" / "S1-T1_LFP")
    assert r["data"].shape == (round(4.75 * 30000), 18) and r["times"][0] == 4.5
    changes, at = np.load(tmp_path / "raw" / "S1-T1_LFP_DIs.npy"), np.load(tmp_path / "raw" / "S1-T1_LFP_DIt.npy")
    assert changes.tolist() == [1, -1] and at.tolist() == [5.0, 9.0]


def test_started_here_with_pulses_for_the_events(make, tmp_path):
    outputs = [{"name": "Laser", "counter": "ctr0", "terminal": "PFI12"}]
    rule = {"name": "At a ripple", "on": True, "detector": "Ripples", "spike_unit": 0, "output": "Laser", "delay_ms": 0.0, "width_ms": 5.0, "pulses": 1,
            "frequency_hz": 20.0, "amplitude": 0.0, "probability": 1.0, "wait_s": 0.5, "most": 0, "gate": "", "gate_above": 0.0, "recording_only": True}
    e = make(started_by="here", pulse_outputs=outputs, lines={"start_line": "Dev2/port0/line1", "device": "Dev2"},
             event_detectors=[{"name": "Ripples", "kind": "band", "channel": "CH20", "on": True, "learn_s": 1.0}],
             closed_loop={"on": False, "rules": [rule]}, simulation={"follows_s": 0.0})
    e.listen()
    until(lambda: e.now.get("detectors") and e.now["detectors"][0]["ready"])
    e.set_loop(True)
    e.record()
    until(lambda: e.now["loop"]["done"] >= 1)
    assert e.now["trigger"] is True
    e.end_recording()
    until(lambda: e.recordings)
    assert e.recordings[0]["status"] == "Saved"
    r = oefile.read(tmp_path / "raw" / "S1-T1_LFP")
    assert (r["data"][:, 33] * r["channels"][33]["bit_volts"] > 2).any()  # "pyRIS start trigger out" is wired to "in" here
    with pytest.raises(RuntimeError, match="Stop first"):
        e.start_impedances()


def test_the_reference_is_taken_off_in_the_window_only(make):
    e = make(channels=[*ELECTRODES["channels"][:4], ELECTRODES["channels"][33]])
    e.per_bit = np.ones(5)
    rng = np.random.default_rng(3)
    e._ring[:200000] = rng.integers(-3000, 3000, (200000, 5))
    e._at[0] = 200000
    raw = e._ring[140000:200000].astype(float)
    assert np.array_equal(e.latest(2)[1], raw)
    e.cfg["reference"] = "CH1, CH3"
    less = raw.copy()
    less[:, :4] -= raw[:, [0, 2]].mean(axis=1, keepdims=True)
    assert np.allclose(e.latest(2)[1], less, atol=1e-3) and np.allclose(e.signal("CH2", 2), less[:, 1], atol=1e-3)
    assert np.array_equal(e.signal("ADC2", 2), raw[:, 4])


def test_a_picture_is_the_same_whether_or_not_parts_of_it_were_drawn_before(make):
    e = make(channels=ELECTRODES["channels"][:3])
    rng = np.random.default_rng(4)
    e._ring[:] = rng.integers(-3000, 3000, e._ring.shape)
    for reference_ in ("", "all"):
        e.cfg["reference"] = reference_
        for end in (200000, 201234, 203000, 400000, 401000, 390000):  # also far on, and back
            e._at[0] = end
            for seconds in (3.0, 3.3):
                got = e.latest(seconds, points=500)
                e._screen._kept = None
                fresh = e.latest(seconds, points=500)
                assert all(np.array_equal(a, b) for a, b in zip(got, fresh))
                assert len(got[0]) <= 502 and got[0][-1] < 0


def test_impedances(make):
    e = make()
    e.start_impedances()
    until(lambda: not e.measuring)
    assert len(e.impedances) == 32 and 1e5 < e.impedances["CH1"][0] < 1e6 and "Impedances at 1000 Hz of 32 electrodes" in e.log[-2][2]
    assert e.shunts == [("CH9", "CH10", 0.994)] and e.log[-1][1:] == ("WARN", "Shunts: CH9 with CH10.")  # the simulated ones have one
    e._ask = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no headstage"))
    e.start_impedances()
    until(lambda: not e.measuring)
    assert e.log[-1][1:] == ("ERROR", "The impedances could not be measured: no headstage")
    del e._ask


def test_the_spectrum_has_the_right_height():
    rate = 1000.0
    t = np.arange(10000) / rate
    f, density = spectrum(np.random.default_rng(0).normal(0, 2, len(t)) + 5 * np.sin(2 * np.pi * 8 * t), rate, 100)
    assert f[0] == 0.5 and f[-1] == 100 and f[np.argmax(density)] == 8
    assert np.median(density) == pytest.approx(2 / np.sqrt(rate / 2), rel=0.1)  # white noise, spread evenly up to half the rate
    assert len(spectrum(np.zeros(100), rate, 100)[0]) == 0


@pytest.mark.parametrize("n, length", [(1000, 5400), (1001, 5000), (2000, 2000)])
def test_the_spectrum_is_that_of_scipy(n, length):
    from scipy.signal import welch

    from pyris.engine.ephys.spectrum import _welch
    x = np.random.default_rng(1).normal(size=length) * 30 + 4
    np.testing.assert_allclose(_welch(x, 500.0, n), welch(x, 500.0, nperseg=n)[1], rtol=1e-9)
