"""Two-photon: planning, files, stage, ROIs and limits, without the engine."""

import copy
import struct

import numpy as np
import pytest

from pyris import drivers, rigs
from pyris.engine.config import load_config
from pyris.engine.playback import BinMovie, find_recordings
from pyris.engine.twophoton.acquisition import depths, plan_acquisition
from pyris.engine.twophoton.binfile import BinReader, BinWriter, ini_values, read_ini, write_ini
from pyris.engine.twophoton.devices import WORLD, check_power, turn_lines
from pyris.engine.twophoton.finder import Anchor
from pyris.engine.twophoton.register import Match, Picture, best_depth, find, likeness, move_for
from pyris.engine.twophoton.rois import LiveTraces, load_rois, save_rois
from pyris.engine.twophoton.scan import line_shift, make_plan, snap_roi, waveforms
from pyris.engine.twophoton.settings import TWOPHOTON
from pyris.engine.twophoton.stage import ABOVE, BELOW, IN_PLANE, StageMap, moves


@pytest.fixture
def cfg():
    out = copy.deepcopy(TWOPHOTON)
    out["scan"]["resonance_hz"] = 8000  # 40 Hz for the full field
    return out


@pytest.mark.parametrize("rig", ["rig2-2p", "rig4-2p"])
def test_rate_of_the_setups(rig):
    cfg = load_config(rigs.RIG_FOLDER / rig / "rig.yaml")
    cfg["acquisition"].update(roi=None, layers=1)
    assert make_plan(cfg).rate_hz == 60 and "piezo" not in waveforms(make_plan(cfg), cfg["scanner"], cfg["piezo"])
    cfg["acquisition"]["layers"] = 4
    assert make_plan(cfg).rate_hz == 15


def test_frame_rate_follows_scanner_region_and_layers(cfg):
    assert make_plan(cfg).frame_rate_hz == 40
    cfg["scan"]["resonance_hz"] = 12000  # the only change for the other scanner
    assert make_plan(cfg).frame_rate_hz == 60
    cfg["acquisition"].update(layers=4)
    assert make_plan(cfg).rate_hz == 15
    cfg["acquisition"].update(layers=1, roi=[100, 100, 300, 200])
    assert make_plan(cfg).frame_rate_hz == 120 and make_plan(cfg).shape == (200, 300)


def test_region_is_what_the_scanner_can_do(cfg):
    x, y, w, h = snap_roi((701.3, -20, 20, 10), cfg["scan"])
    assert (w, h) == (64, 64) and x + w <= 750 and y == 0 and x % 2 == 0
    assert snap_roi((-5, -5, 5000, 5000), cfg["scan"]) == (0, 0, 750, 400)


def test_waveforms_stay_in_their_limits_and_close(cfg):
    cfg["acquisition"].update(layers=3, piezo_amplitude_v=1.5, piezo_offset_v=0.25, piezo_movement="steps")
    plan = make_plan(cfg)
    assert plan.piezo_v == (0.5, 1.0, 1.5) and plan.layer_um == 0  # µm are not guessed
    cfg["piezo"]["um_per_v"] = 40.0
    assert make_plan(cfg).layer_um == 20
    out = waveforms(plan, cfg["scanner"], cfg["piezo"])
    assert len(out["galvo_y"]) == len(out["piezo"]) == 1200
    lo, hi = cfg["scanner"]["galvo_v"]
    assert out["galvo_y"].min() >= lo - 1e-9 and out["galvo_y"].max() <= hi + 1e-9
    assert np.allclose([out["piezo"][399], out["piezo"][799], out["piezo"][1199]], [0.5, 1.0, 1.5])
    assert abs(out["piezo"][0] - out["piezo"][-1]) < 0.01  # played again and again: no jump


