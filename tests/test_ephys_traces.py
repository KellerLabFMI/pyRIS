"""The ePhys recording in line with the images: reading and lining up its files, the list of all pulses, and the plots on the Playback page and in the
ePhys window."""

import copy
import csv
import datetime
import json
import os
import time

import numpy as np
import pytest
from PySide6 import QtCore
from test_acquire_layout import window  # noqa: F401
from test_ephys import make, until  # noqa: F401
from test_ephys_window import make as make_window  # noqa: F401
from test_recorded import found_of

from pyris.engine.ephys import oefile, trace
from pyris.engine.ephys.protocol import protocol_volts, pulses
from pyris.engine.ephys.settings import EPHYS
from pyris.engine.stim.rows import rows_of_files
from pyris.engine.widfile import WidWriter

CHANNELS = [{"name": "Vm", "units": "mV", "per_bit": 0.01}, {"name": "Im", "units": "pA", "per_bit": 0.05}]


def ephys(folder, base="S1-T5", seconds=12.0, rate=20000, ending="patch", rise=10000, fall=210000, channels=CHANNELS):
    """Vm is the number of the sample modulo 1000 with one spike; Im is a sine of 1 Hz from the start trigger on."""
    n = round(seconds * rate)
    k = np.arange(n)
    data = np.stack([k % 1000, 1000 * np.sin(2 * np.pi * (k - (rise or 0)) / rate)], axis=1).round().astype(np.int16)
    data[123456:123457, 0] = 30000
    w = oefile.StreamWriter(folder / base, ending, rate, channels, 700, "made up", ending, rise=None if rise is None else rise + 700)
    w.write(data)
    w.close(None if fall is None else fall + 700)
    return data


def read(reader, *want):
    reader.want(*want)
    got = None
    end = time.monotonic() + 10
    while got is None or reader.done < reader.bins:
        assert time.monotonic() < end and not reader.error, reader.error or "took too long"
        got = reader.take() or got
        time.sleep(0.002)
    reader.want(*want)  # now that everything is there
    while (got := reader.take()) is None:
        time.sleep(0.002)
    return got


# ------------------------------------------------------------------ the files
def test_the_times_count_from_the_start_trigger(tmp_path):
    data = ephys(tmp_path)
    (s,), problems = trace.find("S1-T5", [tmp_path / "nowhere", tmp_path, tmp_path])
    assert problems == [] and (s.kind, s.channels, s.samples, s.start, s.stop) == ("patch", [("Vm", "mV"), ("Im", "pA")], 240000, 10000, 210000)
    assert s.span == (-0.5, 11.5)
    r = trace.Reader(s)
    got = read(r, (0, 1), 2.0, 2.05)  # so short that every sample is there
    t, vm = got[0]
    assert len(t) == 1000 and t[0] == 2.0 and np.allclose(vm, data[50000:51000, 0] * 0.01)
    assert np.allclose(got[1][1], data[50000:51000, 1] * 0.05)
    for first, last in ((-1.0, 12.0), (5.0, 6.5), (5.4, 5.8)):  # drawn in stretches: no spike is lost
        t, vm = read(r, (0,), first, last, 200)[0]
        assert len(t) <= 420 and vm.max() == 300.0 and abs(t[vm.argmax()] - (123456 - 10000) / 20000) < 1.5 * (last - first) / 100
        assert t[0] >= max(first, -0.5) - 0.02 and t[-1] <= min(last, 11.5) + 0.02
    assert [len(v) for v in read(r, (0,), 20.0, 30.0)[0]] == [0, 0]
    r.close()


def test_the_end_of_the_file_is_there_though_it_fills_no_whole_stretch(tmp_path):
    ephys(tmp_path, seconds=0.5005, rise=0, fall=None)
    (s,), _ = trace.find("S1-T5", [tmp_path])
    r = trace.Reader(s)
    assert s.samples == 10010 and r.bins == 40
    read(r, (0,), 0, 1)
    assert (r._low[-1][0], r._high[-1][0]) == (0, 999)  # samples 9984 to 10009
    r.close()


@pytest.mark.parametrize("seconds, stretch, words", [
    (10.0005, 1.00005, "Lined up by the start trigger and its end"),  # the clocks differ by 50 millionths
    (9.99, 0.999, "Lined up by the start trigger and its end"),  # the trigger went low a little after the last image
    (8.0, 1.0, "Lined up by the start trigger. Its end is not used: it was high for 10.00 s, the images last 8.00 s"),
    (None, 1.0, "Lined up by the start trigger")])
