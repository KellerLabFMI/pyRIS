"""Light of the fiber photometry laser when something is wrong: it goes off, or does not go on, and the recording or the scan says why."""

import time

import pytest
from test_fiber_engine import engine, scanned, wait  # noqa: F401

from pyris.engine.fiber import fiberfile, protocol as p


def errors(e, level="ERROR"):
    return [text for _, said, text in e.log if said == level]


def a_protocol(powers=(2, 20), blocks=1):
    return p.Protocol("test", baseline_before_ms=200, baseline_after_ms=200, blocks=blocks, pre_ms=1500, stim_ms=200, post_min_ms=100, post_max_ms=100,
                      conditions=p.fill_combinations([(1, "f0")], list(powers)))


def commands(e, monkeypatch):
    """What the board is told from now on."""
    told, put = [], e.board_cmd.put
    monkeypatch.setattr(e.board_cmd, "put", lambda c: (told.append(c), put(c)))
    return told


# ------------------------------------------------------------------ by hand
def test_no_light_by_hand_that_is_not_allowed(engine):  # noqa: F811
    e = engine
    most = e.laser.max_mw
    with pytest.raises(ValueError):
        e.set_laser_power(most + 0.1)
    e.set_laser_power(most)
    assert e.laser.power_mw == e.cfg["fiber"]["power_mw"] == most
    for volts in ((float("nan"), 0), (0, -e.cfg["galvo"]["limit_v"] - 0.01)):
        with pytest.raises(ValueError, match="limits"):
            e.aim(*volts)
    assert e.hand_volts == tuple(e.cfg["galvo"]["park_v"])
    e.laser.connected = False
    with pytest.raises(RuntimeError, match="not connected"):
        e.set_light(True)
    with pytest.raises(ValueError):  # kept for when it is connected again, so it is checked now
        e.set_laser_power(most + 0.1)
    assert e.cfg["fiber"]["power_mw"] == most
    e.laser.connected = True
    assert not e.hand_laser and not e.laser.emission


def test_light_by_hand_does_not_go_on_into_a_recording(engine):  # noqa: F811
    e = engine
    e.set_light(True)
    assert e.laser.emission and e.light_state()["laser"]["status"] == "on"
    e.start_recording(duration_s=0.5)
    assert not e.laser.emission and not e.hand_laser
    e.wait_idle()
    assert e.last_result["problems"] == []


def test_a_laser_that_does_not_answer_gets_no_light_and_is_connected_again(engine, monkeypatch):  # noqa: F811
    e = engine
    monkeypatch.setattr(type(e), "RECONNECT_S", 0.1)
    e.set_light(True)
    first, told = e.laser, commands(e, monkeypatch)
    first.broken = True
    wait(e, lambda: not e.hand_laser, 5)
    assert ("block_laser",) in told and ("static", {"laser": False}) in told  # USB does not work any more, so the board keeps the light off
    assert len(errors(e)) == 1 and "Laser light off: Laser not connected" in errors(e)[0]
    wait(e, lambda: e.laser is not first and e.laser.connected, 10)
    assert any("Laser connected" in text for text in errors(e, "INFO")) and not e.laser.emission and not e.hand_laser  # not by itself again
    e.set_light(True)
    assert e.laser.emission


# ------------------------------------------------------------------ in a protocol
@pytest.mark.parametrize("fault, words", [("power", "it says 7 mW instead of"), ("emission", "its emission is not on")])
def test_no_pulse_at_a_power_that_the_laser_does_not_confirm(engine, monkeypatch, fault, words):  # noqa: F811
    e = engine
    scanned(e)
    if fault == "power":
        monkeypatch.setattr(e.laser, "read_power", lambda: 7.0)
    else:
        monkeypatch.setattr(e.laser, "read_emission", lambda: False)
    told = commands(e, monkeypatch)
    started = e.start_protocol(a_protocol())
    wait(e, lambda: e.stim_error)
    first = e.job["protocol"][1].trials[0]
    assert ("block_laser",) in told and e._frames_seen() <= first.stim_frame  # before the first pulse
    e.wait_idle()
    assert words in e.stim_error and e.stim_error in e.last_result["problems"] and not e.new_stim_events()
    config = fiberfile.read_h5(started["names"]["wii0"])
    assert config["frames_saved"] == started["frames"] and config["stimulation_stopped_in_trial"] == 1
    assert words in config["stimulation_problem"]