def test_piezo_moves_steadily_unless_steps_are_chosen(cfg):
    """As Iris did it on rig 4: 11 V over 4 layers, back in the last 150 of 1600 lines."""
    a = cfg["acquisition"]
    assert a["piezo_movement"] == "steady"
    a.update(layers=4, piezo_amplitude_v=11.0)
    plan = make_plan(cfg)
    v = waveforms(plan, cfg["scanner"], cfg["piezo"])["piezo"]
    assert len(v) == 1600 and v[0] == 0
    assert np.allclose(np.diff(v[:1450]), 11 / 1600)  # one speed through all layers, also from one to the next
    assert v.max() == v[1449] and abs(v.max() - 11 * 1449 / 1600) < 1e-9  # so 11 V stay below the limit of 10 V
    back = np.diff(np.append(v[1449:], v[0]))
    assert (back < 0).all() and v.min() == 0 and np.abs(back).max() < 0.12  # no jump, also not into the next round
    assert np.allclose(v[[200, 600, 1000, 1400]], plan.piezo_v)  # the middle of each frame

    cfg["piezo"]["um_per_v"] = 40.0
    steady = make_plan(cfg)
    a["piezo_movement"] = "steps"
    steps = make_plan(cfg)
    assert steps.piezo_v == steady.piezo_v and steps.layer_um == steady.layer_um == 110  # the same depths, to compare the two
    v = waveforms(steps, cfg["scanner"], cfg["piezo"])["piezo"].reshape(4, 400)
    assert np.allclose(v[:, 149:], np.array(steps.piezo_v)[:, None])
    a["piezo_movement"] = "up"
    with pytest.raises(ValueError, match="piezo_movement"):
        make_plan(cfg)


def test_galvo_voltage_comes_earlier_by_its_delay(cfg):
    cfg["acquisition"].update(layers=2, piezo_amplitude_v=1.0)
    plan = make_plan(cfg)
    cfg["scanner"]["galvo_delay_lines"] = 0
    plain = waveforms(plan, cfg["scanner"], cfg["piezo"])
    cfg["scanner"]["galvo_delay_lines"] = 4
    early = waveforms(plan, cfg["scanner"], cfg["piezo"])
    assert np.array_equal(early["galvo_y"][:-4], plain["galvo_y"][4:]) and np.array_equal(early["galvo_y"][-4:], plain["galvo_y"][:4])
    assert np.array_equal(early["piezo"], plain["piezo"])
    for wrong in (-1, plan.flyback_lines + 1):
        cfg["scanner"]["galvo_delay_lines"] = wrong
        with pytest.raises(ValueError, match="galvo_delay_lines"):
            waveforms(plan, cfg["scanner"], cfg["piezo"])


@pytest.mark.parametrize("mirrors", ["resonant_galvo", "galvo_galvo"])
def test_a_voltage_that_is_no_number_does_not_pass_a_limit(cfg, mirrors):
    cfg["scan"]["mirrors"] = mirrors
    plan = make_plan(cfg)
    waveforms(plan, cfg["scanner"], cfg["piezo"])
    with pytest.raises(ValueError, match="limit"):
        waveforms(plan, {**cfg["scanner"], "galvo_v": [float("nan"), 3.0]}, cfg["piezo"])
    cfg["acquisition"]["piezo_offset_v"] = float("nan")
    with pytest.raises(ValueError, match="piezo.limit_v"):
        make_plan(cfg)


def test_piezo_outside_its_limits_is_refused(cfg):
    a = cfg["acquisition"]
    for wrong in ({"layers": 5}, {"layers": 0}, {"layers": 4, "piezo_amplitude_v": 9.0, "piezo_offset_v": 2.0},
                  {"layers": 2, "piezo_amplitude_v": 0.0}, {"layers": 1, "piezo_offset_v": -0.1}):
        cfg["acquisition"] = {**a, **wrong}
        with pytest.raises(ValueError, match="iezo"):
            make_plan(cfg)
    cfg["acquisition"] = {**a, "layers": 1, "piezo_offset_v": 2.5, "piezo_amplitude_v": 9.0}
    assert make_plan(cfg).piezo_v == (2.5,)  # one layer: the amplitude does not count


@pytest.mark.parametrize("offset", [-5, -1, 0, 2, 7])
def test_line_offset_is_measured(cfg, offset):
    from pyris.drivers.digitizer.simulated import SimulatedDigitizer
    # by chance two of the four images can have the same noise one line apart (once in thousands of scans): that moves the likeness of the lines by a pixel
    cfg["simulation"].update(speed=1000, tissue_at=[0, 0, -150, 0], noise=1)
    d = SimulatedDigitizer(cfg)
    d.open()
    d.set_line_offset(offset)
    d.start(make_plan(cfg))
    image = np.mean([d.read(1)[1][0] for _ in range(4)], axis=0)
    shift, sure = line_shift(image[cfg["scan"]["flyback_lines"] + 1:], 1)
    assert sure > 0.25
    assert abs(offset + shift * cfg["digitizer"]["samples_per_pixel"] / 2) <= 0.5


def test_every_second_line_is_turned():
    lines = np.arange(12).reshape(4, 3)
    assert turn_lines(lines).tolist() == [[0, 1, 2], [5, 4, 3], [6, 7, 8], [11, 10, 9]]
    assert turn_lines(lines, first_line=1).tolist() == [[2, 1, 0], [3, 4, 5], [8, 7, 6], [9, 10, 11]]