def test_the_two_clocks(tmp_path, seconds, stretch, words):
    ephys(tmp_path)
    (s,), _ = trace.find("S1-T5", [tmp_path])
    s.line_up(seconds)
    assert s.stretch == pytest.approx(stretch) and s.words == words and s.time(210000) == pytest.approx(10 * stretch)
    assert abs(s.sample(s.time(98765)) - 98765) <= 1


def test_files_of_open_ephys_do_not_say_when_the_start_trigger_came(tmp_path):
    ephys(tmp_path, ending="EEG", rise=None, fall=None)
    assert "start_trigger" not in json.loads((tmp_path / "S1-T5_EEG.oebin").read_text())
    (s,), _ = trace.find("S1-T5", [tmp_path])
    s.line_up(12.0)
    assert not s.known and s.words.startswith("Not lined up") and s.time(0) == 0


def test_all_boards_of_a_recording_are_found_and_damaged_ones_are_told(tmp_path):
    (tmp_path / "350").mkdir()
    ephys(tmp_path, "S1-T350012")
    ephys(tmp_path / "350", "S1-T350012", ending="EEG")
    ephys(tmp_path, "S1-T35001", ending="LFP")  # another recording
    (tmp_path / "S1-T350012_LFP.oebin").write_text('{"continuous": []}')
    sources, problems = trace.find("S1-T350012", trace.folders_of(f" {tmp_path} ;; "))
    assert [s.kind for s in sources] == ["patch", "EEG"] and len(problems) == 1 and "S1-T350012_LFP.oebin" in problems[0]


def test_nothing_is_read_while_a_recording_runs(tmp_path):
    ephys(tmp_path)
    (s,), _ = trace.find("S1-T5", [tmp_path])
    busy = [True]
    r = trace.Reader(s, lambda: busy[0])
    r.want((0,), 0, 1)
    time.sleep(0.4)
    assert r.done == 0 and r.take() is None
    busy[0] = False
    until(lambda: r.take() is not None)
    r.close()


# ------------------------------------------------------------------ the pulses of the ePhys program
@pytest.mark.parametrize("changes", [
    {"shape": "steps", "first": -100.0, "increment": 50.0, "sweeps": 4, "repeats": 2}, {"shape": "ramp", "first": 80.0, "sweeps": 1},
    {"shape": "pulses", "first": 40.0, "sweeps": 2, "on_ms": 5.0, "pulses": 3, "frequency_hz": 50.0}])
def test_the_listed_pulses_are_those_of_the_waveform(changes):
    cfg = copy.deepcopy(EPHYS)
    cfg["protocol"].update(changes)
    listed, volts = pulses(cfg["protocol"], 20000), protocol_volts(cfg, 20000)
    again = np.zeros(len(volts))
    for a, b, v in listed:
        again[a:b] = np.linspace(0, v, b - a) if changes["shape"] == "ramp" else v
    assert np.allclose(again / 400, volts) and all(v for *_, v in listed)


