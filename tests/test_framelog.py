"""The table with the details of each frame: engine/framelog.py, for two-photon and widefield, and in the NWB file."""

import csv
import re
import time
import types
from pathlib import Path

import numpy as np
import pytest
from pynwb import NWBHDF5IO, validate
from test_newrig import ENGINES, first_of_each, folder  # noqa: F401
from test_saved_channels import _cfg
from test_twophoton_engine import light, make

from pyris import rigs
from pyris.engine import combine, config, framelog, newrig, notes, recorded
from pyris.engine.calibration import GalvoCalibration, fit_map
from pyris.engine.config import defaults, load_config
from pyris.engine.engine import Engine
from pyris.engine.nwbmovie import Images
from pyris.engine.opto import OptoTarget, StimEvent
from pyris.engine.recorder import FrameDetails
from pyris.engine.twophoton.binfile import BinReader, read_ini
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.link import Link


@pytest.fixture
def two_photon(tmp_path):
    made = []

    def start(**simulation):
        cfg = make(tmp_path, **simulation)
        cfg["piezo"]["retrace_lines"] = 40
        cfg["storage"]["frame_details"] = True
        made.append(TwoPhotonEngine(cfg))
        made[0].wait_ready()
        light(made[0])
        return made[0]
    yield start
    for e in made:
        e.shutdown()


def tables_of(folder):
    out = {}
    for path in sorted(Path(folder).rglob("*_framelog.csv")):
        with open(path, encoding="utf-8", newline="") as f:
            out[path.name[:-len("_framelog.csv")]] = list(csv.DictReader(f))
    return out


def in_nwb(base, tmp_path):
    file = combine.combine(base, [f for f in (tmp_path / "data", tmp_path / "rec", tmp_path / "records" / "0") if f.is_dir()], tmp_path, say=lambda text: None, ending=".nwb")
    assert all(combine.check(file).values()) and not validate(path=str(file))
    io = NWBHDF5IO(str(file), "r")
    return io, io.read()


# ------------------------------------------------------------------ the switch
def test_on_for_new_setups(folder):  # noqa: F811
    for engine in ENGINES:
        if "frame_details" not in defaults(engine).get("storage", {}):
            continue
        assert defaults(engine)["storage"]["frame_details"] is False
        path = folder / f"rig9-{engine}" / "rig.yaml"
        newrig.write(path, first_of_each(engine))
        assert load_config(path)["storage"]["frame_details"] is True and newrig.read(path)["storage"]["frame_details"] is True
        old = path.read_text(encoding="utf-8")
        assert "  frame_details: true\n" in old
        old = old.replace("  frame_details: true\n", "")
        path.write_text(old if "  record_nwb: true\n" in old else old.replace("storage:\n", ""), encoding="utf-8")  # made before there was the switch
        assert load_config(path)["storage"]["frame_details"] is False and newrig.read(path)["storage"]["frame_details"] is False


def test_the_setups_of_the_lab_have_it_off():
    real = config.rig_files(rigs.RIG_FOLDER)
    assert len(real) > 10 and not any(load_config(p).get("storage", {}).get("frame_details") for p in real)


def test_without_it_nothing_is_different(tmp_path):
    e = TwoPhotonEngine(make(tmp_path))
    try:
        e.wait_ready()
        light(e)
        e.start_recording()
        assert not e.wait_idle(30)["problems"]
        assert not tables_of(tmp_path)
        ini = read_ini(next((tmp_path / "data").glob("*.ini")))
        assert not [k for k in ini if "dwell_us" in k or "average" in k]
    finally:
        e.shutdown()