def test_time_series_is_divided_at_the_chosen_length(cfg):
    a = plan_acquisition(cfg, make_plan(cfg), 930)
    assert not a.errors and a.rounds == 12000 and a.files == [12000]  # 5 min fit into one file
    cfg["acquisition"]["duration_s"] = 660
    assert plan_acquisition(cfg, make_plan(cfg), 930).files == [12000, 12000, 2400]
    cfg["storage"]["max_file_min"] = 20
    assert plan_acquisition(cfg, make_plan(cfg), 930).files == [26400]


def test_z_series_up_down_and_both(cfg):
    cfg["acquisition"]["type"] = "z"
    assert plan_acquisition(cfg, make_plan(cfg), 930).errors
    z = cfg["zseries"]
    z.update(start_um=100, stop_um=50, step_um=20, frames=5)
    a = plan_acquisition(cfg, make_plan(cfg), 930)
    assert a.depths == [100, 80, 60] and [s.z_um for s in a.segments] == [100, 80, 60] and a.files == [15]
    cfg["acquisition"]["type"] = "time_z"
    z.update(repeats=3, interval_s=60)
    a = plan_acquisition(cfg, make_plan(cfg), 930)
    assert len(a.segments) == 9 and sum(a.files) == 45 and [s.start_round for s in a.segments[::3]] == [0, 2400, 4800]
    z.update(order="depths", depth_duration_s=2)
    a = plan_acquisition(cfg, make_plan(cfg), 930)
    assert [s.rounds for s in a.segments] == [80, 80, 80]
    assert depths(0, 10, 2.5).tolist() == [0, 2.5, 5, 7.5, 10]


def test_compensation_and_its_limits(cfg):
    cfg["acquisition"]["type"] = "z"
    z = cfg["zseries"]
    z.update(start_um=0, stop_um=100, step_um=50, power_on=True, power_percent=[10, 40], gain_on=True,
             gain_percent=[[40, 50], [60, 70]])
    a = plan_acquisition(cfg, make_plan(cfg), 930)
    assert np.allclose([s.power for s in a.segments], [10, 20, 40])  # exponential
    assert [s.gains for s in a.segments] == [(40, 50), (50, 60), (60, 70)]
    cfg["power"]["mw_at_full"] = {930: 200}
    assert "75 mW" in plan_acquisition(cfg, make_plan(cfg), 930).errors[0]  # 80 mW at the deepest: refused, not clipped
    cfg["power"]["mw_at_full"] = {}
    z["gain_percent"][1] = [95, 50]
    assert "gain" in plan_acquisition(cfg, make_plan(cfg), 930).errors[0].lower()


def test_power_limit_in_mw(cfg):
    p = cfg["power"]
    check_power(p, 100, 930)  # nothing measured: only percent can be limited
    p["mw_at_full"] = {920: 100, 1040: 60}
    check_power(p, 75, 920)
    with pytest.raises(ValueError, match="more than the allowed"):
        check_power(p, 76, 920)
    check_power(p, 100, 1040)
    with pytest.raises(ValueError):
        check_power(p, 80, 0)  # wavelength not known: the highest measured value counts


def test_devices_refuse_what_is_outside_and_what_is_not_entered(cfg):
    world = [0.0] * len(WORLD)
    pmt = drivers.connect(cfg, "detector", world=world)[0]
    with pytest.raises(ValueError):
        pmt.set_gain(0, 91)
    pmt.set_gain(0, 60)
    pmt.set_on(0, True)
    assert world[WORLD.index("on0")] == 1
    pmt.close()
    assert world[WORLD.index("on0")] == 0 and world[WORLD.index("gain0")] == 0
    laser = drivers.connect(cfg, "imaging_laser", world=world)[0]
    with pytest.raises(ValueError):
        laser.set_wavelength(1200)
    laser.set_shutter(True)
    laser.close()
    assert world[WORLD.index("beam")] == 0
    cfg["stage"]["axes"]["x"].update(min=-100, max=100)
    stage = drivers.connect(cfg, "stage", world=world)[0]
    with pytest.raises(ValueError, match="allowed travel"):
        stage.move_to({"x": 101.0})
    for kind, name in (("scanner", "ni_resonant"), ("digitizer", "iris_fpga"), ("detector", "ni_pmt"), ("power", "rotation_stage"),
                       ("power", "pockels_cell"), ("stage", "mcm5000"), ("imaging_laser", "spectra_physics")):
        cfg["hardware"][kind] = name
        with pytest.raises(RuntimeError, match="not entered"):
            drivers.connect(cfg, kind, world=world)