def test_protocols_and_rules_are_listed_like_all_other_pulses(make, tmp_path):  # noqa: F811
    e = make(started_by="here")
    e.apply({"protocol": {**e.cfg["protocol"], "sweeps": 3, "first": -100.0, "increment": 100.0, "before_ms": 50.0, "on_ms": 100.0, "after_ms": 50.0,
                          "start": "recording", "start_after_s": 0.2}})
    e.listen()
    e.give("Light at the perturbation")  # before the recording: only in the window
    until(lambda: len(e.given) == 10)
    e.start_protocol()
    until(lambda: e.now.get("armed"))
    e.record()
    until(lambda: len(e.given) == 12)
    e.give("Light at the perturbation")
    until(lambda: len(e.given) == 22)
    e.apply({"protocol": {**e.cfg["protocol"], "sweeps": 1, "on_ms": 5000.0, "start": "now"}})
    e.start_protocol()
    until(lambda: len(e.given) == 23)
    time.sleep(0.2)
    rows = {r.name: r for r in e.stim_rows(e.latest(5)[2], 5)}
    assert list(rows) == ["Closed loop, Light at the perturbation", "Patch clamp"] and rows["Patch clamp"].off[-1] > 0  # it goes on
    e.stop_protocol()
    until(lambda: e.given[-1].off - e.given[-1].on < 2 * e.rate)
    e.end_recording()
    until(lambda: e.recordings)
    e.settle()
    with open(tmp_path / "records/0/S1-T1_patch_estim.csv", encoding="utf-8", newline="") as f:
        listed = list(csv.DictReader(f))
    light, cell = ([r for r in listed if r["module"] == m] for m in ("Closed loop", "patch"))
    assert len(light) == 10 and {(r["signal"], r["line"], r["shape"]) for r in light} == {("Light at the perturbation", "Opto", "ttl")}
    assert set(np.diff([int(r["on_sample"]) for r in light])) == {1000} and {int(r["off_sample"]) - int(r["on_sample"]) for r in light} == {200}
    assert [(r["pulse"], float(r["current_ua"])) for r in cell] == [("1", -1e-4), ("2", 1e-4), ("3", -1e-4)]
    assert len(found_of("S1-T1", tmp_path / "raw", tmp_path / "records").stim) == 2
    data = oefile.read(tmp_path / "raw" / "S1-T1_patch")
    start = json.loads((tmp_path / "raw" / "S1-T1_patch.oebin").read_text())["start_trigger"]
    volts = data["data"] * [c["bit_volts"] for c in data["channels"]]
    opto = np.flatnonzero(np.diff((volts[:, 7] > 2).astype(int)) == 1) + 1 - start["high_at_sample"]
    assert np.abs(opto[opto >= 0] - [int(r["on_sample"]) for r in light]).max() <= 1
    for r in cell:
        a, b = (int(r[k]) + start["high_at_sample"] for k in ("on_sample", "off_sample"))
        assert np.allclose(volts[a + 200:b - 200, 2], float(r["current_ua"]) * 1e6 / 400, atol=0.05)
    assert int(cell[2]["off_sample"]) - int(cell[2]["on_sample"]) < 2 * e.rate  # it was ended after 0.2 s
    found = {r.name: r for r in rows_of_files([tmp_path / "records/0"], "S1-T1_patch")}
    assert sorted(found) == sorted(rows) and found["Patch clamp"].forms == ((1, "square", -1e-4), (1, "square", 1e-4), (1, "square", -1e-4))
    assert start["low_at_sample"] > start["high_at_sample"]


def test_a_command_in_steps_of_10_us(make, tmp_path):  # noqa: F811
    """The inputs take 20,000 samples per second all the same. Each of them sees the mean of five steps."""
    e = make(started_by="here", closed_loop={"on": False, "rules": [
        {**EPHYS["closed_loop"]["rules"][0], "name": "Short", "output": "Command", "amplitude": 400.0, "delay_ms": 0.12, "width_ms": 0.03, "pulses": 4,
         "frequency_hz": 1000.0}]})
    e.apply({"command": {**e.cfg["command"], "step_us": 10.0}, "protocol": {
        **e.cfg["protocol"], "shape": "pulses", "sweeps": 3, "first": 400.0, "increment": 0.0, "before_ms": 20.02, "on_ms": 0.07, "after_ms": 20.0,
        "pulses": 5, "frequency_hz": 400.0, "start": "recording", "start_after_s": 0.2}})
    e.listen()
    assert e.limits[0].analog_hz >= 100000
    e.start_protocol()
    e.record()
    until(lambda: len(e.given) == 15 and not e.now.get("protocol"))
    e.give("Short")
    until(lambda: len(e.given) == 19 and e.last_protocol()["sweeps"][2:])
    assert {len(t) for t, *_ in e.last_protocol()["sweeps"]} == {1002}  # (20.02 + 4 / 400 + 0.07 + 20) ms at 20 kHz
    e.end_recording()
    until(lambda: e.recordings)
    e.settle()
    with open(tmp_path / "records/0/S1-T1_patch_estim.csv", encoding="utf-8", newline="") as f:
        listed = list(csv.DictReader(f))
    cell, short = ([r for r in listed if r["module"] == m] for m in ("patch", "Closed loop"))
    on, off = (np.array([float(r[k]) for r in cell]) for k in ("on_s", "off_s"))
    assert np.allclose(off - on, 70e-6, atol=2e-6) and np.allclose(np.diff(on)[:4], 0.0025, atol=2e-6)
    assert np.allclose(on[5] - on[0], 0.05009, atol=2e-6)  # one sweep
    begin, end = (np.array([float(r[k]) for r in short]) for k in ("on_s", "off_s"))
    assert np.allclose(end - begin, 30e-6, atol=2e-6) and np.allclose(np.diff(begin), 0.001, atol=2e-6)
    assert all(int(r["off_sample"]) - int(r["on_sample"]) in (1, 2) for r in short)  # the samples in which the pulse was
    data = oefile.read(tmp_path / "raw" / "S1-T1_patch")
    rise = json.loads((tmp_path / "raw" / "S1-T1_patch.oebin").read_text())["start_trigger"]["high_at_sample"]
    pa = data["data"][:, 2] * data["channels"][2]["bit_volts"] * 400
    for r, us in [*((r, 70) for r in cell), *((r, 30) for r in short)]:
        a, b = (int(r[k]) + rise for k in ("on_sample", "off_sample"))
        assert pa[a:b].sum() * 50 == pytest.approx(400 * us, rel=0.1) and np.abs(pa[[a - 1, b]]).max() < 5  # all of its charge is in these samples
    about = json.loads((tmp_path / "records/0/S1-T1_patch_ephys.json").read_text())["protocols"]
    assert [(p["step_us"], p["samples_per_sweep"], p["found_in_the_recorded_command"]) for p in about] == [(10.0, 1001.8, True)]


