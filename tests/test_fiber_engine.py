"""The fiber photometry engine with simulated devices: live view, fiber scan, protocol, files."""

import time
from pathlib import Path

import h5py
import numpy as np
import pytest
from test_notes import noted
from test_recorded import found_of

from pyris.engine.config import REPO_ROOT, load_config
from pyris.engine.fiber import fiberfile, protocol as p
from pyris.engine.fiber.engine import FiberEngine
from pyris.engine.fiber.simulation import CENTRES
from pyris.engine.fiber.traces import Roi
from pyris.engine.recorded import everything


@pytest.fixture
def engine(tmp_path, request):
    """param: settings of the board that are different."""
    cfg = load_config(REPO_ROOT / "rigs" / "rig8-fiber" / "rig.yaml")
    cfg["_simulate"] = True
    cfg["_path"] = str(tmp_path / "rig.yaml")
    for key in ("save_folder", "records_folder", "lost_frames_folder", "test_stack_id_folder"):
        cfg[key] = str(tmp_path / key)
    cfg["fiber"].update(sets_folder=str(tmp_path / "sets"), protocols_folder=str(tmp_path / "protocols"))
    cfg["fiber"]["scan"].update(points=14, half_width_v=0.7)
    cfg["board"].update(getattr(request, "param", {}))
    e = FiberEngine(cfg)
    e.wait_ready()
    e.set_fibers([Roi(f"f{i}", *CENTRES[i], 20, number=i + 1) for i in (0, 2, 3, 5)])
    yield e
    e.shutdown()


def wait(e, ready, seconds=60):
    end = time.time() + seconds
    while not ready():
        e.poll()
        assert time.time() < end, e.messages[-3:]
        time.sleep(0.01)


def scanned(e):
    e.run_fiber_scan()
    wait(e, lambda: e.state == "idle")
    assert e.scan_result, e.messages[-3:]


def spot(e, volts):
    m = np.array(e.cfg["simulation"]["true_volts_to_px"])
    return m[:, :2] @ volts + m[:, 2]


def test_scan_finds_the_fibers(engine):
    engine.set_fibers([*engine.fibers, Roi("empty", 440, 660, 15, number=20)])
    scanned(engine)
    fibers = {f["name"]: f for f in engine.scan_result["fibers"]}
    assert not fibers["empty"]["found"]
    for i in (0, 2, 3, 5):
        assert np.hypot(*(spot(engine, engine.fiber_volts()[i + 1]) - CENTRES[i])) < 8
    assert engine.scan_result["fit_error_px"] < 8
    wait(engine, lambda: engine.hand_volts == (0.0, 0.0))
    assert not engine.laser.emission
    assert np.hypot(*(spot(engine, engine.aim_pixel(*CENTRES[4])) - CENTRES[4])) < 12
    assert engine.scan_moved() == []
    engine.set_fibers([Roi("f0", 300, 550, 20, number=1)])
    assert engine.scan_moved() == ["f0"]


def test_protocol_is_recorded_with_everything(engine):
    scanned(engine)
    prot = p.Protocol("test", baseline_before_ms=500, baseline_after_ms=300, blocks=1, pre_ms=1500, stim_ms=200, post_min_ms=400,
                      post_max_ms=600, conditions=p.fill_combinations([(1, "f0"), (3, "f2")], [2, 20]))
    assert engine.protocol_problems(prot) == []
    started = engine.start_protocol(prot, seed=3)
    seen, events, traces = [], [], []
    while engine.state != "idle":
        engine.poll()
        words = engine.trial_words()
        if words and words not in seen:
            seen.append(words)
        n, m = engine.new_samples()
        traces.append(m)
        events += engine.new_stim_events()
        time.sleep(0.01)
    assert engine.last_result["problems"] == []
    assert seen[0] == "Baseline, then 4 trials" and seen[-1].startswith("Trial 4 of 4: fiber")
    tif = started["names"]["wid0"]
    movie = fiberfile.read_tif(tif)
    assert movie.shape == (started["frames"], 160, 400) and tif.endswith(".tif")
    config = fiberfile.read_h5(tif[:-4] + "_config.h5")
    assert config["finished"] and config["frames_saved"] == len(movie) and config["frames_dropped"] == 0
    assert config["fps"] == 50 and list(config["galvo_calibration"]["fiber_number"]) == [1, 3, 4, 6]
    trials = config["protocol"]["trials"]
    assert config["protocol"]["seed"] == 3
    assert events == [(f + 1, mw) for f, mw in zip(trials["stim_frame"], trials["power_mw"])]
    with h5py.File(tif[:-4] + "_aux.h5") as f:
        means = f["roi_traces/values"][()]
        assert list(f["frames/camera_frame_number"][()]) == list(range(1, len(movie) + 1))
        assert np.isfinite(f["frames/camera_time_s"][()]).all()
    assert np.allclose(np.concatenate(traces), means)
    # the fiber that was stimulated answers, from the frame after the first pulse on
    for fiber, mw, at, n in zip(trials["fiber"], trials["power_mw"], trials["stim_frame"], trials["stim_frames"]):
        if mw == 20:
            k = [1, 3, 4, 6].index(fiber)
            assert means[at + 2:at + n, k].mean() > 1.3 * means[at - 10:at + 1, k].mean()
    # no light during an exposure: the pulses are in the dark gap of their frame
    sched = engine.plan()
    rows = np.genfromtxt(next(Path(engine.cfg["records_folder"]).rglob("*_stim.csv")),
                         delimiter=",", names=True, dtype=None, encoding="utf-8")
    phase = rows["on_tick"] % sched.cycle_ticks
    assert (phase >= sched.exposure_ticks + sched.readout_ticks).all()
    assert (phase + rows["off_tick"] - rows["on_tick"] < sched.cycle_ticks).all()
    # and Playback finds all of it
    found = found_of(Path(tif).stem, Path(tif).parent, engine.cfg["records_folder"])
    assert noted(engine, Path(tif).stem, Path(tif).parent, engine.cfg["records_folder"])["role"] == "main"
    fibers, = found.sources
    assert (fibers.kind, fibers.count, fibers.samples, fibers.rate) == ("Fibers", means.shape[1], len(movie), 50) and np.allclose(fibers.data(), means)
    assert [(r.name, len(r.on)) for r in found.stim] == [("Opto", len(rows))] and not found.problems
    next(Path(engine.cfg["records_folder"]).rglob("*_stim.csv")).unlink()  # as from FiberQuest: the trials say when there was light
    row, = everything(Path(tif).stem, [Path(tif).parent]).stim
    assert np.allclose(row.on, np.array(trials["stim_frame"]) / 50) and np.allclose(row.off - row.on, np.array(trials["stim_frames"]) / 50)


