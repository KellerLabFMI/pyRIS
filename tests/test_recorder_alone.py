"""The auxiliary recorder and the photometry read their board in a process of its own (auxrec/core.py): what happens if the program with the window is ended by force, or stands still, and
if that process itself ends."""

import csv
import json
import os
import signal
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from test_auxrec import ach, config, read_lvd, until
from test_photometry import config as photometry

from pyris.engine import alone, stackid
from pyris.engine.auxrec import board as board_module
from pyris.engine.auxrec.board import FarLights, apart
from pyris.engine.auxrec.core import Core
from pyris.engine.auxrec.engine import AuxRecEngine
from pyris.engine.auxrec.follower import Follower
from pyris.engine.photometry.engine import PhotometryEngine
from pyris.engine.photometry.lights import Lights

PROGRAM = """
import json, os, sys, time

def main(settings):
    print(os.getpid(), flush=True)  # on Windows the python of a venv is only a starter, with another number
    cfg = json.loads(open(settings, encoding="utf-8").read())
    if "lights" in cfg:
        from pyris.engine.photometry.engine import PhotometryEngine as Engine
    else:
        from pyris.engine.auxrec.engine import AuxRecEngine as Engine
    e = Engine(cfg)
    e.wait_ready()
    e.listen()
    if "lights" in cfg:
        e.lights_on()
    told = ()
    while True:
        now = [e.state, e.current_stack_id(), len(e.recordings), e.board.process.pid]
        if now != told:
            told = now
            print(json.dumps(now), flush=True)
        time.sleep(0.01)

if __name__ == "__main__":
    main(sys.argv[1])
"""