# ------------------------------------------------------------------ Playback
def images(folder, base="S1-T5", n=200, fps=20):
    w = WidWriter(folder / f"{base}_ch525.wid")
    for k in range(n):
        w.write(np.full((40, 60), 1000 + 10 * k, np.uint16))
    w.close()
    (folder / f"{base}_ch525.wii").write_text(f"FrameRate = {fps}\n")


def edges(plot):
    """Left and right edge of the area of a plot, on the screen."""
    box = plot.getPlotItem().vb.sceneBoundingRect()
    return [plot.mapToGlobal(plot.mapFromScene(p)).x() for p in (box.topLeft(), box.topRight())]


def shown(w, page, wait=lambda: True):
    w.nav.setCurrentRow(w.PAGES.index("Playback"))
    end = time.monotonic() + 15
    while page._rec is None or not wait():
        assert time.monotonic() < end, "took too long"
        w.pump(0.05)
    w.pump(0.4)


def test_playback_with_the_ephys_recording(window, tmp_path):  # noqa: F811
    from pyris.engine.playback import Region
    w, page, e = window, window.playback, window.playback.ephys
    for f in ("eeg", "eeg_records"):
        (tmp_path / f).mkdir()
    ephys(tmp_path / "eeg")
    (tmp_path / "eeg_records" / "0").mkdir()
    (tmp_path / "eeg_records" / "0" / "S1-T5_patch_estim.csv").write_text(
        "module,signal,line,pulse,on_s,off_s,on_sample,off_sample,shape,volts,current_ua\ndbs,A1-7,A1-7 against ground,1,2.0,2.5,40000,50000,biphasic,,-80\n")
    images(tmp_path)
    w.cfg["ephys_folders"] = f"{tmp_path / 'eeg'}; {tmp_path / 'eeg_records'}"
    shown(w, page, lambda: e.data)
    page.keep.setCurrentIndex(0)
    page.regions[:] = [Region("R1", "rect", 30, 20, width=10, height=10)]
    page._regions_changed()
    w.pump(1)
    dff, below = page.plots[0, "dff"], e.plots["dff"]
    assert e.row.isVisible() and below.isVisible() and not e.plots["mean"].isVisible() and e.status.text() == "Lined up by the start trigger and its end."
    assert e.channel.text() == "Vm" and list(e.names) == ["patch Vm", "patch Im"] and [e.other.itemText(k) for k in range(3)] == ["ch525 of the ROIs", "Vm", "Im"]
    t, y = e.lines["dff"].getData()
    assert y.max() == 300 and abs(t[y.argmax()] - 5.6728) < 0.02 and t[0] < 0.05
    strip = page.stim_strips["dff"]
    assert [r.name for r in strip.rows] == ["DBS, A1-7"] and edges(dff) == edges(below) == edges(strip)
    # the ePhys trace over the image trace, with its own axis; every plot stays in line
    e.over_btn.click()
    w.pump(0.4)
    over = e.overlays[dff]
    assert over.lines[0].getData()[1].max() == 300 and dff.getPlotItem().getAxis("right").labelText == "Vm (mV)"
    assert edges(dff) == edges(below) == edges(strip) and edges(dff)[1] < dff.mapToGlobal(dff.rect().topRight()).x() - 50
    assert over.view.viewRange()[0] == pytest.approx(dff.getPlotItem().vb.viewRange()[0])
    # the image trace over the ePhys trace, then the injected current over it
    e.back_btn.click()
    w.pump(0.4)
    line = e.overlays[below].lines[0]
    assert np.allclose(line.getData()[1], page.curves[0, 0, "dff"].yData) and below.getPlotItem().getAxis("right").labelText == "ch525 ΔF/F"
    e.other.setCurrentIndex(2)
    e.other.activated.emit(2)
    dff.setXRange(1, 1.02, padding=0)
    w.pump(0.8)
    t, y = e.overlays[below].lines[0].getData()
    assert below.getPlotItem().getAxis("right").labelText == "Im (pA)" and np.allclose(y, 50 * np.sin(2 * np.pi * t), atol=0.1) and len(t) > 300
    assert w.cfg["display"]["ephys_traces"] == {"below": True, "over_images": True, "over_ephys": True, "channels": None, "alone": None,
                                                    "other": "patch Im", "filters": {}}
    # and all of it away again
    for b in (e.back_btn, e.over_btn, e.below_btn):
        b.click()
    w.pump(0.2)
    assert not below.isVisible() and not e.row.isVisible() and over.lines == [] and not dff.getPlotItem().getAxis("right").isVisible()