def test_no_light_when_the_laser_fails_in_a_protocol(engine):
    scanned(engine)
    prot = p.Protocol("test", baseline_before_ms=200, baseline_after_ms=200, blocks=2, pre_ms=1500, stim_ms=200, post_min_ms=100,
                      post_max_ms=100, conditions=p.fill_combinations([(1, "f0")], [2, 20]))
    started = engine.start_protocol(prot)
    wait(engine, lambda: engine.trial and engine.trial.number == 2)
    engine.laser.broken = True
    engine.wait_idle()
    assert "No more stimulation" in engine.last_result["problems"][-1]
    config = fiberfile.read_h5(started["names"]["wii0"])
    assert config["frames_saved"] == started["frames"]  # the recording went on
    assert config["stimulation_stopped_in_trial"] in (2, 3)


def test_by_hand_in_the_live_view(engine):
    scanned(engine)
    engine.start_live()
    wait(engine, lambda: len(engine._samples) > 5)
    engine.aim_at_fiber(3)
    engine.set_light(True)
    engine.new_samples()
    wait(engine, lambda: len(engine._samples) > 15)
    lit = engine.new_samples()[1][-5:].mean(axis=0)
    with pytest.raises(RuntimeError, match="light off"):
        engine.set_laser_power(3)
    engine.set_light(False)
    assert not engine.laser.emission
    wait(engine, lambda: len(engine._samples) > 15)
    dark = engine.new_samples()[1][-5:].mean(axis=0)
    assert lit[1] > 2 * dark[1] and lit[0] < 2 * dark[0]
    with pytest.raises(ValueError, match="limits"):
        engine.aim(6, 0)
    engine.set_fibers(engine.fibers[:2])  # also while it runs
    wait(engine, lambda: engine._samples)
    assert engine.new_samples()[1].shape[1] == 2
    engine.stop()


def test_interlock_switches_the_light_off(engine):
    engine.set_light(True)
    engine.laser.problem = "The interlock of the laser is open."
    wait(engine, lambda: not engine.hand_laser, 5)
    assert not engine.laser.emission
    with pytest.raises(RuntimeError, match="interlock"):
        engine.set_light(True)


def test_what_keeps_a_protocol_from_running(engine):
    prot = p.Protocol("x", conditions=p.fill_combinations([(1, "f0")], [2, 90]), pre_ms=100)
    texts = " ".join(x.text for x in engine.protocol_problems(prot))
    for words in ("Find fibers", "above the laser limit", "pre time", "was not found"):
        assert words in texts
    engine.cfg["acquisition"]["exposure_ms"] = 13
    assert "longer than a frame" in " ".join(x.text for x in engine.protocol_problems(prot))
    with pytest.raises(ValueError, match="cannot run"):
        engine.start_protocol(prot)