class Program:
    def __init__(self, folder, cfg, env):
        (folder / "program.py").write_text(PROGRAM, encoding="utf-8")
        (folder / "settings.json").write_text(json.dumps(cfg), encoding="utf-8")
        self.p = subprocess.Popen([sys.executable, str(folder / "program.py"), str(folder / "settings.json")], stdout=subprocess.PIPE, text=True, env=env)
        self.pid, self.now = int(self.p.stdout.readline()), ["", None, 0, 0]
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            self.now = json.loads(line)

    def kill(self):
        os.kill(self.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        self.p.wait(10)


@pytest.fixture
def program(tmp_path, monkeypatch):
    monkeypatch.setattr(alone, "FOLDER", tmp_path / "pyris_alone")
    env = {**os.environ, "TMPDIR": str(tmp_path), "TEMP": str(tmp_path), "TMP": str(tmp_path)}
    env.pop(alone.WINDOW, None)
    made = []

    def start(cfg):
        made.append(Program(tmp_path, cfg, env))
        return made[-1]
    yield start
    for p in made:
        p.p.kill()
        alone.stop(p.pid)
        if p.now[3]:
            until(lambda: not alone.alive(p.now[3]), 40)


def slow(cfg, **simulation):
    """At its own speed: there is time to end the program in the middle."""
    cfg["simulation"].update(**{"first_s": 2.0, "high_s": 6.0, "period_s": 60.0, "speed": 1.0, **simulation})
    return cfg


# ------------------------------------------------------------------ the program is ended by force
def test_the_recording_goes_on_to_the_end_of_the_start_signal(program, tmp_path):
    p = program(slow(config(tmp_path)))
    until(lambda: p.now[:2] == ["recording", 1])
    time.sleep(0.3)
    p.kill()
    until(lambda: alone.running(p.pid))
    assert not alone.running(p.pid)[p.pid][0]["light"]
    until(lambda: not alone.alive(p.now[3]))
    head, data = read_lvd(tmp_path / "data" / "S1-T1.lvd")
    assert len(data) == 8000 and np.flatnonzero(data[:, 0] > 2.5).tolist() == list(range(1000, 7000))  # 1 s before, 6 s, 1 s after
    a = ach(tmp_path / "data" / "S1-T1.ach")
    assert a["auxrec.expid"] == '"1"' and a["pyris.samples"] == '"8000"' and a["pyris.samples_trigger_high"] == '"6000"'
    assert "pyRIS ended during this recording" in a["pyris.problems"]
    assert not list((tmp_path / "data").glob("aux_*")) and not alone.running()


def test_the_next_files_of_the_recording_are_there_as_well(program, tmp_path):
    p = program(slow(config(tmp_path), high_s=2.0, period_s=2.5))  # low for 0.5 s: the same recording
    until(lambda: p.now[:2] == ["recording", 1])
    p.kill()
    until(lambda: (tmp_path / "data" / "S1-T3.ach").exists() and (tmp_path / "data" / "S1-T3.ach").stat().st_size)
    alone.stop(p.pid)
    until(lambda: not alone.alive(p.now[3]))
    for n in (1, 2, 3):
        assert len(read_lvd(tmp_path / "data" / f"S1-T{n}.lvd")[1]) == 4000 and ach(tmp_path / "data" / f"S1-T{n}.ach")["auxrec.expid"] == f'"{n}"'
    assert "before the signal went low" in ach(tmp_path / "data" / "S1-T4.ach")["pyris.problems"]


def test_it_can_be_stopped(program, tmp_path):
    p = program(slow(config(tmp_path), high_s=300.0, period_s=400.0))
    until(lambda: p.now[0] == "recording")
    p.kill()
    until(lambda: alone.running(p.pid))
    alone.stop(p.pid)
    until(lambda: not alone.alive(p.now[3]))
    assert 1000 < len(read_lvd(tmp_path / "data" / "S1-T1.lvd")[1]) < 30000


@pytest.mark.parametrize("make", [config, photometry])
def test_without_a_recording_it_ends_at_once(program, tmp_path, make):
    p = program(slow(make(tmp_path), first_s=100.0))
    until(lambda: p.now[0] == "live")
    p.kill()
    until(lambda: not alone.alive(p.now[3]), 5)
    assert not alone.running(p.pid) and not list((tmp_path / "data").glob("*"))


def test_the_photometry_goes_on_with_its_lights(program, tmp_path):
    p = program(slow(photometry(tmp_path), first_s=3.0))
    until(lambda: p.now[:2] == ["recording", 1])
    p.kill()
    until(lambda: alone.running(p.pid))
    assert alone.running(p.pid)[p.pid][0]["light"]  # the lasers stay on until then: guard.py
    until(lambda: not alone.alive(p.now[3]))
    rows = list(csv.DictReader((tmp_path / "data" / "S1-T1_photometry.csv").open()))
    for name in ("405 nm", "561 nm"):
        t = np.array([float(r["time_s"]) for r in rows if r["light"] == name])
        assert t[-1] > 7.9 and np.allclose(np.diff(t), 0.030, atol=0.0011)
    a = ach(tmp_path / "data" / "S1-T1.ach")
    assert a["pyris.photometry.light1"] == '"561 nm"' and a["pyris.photometry.file"] == '"S1-T1_photometry.csv"' and "lights were off" not in a["pyris.problems"]


# ------------------------------------------------------------------ this program goes on
@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(alone, "FOLDER", tmp_path / "pyris_alone")
    made = []

    def make(cls, cfg):
        made.append(cls(cfg))
        made[-1].wait_ready()
        return made[-1]
    yield make
    for e in made:
        e.shutdown()


def test_a_program_that_stands_still_loses_nothing_of_the_file(run, tmp_path, monkeypatch):
    monkeypatch.setattr(board_module, "SHARED_S", 0.5)
    e = run(AuxRecEngine, slow(config(tmp_path), first_s=1.5, high_s=4.0))
    feed, still = e.training.feed, threading.Event()

    def hangs(block):
        if e.saved_s > 1 and not still.is_set():
            still.set()
            time.sleep(1.5)
        feed(block)
    e.training.feed, e.WAITS_S = hangs, (0.0,) * 3
    e.listen()
    until(lambda: e.recordings)
    assert still.is_set() and not e.recordings[0]["problems"] and e.recordings[0]["seconds"] == 6
    assert np.count_nonzero(read_lvd(tmp_path / "data" / "S1-T1.lvd")[1][:, 0] > 2.5) == 4000
    assert any("stimulation and training have ended. The recording goes on" in text for *_, text in e.log)
    until(lambda: any("Listening again" in text for *_, text in e.log) and e.listening)


def test_a_process_that_ends_is_started_again(run, tmp_path):
    e = run(AuxRecEngine, slow(config(tmp_path), high_s=2.0, period_s=4.0))
    e.listen()
    until(lambda: e.saved_s > 1.2)
    e.board.process.kill()
    until(lambda: e.recordings)
    r = e.recordings[0]
    assert r["seconds"] > 1.2 and "incomplete" in r["problems"][0] and len(read_lvd(tmp_path / "data" / f"{r['base']}.lvd")[1]) == round(r["seconds"] * 1000)
    until(lambda: len(e.recordings) >= 2)
    assert not e.recordings[1]["problems"] and e.listening


def test_lights_go_off_if_the_process_ends(run, tmp_path, monkeypatch):
    made = []
    from pyris.engine.photometry import lights
    close = lights.Lights.close
    monkeypatch.setattr(lights.Lights, "close", lambda self: (made.append("closed"), close(self)))
    e = run(PhotometryEngine, slow(photometry(tmp_path), first_s=100.0))
    e.listen()
    e.lights_on()
    assert e.lights.is_on and not made
    e.board.process.kill()
    until(lambda: not e.lights.is_on)
    assert made  # they were opened and closed here, which leaves them dark
    until(lambda: any("Switch them on again" in text for *_, text in e.log) and e.listening)
    e.lights_on()
    assert e.lights.is_on and e.lights.ready
    e.stop()
    until(lambda: not e.lights.is_on)


def test_lights_that_are_refused_say_why(run, tmp_path):
    cfg = photometry(tmp_path)
    cfg["lights"][1].update(device="obis-561", max_power_mw=500)
    e = run(PhotometryEngine, cfg)
    assert e.lights.limit("405 nm") is None and e.lights.limit("561 nm") == 50
    e.listen()
    with pytest.raises(ValueError, match="Enter a power for 561 nm"):
        e.lights_on()
    cfg["photometry"]["power_mw"] = {"561 nm": 51}
    with pytest.raises(ValueError, match="outside"):
        e.lights_on()
    assert not e.lights.is_on
    cfg["photometry"]["power_mw"] = {"561 nm": 20}
    e.lights_on()
    assert e.lights.is_on
    c = e.shutdown()
    assert c.items[0].text == "All off" and not c.failed and not e.lights.is_on


# ------------------------------------------------------------------ parts
def test_a_board_that_only_one_program_can_open_stays_here(tmp_path):
    cfg = config(tmp_path)
    assert apart(cfg)
    cfg["hardware"].update(analog_in="labjack", valves="none")
    assert apart(cfg)
    cfg["hardware"]["valves"] = "labjack"
    assert not apart(cfg)
    cfg["hardware"]["analog_in"] = "ni"
    assert apart(cfg)


def test_another_follower_goes_on_with_the_numbers(tmp_path):
    file = tmp_path / "now.json"
    stackid.write_current(file, "S1-T1", "rig", [1])
    first = Follower(lambda: stackid.read_current(file))
    first.look_before()
    stackid.write_current(file, "S1-T7", "rig", [7])
    assert (look := first.rise(False)).done.wait(5) and look.number == 7
    state = json.loads(json.dumps(first.state()))
    second = Follower(lambda: stackid.read_current(file))
    second.resume(state, next_file=False)
    assert (look := second.rise(True)).done.wait(5) and look.number == 7
    stackid.write_current(file, "S1-T7", "rig", [7, 8])
    third = Follower(lambda: stackid.read_current(file))
    third.resume(state, next_file=True)
    assert (look := third.rise(True)).done.wait(5) and look.number == 8




def test_a_start_that_fails_leaves_nothing_running(run, tmp_path):
    e = run(AuxRecEngine, slow(config(tmp_path), first_s=100.0))
    begins, e.stim.listen = e.stim.listen, lambda: 1 / 0
    with pytest.raises(ZeroDivisionError):
        e.listen()
    assert e.board._head[1] and not e.listening  # it has stopped reading
    e.stim.listen = begins
    e.listen()
    assert e.listening


def test_lights_that_do_not_come_back_do_not_keep_the_recorder(run, tmp_path):
    e = run(PhotometryEngine, slow(photometry(tmp_path), first_s=100.0))
    e.listen()
    e.lights.open = lambda: 1 / 0
    e.board.process.kill()
    until(lambda: any("Listening again" in text for *_, text in e.log) and e.listening)
    assert any("The lights cannot be used" in text for *_, text in e.log) and not e.lights.is_on


def test_lights_that_come_late_are_told_by_the_process(tmp_path):
    """The lasers are in the process, so what the window says about them has to come from there."""
    from pyris.drivers.laser.simulated import SimulatedLaser
    lights = Lights(photometry(tmp_path))
    name = lights.entries()[0]["name"]
    lights.lasers[name] = laser = SimulatedLaser({"laser": {"max_power_mw": 10.0}})
    core = Core(lights.cfg, lambda *message: None, None, None, lights)
    for seconds, late in ((0.0, []), (10.0, [name])):  # 10 s: as a Coherent OBIS
        laser.START_S = seconds
        _, now = core.light("entries", {})
        far = FarLights(lights.cfg, SimpleNamespace(ask=lambda *a, answer=now, **k: (None, answer), gone=False))
        far._do("check")
        assert far.late == late
