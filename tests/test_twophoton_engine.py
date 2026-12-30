"""The two-photon engine and its window with simulated devices."""

import json
import os
import time
from types import SimpleNamespace

import numpy as np
import pytest
import yaml
from test_notes import noted
from test_recorded import found_of

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pyris import rigs
from pyris.engine.config import load_config, shipped
from pyris.engine.playback import Recording, Region, find_recordings
from pyris.engine.twophoton.binfile import BinReader, read_ini
from pyris.engine.twophoton.devices import WORLD
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.rois import load_rois
from pyris.engine.twophoton.stage import StageMap, depth
from pyris.engine.twophoton.zlayout import layout_of


def make(tmp_path, rig="rig2-2p", **simulation):
    folder = tmp_path / rig
    folder.mkdir()
    (folder / "rig.yaml").write_text(shipped(rigs.RIG_FOLDER / rig / "rig.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    cfg = load_config(folder / "rig.yaml")
    cfg.update(_simulate=True, save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"),
               lost_frames_folder=str(tmp_path / "lost"), records_folder=str(tmp_path / "records"), min_free_disk_gb=0)
    cfg["power_meter"].update(folder=str(tmp_path / "power"), sensor_max_mw=500, settle_s=0.05, readings=2)
    cfg["simulation"].update(simulation)
    cfg["storage"]["save_details"] = True  # most tests look into it
    cfg["acquisition"].update(roi=[200, 100, 128, 80], duration_s=0.5)
    cfg["scan"]["regions"] = True  # the setups themselves image the full field only: test_twophoton_full_field.py
    cfg["hardware"]["opto_from"] = "imaging"  # the setup itself has it on the auxiliary board: test_twophoton_opto.py
    cfg["scan"]["resonance_hz"] = 8000  # 200 Hz with 80 lines
    cfg["stage"]["shared_line"] = False  # moved by pyRIS; it is locked at first: test_twophoton_stage_lock.py
    cfg["simulation"]["stage_taken"] = simulation.get("stage_taken", True)  # and only after Take control: test_twophoton_new_zero.py
    return cfg


@pytest.fixture
def engine(tmp_path):
    e = TwoPhotonEngine(make(tmp_path))
    e.wait_ready()
    yield e
    e.shutdown()


def light(e):
    e.set_laser_shutter(True)
    e.set_power(15)
    e.set_pmt(0, True)
    e.set_pmt(1, True)


def details(e, k=-1):
    return json.loads(sorted(e_folder(e).glob("*_acq.json"), key=lambda p: p.stat().st_mtime)[k].read_text(encoding="utf-8"))


def about(e):
    """What is known about the recordings with the test numbers from 1 on."""
    from pathlib import Path
    return Path(e.cfg["records_folder"]) / "0"


def e_folder(e):
    from pathlib import Path
    return Path(e.cfg["save_folder"])


def files_of_a_second(e):
    """Three files, at 200 Hz. In shorter ones a slow computer has no stack ID for the next file in time, and the recording goes on in the same file, as it should."""
    e.cfg["storage"]["max_file_min"], e.cfg["acquisition"]["duration_s"] = 1 / 60, 2.5


def test_time_series_in_several_files(engine):
    e = engine
    light(e)
    e.set_regions([Region("R1", "circle", 250, 130, radius=8)])
    files_of_a_second(e)
    info = e.start_recording("a note")
    r = e.wait_idle(30)
    assert info["frames"] == 500 and r["problems"] == [] and r["frames"] == 500 and len(r["files"]) == 3
    metas = sorted((json.loads(p.read_text(encoding="utf-8")) for p in e_folder(e).glob("*_acq.json")), key=lambda m: m["stack_id"])
    assert [m["frames_per_channel"] for m in metas] == [200, 200, 100]
    assert [m["recording"]["first_frame"] for m in metas] == [0, 200, 400] and metas[0]["notes"] == "a note"
    for m in metas:
        for s, p in m["files"].items():
            b = BinReader(p)
            assert b.shape == (80, 128) and b.total == m["frames_per_channel"] and not b.left_over
            assert float(read_ini(p.replace(".bin", ".ini"))["pyris.framerate_hz"]) == 200
        back = load_rois(about(e) / f"{m['base']}_rois.json")
        mean = np.mean([BinReader(m["files"]["ch525"]).frame(i) for i in range(m["frames_per_channel"])], axis=0)
        assert "regions" not in back and back["roi"] == (200, 114, 128, 66)  # without the flyback
        assert np.abs(back["images"]["ch525"][0].astype(float) - np.clip(mean[14:], 0, None)).max() < 1  # the reference
        assert not found_of(m["base"], e_folder(e), about(e)).problems
        assert noted(e, m["base"], e_folder(e), about(e))["first_stack_id"] == metas[0]["stack_id"]
    assert e.world[WORLD.index("shutter")] == 0


def frames_per_depth(e) -> list:
    """What calliope reads from the .ini of a z series."""
    ini = read_ini(details(e)["files"]["ch525"].replace(".bin", ".ini"))
    return [int(ini[f"FPGA.{k}"]) for k in ("framesperzstep", "framesperlayer")]


def test_a_warning_does_not_end_a_z_series(engine):
    """Such as frames that are dark, because the shutter opened late on a busy computer."""
    e = engine
    light(e)
    e.cfg["acquisition"]["type"] = "z"
    e.cfg["zseries"].update(start_um=150.0, stop_um=210.0, step_um=30.0, frames=6, power_on=False, gain_on=False)
    e.start_recording()
    e.status_q.put(("scan", "problem", "The first 2 frames are dark: the shutter opened late."))
    r = e.wait_idle(30)
    assert r["frames"] == 18 and any("2 frames are dark" in p for p in r["problems"])


def test_z_series_moves_compensates_and_returns(engine):
    e = engine
    light(e)
    e.cfg["acquisition"]["type"] = "z"
    e.cfg["zseries"].update(start_um=150.0, stop_um=210.0, step_um=30.0, frames=6, power_on=True, power_percent=[10, 40],
                            gain_on=True, gain_percent=[[50, 50], [70, 60]])
    e.start_recording()
    seen, before = set(), None
    while e.state == "recording":
        e.poll()
        z = e.position()["z_fine"]
        if e.progress.get("saving") and z == before:  # at rest: the news of the saving can be 0.1 s old
            seen.add(round(z))
        before = z
        with pytest.raises(RuntimeError):
            e.go({"x": 100.0}) if e.state == "recording" else (_ for _ in ()).throw(RuntimeError())
        time.sleep(0.005)
    assert e.last_result["problems"] == [] and e.last_result["frames"] == 18
    m = details(e)
    assert [(s["first_frame"], s["frames"], s["z_um"]) for s in m["segments"]] == [(0, 6, 150), (6, 6, 180), (12, 6, 210)]
    assert frames_per_depth(e) == [6, 6]
    assert np.allclose([s["power_percent"] for s in m["segments"]], [10, 20, 40])
    t = time.time()
    while time.time() - t < 5 and (abs(e.position()["z_fine"] - 150) > 1 or e.links["power"].state["percent"] != 15
                                   or e.links["detector"].state["gain"] != [50, 50]):
        time.sleep(0.05)
    assert abs(e.position()["z_fine"] - 150) <= 1 and e.links["power"].state["percent"] == 15  # as before
    assert e.links["detector"].state["gain"] == [50, 50]


def test_repeated_stacks_with_piezo_layers(tmp_path):
    cfg = make(tmp_path)
    cfg["piezo"]["retrace_lines"] = 40
    e = TwoPhotonEngine(cfg)
    try:
        e.wait_ready()
        stacks_with_layers(e)
    finally:
        e.shutdown()


def stacks_with_layers(e):
    e.cfg["acquisition"].update(type="time_z", layers=2)
    e.cfg["zseries"].update(start_um=150.0, stop_um=170.0, step_um=20.0, frames=5, repeats=2, interval_s=0.0)
    e.start_recording()
    r = e.wait_idle(30)
    assert r["problems"] == [] and r["frames"] == 20
    m = details(e)
    assert BinReader(m["files"]["ch610"], 2).n == 20 and m["scan"]["layers"] == 2
    assert read_ini(m["files"]["ch525"].replace(".bin", ".ini"))["piezo.nbrlayers"] == "2"
    assert frames_per_depth(e) == [5, 10] and {s["frames"] for s in m["segments"]} == {5}  # calliope divides the file as if it had 1 layer
    assert len(load_rois(about(e) / f"{m['base']}_rois.json")["images"]["ch525"]) == 2


@pytest.mark.parametrize("kind", ["time", "z"])
def test_a_recording_straight_into_nwb_is_as_one_in_bin(engine, kind):
    e = engine
    light(e)
    if kind == "z":
        e.cfg["acquisition"]["type"] = "z"
        e.cfg["zseries"].update(start_um=150.0, stop_um=170.0, step_um=10.0, frames=5)
    else:
        files_of_a_second(e)
    seen = {}
    for nwb in (False, True):
        e.cfg["storage"]["record_nwb"] = nwb
        e.start_recording()
        r = e.wait_idle(30)
        assert r["problems"] == [] and e.state == "idle"
        seen[nwb] = [Recording(f) for f in reversed(find_recordings(e_folder(e))) if all(p.endswith(".nwb") == nwb for p in f["channels"].values())]
    assert len(seen[True]) == len(seen[False]) >= 1
    for a, b in zip(seen[False], seen[True]):
        assert a.problems == b.problems == [] and (a.n, a.fps) == (b.n, b.fps)
        for m, x in zip(a.movies, b.movies):
            assert (type(x), x.suffix, x.skip, x.dtype, x.aspect) == (type(m), m.suffix, m.skip, m.dtype, m.aspect)
            assert m.info.keys() <= x.info.keys() and x.full_field() == m.full_field() and x.sensor_region() == m.sensor_region()
            image = x.frame(x.n - 1)
            assert image.shape == (m.height, m.width) and image.any()
            assert (layout_of(x) is None) == (layout_of(m) is None) == (kind == "time")
    names = {p.name for p in e_folder(e).iterdir()}
    assert not any(n.endswith(".places") for n in names) and sum(n.endswith(".ini") for n in names) == 2 * len(seen[False])


def test_nwb_of_a_killed_acquisition_process_is_closed(engine):
    e = engine
    light(e)
    e.cfg["storage"]["record_nwb"] = True
    e.cfg["acquisition"]["duration_s"] = 20
    e.start_recording()
    end = time.time() + 20
    while time.time() < end and e.progress.get("saved", 0) < 60:
        e.poll()
        time.sleep(0.01)
    e.process.kill()
    e.wait_idle(30)
    (found,) = find_recordings(e_folder(e))
    rec = Recording(found)
    assert rec.n >= 50 and not list(e_folder(e).glob("*.places")) and rec.movies[0].frame(rec.n - 1).any()


def test_line_offset_in_live_view_and_in_the_files(tmp_path):
    e = TwoPhotonEngine(make(tmp_path, line_offset=20))
    try:
        e.wait_ready()
        e.start_recording()
        time.sleep(0.1)
        with pytest.raises(RuntimeError):
            e.set_line_offset(5)
        e.wait_idle(20)
        e.set_line_offset(20)
        with pytest.raises(ValueError):
            e.set_line_offset(-100_000)
        e.start_recording()
        assert e.wait_idle(20)["problems"] == []
        m = details(e)
        ini = read_ini(m["files"]["ch525"].replace(".bin", ".ini"))
        assert m["scan"]["line_offset"] == 20 and ini["pyris.line_offset"] == "20" and ini["CRS.startdelay"] == "2532"
        with pytest.raises(RuntimeError, match="too little"):
            e.line_offset_from([np.random.default_rng(0).normal(size=(80, 128))])
    finally:
        e.shutdown()


def test_time_series_at_each_depth_and_stop(engine):
    e = engine
    e.cfg["acquisition"]["type"] = "time_z"
    e.cfg["zseries"].update(start_um=150.0, stop_um=250.0, step_um=50.0, order="depths", depth_duration_s=1.0)
    e.start_recording()
    t = time.time()
    while e.progress.get("saved", 0) < 250 and time.time() - t < 20:
        e.poll()
        time.sleep(0.01)
    e.stop()
    r = e.wait_idle(20)
    assert r["stopped"] and 250 <= r["frames"] < 600 and "stopped" in r["problems"][0]
    m = details(e)
    assert frames_per_depth(e) == [m["segments"][0]["frames"]] * 2 == [200, 200]  # not zseries.frames
    assert BinReader(m["files"]["ch525"]).total == r["frames"] == sum(s["frames"] for s in m["segments"])
    assert e.world[WORLD.index("shutter")] == 0


def test_a_busy_closed_loop_costs_images_on_the_screen_but_none_in_the_file(engine):
    e = engine
    light(e)
    for hz, fewest, most in ((0, 0, 0), (2, 1, 2), (None, 3, 100)):  # images per second, and how many are seen in half a second
        e.limit_live(hz)
        assert e._display()["on"] and e._display()["hz"] == 20  # only recordings are limited
        for _ in range(5):  # a busy computer shows fewer now and then: one of five recordings has to show enough
            e.start_recording()
            e.latest_frame(0)  # from before
            seen = 0
            while e.state == "recording":
                e.poll()
                seen += e.latest_frame(0) is not None
                time.sleep(0.01)
            r = e.wait_idle(30)
            assert seen <= most and r["frames"] == 100 and r["problems"] == []
            if seen >= fewest:
                break
        assert seen >= fewest


def test_lost_frames_keep_the_others_at_their_time(tmp_path):
    e = TwoPhotonEngine(make(tmp_path, lose_frames=[10, 11, 50]))
    try:
        e.wait_ready()
        e.start_recording()
        r = e.wait_idle(30)
        assert r["lost"] == 3 and r["frames"] == 100 and "3 frames lost" in r["problems"][0]
        m = details(e)
        b = BinReader(m["files"]["ch525"])
        assert b.total == 100 and not b.frame(10).any() and not b.frame(50).any() and b.frame(12).any()
        rows = (about(e) / f"{m['base']}_ch525_frames.csv").read_text().splitlines()[1:]
        assert [i for i, row in enumerate(rows) if row.endswith("blank")] == [10, 11, 50]
        assert r["lost_in"] == {m["base"]: 3} and not list((tmp_path / "lost").iterdir())  # the temporary file is gone
    finally:
        e.shutdown()


def test_without_lost_frames_nothing_is_left(engine, tmp_path):
    engine.start_recording()
    until = time.time() + 10
    while not list((tmp_path / "lost").glob("S1-T*.txt")) and time.time() < until:
        engine.poll()
    assert engine.state == "recording"  # it is there while the recording runs
    r = engine.wait_idle(30)
    assert r["lost"] == 0 and r["lost_in"] == {}
    assert {p.suffix for p in e_folder(engine).iterdir()} == {".bin", ".ini", ".json"}  # nothing else at the save path
    assert not list((tmp_path / "lost").iterdir()) and not list(about(engine).glob("*_frames.csv"))


def test_scan_settings_are_a_block_at_the_end_of_the_ini(engine):
    e = engine
    light(e)
    e.cfg["acquisition"]["type"] = "time_z"
    e.cfg["zseries"].update(start_um=150.0, stop_um=190.0, step_um=20.0, frames=4, repeats=2, interval_s=0.0, power_on=True,
                            power_percent=[10, 40], gain_on=True, gain_percent=[[50, 50], [70, 60]])
    e.start_recording()
    assert e.wait_idle(40)["problems"] == []
    m = details(e)
    file = m["files"]["ch525"].replace(".bin", ".ini")
    with open(file, encoding="latin-1") as f:
        lines = f.read().splitlines()
    # readini.m stops at a line without "=" and drops a name that is also the beginning of another
    assert all(line.count("=") == 1 and line[0] not in "=[" for line in lines)
    names = [line.split("=")[0] for line in lines]
    assert len(set(names)) == len(names) and not any(b.startswith(a + ".") for a in names for b in names)
    first = next(i for i, n in enumerate(names) if n.startswith("pyris.scan."))
    assert names[0] == "name" and names[first - 1] == "pyris.pmt_gain_percent" and all(n.startswith("pyris.scan.") for n in names[first:])
    ini = read_ini(file)
    assert ini["pyris.scan.z_depths_um"] == "150 170 190" and ini["pyris.scan.z_stacks"] == "2"
    assert ini["pyris.scan.z_laser_power_percent"] == "10 20 40" and ini["pyris.scan.z_pmt_gain_percent_ch610"] == "50 55 60"
    assert ini["pyris.scan.region_px"] == "200 100 128 80" and ini["pyris.scan.laser_power_percent"] == "10"


def test_missing_devices_say_so_and_limits_hold(tmp_path):
    e = TwoPhotonEngine(make(tmp_path, not_connected=["stage", "power"]))
    try:
        e.wait_ready()
        assert e.state == "idle" and not e.device_state("stage")["connected"] and "no stage" in e.device_state("stage")["error"]
        e.start_live()  # needs neither
        t = time.time()
        while e.latest_frame(0) is None and time.time() - t < 10:
            e.poll()
            time.sleep(0.01)
        e.stop()
        e.wait_idle(10)
        e.cfg["acquisition"]["type"] = "z"
        e.cfg["zseries"].update(start_um=0.0, stop_um=10.0)
        with pytest.raises(RuntimeError, match="Stage: not connected"):
            e.start_recording()
        e.cfg["power"]["mw_at_full"] = {930: 200}
        with pytest.raises(ValueError, match="75 mW"):
            e.set_power(40)
        with pytest.raises(ValueError):
            e.set_power(101)
    finally:
        e.shutdown()


def test_origin_and_locations_are_kept(engine, tmp_path):
    e = engine
    e.go({"x": 40.0, "z_fine": 170.0})
    t = time.time()
    while time.time() - t < 5 and (abs(e.position()["x"] - 40) > 0.01 or abs(e.position()["z_fine"] - 170) > 0.01):
        time.sleep(0.05)
    e.set_origin()
    e.save_location("V1")
    assert abs(e.shown_position()["x"]) < 0.01
    saved = yaml.safe_load((tmp_path / "rig2-2p" / "stage_simulated.yaml").read_text())  # not mixed with the real stage's
    assert saved["locations"][0]["name"] == "V1" and saved["origin"]["x"] == 40


def until(e, done, seconds=300):
    t = time.time()
    while not done():
        assert time.time() - t < seconds, e.log
        e.poll()
        time.sleep(0.005)


def stands_at(e, **at):
    return lambda: all(abs(e.position()[a] - v) < 0.01 for a, v in at.items())


def test_go_to_uses_fine_z_only(engine):
    e = engine
    e.go({"x": 30.0, "z_fine": 150.0, "z_coarse": 1000.0})
    until(e, stands_at(e, x=30, z_coarse=1000))
    e.keep_z()
    e.save_location("V1")
    e.step_stage("z_coarse", -900)  # lifted for water
    until(e, stands_at(e, z_coarse=100))
    with pytest.raises(ValueError, match="bring coarse z nearer"):
        e.go_to_z()
    e.go({"z_coarse": 970.0, "x": 0.0})  # back, roughly
    until(e, stands_at(e, z_coarse=970, x=0))
    e.go_to_z()
    until(e, stands_at(e, z_fine=180))
    assert e.position()["z_coarse"] == 970 and e.position()["x"] == 0  # the same z as before, by fine z alone
    e.go({"z_fine": 100.0})
    until(e, stands_at(e, z_fine=100))
    e.go_to(e.map.locations[0].at)
    until(e, stands_at(e, x=30, z_fine=180))
    until(e, lambda: e._way is None)  # seen to stand still
    assert e.position()["z_coarse"] == 970
    # the depths of a z series are the same places as well
    e.cfg["acquisition"]["type"] = "z"
    e.cfg["zseries"].update(start_um=1140.0, stop_um=1160.0, step_um=10.0, frames=40)  # long enough to see it at rest
    e.start_recording()
    seen, before = set(), None
    while e.state == "recording":
        e.poll()
        read = e.links["stage"].state  # a new one with every reading of the stage
        if read is not before:
            if e.progress.get("saving") and before and read["z_fine"] == before["z_fine"]:
                seen.add(round(read["z_fine"]))  # at rest for two readings: the news of the saving can be 0.1 s old
            before = read
        time.sleep(0.01)
    assert e.last_result["problems"] == [] and seen == {170, 180, 190} and e.position()["z_coarse"] == 970


def test_reference_is_found_again_and_the_other_places_with_it(tmp_path):
    first = make(tmp_path)
    first["acquisition"].update(roi=None, duration_s=1.0)
    e = TwoPhotonEngine(first)
    try:
        e.wait_ready()
        light(e)
        e.session = {"subject_id": "M1"}
        e.go({"x": 100.0, "y": 50.0, "z_fine": 150.0})
        until(e, stands_at(e, x=100, y=50))
        e.map.add({**e.position(), "x": 400.0, "y": -150.0, "z_fine": 170.0}, "B")
        e.set_regions([Region("R1", "circle", 250, 130, radius=8)])
        e.start_recording()
        assert e.wait_idle(30)["problems"] == []
    finally:
        e.shutdown()
    path = next((tmp_path / "records" / "0").glob("*_rois.json"))
    (tmp_path / "later").mkdir()
    cfg = make(tmp_path / "later", tissue_at=[21.4, -12.6, 5.3, 2.0])  # the mouse is mounted a little differently
    cfg["acquisition"]["roi"] = None
    e = TwoPhotonEngine(cfg)
    f = e.finder
    a = np.deg2rad(2.0)

    def now_at(x, y):
        return np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]]) @ [x, y] + [21.4, -12.6]
    try:
        e.wait_ready()
        light(e)
        e.go({"x": 100.0, "y": 50.0, "z_fine": 150.0})
        until(e, stands_at(e, x=100, y=50))
        f.set_file(path, load_rois(path))
        with pytest.raises(RuntimeError, match="Calibrate"):
            f.measure(12)
        f.calibrate()
        with pytest.raises(RuntimeError, match="wait, or press Stop"):
            e.go({"x": 0.0})
        until(e, lambda: not f.busy)
        assert not f.error and np.allclose(f.um_per_px(), [0.5, 0.75], rtol=0.01)
        f.measure(12)
        until(e, lambda: not f.busy)
        r = f.result
        assert r is not None and r.sure, (f.error, r)
        until(e, stands_at(e, x=100, y=50, z_fine=150))  # it went back
        assert abs(r.move["z_fine"] - 5.3) < 1.0 and abs(r.angle - 2.0) < 0.1
        b = {p.name: p.at for p in f.places()}
        assert np.allclose([b["S1-T1"]["x"], b["S1-T1"]["y"]], now_at(100, 50), atol=0.3)
        assert np.allclose([b["B"]["x"], b["B"]["y"]], now_at(400, -150), atol=0.8)
        assert abs(b["B"]["z_fine"] - 175.3) < 1.0 and not any(n.startswith("ROI") for n in b)  # what was drawn for the traces is no place
        f.move()
        until(e, lambda: not f.busy)
        assert f.result.remaining and max(abs(v) for v in f.result.move.values()) < 0.3
        f.file["images"].pop("ch610")  # as in a recording without this channel
        f.measure(0)
        until(e, lambda: not f.busy)
        assert not f.error and f.result.clear and max(abs(v) for v in f.result.move.values()) < 0.5
        # far away it says that this is not the place
        e.go({"x": 700.0, "y": 500.0})
        until(e, stands_at(e, x=700, y=500))
        f.measure(0)
        until(e, lambda: not f.busy)
        assert not f.result.clear
        with pytest.raises(RuntimeError):
            f.move()
        f.measure(12)
        e.stop()
        e.wait_idle(10)
        until(e, lambda: not f.busy)
        assert f.error == "Stopped."
    finally:
        e.shutdown()


