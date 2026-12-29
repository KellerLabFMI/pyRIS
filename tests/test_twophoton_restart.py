"""A time series in several files, each of them a scan of its own (scanner.restart_for_each_file), so that others make a file for each, too."""

import json
import time
import types
from pathlib import Path

import numpy as np
import pytest

from pyris.engine.auxrec.follower import Follower
from pyris.engine.twophoton import worker
from pyris.engine.twophoton.binfile import BinReader, read_ini
from pyris.engine.twophoton.devices import WORLD
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.scan import make_plan
from test_twophoton_faults import make


class Rig:
    """Scanner and digitizer of a Run: every image has its number in the scan and the number of the scan in it."""

    def __init__(self, cfg, plan, lost=()):
        self.cfg, self.plan, self.lost = cfg, plan, set(lost)  # lost: (scan, frame)
        self.did, self.scan, self.refuse, self.offset = [], -1, [], None
        self.scanner = types.SimpleNamespace(cfg=cfg, problem="", clock_mhz=None, go=lambda: None, start=self.begin, stop=lambda: self.did.append("shut"),
                                             set_shutter=lambda on: self.did.append("light" if on else "shut"))
        self.digitizer = types.SimpleNamespace(read=self.read, waiting=lambda: 0, start=lambda p: None, stop=lambda: self.did.append("card off"),
                                               set_line_offset=lambda n: setattr(self, "offset", n))

    def begin(self, plan, pulses):
        if self.refuse and self.refuse.pop(0):
            raise RuntimeError("the board is busy.")
        self.scan, self.n = self.scan + 1, 0
        self.did.append("scan")

    def read(self, timeout):
        while (self.scan, self.n) in self.lost:
            self.n += 1
        self.n += 1
        return self.n - 1, np.full((2, *self.plan.shape), 1000 * self.scan + self.n - 1, np.int16)


@pytest.fixture
def run_of(tmp_path, monkeypatch):
    monkeypatch.setattr(worker.Run, "REST_S", 0.05)

    def begin(sizes, known, lost=(), refuse=(), average=1):
        cfg, told, saved = make(tmp_path), [], []
        cfg["digitizer"]["dark_ms"] = 60
        if average > 1:
            cfg["averaging"]["frames"] = True
            cfg["acquisition"]["frame_average"] = average
        plan = make_plan(cfg)
        assert plan.frame_average == average
        rig = Rig(cfg, plan, lost)
        run = worker.Run({"run": 1, "plan": plan, "rounds": sum(sizes), "sizes": sizes, "restarts": True, "segment": {"number": 0, "rounds": sum(sizes)}},
                         rig.scanner, rig.digitizer, [], lambda kind, data: told.append((kind, data)))
        run.writer.put = lambda frame, note=None: saved.append(None if frame is None else int(frame[0, 0, 0]))
        run.writer.add = lambda part: None
        run.display.offer = lambda *a: None
        for unit in known:
            run.add({"unit": unit})
        rig.refuse = list(refuse)
        run.start()
        return run, rig, told, saved
    return begin


def to_the_end(run):
    end = time.monotonic() + 10
    while not run.ended:
        assert time.monotonic() < end
        run.step()
    run.stop()


def test_a_scan_for_each_file(run_of):
    run, rig, told, saved = run_of([4, 4, 2], [1, 2])
    run.set_line_offset(7)
    to_the_end(run)
    assert saved == [0, 1, 2, 3, 1000, 1001, 1002, 1003, 2000, 2001]
    assert rig.did[:8] == ["scan", "light", "shut", "card off", "scan", "light", "shut", "card off"] and rig.did.count("light") == 3
    assert [d["unit"] for k, d in told if k == "between"] == [1, 2] and rig.offset == 7
    assert [(d["unit"], d["dark"]) for k, d in told if k == "light"] == [(0, 2), (1, 2), (2, 2)]


def test_mean_of_frames_begins_anew_with_each_file(run_of):
    run, _, _, saved = run_of([2, 2], [1], average=3)
    to_the_end(run)
    assert saved == [1, 4, 1001, 1004]