@pytest.mark.usefixtures("first_checks_done")
def test_stage_controller_speaks_as_expected(cfg, monkeypatch):
    import time

    import serial
    sent, times = [], []

    class Port:
        def __init__(self, *a, **k):
            self.at = {"1": 128000, "3": 230400}  # steps, 5 and 9 mm from the zero. The encoder of motor 1 has 2 counts for 25.6 of them, that of motor 3 has 10

        def reset_input_buffer(self): ...

        def write(self, data):
            text = data.decode()
            sent.append(text)
            times.append(time.perf_counter())
            m, c = text[1], text[2:].strip()
            if c == "?8R":
                self.answer = f"/0{round(self.at[m] / 12.8) if m == '1' else round(self.at[m] / 2.56)}R\r"
            elif c == "?0R":
                self.answer = f"/0{self.at[m]}R\r"
            else:
                if c[0] == "A":
                    self.at[m] = int(c[1:-1])
                self.answer = "/0okR\r"

        def read_until(self, _end):
            return self.answer.encode()

        def close(self): ...
    monkeypatch.setattr(serial, "Serial", Port)
    cfg["stage"]["com_port"] = "COM9"
    cfg["stage"]["axes"]["x"].update(motor=1, counts=2.0, steps=25.6, min=3000, max=7000)
    cfg["stage"]["axes"]["z_fine"].update(motor=3, counts=10.0, steps=25.6, invert=True, min=-12000, max=-6000)
    cfg["hardware"]["stage"] = "mcm5000"
    for shared, why in ((None, "shared_line"), (True, "control box can move the stage too")):
        cfg["stage"]["shared_line"] = shared
        with pytest.raises(RuntimeError, match=why):
            drivers.connect(cfg, "stage")
    assert not sent
    cfg["stage"]["shared_line"] = False
    stage = drivers.connect(cfg, "stage")[0]
    assert stage.axes == ("x", "z_fine") and stage.position() == {"x": 5000, "z_fine": -9000}
    with pytest.raises(RuntimeError, match="Take control"):
        stage.move_to({"x": 5010.0})
    stage.take()
    stage.move_to({"x": 5010.0, "z_fine": -8950.0})
    assert "/1A128256R\r" in sent and "/3A229120R\r" in sent and stage.position() == {"x": 5010, "z_fine": -8950}
    n = len(sent)
    for beyond in (-5999.0, -8499.0):  # its travel, and the room since it was taken
        with pytest.raises(ValueError):
            stage.move_to({"x": 5010.0, "z_fine": beyond})
    assert len(sent) == n  # refused before anything moved
    stage.d["axes"]["x"]["steps"] = 2.0  # one number for both, which would send x to a thirteenth of the way
    with pytest.raises(RuntimeError, match="its steps and its encoder differ"):
        stage.move_to({"z_fine": -8960.0, "x": 5020.0})
    stage.d["axes"]["x"]["steps"] = 25.6
    assert not any(c[2] == "A" for c in sent[n:]) and stage.position() == {"x": 5010, "z_fine": -8950}  # the other axis neither
    assert not any(c[2] in "Zz" for c in sent)  # never home, which goes through the whole travel, and never a new zero

    # Stop has to be confirmed
    stage.stop()
    assert sent[-2:] == ["/3TR\r", "/1TR\r"]  # z first: it can touch something
    assert min(b - a for a, b in zip(times, times[1:])) > 0.045  # as Iris and Thorlabs' own program: the controller gets 50 ms for each command
    lost = [2]
    ask = stage._ask

    def bad_line(axis, command):
        if command == "TR" and lost[0]:
            lost[0] -= 1
            return ""
        return ask(axis, command)
    monkeypatch.setattr(stage, "_ask", bad_line)
    stage.stop()  # the third time it came through
    lost[0] = 1000
    with pytest.raises(RuntimeError, match="did not confirm Stop"):
        stage.stop()
    stage.release("Test.")
    assert "did not confirm Stop" in stage.released


# ---------------------------------------------------------------------- files
def test_bin_file_as_load_bin_reads_it(tmp_path):
    rng = np.random.default_rng(1)
    frames = rng.integers(-300, 3000, (7, 4, 6), dtype=np.int16)
    w = BinWriter(tmp_path / "a.bin", (4, 6))
    for f in frames:
        w.write(f)
    w.close()
    raw = (tmp_path / "a.bin").read_bytes()
    assert struct.unpack("<hh", raw[:4]) == (4, 6) and len(raw) == 4 + 7 * 48
    assert np.array_equal(np.frombuffer(raw[4:], "<i2").reshape(7, 4, 6), frames)
    r = BinReader(tmp_path / "a.bin", layers=2, layer=1)
    assert r.n == 3 and np.array_equal(r.frame(2), frames[5])
    assert np.array_equal(next(r.rows([1], 1, 3)), frames[3][1:3])
    with pytest.raises(FileExistsError):
        BinWriter(tmp_path / "a.bin", (4, 6))