# ------------------------------------------------------------------ two-photon
@pytest.mark.parametrize("raw", ["", "raw", "nwb"])
def test_two_photon_each_frame_and_the_nwb_file(two_photon, tmp_path, raw):
    """raw: an ending of its own for the raw files; nwb: the images straight into NWB."""
    e = two_photon(lose_frames=[60, 61])
    if raw == "nwb":
        e.cfg["storage"]["record_nwb"] = True
    else:
        e.cfg["raw_ending"] = raw
    e.cfg["storage"].update(max_lost_percent=100, max_file_min=0.5 / 60)
    e.cfg["acquisition"]["duration_s"] = 1.0
    e.start_recording()
    while e.progress.get("saved", 0) < 40:
        e.poll()
        time.sleep(0.01)
    e.set_power(22)
    e.set_gain(1, 40)
    e.wait_idle(30)
    found = tables_of(tmp_path)
    assert len(found) == 2  # one for each stack ID
    rows = [r for t in found.values() for r in t]
    movies = [len(Images(p)) if raw == "nwb" else BinReader(p).n for p in sorted((tmp_path / "data").glob(f"*_ch525.{raw or 'bin'}"))]
    assert [len(t) for t in found.values()] == movies
    for t in found.values():
        assert [int(r["frame"]) for r in t] == list(range(len(t)))
        np.testing.assert_allclose([float(r["start_s"]) for r in t], np.arange(len(t)) / 200, atol=2e-6)
        np.testing.assert_allclose([float(r["stop_s"]) for r in t], (np.arange(len(t)) + 1) / 200, atol=2e-6)
    blank = [k for k, r in enumerate(rows) if r["status"] == "blank"]
    assert blank == [60, 61, 160, 161]  # each file is a scan of its own on this setup, and the simulated digitizer loses these frames of every scan
    assert all(rows[k]["scans"] == "0" for k in blank) and {r["scans"] for r in rows} == {"0", "1"}
    percent = [float(r["power_percent"]) for r in rows]
    assert percent[0] == 15 and percent[-1] == 22 and percent == sorted(percent)
    assert rows[-1]["ch610_gain_percent"] == "40" and rows[0]["ch525_on"] == "1"
    assert all(0 <= float(r["stage_age_s"]) < 1.5 and r["stage_x_um"] and r["laser_nm"] and r["laser_shutter"] == "1" for r in rows)

    base = list(found)[0]
    assert recorded.base_of(f"{base}_framelog.csv") == base and recorded.what_is(f"{base}_framelog.csv") != recorded.OTHER
    assert re.search(f"^(?:{notes.MINE['imaging']})$", "_framelog.csv")
    io, f = in_nwb(base, tmp_path)
    with io:
        t = f.intervals["twophoton_frames"]
        assert len(t) == len(found[base]) and "status" in t.colnames and "z_planned_um" not in t.colnames
        assert "as set" in t["power_percent"].description and list(t["status"][:]) == [r["status"] for r in found[base]]
        movie = f.acquisition["twophoton_ch525"]
        np.testing.assert_allclose(t["start_time"][:], (movie.starting_time or 0) + np.arange(len(t)) / movie.rate if movie.rate else movie.timestamps[:])
        np.testing.assert_allclose(t["stop_time"][:] - t["start_time"][:], 1 / 200, atol=1e-5)


def test_depths_layers_and_averages(two_photon, tmp_path):
    e = two_photon(lose_frames=[50])
    e.cfg["storage"]["max_lost_percent"] = 100
    e.cfg["averaging"].update(lines=True, frames=True)
    e.cfg["acquisition"].update(type="time_z", layers=2, frame_average=2)
    e.cfg["zseries"].update(start_um=150.0, stop_um=170.0, step_um=20.0, frames=8, repeats=1, interval_s=0.0, power_on=True, power_percent=[10, 40])
    e.start_recording()
    e.wait_idle(60)
    rows, = tables_of(tmp_path).values()
    ini = read_ini(next((tmp_path / "data").glob("*.ini")))
    assert ini["pyris.scan.frame_average"] == "2" and float(ini["pyris.scan.dwell_us"]) == 0.02
    assert [r["layer"] for r in rows] == ["1", "2"] * 16 and len({r["piezo_v"] for r in rows}) == 2
    assert [float(r["z_planned_um"]) for r in rows] == [150.0] * 16 + [170.0] * 16
    z = [float(r["stage_z_fine_um"]) + float(r["stage_z_coarse_um"]) for r in rows]
    np.testing.assert_allclose(z, [150] * 16 + [170] * 16, atol=1)
    np.testing.assert_allclose([float(r["power_percent"]) for r in rows], [10] * 16 + [40] * 16)
    assert {r["scans"] for r in rows} <= {"1", "2"} and [r["scans"] for r in rows].count("1") <= 1
    start, stop = (np.array([float(r[k]) for r in rows]) for k in ("start_s", "stop_s"))
    np.testing.assert_allclose(stop - start, 3 / 200, atol=2e-6)  # two scans of a layer, and the other layer between them
    assert start[16] - start[15] > 5 / 200  # the way of the stage


def test_light_of_the_opto_laser(two_photon, tmp_path):
    e = two_photon()
    e.opto_plan.events = [StimEvent(0.2, [], pulse_ms=8, freq_hz=20, n_pulses=4, power_mw=20)]
    e.start_recording()
    assert not e.wait_idle(30)["problems"]
    rows, = tables_of(tmp_path).values()
    with open(next(tmp_path.rglob("*_stim.csv")), encoding="utf-8") as f:
        pulses = [(float(r["on_s"]), float(r["off_s"])) for r in csv.DictReader(f)]
    assert len(pulses) == 4
    for r in rows:
        a, b = float(r["start_s"]), float(r["stop_s"])
        assert float(r["opto_ms"]) == pytest.approx(1000 * sum(max(0, min(b, off) - max(a, on)) for on, off in pulses), abs=2e-3)


def test_it_cannot_be_written(two_photon, tmp_path, monkeypatch):
    e = two_photon()
    monkeypatch.setattr(framelog, "as_text", lambda v: 1 / 0)
    e.start_recording()
    r = e.wait_idle(30)
    assert not r["problems"] and r["frames"] == 100  # the images are not affected
    assert [t for _, level, t in e.log if level == "WARN" and "_framelog.csv is not complete" in t]