def test_full_frame_and_plain_recording(engine):
    engine.start_full_frame()
    wait(engine, lambda: engine.new_samples()[1].shape[0] > 0)
    assert engine.latest_frame(0)[0].shape == (1200, 1200)
    engine.stop()
    wait(engine, lambda: engine.state == "idle")
    engine.save_fiber_set("cable A")
    got = engine.start_recording(duration_s=0.5)
    engine.wait_idle()
    config = fiberfile.read_h5(got["names"]["wii0"])
    assert config["frames_saved"] == 25 and config["fiber_set"] == "cable A" and "protocol" not in config
    engine.set_fibers([Roi("far", 100, 100, 20, number=1)])
    with pytest.raises(ValueError, match="far"):
        engine.start_recording(duration_s=0.5)


def test_other_modules_of_the_stim_page_play_with_the_frames(engine):
    e, s = engine, engine.stim
    s.set_lines("tms", "imaging", trigger="port0/line9")
    s.change("tms", start_delay_s=0.1, pulses_per_burst=2, intra_hz=20.0, train_on_s=0.1, trains=1)
    s.use("tms", True)
    with pytest.raises(RuntimeError, match="not armed"):
        e.start_recording(duration_s=0.5)
    s.arm("tms")
    e.start_recording(duration_s=0.5)
    e.wait_idle(30)
    assert e.last_result["problems"] == []
    given = np.genfromtxt(next(Path(e.cfg["records_folder"]).rglob("*_estim.csv")), delimiter=",", names=True, dtype=None, encoding="utf-8")
    assert set(given["module"]) == {"tms"} and given["on_s"][0] == pytest.approx(0.1)
    s.use("tms", False)
    with pytest.raises(ValueError, match="laser"):  # the line of the laser is not free
        s.set_lines("tms", "imaging", trigger=e.cfg["board"]["laser_line"])


# the camera starts its frames itself, as with FiberQuest; its exposure output is wired to the board or not
OWN_RATE = {"frames_started_by": "camera"}


@pytest.mark.parametrize("engine", [OWN_RATE], indirect=True)
def test_scan_with_a_camera_at_its_own_rate(engine):
    e = engine
    assert e.plan().fps == pytest.approx(1000 / (11 + 160 * 0.02056 + 0.1), rel=0.01)  # as fast as the exposure allows
    e.cfg["fiber"]["scan"].update(fine_points=7)
    scanned(e)
    assert e.scan_result["fit_error_px"] < 8
    for i in (0, 2, 3, 5):
        assert np.hypot(*(spot(e, e.fiber_volts()[i + 1]) - CENTRES[i])) < 8
    wait(e, lambda: e.hand_volts == (0.0, 0.0) and not e.hand_laser and not e.board_static["laser"])
    e.run_fiber_scan()
    wait(e, lambda: e.scan.done > 3)
    e.stop()
    wait(e, lambda: e.state == "idle" and not e.board_static["laser"])
    assert "Stop was pressed" in e.scan.result["message"] and e.scan_result is not e.scan.result
    e.start_live()  # the mirrors go where they are sent
    wait(e, lambda: len(e.new_samples()[0]) > 0)
    e.aim_at_fiber(1)
    e.set_light(True)
    wait(e, lambda: np.allclose(e.static_state[2:5], [1, *e.fiber_volts()[1]]), 10)


@pytest.mark.parametrize("engine", [OWN_RATE, {**OWN_RATE, "camera_exposure_in": ["PFI0"]}], indirect=True)
def test_recording_with_a_camera_at_its_own_rate(engine):
    e, wired = engine, engine.cfg["board"]["camera_exposure_in"][0]
    problems = e.protocol_problems(p.Protocol(conditions=[p.Condition(1, "f0", 1.0)]))
    assert [x.is_error for x in problems] == [True] and "dark gap" in problems[0].text
    out = e.start_recording(duration_s=1.0)
    if wired:
        with pytest.raises(RuntimeError, match="only follows"):
            e.aim(0.1, 0.1)
    e.wait_idle(30)
    assert not e.last_result["problems"], e.last_result
    assert len(fiberfile.read_tif(out["names"]["wid0"])) == out["frames"]
    with h5py.File(out["names"]["wii0"]) as f:
        assert f.attrs["trigger_mode"] == "internal"


def test_cooling(engine):
    assert engine.cam_info[0]["cooling"]["fans"] == ["High", "Medium", "Low"]
    engine.set_cooling(0, "Low", -10.0)
    wait(engine, lambda: engine.cam_info[0]["cooling"]["sensor_c"] == -10)
    assert engine.cam_info[0]["cooling"]["fan"] == "Low" and engine.cfg["cameras"][0]["temperature_c"] == -10
    saved = Path(engine.cfg["_path"]).with_name("settings.yaml").read_text()
    assert "fan_speed: Low" in saved and "temperature_c: -10.0" in saved
    engine.set_cooling(0, "Low", -60.0)
    wait(engine, lambda: engine.cam_info[0]["cooling"].get("problem"))
    assert "-25 to 25" in engine.cam_info[0]["cooling"]["problem"] and any("not cooled as asked" in m for m in engine.messages)