def test_ini_has_the_keys_of_the_present_program(cfg, tmp_path):
    cfg["acquisition"]["layers"] = 4
    write_ini(tmp_path / "a.ini", ini_values(cfg, make_plan(cfg), "ch525", 1e9, {"note": 'a="b"\nc'}))
    lines = (tmp_path / "a.ini").read_text().splitlines()
    assert 'piezo.amplitude="4"' in lines and 'pyris.piezo_offset_v="0"' in lines
    assert 'piezo.nbrlayers="4"' in lines and all(line.count("=") == 1 for line in lines)
    ini = read_ini(tmp_path / "a.ini")
    assert ini["CRS.noScanLines"] == "400" and ini["name"] == "525" and float(ini["pyris.framerate_per_layer_hz"]) == 10
    assert ini["FPGA.framesperzstep"] == ini["FPGA.framesperlayer"] == "0"  # no z series


def test_bin_recording_is_found_and_played_by_layer(cfg, tmp_path):
    cfg["acquisition"].update(layers=2, roi=[100, 40, 64, 160])
    cfg["piezo"]["retrace_lines"] = 100
    plan = make_plan(cfg)
    for s in ("ch525", "ch610"):
        w = BinWriter(tmp_path / f"S1-T5_{s}.bin", plan.shape)
        for i in range(6):
            w.write(np.full(plan.shape, i, np.int16))
        w.close()
        write_ini(tmp_path / f"S1-T5_{s}.ini", ini_values(cfg, plan, s, 1e9))
    (tmp_path / "S1-T5_ch525_frames.csv").write_text("frame,status\n" + "".join(
        f"{i},{'blank' if i == 3 else 'ok'}\n" for i in range(6)))
    found = find_recordings([tmp_path])
    assert [r["base"] for r in found] == ["S1-T5"] and set(found[0]["channels"]) == {"ch525", "ch610"}
    m = BinMovie(tmp_path / "S1-T5_ch525.bin", layer=1)
    assert m.n == 3 and m.fps == plan.rate_hz and m.frame(2).max() == 5 and m.blank.tolist() == [False, True, False]
    assert m.sensor_region() == [100, 54, 64, 146] and m.full_field() == [750, 400]  # without the lines of the flyback
    assert m.frame(0).shape == (m.height, m.width) == (146, 64) and next(iter(m.rows([0], 140, 146))).shape == (6, 64)
    ini = tmp_path / "S1-T5_ch525.ini"
    ini.write_text("\n".join(x for x in ini.read_text().splitlines() if "flyback" not in x))
    assert BinMovie(tmp_path / "S1-T5_ch525.bin").frame(0).shape == (160, 64)  # a file that does not say it is shown whole


def test_position_and_reference_image_come_back(tmp_path):
    rng = np.random.default_rng(0)
    image = rng.integers(-50, 2000, (2, 30, 40), dtype=np.int16)
    path = tmp_path / "S1-T5_rois.json"
    save_rois(path, (10, 20, 40, 30), (750, 400), {"ch525": image}, {"position": {"x": 3.0}})
    back = load_rois(path)
    assert back["roi"] == (10, 20, 40, 30) and back["stage"]["position"] == {"x": 3.0}
    assert np.array_equal(back["images"]["ch525"], np.clip(image, 0, None))
    with pytest.raises(FileExistsError):
        save_rois(path, (0, 0, 1, 1), (750, 400))
    (tmp_path / "bad_rois.json").write_text("{}")
    with pytest.raises(ValueError, match="not the _rois.json file"):
        load_rois(tmp_path / "bad_rois.json")


def test_live_traces_keep_a_minute_and_give_dff():
    t = LiveTraces()
    key = t.set_regions([1, 2])
    t.add(key, [(i / 10, [[100.0 + (i == 700), 50.0], [10.0, np.nan]]) for i in range(1000)])
    x, v = t.get("dff")
    assert x[-1] - x[0] <= 60 and v.shape[:2] == (2, 2) and np.allclose(np.median(v[0, 0]), 1) and np.isclose(v[0, 0].max(), 1.01)
    t.add(key - 1, [(200.0, [[0, 0], [0, 0]])])  # of the ROIs before
    assert t.t[-1] < 100