def test_closing_leaves_everything_off(tmp_path):
    e = TwoPhotonEngine(make(tmp_path))
    e.wait_ready()
    light(e)
    e.set_opto(True, 5)
    opto = e.links["laser"].driver
    e.start_recording()
    time.sleep(0.3)
    e.shutdown()  # in the middle of a recording
    w = dict(zip(WORLD, e.world))
    assert w["shutter"] == w["beam"] == w["power"] == w["on0"] == w["on1"] == w["gain0"] == 0
    assert not opto.emission and not any(link.connected for link in e.links.values())
    assert details(e)["result"]["channels"]["ch525"]["written"] >= 0  # what was recorded is described


@pytest.mark.parametrize("rig", ["rig2-2p", "rig4-2p"])
def test_window(tmp_path, rig):
    from PySide6 import QtWidgets

    from labstyle import COLOR, apply_style
    from pyris.gui.twophoton.window import PAGES, TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    e = TwoPhotonEngine(make(tmp_path, rig))
    w = TwoPhotonWindow(e)
    w.show()

    def until(done, seconds=120):
        t = time.time()
        while not done():
            assert time.time() - t < seconds, e.log
            app.processEvents()
            time.sleep(0.005)
    try:
        until(lambda: e.state == "idle")
        e.session = {"subject_id": "M1", "state": "awake"}
        w.laser.shutter.click()
        w.laser.power._box.setValue(12)
        w.laser.all_pmts.click()
        until(lambda: e.links["power"].state.get("percent") == 12 and e.links["detector"].state["on"] == [True, True])  # both are recorded
        until(lambda: w.laser.pmts[1][0].lit and w.laser.all_pmts.text() == "PMT 1 and 2 on")
        w.laser.pmts[1][0].click()  # in the settings, each one alone
        until(lambda: e.links["detector"].state["on"] == [True, False] and w.laser.all_pmts.text() == "PMT 1 on, PMT 2 off")
        w.laser.all_pmts.click()  # one is on: off
        until(lambda: not any(e.links["detector"].state["on"]) and w.laser.all_pmts.text() == "PMT 1 and 2 off")
        w.save_boxes["ch610"].click()
        w.laser.all_pmts.click()  # only what is saved
        until(lambda: e.links["detector"].state["on"] == [True, False])
        w.save_boxes["ch610"].click()
        w.live_btn.click()
        until(lambda: all(p.live is not None for p in w.panels))
        # both channels in one image, and back
        w.overlay_btn.click()
        assert e.cfg["display"]["overlay"] and not w.panels[1].glw.isVisible() and [p.color for p in w.panels] == ["green", "red"]  # grey ones could not be told apart
        w.save_boxes["ch610"].click()  # one channel is left: no overlay, until there are two again
        assert not w.overlay_btn.isEnabled() and w.panels[1]._shown_in is w.panels[1].vb and "PMT 2 (ch610)" in w.panels[1].mark.text
        w.save_boxes["ch610"].click()
        assert w.panels[1]._shown_in is w.panels[0].vb and w.panels[1].mark is None and e.saved_channels == ["ch525", "ch610"]
        w.overlay_btn.click()
        assert w.panels[1].glw.isVisible() and not e.cfg["display"]["overlay"] and [p.color for p in w.panels] == ["grey", "grey"]
        # every arrow of the stage moves its axis by one step
        start = e.position()
        assert len(w.stage.buttons) == 8  # none for coarse z
        for b, (axis, by) in zip(w.stage.buttons, (("rotation", -0.2), ("y", -10), ("rotation", 0.2), ("x", -10), ("y", 10), ("x", 10),
                                                   ("z_fine", -10), ("z_fine", 10))):
            at = e.position()
            b.click()
            until(lambda: all(abs(e.position()[a] - v - (by if a == axis else 0)) < 0.01 for a, v in at.items()))
        assert all(abs(e.position()[a] - v) < 0.02 for a, v in start.items())
        # the relative z has a zero of its own
        w.stage.update_state()
        assert w.stage.relative.text() == "– µm"
        origin = dict(e.map.origin)
        w.stage.zero.click()
        w.stage._step("z_fine", 1)
        w.stage._step("z_coarse", -1)
        w.stage._step("z_coarse", -1)
        until(lambda: e.relative_z == pytest.approx(-10, abs=0.02))
        w.stage.update_state()
        assert w.stage.relative.text() == "-10.0 µm" and e.map.origin == origin
        w.stage._set_origin()
        assert e.relative_z == pytest.approx(-10, abs=0.02)
        assert StageMap.load(e.map.path).zero_z == e.map.zero_z
        e.map.set_origin(origin)
        e.go({"z_fine": start["z_fine"], "z_coarse": start["z_coarse"]})
        until(lambda: abs(depth(e.position()) - depth(start)) < 0.02)
        w.rois._drawn("rect", 210, 110, 230, 130)
        assert [r.name for r in e.regions] == ["R1"]
        until(lambda: len(e.traces.t) > 20)
        # start and stop from where the stage is, and the way back to the middle
        w.acq.set_type("z")
        w.acq.set_btns["start"].click()
        e.go({"z_fine": 190.0})
        until(lambda: abs(e.position()["z_fine"] - 190) < 0.01)
        w.acq.update_state()
        w.acq.set_btns["stop"].click()
        w.acq.update_state()
        w.acq.go_btns["middle"].click()
        until(lambda: abs(e.position()["z_fine"] - 170) < 0.01 and e._way is None)
        w.acq.step.setValue(20)
        w.acq.frames.setValue(4)
        assert w._plan.depths == [150, 170, 190] and w._plan.rounds == 12
        until(w.rec_btn.isEnabled)  # refreshed 30 times a second; off while the range had no stop
        w.rec_btn.click()  # live stops, then the recording starts
        until(lambda: e.last_result is not None and e.state == "idle")
        assert e.last_result["problems"] == [] and not w.problem_text()
        w._tick()
        assert w.state_shown() == ("ok", "Saved")
        # the ROIs were only for the screen: Playback begins without any, and its row is that of Acquire
        w.show_page("Playback")
        until(lambda: w.playback._rec is not None and w.playback._frames)
        assert w.playback.regions == []
        w.nav.setCurrentRow(0)
        w.locations.load(next(about(e).glob("*_rois.json")))
        assert [r.name for r in e.regions] == ["R1"] and e.reference["images"]
        w.locations.update_state()
        w.find.alone.click()
        assert "reference" in w.panels[0].info.text()
        for i in range(len(PAGES)):
            w.show_page(PAGES[i])
            app.processEvents()
        for i in range(w.settings.nav.count()):
            w.settings.nav.setCurrentRow(i)
            w.settings.apply()
            assert w.settings.msg.text() == "Nothing changed.", w.settings.sections[i][0]
        # Optics: the wavelength of the laser, or one to plan with, which does not touch the laser
        w.show_page("Optics")
        nm = e.wavelength_nm
        until(lambda: w.optics.wavelength() == nm)
        assert (w.optics.nm.value() == nm if nm else w.optics.nm.text() == "Not known") and not w.optics.nm.isEnabled()
        for view in range(4):
            w.optics.show_view(view)
            app.processEvents()
        assert not [i for i in w.optics.lightpath.scene().items() if "Cannot draw" in getattr(i, "text", str)()]
        w.optics.follow.setChecked(False)
        w.optics.nm.setValue(1010)
        assert w.optics.wavelength() == 1010 and e.wavelength_nm == nm
        w.optics.live_box.setChecked(False)
        # the names of the PMTs: refused when two files would have the same name, used after a restart
        # a PMT that is on is a green button, one that is off or not connected is not
        def fill(b):
            return b.grab().toImage().pixelColor(6, b.height() // 2).name().upper()
        (on, _), (off, _) = w.laser.pmts
        until(lambda: on.lit)
        assert fill(on) == COLOR["ok"] and fill(off) == COLOR["control"] and off.text() == "PMT 2 (ch610) off"
        own = not w.laser.typed  # a laser that is run by hand has no button for its shutter
        assert w.laser.shutter.isVisibleTo(w.laser) == own and not w.laser.opto.lit
        assert not own or w.laser.shutter.lit and fill(w.laser.shutter) == COLOR["ok"]
        w.laser.opto.click()
        until(lambda: w.laser.opto.lit)
        assert fill(w.laser.opto) == COLOR["ok"]
        w.laser.opto.click()
        until(lambda: not w.laser.opto.lit)
        if own:
            w.laser.shutter.click()
            until(lambda: not w.laser.shutter.lit)
            assert fill(w.laser.shutter) == COLOR["control"]

        class Unplugged:  # the engine as the panel sees it without the PMTs; the real one keeps its device
            links = {**e.links, "detector": SimpleNamespace(connected=False, state={})}

            def __getattr__(self, name):
                return getattr(e, name)
        w.laser.engine = Unplugged()
        w.laser.update_state()
        assert not on.lit and fill(on) != COLOR["ok"] and on.text() == "PMT 1 (ch525)"
        w.laser.engine = e
        w.laser.update_state()
        assert w.laser.pmts[0][0].text() == "PMT 1 (ch525) on" and w.panels[1].title.text() == "PMT 2 (ch610)"
        w.settings.nav.setCurrentRow([s[0] for s in w.settings.sections].index("Detectors"))
        field = next(f.widget for f in w.settings.fields["Detectors"] if f.path == ("channels", 1, "suffix"))
        field.setText("ch525")
        w.settings.apply()
        assert "of its own" in w.settings.msg.text() and "_pending" not in e.cfg
        field.setText("ch700")
        w.settings.apply()
        assert e.cfg["_pending"]["channels"][1]["suffix"] == "ch700" and e.channels == ["ch525", "ch610"]
        w._draw = w.draw_btn.click()
        w.draw_btn.click()
        assert e.cfg["acquisition"]["roi"] == [200, 100, 128, 80]
        w.full_btn.click()
        assert w._scan.is_full and w.thumb.roi is None
    finally:
        w.close()
        app.processEvents()


def test_a_channel_without_its_tick_is_shown_and_not_saved(tmp_path):
    from PySide6 import QtWidgets

    from labstyle import apply_style
    from pyris.gui.twophoton.window import TwoPhotonWindow
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    apply_style(app)
    e = TwoPhotonEngine(make(tmp_path))
    w = TwoPhotonWindow(e)
    w.show()

    def until(done, seconds=120):
        t = time.time()
        while not done():
            assert time.time() - t < seconds, e.log
            app.processEvents()
            time.sleep(0.005)
    try:
        until(lambda: e.state == "idle")
        e.session = {"subject_id": "M1", "state": "awake"}  # else it asks
        light(e)
        e.set_gain(0, 40)
        e.set_gain(1, 60)
        until(lambda: e.links["detector"].state["gain"] == [40, 60])
        both = w._load
        w.save_boxes["ch525"].click()
        assert w._load == tuple(x / 2 for x in both)
        assert "Not saving: PMT 1 (ch525)" == w.panels[0].mark.text and w.panels[1].mark.text == "&nbsp;"
        app.processEvents()
        a, b = (p.vb.sceneBoundingRect() for p in w.panels)
        assert a.top() >= w.panels[0].mark.sceneBoundingRect().bottom() and (a.top(), a.height()) == (b.top(), b.height())  # above the image, both as high

        def traced():
            return [any(x.xData is not None and len(x.xData) for x in curves) for curves in w.traces.curves]
        until(w.rec_btn.isEnabled)
        w.rec_btn.click()
        until(lambda: w.panels[0].live is not None)  # shown all the same while frames come
        until(lambda: traced() == [True, True])
        assert not any(b.isEnabled() for b in w.save_boxes.values())
        until(lambda: e.last_result is not None and e.state == "idle")
        until(lambda: w.save_boxes["ch525"].isEnabled())
        # its last frame does not stay, that of the other one does
        assert w.panels[0].live is None and w.panels[0].img.image is None and w.panels[0].isVisible()
        assert w.panels[1].live is not None and w.panels[1].img.image is not None and w.thumb is w.panels[1].thumb
        until(lambda: traced() == [False, True])  # no image, no trace
        m = details(e)
        base = m["base"]
        assert not list(e_folder(e).glob(f"{base}*ch525*"))
        assert list(m["files"]) == list(m["result"]["channels"]) == ["ch610"] and m["channels_not_recorded"] == ["ch525"]
        assert m["result"]["problems"] == [] and BinReader(m["files"]["ch610"]).n == m["frames_per_channel"]
        ini = read_ini(m["files"]["ch610"].replace(".bin", ".ini"))
        assert float(next(v for k, v in ini.items() if k.endswith("pmt_gain_percent"))) == 60  # its own, not that of PMT 1
        # the file holds PMT 2: its mean is the reference image of PMT 2
        images = load_rois(about(e) / f"{base}_rois.json")["images"]
        frames = BinReader(m["files"]["ch610"])
        mean = np.mean([frames.frame(i) for i in range(frames.n)], axis=0)[-images["ch610"][0].shape[0]:]
        assert list(images) == ["ch610"] and np.abs(np.clip(mean, 0, None) - images["ch610"][0]).max() <= 1
        w.show_page("Playback")
        until(lambda: w.playback._rec is not None and w.playback._frames)
        assert [p.title.text() for p in w.playback.panels if not p.isHidden()] == ["PMT 2 (ch610)"] and not w.playback._rec.problems
        w.save_boxes["ch610"].click()
        assert w.panels[1].live is None and w.panels[1].img.image is None  # at once
        w.nav.setCurrentRow(0)
        until(lambda: traced() == [False, False])
        assert not len(w.panels[1].hist.plot.getData()[0])
        assert w.rec_btn.text() == "Record without images"
    finally:
        w.close()
        app.processEvents()


def test_every_file_of_a_recording_has_the_ticked_channels(engine):
    e = engine
    light(e)
    e.saved_channels = ["ch610"]
    e.cfg["storage"]["max_file_min"] = 0.25 / 60  # 0.5 s in two files
    e.start_recording()
    e.saved_channels = ["ch525"]  # too late for this one
    r = e.wait_idle(30)
    assert r["problems"] == []
    names = sorted(p.name for p in e_folder(e).glob("*.bin"))
    assert len(names) == 2 and all(n.endswith("_ch610.bin") for n in names)


def test_only_the_movies_and_their_settings_are_saved_by_default(engine, tmp_path):
    from pyris.engine.files import recordings_today
    from pyris.engine.twophoton.settings import TWOPHOTON
    assert TWOPHOTON["storage"]["save_details"] is False
    e = engine
    e.cfg["storage"]["save_details"] = False
    e.session = {**e.session, "subject_id": "M7"}
    e.start_recording()
    until = time.time() + 30
    while e.state != "idle" and time.time() < until:
        e.poll()
        time.sleep(0.02)
    assert {p.suffix for p in e_folder(e).iterdir()} == {".bin", ".ini"}
    (a,), b = recordings_today(e.cfg), e.recordings[-1]
    assert {k: a[k] for k in ("base", "frames", "frames_planned", "status", "mouse")} == {
        k: b[k] for k in ("base", "frames", "frames_planned", "status", "mouse")} and a["mouse"] == "M7"