def test_nothing_else_moves_the_mirrors_or_the_power_in_a_protocol(engine):  # noqa: F811
    e = engine
    scanned(e)
    e.start_protocol(a_protocol([2]))
    for do in (lambda: e.set_laser_power(3), lambda: e.set_light(True), lambda: e.aim(0, 0), lambda: e.aim_at_fiber(1), e.park):
        with pytest.raises(RuntimeError, match="The program|by the program"):
            do()
    with pytest.raises(RuntimeError, match="fixed while"):
        e.set_fibers([])
    e.stop()
    e.wait_idle()
    assert not e.laser.emission


def test_a_protocol_in_several_movies(engine):  # noqa: F811
    """Every trial is in the table of the movie where its light comes, and each movie says where it belongs."""
    e = engine
    e.cfg["storage"].update(limit_file=True, max_file_min=1 / 60)
    scanned(e)
    e.start_protocol(a_protocol(blocks=2))
    with pytest.raises(RuntimeError):
        e.start_protocol(a_protocol())
    job = e.job
    e.wait_idle()
    assert e.last_result["problems"] == [] and len(job["parts"]) > 2
    first, trials = 0, []
    for i, part in enumerate(job["parts"]):
        said = fiberfile.read_h5(next(f for f in part["names"].values() if str(f).endswith("_config.h5")))
        rec = said["recording"]
        assert (rec["file"], rec["files"], rec["first_frame"], rec["first_stack_id"]) == (i + 1, len(job["parts"]), first, job["parts"][0]["stack"])
        assert rec["frames"] == job["n_frames"]
        trials += list(said["protocol"]["trials"]["trial"])
        first += part["frames"]
    assert trials == [1, 2, 3, 4] and first == job["n_frames"]


def test_a_protocol_needs_a_laser_that_is_well(engine):  # noqa: F811
    e = engine
    scanned(e)
    e.laser.problem = "The laser is in CWP mode, not Digital."
    with pytest.raises(RuntimeError, match="not Digital"):
        e.start_protocol(a_protocol())
    assert e.state == "idle" and e._run_plan is None
    e.start_recording(duration_s=0.3)  # without stimulation it does not matter
    e.wait_idle()
    assert e.last_result["problems"] == []


def test_fibers_that_have_moved_need_a_new_scan(engine):  # noqa: F811
    e = engine
    scanned(e)
    a = e.fibers[0]
    e.set_fibers([type(a)(a.name, a.x + 25, a.y, a.radius, number=a.number), *e.fibers[1:]])
    with pytest.raises(ValueError, match="Moved since the fiber scan: f0"):
        e.start_protocol(a_protocol())


# ------------------------------------------------------------------ in a fiber scan
def test_a_scan_does_not_begin_without_what_it_needs(engine):  # noqa: F811
    e = engine
    fibers = e.fibers
    e.set_fibers([])
    with pytest.raises(RuntimeError, match="There are no fibers"):
        e.run_fiber_scan()
    a = fibers[0]
    e.set_fibers([type(a)("edge", 5, 5, 20, number=1)])
    with pytest.raises(ValueError, match="Not fully inside .*edge"):
        e.run_fiber_scan()
    with pytest.raises(ValueError, match="Not fully inside .*edge"):
        e.start_recording(duration_s=0.3)
    e.set_fibers(fibers)
    e.laser.problem = "The interlock of the laser is open."
    with pytest.raises(RuntimeError, match="interlock"):
        e.run_fiber_scan()
    e.laser.connected = False
    with pytest.raises(RuntimeError, match="not connected"):
        e.run_fiber_scan()
    assert e.state == "idle" and not e.laser.emission
    e.laser.connected, e.laser.problem = True, ""


def ended_by(e, why):
    wait(e, lambda: e.state == "idle", 15)
    assert not e.laser.emission and any(why in text for text in errors(e, "WARN")), errors(e, "WARN")
    wait(e, lambda: e.hand_volts == tuple(e.cfg["galvo"]["park_v"]), 5)


def test_a_scan_waits_for_the_light_but_not_for_ever(engine, monkeypatch):  # noqa: F811
    e = engine
    monkeypatch.setattr(e.laser, "read_emission", lambda: False)
    monkeypatch.setattr(type(e), "EMISSION_S", 1.0)
    e.run_fiber_scan()
    began = time.time()
    ended_by(e, "does not say that its emission is on")
    assert time.time() - began > 0.9 and e.scan_result is None
    e.run_fiber_scan()
    e.stop()
    ended_by(e, "Stop was pressed")


def test_a_laser_that_fails_ends_the_scan_and_the_last_aim_stays(engine):  # noqa: F811
    e = engine
    scanned(e)
    before = e.fiber_volts()
    e.run_fiber_scan()
    wait(e, lambda: e.job is not None and e.job["kind"] == "calibration")
    e.laser.problem = "The interlock of the laser is open."
    ended_by(e, "interlock")
    assert e.fiber_volts() == before and e.job is None