def test_traces_on_screen_keep_their_peaks_with_few_points():
    from pyris.gui.twophoton.roi_bar import thinned, with_gaps
    t = np.arange(3600) / 60 + 5
    v = np.random.default_rng(0).normal(size=(3, 3600))
    v[1, 1777], v[2, 100:200] = 50, np.nan
    at, few = thinned(t, v, 700)
    assert len(at) == few.shape[1] and 500 < len(at) <= 760 and few[1].max() == 50
    assert np.isnan(few[2]).any() and not np.isnan(few[:2]).any() and np.all(np.diff(at) > 0)
    assert abs(at[np.argmax(few[1])] - t[1777]) < 0.25
    assert thinned(t[:300], v[:, :300], 700)[0] is not at and len(thinned(t[:300], v[:, :300], 700)[0]) == 300
    assert with_gaps(t, at, few)[1].shape == few.shape  # nothing is missing
    there = (t < 20) | (t > 30)  # no line over the time in which the display was paused
    for points in (700, 10000):
        at, few = with_gaps(t[there], *thinned(t[there], v[:, there], points))
        gap = np.flatnonzero(np.isnan(few[0]))
        assert len(gap) == 1 and 20 < at[gap[0]] < 30 and at[gap[0] - 1] < 20.2 and at[gap[0] + 1] > 29.8 and np.all(np.diff(at) > 0)


# ---------------------------------------------------------------------- stage
def test_origin_and_locations(tmp_path):
    m = StageMap.load(tmp_path / "stage.yaml")
    here = {"x": 100.0, "y": 50.0, "z_fine": 20.0, "z_coarse": 1000.0, "rotation": 0.0}
    m.add(here)
    m.set_origin(here)
    assert set(m.relative(here).values()) == {0.0}
    m.add({**here, "z_coarse": 1100.0}, "deep")
    m.add({**here, "z_fine": 0.0, "z_coarse": 1020.0}, "same")  # the other axis moved, the plane is the same
    with pytest.raises(ValueError):
        m.add(here, "deep")
    again = StageMap.load(tmp_path / "stage.yaml")
    assert [x.name for x in again.locations] == ["L1", "deep", "same"] and again.origin == here
    assert [m.direction(x, here, 5) for x in again.locations] == [IN_PLANE, BELOW, IN_PLANE]
    assert m.direction(again.locations[0], again.locations[1].at, 5) == ABOVE


def test_way_to_a_location_goes_up_first_and_down_last():
    now = {"x": 0, "y": 0, "z_fine": 100, "z_coarse": 100}
    assert moves(now, {"x": 5, "z_fine": 50, "z_coarse": 100}, play=10) == [{"z_fine": 40}, {"x": 5}, {"z_fine": 50}]
    # coarse z was changed since: fine z makes up for it, coarse z is never moved
    assert moves(now, {"x": 0, "z_fine": 50, "z_coarse": 200}, play=10) == [{"z_fine": 150}]
    assert moves(now, {"x": 5}) == [{"x": 5}]


# ---------------------------------------------------------------------- registration
def tissue(cfg, frames, turn=0.0, tissue_turn=0.0, first=0, **at):
    """Mean of simulated frames at a place of the stage."""
    cfg["simulation"].update(speed=1e6, tissue_at=[0, 0, 0, tissue_turn])
    world = [0.0] * len(WORLD)
    for k, v in {**dict(power=15, gain0=50, gain1=50, on0=1, on1=1, shutter=1, beam=1, nm=960, rotation=turn), **at}.items():
        world[WORLD.index(k)] = v
    d = drivers.connect(cfg, "digitizer", world=world)[0]
    d.start(make_plan(cfg))
    return Picture.of(sum(d._frame(first + i).astype(float) for i in range(frames)) / frames, (0, 0, 750, 400), 14)


def test_shift_and_turn_are_measured_to_a_fraction_of_a_pixel(cfg):
    m = np.array([[-2.0, 0.0], [0.0, -1 / 0.75]])  # px per µm of the simulated stage
    ref = tissue(cfg, 60, x=100, y=50, z_fine=150)
    for dx, dy, turn in ((23.7, -14.2, 0.0), (-80.0, 60.0, 0.0), (3.0, 2.0, -5.0)):
        got = find(ref, tissue(cfg, 20, first=5000, x=100 + dx, y=50 + dy, z_fine=150, tissue_turn=turn), m)
        assert got.clear and abs(got.angle - turn) < 0.1
        if not turn:
            assert np.allclose(move_for(got.shift, m), [-dx, -dy], atol=0.25)  # µm
    small = tissue({**copy.deepcopy(cfg)}, 20, first=900, x=110, y=50, z_fine=150)
    part = Picture(small.images[:, 100:250, 200:500], 200, 114)  # another imaging region
    assert np.allclose(move_for(find(ref, part, m).shift, m), [-10, 0], atol=0.35)  # few cells: 0.1 µm of noise