def test_readings_have_the_time_of_the_answer():
    values = iter(range(1000))
    link = Link("Stage", lambda: types.SimpleNamespace(label="stage", close=lambda: None), lambda d: {"x": next(values)}, 0.01)
    time.sleep(0.2)
    link.close()
    times, states = zip(*link.readings)
    assert list(times) == sorted(times) and states[-1] == {} and [s["x"] for s in states[:-1]] == list(range(len(states) - 1))


# ------------------------------------------------------------------ widefield
@pytest.mark.parametrize("mode, wired, nwb", [("separate", False, False), ("multiplexed", True, False), ("separate", False, True)])
def test_widefield(tmp_path, mode, wired, nwb):
    cfg = _cfg(tmp_path, mode)
    cfg["storage"].update(frame_details=True, record_nwb=nwb, max_file_min=1 / 60)
    if wired:
        cfg["board"]["camera_exposure_in"] = ["PFI0", "PFI1"]
    e = Engine(cfg)
    try:
        e.wait_ready()
        names = [c["suffix"] for c in e.channel_list(e.plan())]
        rate = e.plan().fps
        volts = np.array([[x, y] for x in (-1, 0, 1) for y in (-1, 0, 1)], float)
        px = volts * 200 + 1024
        e.calibration = GalvoCalibration(volts_to_px=fit_map(volts, px, "affine"), px_to_volts=fit_map(px, volts, "affine"))
        e.opto_plan.targets = [OptoTarget("A", "point", 1024, 1024)]
        e.opto_plan.events = [StimEvent(1.2, ["A"], pulse_ms=100, freq_hz=1, n_pulses=1, power_mw=3)]
        e.start_recording(duration_s=1.9)
        r = e.wait_idle(60)
        assert not r["problems"], r["problems"]
    finally:
        e.shutdown()
    found = tables_of(tmp_path)
    assert len(found) == 4 and {n.split("_")[-1] for n in found} == set(names)
    for name, rows in found.items():
        assert [int(x["frame"]) for x in rows] == list(range(len(rows))) and all(x["status"] == "ok" and x["camera_counter"] for x in rows)
        start = np.array([float(x["start_s"]) for x in rows])
        np.testing.assert_allclose(np.diff(start), 1 / rate, rtol=1e-3)
        assert start[0] < 1 / rate
        assert (sum(float(x["opto_ms"]) for x in rows) > 0) == name.startswith(r["files"][1])  # the file with the pulse
    second = [rows for name, rows in found.items() if name.startswith(r["files"][1])]
    for rows in second:
        lit = [float(x["start_s"]) for x in rows if float(x["opto_ms"]) > 0]
        assert lit and 0.2 - 1 / rate <= min(lit) and max(lit) <= 0.3 + 1e-6
    io, f = in_nwb(r["files"][1], tmp_path)
    with io:
        assert set(f.intervals) == {f"widefield_{n}_frames" for n in names} and "opto_ms" in f.intervals[f"widefield_{names[0]}_frames"].colnames


def test_a_camera_at_its_own_rate(tmp_path):
    d = {"path": str(tmp_path / "a_framelog.csv"), "rate": 1000, "cycle": 100, "trigger": 0, "exposure": 50, "full": 65535, "pulses": {}}
    log = FrameDetails(d, 10)
    log.put(({"frame": 10, "counter": 5, "arrival": 1.0, "status": "ok", "tick": 700}, 0))
    log.put(({"frame": 11, "counter": "", "arrival": "", "status": "blank"}, 0))
    log.put(({"frame": 12, "counter": 7, "arrival": 1.2, "status": "ok", "tick": 903}, 3))
    assert log.close() == ""
    got = framelog.read(d["path"])
    assert got["start_s"] == ["0", "", "0.203"] and got["exposure_tick"] == ["700", "", "903"] and got["saturated_px"] == ["0", "0", "3"]


# ------------------------------------------------------------------ parts
def test_share_of_a_frame():
    s = framelog.Share([10, 30], [20, 35])
    assert [s.within(a, b) for a, b in ((0, 10), (0, 15), (12, 14), (15, 32), (0, 100), (40, 50))] == [0, 5, 2, 7, 15, 0]


def test_a_file_that_was_cut_off(tmp_path):
    path = tmp_path / "a_framelog.csv"
    path.write_text("frame,start_s\n0,0\n1,0.5\n2,1", encoding="utf-8")
    assert framelog.read(path) == {"frame": ["0", "1"], "start_s": ["0", "0.5"]}


def test_saturated():
    a = np.zeros((4, 4), np.uint16)
    assert framelog.saturated(a, 65535) == 0
    a[1, :3] = 65535
    assert framelog.saturated(a, 65535) == 3