def test_lost_frames_stay_in_their_file(run_of):
    run, _, _, saved = run_of([4, 4], [1], lost=[(0, 1), (0, 3), (0, 4), (1, 0)])
    to_the_end(run)
    assert saved == [0, None, 2, None, None, 1001, 1002, 1003]


def test_without_a_stack_id_the_scan_goes_on(run_of):
    """The images of one file are never interrupted. What is said too late does not reach the writer."""
    run, rig, told, saved = run_of([4, 4, 2], [2])
    while run.next < 5:
        run.step()
    run.writer.add = lambda part: pytest.fail("too late")
    run.add({"unit": 1})
    to_the_end(run)
    assert saved == [*range(8), 1000, 1001] and rig.did.count("scan") == 2 and [d["unit"] for k, d in told if k == "between"] == [2]


def test_one_refused_start_does_not_end_the_recording(run_of):
    run, _, told, saved = run_of([3, 3], [1], refuse=[False, True])
    to_the_end(run)
    assert saved == [0, 1, 2, 1000, 1001, 1002] and sum(k == "note" for k, _ in told) == 1


def test_a_start_that_is_refused_twice_does(run_of):
    run, *_ = run_of([3, 3], [1], refuse=[False, True, True])
    with pytest.raises(RuntimeError, match="busy"):
        to_the_end(run)
    run.stop()


def test_stop_between_two_files(run_of):
    """The shutter does not open once more."""
    run, rig, *_ = run_of([3, 3], [1])
    while run.begins_at is None:
        run.step()
    run.stop()
    assert rig.did.count("light") == 1 and rig.did[-2:] == ["shut", "card off"]


@pytest.fixture
def engine(tmp_path):
    cfg = make(tmp_path)
    assert cfg["scanner"]["restart_for_each_file"]  # this setup has it
    cfg["digitizer"]["dark_ms"] = 60
    cfg["acquisition"]["duration_s"] = 0.5
    cfg["storage"]["max_file_min"] = 0.2 / 60
    e = TwoPhotonEngine(cfg)
    e.wait_ready()
    yield e
    e.shutdown()


def signal_of(e):
    """Records until the end. [(time, is the shutter open)] at each change of it, and the numbers that a listener finds for its rises."""
    follower, looks, changes = Follower(e.read_leader), [], [(time.monotonic(), False)]
    follower.look_before()
    e.start_recording()
    end = time.monotonic() + 30
    while e.state != "idle":
        assert time.monotonic() < end, e.log
        e.poll()
        if (is_open := bool(e.world[WORLD.index("shutter")])) != changes[-1][1]:
            now = time.monotonic()
            if is_open:
                looks.append(follower.rise(len(changes) > 1 and now - changes[-1][0] < 1.0))
            else:
                looks[-1].fell.set()
            changes.append((now, is_open))
        time.sleep(0.002)
    for look in looks:
        look.done.wait(5)
    return changes, [look.number for look in looks]


def test_the_auxiliary_recorder_gets_one_file_for_each(engine):
    e = engine
    changes, numbers = signal_of(e)
    details = sorted((json.loads(p.read_text(encoding="utf-8")) for p in Path(e.cfg["save_folder"]).glob("*_acq.json")), key=lambda m: m["stack_id"])
    assert len(details) == 3 and not any(m["result"]["problems"] for m in details)
    assert numbers == [m["stack_id"] for m in details]
    assert [up[0] - down[0] > 1.1 for down, up in zip(changes[2::2], changes[3::2])] == [True, True]
    assert [m["frames_per_channel"] for m in details] == [BinReader(m["files"]["ch525"]).total for m in details]
    assert all(m["recording"]["scan_of_its_own"] and m["recording"]["dark_at_start"] >= 1 for m in details)
    begin = [read_ini(m["files"]["ch525"].replace(".bin", ".ini"))["time"] for m in details]
    assert len(set(begin)) == 3  # with the pause, not as if one file followed the other at once


def test_a_z_series_and_opto_pulses_have_no_pause(engine):
    e = engine
    plan = types.SimpleNamespace(uses_z=True, files=[1, 2], pulses=None)
    assert not e.restarts(e.cfg, plan)
    plan.uses_z = False
    assert e.restarts(e.cfg, plan)
    plan.pulses = object()
    assert not e.restarts(e.cfg, plan)