@pytest.mark.parametrize("mirror", [(1, 1), (-1, 1), (1, -1), (-1, -1)])
def test_suggested_move_leads_to_the_reference_whichever_way_the_axes_count(cfg, mirror):
    """An axis that counts the other way moves the image the other way, which Calibrate has measured."""
    ref, now = tissue(cfg, 40, x=100, y=50, z_fine=150), tissue(cfg, 20, x=112, y=43, z_fine=150)
    across, down = (slice(None, None, k) for k in mirror)
    ref, now = (Picture(p.images[:, down, across], p.x0, p.y0) for p in (ref, now))  # as if the stage moved it the other way
    m = np.array([[-2.0, 0.0], [0.0, -1 / 0.75]]) * np.array(mirror)[:, None]
    assert np.allclose(move_for(find(ref, now, m).shift, m), [-12, 7], atol=0.25)


@pytest.mark.parametrize("at", [(100, 50, 150), (250, -60, 165), (-200, 130, 200)])
def test_depth_is_not_pulled_to_where_the_images_have_less_noise(cfg, at):
    """Issue 65: up to 3 µm at the second place."""
    x, y, z = at
    ref, here = tissue(cfg, 40, x=x, y=y, z_fine=z), Match(np.zeros(2), 0.0, 1.0, 1.0, 9.0)
    zs, scores = z + np.arange(-6, 7) + 0.3, []
    for k, d in enumerate(zs):
        halves = [tissue(cfg, 8, first=5000 + 40 * k + 10 * h, x=x, y=y, z_fine=d) for h in (0, 1)]
        scores.append(np.mean(likeness(ref, *halves, here)))
    found, inside = best_depth(zs, scores)
    assert inside and abs(found - z) < 1.0


@pytest.mark.parametrize("at", [dict(x=500, y=350, z_fine=150), dict(x=100, y=50, z_fine=210), dict(x=100, y=50, z_fine=150, power=0)])
def test_another_place_is_not_taken_for_the_reference(cfg, at):
    ref = tissue(cfg, 60, x=100, y=50, z_fine=150)
    assert not find(ref, tissue(cfg, 20, first=700, **at), np.array([[-2.0, 0.0], [0.0, -1 / 0.75]])).clear


def test_best_depth_between_the_measured_ones():
    z = np.arange(100, 111.0)
    at, inside = best_depth(z, 1 - 0.01 * (z - 104.3) ** 2)
    assert inside and abs(at - 104.3) < 1e-6
    assert best_depth(z, z) == (110, False)


def test_other_places_follow_the_reference(cfg):
    a = Anchor({"x": 0.0, "y": 0.0, "z_fine": 10.0, "z_coarse": 5.0}, {"x": 7.0, "y": -3.0, "z_fine": 30.0, "z_coarse": 5.0}, 90.0, ())
    got = a.present({"x": 100.0, "y": 0.0, "z_fine": 12.0, "z_coarse": 5.0})
    assert np.allclose([got[k] for k in ("x", "y", "z_fine", "z_coarse")], [7, 97, 32, 5])


# ---------------------------------------------------------------------- proportions of the images
def test_circle_is_round_on_the_screen(cfg):
    from pyris.gui.regions import dragged, reshaped
    k = make_plan(cfg).aspect
    assert k == 400 / 750  # the field with the flyback is a square, so the image of 386 lines is 3.5 % lower than wide
    r = dragged("R1", "circle", 300, 200, 300, 200 + 40 * k, aspect=k)  # downwards by as much as 40 pixels sideways
    assert r.radius == pytest.approx(40)
    y0, y1, mask = r.mask(400, 750, 0)
    assert (mask.any(axis=0).sum(), mask.any(axis=1).sum()) == (80, 42)
    assert reshaped(r, 310, 210, (60, 60 * k)).aspect == k


def test_pmt_names_and_channels_that_cannot_be_used(cfg):
    from pyris.engine.twophoton.settings import check_channels, pmt_name
    assert [pmt_name(cfg, k) for k in (0, 1)] == ["PMT 1 (ch525)", "PMT 2 (ch610)"]
    check_channels(cfg)
    for name in ("", "ch_610", "a/b", "ch 6", "CH525"):  # the last one is the same file as ch525 on Windows
        cfg["channels"][1]["suffix"] = name
        with pytest.raises(ValueError):
            check_channels(cfg)
        with pytest.raises(ValueError):
            make_plan(cfg)  # and no recording starts