def test_playback_without_an_ephys_recording(window, tmp_path):  # noqa: F811
    w, page, e = window, window.playback, window.playback.ephys
    ephys(tmp_path)  # of another one
    images(tmp_path, "S1-T6")
    later = time.time() + 5
    os.utime(tmp_path / "S1-T6_ch525.wid", (later, later))  # Playback opens the newest recording, and the ePhys one alone can be opened, too
    shown(w, page, lambda: page._rec.base == "S1-T6")
    assert page.below.isHidden()  # no ROI, and no signals either
    page.traces_btn.click()
    assert not e.row.isVisible() and not e.plots["dff"].isVisible() and page.plots[0, "dff"].getPlotItem().getAxis("bottom").isVisible()
    e.over_btn.click()
    assert e.row.isVisible() and e.status.text().startswith("No signals of S1-T6 in ") and "Folders with ePhys and auxiliary recordings" in e.status.text()


# ------------------------------------------------------------------ what else there is, with or without images
EEG = [{"name": f"CH{k + 1}", "units": "uV", "per_bit": 0.195} for k in range(8)]


def eeg(folder, base="S1-T5", rate=1000, seconds=20):
    """Eight sines of 100 µV, the start trigger from 1 s to 11 s, digital input 1 high for 0.5 s of every second, input 3 from the beginning to 4 s."""
    n = rate * seconds
    data = (100 / 0.195 * np.sin(2 * np.pi * np.arange(n)[:, None] * np.arange(1, 9) / rate)).round().astype(np.int16)
    lines = (np.arange(n) % rate < rate // 2).astype(np.uint8) | (np.arange(n) < 5 * rate).astype(np.uint8) << 2
    w = oefile.StreamWriter(folder / base, "EEG", rate, EEG, 5000, "made up", "EEG", lines=8, rise=rate + 5000)
    w.write(data, lines)
    w.close(11 * rate + 5000)


def aux(folder, base="S1-T5", pyris=True, rate=1000):
    """Running is the time in s, 10 V at most; the shutter is high from 2 s to 12 s."""
    from pyris.engine.auxrec.lvdfile import LvdWriter, write_ach
    t = np.arange(15 * rate) / rate
    w = LvdWriter(folder / f"{base}.lvd", rate, 2, datetime.datetime(2026, 1, 1), 10)
    w.write(np.stack([np.minimum(t, 10), 5.0 * ((t >= 2) & (t < 12))], axis=1))
    w.close()
    cfg = {"channels": [{"name": n, "input": f"ai{k}"} for k, n in enumerate(("Running", "Shutter" if not pyris else "start"))],
           "analog_in": {"device": "Dev1", "range_v": 10}}
    write_ach(folder / f"{base}.ach", cfg, rate, 5, "pc", {"trigger_channel": "start", "samples_before_trigger": 2000, "samples_trigger_high": 10000} if pyris else {})


@pytest.mark.parametrize("pyris", [True, False])
def test_the_auxiliary_recorder_is_lined_up_also_a_file_of_labview(tmp_path, pyris):
    aux(tmp_path, pyris=pyris)
    (s,), problems = trace.find("S1-T5", [tmp_path])
    assert not problems and (s.kind, s.samples, s.start, s.stop, s.channels[0]) == ("Aux", 15000, 2000, 12000, ("Running", "V")) and s.span == (-2, 13)
    r = trace.Reader(s)
    for most in (100000, 50):  # every sample, and in stretches from the overview
        t, y = read(r, (0,), 1.0, 7.0, most)[0]
        assert abs(t[0] - 1) < 0.3 and np.allclose(y[2:-2], t[2:-2] + 2, atol=0.5)
    r.close()
    (tmp_path / "S1-T5.ach").unlink()  # then nobody knows which channel the trigger is
    (s,), _ = trace.find("S1-T5", [tmp_path])
    assert not s.known and s.channels == [("Channel 0", "V"), ("Channel 1", "V")]
    (tmp_path / "S1-T5.lvd").write_bytes(b"something else, and not samples at all")
    assert trace.find("S1-T5", [tmp_path])[1] == ["the auxiliary recording cannot be read: S1-T5.lvd is not a recording of the auxiliary recorder"]


def test_digital_inputs_events_and_spikes(tmp_path):
    eeg(tmp_path)
    (tmp_path / "records" / "0").mkdir(parents=True)
    (tmp_path / "records" / "0" / "S1-T5_EEG_events.csv").write_text(
        'sample,time_s,kind,name,value,unit\n500,0.5,event,"Theta, peak",1,\n700,0.7,spike,"CH1",-80,2\n100,0.1,spike,"CH1",-80,1\n'
        '700,0.7,rule,"Light",500,Opto\n900,0.9,protocol,"stopped",0,\n')
    (s,), _ = trace.find("S1-T5", [tmp_path])
    rows = {r.name: r for r in s.events([tmp_path / "records"])}
    assert list(rows) == ["EEG input 1", "EEG input 3", "Theta, peak", "CH1", "Protocol"]
    assert np.allclose(rows["EEG input 1"].on, np.arange(-1, 19)) and np.allclose(rows["EEG input 1"].off, np.arange(-0.5, 19))
    assert np.allclose(rows["EEG input 3"].on, [-1]) and np.allclose(rows["EEG input 3"].off, [4])
    assert np.allclose(rows["CH1"].on, [-0.9, -0.3]) and np.allclose(rows["Theta, peak"].on, [-0.5]) and np.allclose(rows["Protocol"].on, [-0.1])


def test_a_recording_without_images_is_played(window, tmp_path):  # noqa: F811
    w, page, e = window, window.playback, window.playback.ephys
    (tmp_path / "aux_data").mkdir()
    eeg(tmp_path)
    aux(tmp_path / "aux_data")
    (tmp_path / "aux_data" / "S1-T5_estim.csv").write_text("module,signal,on_s,off_s,shape,volts,current_ua\ntms,trigger,2.0,2.5,ttl,,\n")
    aux(tmp_path / "aux_data", "S1-T4")
    w.cfg["ephys_folders"] = str(tmp_path / "aux_data")
    shown(w, page, lambda: len(e.data) == 10 and page.files.paths and page.table.rowCount() == 2)
    assert [page.table.text(k, "channels") for k in range(2)] in (["EEG, Auxiliary recorder", "Auxiliary recorder"], ["Auxiliary recorder", "EEG, Auxiliary recorder"])
    assert page.status.text() == "No images, 21.0 s" and page.name.text().startswith("S1-T5")
    for part in (page.rois, page.frame_box, page.keep, page.show_images, page.show_kind, page.thumb, page.plots[0, "dff"], e.plots["mean"], e.over_btn):
        assert not part.isVisible(), part
    p = e.plots["dff"]
    assert p.isVisible() and e.channel.text() == "10 of 10" and len(e.stacks["dff"]) == 10
    assert e.status.text() == ("EEG: lined up by the start trigger. Auxiliary recorder: lined up by the start trigger and its end. "
                               "EEG: 500 µV from one line to the next. The others each have a scale of their own.")
    told, e.scales = e.status.text(), {}
    for k, r in enumerate(e.readers):  # all of them at once
        r.take = lambda got={c: trace for (n, c), trace in e.data.items() if n == k}: got
    e.tick()
    assert e.status.text() == told  # the words belong to what is drawn now, not to what was drawn before
    for r in e.readers:
        del r.take
    assert [r.name for r in page.stim_strips["dff"].rows] == ["TMS"] and [r.name for r in page.event_strips["dff"].rows] == ["EEG input 1", "EEG input 3"]
    assert edges(p) == edges(page.stim_strips["dff"]) == edges(page.event_strips["dff"])
    assert {f.name for f in page.files.paths} == {f.name for f in tmp_path.rglob("S1-T5*")} and page.files.table.item(0, 1).text() == "Pulses of the stimulation"
    # the cursor goes through the time of the signals, which begins before the start trigger
    assert page.time_label.text() == "-2.00 / 19.00 s"
    page._go_time(5.0)
    assert page.time_label.text().startswith("5.00 ") and page.cursors[0].value() == pytest.approx(5.0)
    page._toggle_play()
    w.pump(0.3)
    page._pause()
    assert page.cursors[0].value() > 5.1
    # one alone has its own axis, and another one can go over it
    e.channel.choose(["Aux Running"])
    e.channel._tell()
    e.other.setCurrentIndex(e.other.findData("EEG CH2"))
    e.other.activated.emit(0)
    e.back_btn.click()
    w.pump(0.5)
    t, y = e.lines["dff"].getData()
    assert e.stacks["dff"] == [] and np.allclose(y[2:-2], np.minimum(t[2:-2] + 2, 10), atol=0.05) and p.getPlotItem().getAxis("right").labelText == "CH2 (µV)"
    assert w.cfg["display"]["ephys_traces"]["alone"] == ["Aux Running"] and w.cfg["display"]["ephys_traces"]["channels"] is None
    # and with images, all of it is where it was
    images(tmp_path, "S1-T4")
    page.open(str(tmp_path / "S1-T4_ch525.wid"))
    page._rec = None
    end = time.monotonic() + 10
    while page._rec is None or not e.data:
        assert time.monotonic() < end
        w.pump(0.05)
    w.pump(0.3)
    assert page.rois.isVisible() and page.keep.isVisible() and e.channel.text() == "Running" and page.below.isHidden()
    page.traces_btn.click()
    assert page.plots[0, "dff"].isVisible()


def test_many_lines_are_gone_through_with_the_wheel(window):  # noqa: F811
    from pyris.engine.stim.rows import Row
    strip = window.playback.event_strips or None
    window.playback._add_plot(0, "dff") if strip is None else None
    strip = window.playback.event_strips["dff"]
    strip.set_rows([Row(f"Input {k}", np.array([1.0]), np.array([2.0])) for k in range(12)])
    assert len(strip.seen) == 8 and "8 of 12" in strip.toolTip()

    class Wheel:
        def __init__(self, y):
            self.y = y

        def angleDelta(self):
            return QtCore.QPoint(0, self.y)

        def accept(self):
            pass
    for _ in range(10):
        strip.wheelEvent(Wheel(-120))
    assert [r.name for r in strip.seen] == [f"Input {k}" for k in range(4, 12)]
    strip.wheelEvent(Wheel(120))
    assert strip.seen[0].name == "Input 3"


# ------------------------------------------------------------------ live
def test_the_ephys_window_shows_the_pulses_and_the_injected_current(make_window):  # noqa: F811
    w = make_window(started_by="here")
    s = w.signals
    assert not s.stim.plot.isVisible() and s.stim.switch.on
    w.engine.apply({"protocol": {**w.cfg["protocol"], "first": 100.0, "sweeps": 1}})
    w.engine.start_protocol()
    w.until(lambda: s.stim.names == ["Patch clamp"])
    assert s.stim.plot.isVisible()
    s.over_btn.click()
    w.until(lambda: s.overlays and s.overlays[0].lines and s.overlays[0].lines[0].getData()[1].max() > 80)
    assert s.lines[0][0].getAxis("right").labelText == "Im (pA)" and w.cfg["display"]["over_on"]
    boxes = [p.vb.sceneBoundingRect() for p in (s.lines[0][0], s.lines[1][0], s.stim.plot)]
    assert len({round(b.left()) for b in boxes}) == len({round(b.right()) for b in boxes}) == 1
    s.stim.switch.set(False)
    w.until(lambda: not s.stim.plot.isVisible())
    s.over_btn.click()
    assert s.overlays[0].lines == [] and not s.lines[0][0].getAxis("right").isVisible()