def test_light_path_of_a_two_photon_setup(cfg):
    from pyris.engine import optics as om
    from pyris.engine.twophoton import optics as tp
    cfg["laser"]["wavelength_nm"] = 637
    optics = tp.example(cfg)
    scope = optics["microscopes"][0]
    paths = tp.light_paths(cfg, scope)
    assert tp.at(paths.laser, 930) > 0.9 and tp.at(paths.laser, 525) < 0.05
    assert tp.at(paths.detection[0], 525) > 0.8 and tp.at(paths.detection[0], 610) < 1e-4
    assert tp.at(paths.detection[1], 610) > 0.8 and tp.at(paths.detection[1], 525) < 1e-4
    assert all(tp.at(d, 930) < 1e-8 for d in paths.detection.values())

    def seen(nm):
        green, red = tp.evaluate(cfg, optics, nm)["channels"]
        return green["excitation"], red["excitation"], next(iter(red["crosstalk"].values()))
    (g1, r1, x1), (g2, r2, x2) = seen(930), seen(1040)
    assert g1 > 0.9 > 0.2 > r1 and r2 > 0.9 > 0.2 > g2 and x1 > 10 * x2
    res = tp.evaluate(cfg, optics, 930)
    assert any("are an example" in text for _, text in res["first"])
    assert res["laser_nm"] == 637 and res["channels"][0]["opto_leak_od"] > 6
    scope["blocker"] = ""  # without it the filters alone keep the lasers out
    assert tp.at(tp.light_paths(cfg, scope).detection[0], 930) > 1e5 * tp.at(paths.detection[0], 930)
    scope["main_use"] = "transmit"  # wrong way round: no light at the sample, none at the PMTs
    paths = tp.light_paths(cfg, scope)
    assert tp.at(paths.laser, 930) < 0.05 and tp.at(paths.detection[0], 525) < 0.05

    scope["main_use"] = "reflect"
    optics["sample"]["fluorophores"]["ch610"] = "mScarlet"  # no two-photon spectrum: said, not guessed
    assert om.builtin_dyes()["mScarlet"].ex2p is None
    row = tp.evaluate(cfg, optics, 930)["channels"][1]
    assert row["excitation"] is None and any("no spectrum of mScarlet" in text for _, text in row["items"])
    res = tp.evaluate(cfg, optics, 0)  # the laser is not connected
    assert any("not known" in text for _, text in res["notes"]) and res["channels"][0]["collection"] > 0.5


def test_optics_file_of_a_two_photon_setup(cfg, tmp_path):
    from pyris.engine import optics as om
    cfg["optics_file"] = str(tmp_path / "optics.yaml")
    optics = om.load_optics(cfg)
    assert optics["current"].startswith("Example") and "blocker" in optics["microscopes"][0]
    optics["microscopes"][0]["name"] = optics["current"] = "Rig 2"
    om.save_optics(cfg, optics)
    assert om.load_optics(cfg) == optics


def test_reference_has_the_colour_that_gives_white_with_the_channel():
    from pyris.gui import theme
    assert theme.over_colors("green") == ("green", "magenta") and theme.over_colors("red") == ("red", "cyan")
    assert theme.over_colors("blue") == ("blue", "yellow") and theme.over_colors("#ff8800") == ("#ff8800", "#0077ff")
    for name in ("grey", "magma", "#ffffff", "#202020"):
        assert theme.over_colors(name) == ("green", "magenta")


def test_hints_on_jagged_lines_fit_the_mirrors(cfg):
    from pyris.gui.twophoton.phase_panel import jumping, uneven
    def with_(mirrors, digitizer=None):
        return {**cfg, "scan": {**cfg["scan"], "mirrors": mirrors}, "hardware": {**cfg["hardware"], "digitizer": digitizer or cfg["hardware"]["digitizer"]}}
    assert "warm" in uneven(with_("resonant_galvo")) and "line trigger" in jumping(with_("resonant_galvo"))
    assert "Level of the trigger" in jumping(with_("resonant_galvo", "alazar")) and "not set in pyRIS" in jumping(with_("resonant_galvo"))
    for mirrors in ("galvo_galvo", "mems"):  # no resonance to warm up, no cable with a line trigger
        assert "warm" not in uneven(with_(mirrors)) and "without a line trigger" in jumping(with_(mirrors))
