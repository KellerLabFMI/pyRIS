"""What goes wrong during a two-photon scan: the light goes off, what was recorded is described, and the program goes on."""

import gc
import json
import math
import multiprocessing as mp
import os
import queue
import signal
import sys
import threading
import time
import types
from pathlib import Path

import numpy as np
import pytest

from pyris import drivers, rigs
from pyris.drivers.digitizer.simulated import SimulatedDigitizer
from pyris.engine import alone
from pyris.engine.config import load_config, shipped
from pyris.engine.twophoton import worker
from pyris.engine.twophoton.binfile import BinReader
from pyris.engine.twophoton.devices import WORLD
from pyris.engine.twophoton.engine import TwoPhotonEngine
from pyris.engine.twophoton.link import Link
from pyris.engine.opto import OptoPlan, StimEvent
from pyris.engine.twophoton.opto import make_pulses
from pyris.engine.twophoton.scan import make_plan


def make(tmp_path, **simulation):
    folder = tmp_path / "rig2-2p"
    folder.mkdir()
    (folder / "rig.yaml").write_text(shipped(rigs.RIG_FOLDER / "rig2-2p" / "rig.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    cfg = load_config(folder / "rig.yaml")
    cfg.update(_simulate=True, save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0,
               lost_frames_folder=str(tmp_path / "lost"), records_folder=str(tmp_path / "records"))
    cfg["simulation"].update(simulation)
    cfg["acquisition"].update(roi=[200, 100, 128, 80], duration_s=20)
    cfg["scan"]["regions"] = True  # the setups themselves image the full field only: test_twophoton_full_field.py
    cfg["hardware"]["opto_from"] = "imaging"  # the setup itself has it on the auxiliary board: test_twophoton_opto.py
    cfg["scan"]["resonance_hz"] = 8000
    cfg["storage"]["save_details"] = True
    cfg["stage"]["shared_line"] = False
    cfg["simulation"]["stage_taken"] = True
    return cfg


@pytest.fixture
def start(tmp_path):
    engines = []

    def begin(**simulation):
        e = TwoPhotonEngine(make(tmp_path, **simulation))
        engines.append(e)
        e.wait_ready()
        return e
    yield begin
    for e in engines:
        e.shutdown()


def until(done, e=None, seconds=15):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, e and e.log
        if e is not None:
            e.poll()
        time.sleep(0.005)


def world(e, name):
    return e.world[WORLD.index(name)]


def details(e):
    file, = Path(e.cfg["save_folder"]).glob("*_acq.json")
    return json.loads(file.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------- the acquisition process
def test_no_images_any_more(start):
    e = start(stops_at_frame=40)
    e.cfg["scanner"]["no_frames_s"] = 3.0
    e.start_recording()
    until(lambda: world(e, "shutter"), e)
    r = e.wait_idle(15)
    assert r["frames"] == 40 and any("no image came for 3 s" in p for p in r["problems"]) and not world(e, "shutter")
    assert details(e)["result"]["channels"]["ch525"]["written"] == 40


def test_closing_does_not_wait_for_images_that_nobody_reads(start):
    """Those that a job of the stage has asked for, which was then cancelled."""
    e = start()
    e.start_live()
    until(lambda: e.state == "live" and e.progress.get("rate_hz", 1), e)
    for number in range(3):
        e.commands.put(("grab", {"number": number, "frames": 2, "layer": 0, "skip": 0}))
        time.sleep(0.5)  # one after the other
    assert not e._steps.empty()
    began = time.monotonic()
    c = e.shutdown()
    assert not c.failed and time.monotonic() - began < 9


def test_acquisition_process_dies(start):
    e = start()
    e.set_laser_shutter(True)
    e.start_recording()
    until(lambda: e.progress.get("saved", 0) > 60, e)
    e.process.kill()
    r = e.wait_idle(15)
    m = details(e)
    n = m["result"]["channels"]["ch525"]["written"]
    on_disk = [BinReader(m["files"][k]).total for k in m["result"]["channels"]]
    # it may end between the two files of a frame: only frames that all channels have count
    assert n > 30 and r["frames"] == n == min(on_disk) and max(on_disk) <= n + 1 and any("process ended" in p for p in r["problems"])
    until(lambda: not world(e, "shutter") and not world(e, "beam"), e)
    with pytest.raises(RuntimeError, match="not connected"):
        e.start_live()


@pytest.mark.skipif(not hasattr(signal, "SIGSTOP"), reason="a process cannot be made to hang here")
@pytest.mark.parametrize("stop", [False, True])
def test_acquisition_process_hangs_with_the_shutter_open(start, monkeypatch, stop):
    e = start()
    monkeypatch.setattr(e, "HANGS_S", (30, 1) if stop else (2, 30))
    e.set_laser_shutter(True)
    e.start_recording()
    until(lambda: e.progress.get("saved", 0) > 60, e)
    os.kill(e.process.pid, signal.SIGSTOP)
    if stop:
        e.stop()
    r = e.wait_idle(15)
    assert r["frames"] > 30 and any("process ended" in p for p in r["problems"])
    until(lambda: not world(e, "shutter") and not world(e, "beam"), e)


def test_lost_frames_are_known_after_the_process_died(start, tmp_path):
    e = start(lose_frames=[10, 11])
    e.start_recording()
    until(lambda: e.progress.get("saved", 0) > 60, e)
    e.process.kill()
    r = e.wait_idle(15)
    m = details(e)
    rows = (tmp_path / "records" / "0" / f"{m['base']}_ch610_frames.csv").read_text().splitlines()[1:]
    assert len(rows) == r["frames"] and [i for i, x in enumerate(rows) if x.endswith("blank")] == [10, 11]
    assert r["lost"] == 2 and r["lost_in"] == {m["base"]: 2} and not list((tmp_path / "lost").iterdir())


def test_program_dies(tmp_path, monkeypatch):
    """The acquisition process is then alone, and has to close the shutter by itself."""
    alive = [True]
    monkeypatch.setattr(alone.Alone, "look", lambda self: not alive[0])
    monkeypatch.setattr(worker, "_high_priority", lambda: None)
    cfg, w = make(tmp_path), [0.0] * len(WORLD)
    commands, status, steps = mp.Queue(), mp.Queue(), mp.Queue()
    t = threading.Thread(target=worker.scan_worker, args=(cfg, commands, status, steps, [], 0, w), daemon=True)
    t.start()
    commands.put(("start", {"run": 1, "plan": make_plan(cfg)}))
    until(lambda: w[WORLD.index("shutter")])
    alive[0] = False
    t.join(timeout=5)
    assert not t.is_alive() and not w[WORLD.index("shutter")]


def test_the_screen_fails_but_not_the_recording(tmp_path):
    cfg = make(tmp_path)
    told = []
    scanner = types.SimpleNamespace(cfg=cfg, problem="", start=lambda *a: None, set_shutter=lambda on: None, stop=lambda: None, go=lambda: None, clock_mhz=None)
    plan = make_plan(cfg)
    frames = iter(range(5))
    digitizer = types.SimpleNamespace(read=lambda t: (next(frames), np.zeros((2, *plan.shape), np.int16)), waiting=lambda: 0,
                                      set_line_offset=lambda n: None, start=lambda p: None, stop=lambda: None)
    run = worker.Run({"run": 1, "plan": plan}, scanner, digitizer, [], lambda kind, data: told.append(kind))

    def broken(*_):
        raise MemoryError
    run.display.frame = broken
    run.start()
    for _ in range(5):
        run.step()
    until(lambda: "display_failed" in told)
    run.stop()
    assert run.next == 5 and told.count("display_failed") == 1


@pytest.mark.parametrize("recording", [False, True])
@pytest.mark.parametrize("layers, lost, late", [(1, (), False), (3, (), False), (1, (-1, 0, 1), False), (1, (), True)])
def test_light_only_once_frames_come(tmp_path, recording, layers, lost, late):
    """Without line pulses the beam stands on one line. In a live view the dark frames do not count, and the opto pulses are moved with them. A recording has every
    frame from the first movement of the galvo on, which is where the images begin for those who record the galvo."""
    cfg, order, told, shown, saved = make(tmp_path), [], {}, [], []
    cfg["digitizer"]["dark_ms"] = 60
    cfg["acquisition"].update(layers=layers, roi=[200, 100, 128, 200])
    cfg["hardware"]["opto"] = True
    plan = make_plan(cfg)
    pulses, errors, _ = make_pulses(OptoPlan(events=[StimEvent(targets=[], start_s=0.5, pulse_ms=10, n_pulses=1)]), cfg, plan.line_rate_hz)
    assert not errors
    dark = math.ceil(0.06 * plan.rate_hz) * layers
    assert dark % layers == 0 and dark / plan.frame_rate_hz >= 0.06
    numbers = iter([None, None, *(i for i in range(dark + 7) if i - dark not in lost)])

    def read(timeout):
        i = next(numbers)
        order.append(i)
        return None if i is None else (i, np.full((2, *plan.shape), i, np.int16))
    armed = {}
    scanner = types.SimpleNamespace(cfg=cfg, problem="", start=lambda p, pulses: armed.update(p=pulses), stop=lambda: None,
                                    set_shutter=lambda on: order.append("light"), go=lambda: None, clock_mhz=None)
    digitizer = types.SimpleNamespace(read=read, waiting=lambda: dark if late and len(order) <= 5 else 0,
                                      set_line_offset=lambda n: None, start=lambda p: order.append("card"), stop=lambda: None)
    wanted = 2 * layers if recording else 0
    run = worker.Run({"run": 1, "plan": plan, "pulses": pulses, **({"rounds": 2, "sizes": [wanted], "segment": {"number": 0, "rounds": 2}} if recording else {})},
                     scanner, digitizer, [], lambda kind, data: told.update({kind: data}))
    if recording:
        run.writer.put = lambda frame, note=None: saved.append(None if frame is None else int(frame[0, 0, 0]))
    run.display.offer = lambda i, frame, *waiting: shown.append((i, int(frame[0, 0, 0])))
    run.start()
    assert order[:5] == ["card", None, None, 0, "light"] and not shown
    while run.next < (dark + 5 if recording else 5):
        run.step()
    run.stop()
    assert "error" not in told  # which would end the recording
    if recording:
        begun = (2 + (dark if late else 0) + layers - 1) // layers
        assert saved == list(range(wanted)) and armed["p"] is pulses and "problem" not in told
        assert shown[0] == (begun * layers, begun * layers) and told["light"] == {"run": 1, "unit": 0, "dark": begun}
    else:
        assert shown == [(i, i + dark) for i in range(5) if i not in lost] and ("problem" in told) == late
        assert (armed["p"].on - pulses.on).tolist() == [dark * plan.roi[3]] and armed["p"].lines == pulses.lines + dark * plan.roi[3]


def test_reference_counts_the_lost_frames_of_its_layer(tmp_path):
    cfg = make(tmp_path)
    cfg["acquisition"].update(layers=2, roi=None)
    plan, told = make_plan(cfg), {}
    w = worker.Writer(plan, lambda kind, data: told.update({kind: data}))
    w.parts.put({"index": 0, "frames": 8, "lost_file": str(tmp_path / "lost.txt"), "records": str(tmp_path), "mean_of": (0, 8), "bin": [str(tmp_path / f"{c}.bin") for c in "ab"],
                 "ini": [{"path": str(tmp_path / f"{c}.ini"), "values": {}, "time_now": False} for c in "ab"], "channels": [0, 1]})
    for i in range(8):
        w.put(None if i in (2, 4) else np.full((2, *plan.shape), 10 * (1 + i % 2), np.int16))  # both of the first layer
    w.finish()
    assert told["part_done"]["lost"] == 2 and (told["part_done"]["mean"][0] == 10).all() and (told["part_done"]["mean"][1] == 20).all()


def test_slow_disk_loses_nothing_and_the_screen_waits(tmp_path, monkeypatch):
    """Stop comes, and the program is closed, while most frames still wait in memory."""
    write, gc_on = worker.BinWriter.write, []

    def slow(self, frame):
        gc_on.append(gc.isenabled())
        time.sleep(0.01)
        write(self, frame)
    monkeypatch.setattr(worker.BinWriter, "write", slow)
    monkeypatch.setattr(worker, "_high_priority", lambda: None)
    cfg, w = make(tmp_path), [0.0] * len(WORLD)
    cfg["simulation"]["noise"] = 1  # the frames are made once more below
    plan, n = make_plan(cfg), 150  # they come in 0.75 s, writing takes 3 s
    commands, status, steps = queue.Queue(), queue.Queue(), queue.Queue()
    part = {"index": 0, "frames": n, "lost_file": str(tmp_path / "lost.txt"), "records": str(tmp_path), "mean_of": (0, n), "bin": [str(tmp_path / f"{c}.bin") for c in "ab"],
            "ini": [{"path": str(tmp_path / f"{c}.ini"), "values": {}, "time_now": False} for c in "ab"], "channels": [0, 1]}
    commands.put(("start", {"run": 1, "plan": plan, "rounds": n, "part": part,
                            "segment": {"number": 0, "rounds": n, "skip": 0, "not_before": 0}}))
    read = SimulatedDigitizer.read

    def read_then_quit(self, *a):
        got = read(self, *a)
        if got is not None and got[0] == n - 1:  # the program is closed as soon as the last frame is there
            commands.put(("quit",))
        return got
    monkeypatch.setattr(SimulatedDigitizer, "read", read_then_quit)
    worker.scan_worker(cfg, commands, status, steps, [], 0, w)
    told = [(kind, data) for _, kind, data in status.queue]
    progress = [d for kind, d in told if kind == "progress"]
    assert max(d["queue"] for d in progress) > 50 and any(d["behind"] for d in progress)
    assert len({d["saved"] for d in progress}) > 4 and not [d for kind, d in told if kind == "error"]
    a = BinReader(tmp_path / "a.bin")
    assert a.total == n and dict(told)["run_done"]["saved"] == n and dict(told)["run_done"]["max_waiting"] > 50
    again = drivers.connect(cfg, "digitizer", world=w)[0]  # what the digitizer gave, once more
    again.start(plan)
    w[:] = [0.0] * len(WORLD)
    w[WORLD.index("shutter")] = 1
    assert all(np.array_equal(a.frame(i), again._frame(i)[0]) for i in range(0, n, 10))
    assert not any(gc_on) and gc.isenabled()


def test_a_value_that_the_card_refuses_does_not_end_a_recording(tmp_path, monkeypatch):
    def refuse(self, samples):
        if self.n_read:
            raise ValueError("The line offset has to leave the first pixel in its line.")
    monkeypatch.setattr(worker, "_high_priority", lambda: None)
    monkeypatch.setattr(SimulatedDigitizer, "n_read", 0, raising=False)
    monkeypatch.setattr(SimulatedDigitizer, "set_line_offset", refuse)
    cfg, w = make(tmp_path), [0.0] * len(WORLD)
    plan, n = make_plan(cfg), 60
    commands, status, steps = queue.Queue(), queue.Queue(), queue.Queue()
    commands.put(("start", {"run": 1, "plan": plan, "rounds": n, "segment": {"number": 0, "rounds": n, "skip": 0, "not_before": 0},
                            "part": {"index": 0, "frames": n, "lost_file": str(tmp_path / "lost.txt"), "records": str(tmp_path), "mean_of": (0, n), "bin": [str(tmp_path / "a.bin")],
                                     "ini": [{"path": str(tmp_path / "a.ini"), "values": {}, "time_now": False}], "channels": [0]}}))
    read = SimulatedDigitizer.read

    def read_then_change(self, *a):
        got = read(self, *a)
        if got is not None:
            self.n_read = 1
            if got[0] in (10, n - 1):
                commands.put(("line_offset", 1000) if got[0] == 10 else ("quit",))
        return got
    monkeypatch.setattr(SimulatedDigitizer, "read", read_then_change)
    worker.scan_worker(cfg, commands, status, steps, [], 0, w)
    told = [(kind, data) for _, kind, data in status.queue]
    assert dict(told)["run_done"]["saved"] == n == BinReader(tmp_path / "a.bin").total
    assert not [d for kind, d in told if kind == "error"] and any("line offset" in d and "goes on" in d for kind, d in told if kind == "note")


def test_the_loop_does_not_wait_for_the_screen(tmp_path):
    plan = make_plan(make(tmp_path))
    d = worker.Display(plan, [])
    d.frame = lambda i, frame: time.sleep(0.05)
    d.start()
    frame, start = np.zeros((2, *plan.shape), np.int16), time.perf_counter()
    for i in range(300):
        d.offer(i, frame, 0)
    assert time.perf_counter() - start < 0.1 and len(d._todo) <= d.ROOM + 1
    d.offer(300, frame, 0, round(0.6 * plan.frame_rate_hz))  # frames wait: pause, then half the rate
    assert d.paused and d.share == 0.5
    d.close()


def test_the_screen_pauses_only_while_frames_really_wait(tmp_path, monkeypatch):
    plan, now, told = make_plan(make(tmp_path)), [100.0], []
    monkeypatch.setattr(worker.time, "perf_counter", lambda: now[0])
    d = worker.Display(plan, [], was_paused=told.append)
    late = round(0.6 * plan.frame_rate_hz)

    def offer(unwritten, after=0.0):
        now[0] += after
        d._todo.clear()
        d.offer(0, None, 0, unwritten)
        return len(d._todo) == 1
    assert offer(round(0.2 * plan.frame_rate_hz)) and not d.paused  # a hiccup of the disk
    assert not offer(late) and d.paused and not offer(0, 0.4) and offer(0, 0.2) and not d.paused
    assert told[0]["what"] == "images" and told[0]["unwritten"] == late and told[0]["seconds"] == pytest.approx(0.6)
    assert not offer(late, 1) and not offer(0, 0.9) and offer(0, 0.2)  # again so soon: twice as long
    for _ in range(5):
        offer(late, 1)
        offer(0, 6)
    assert d._hold_s == d.LONGEST_HOLD_S and d.slowed == len(told) == 7
    assert not offer(late, 60) and offer(0, 0.6)  # a long time later: short again
    offer(late, 1)
    d.close()
    assert len(told) == 9  # also the one that lasts until the end


def test_the_traces_give_way_before_the_images(tmp_path, monkeypatch):
    from pyris.engine.playback import Region
    plan, now, told, shown = make_plan(make(tmp_path)), [100.0], [], []
    monkeypatch.setattr(worker.time, "perf_counter", lambda: now[0])
    wanted = types.SimpleNamespace(wanted=False, offer=lambda *a: None)
    d = worker.Display(plan, [types.SimpleNamespace(put=lambda *a: shown.append(a[1]))] * plan.channels, was_paused=told.append, quick=wanted)
    d.set({"regions": [Region("R1", "rect", 30, 30, width=10, height=10)], "key": 1})
    frame, n = np.ones((plan.channels, *plan.shape), np.int16), [0]

    def offer(unwritten=0, after=0.2, lag=0):
        """(traces, images) that this frame gives."""
        now[0] += after
        d._todo.extend([None] * lag)
        d.offer(n[0], frame, 0, unwritten)
        todo = [x for x in d._todo if x is not None]
        d._todo.clear()
        shown.clear()
        for x in todo:
            d.frame(*x)
        n[0] += 1
        return sum(map(len, d.take_traces().values())), bool(shown)
    some, many = round(0.3 * plan.frame_rate_hz), round(0.6 * plan.frame_rate_hz)
    assert offer() == (1, True)
    assert offer(some) == (0, True)  # the traces first
    assert offer(many) == (0, False) and offer(0, 0.4) == (0, False)  # then the images
    assert offer(0, 0.2) == (0, True) and offer(0, 1) == (1, True)  # and they come back in the other order
    assert [t["what"] for t in told] == ["images", "traces"] and told[1]["unwritten"] == many
    assert offer(lag=d.TRACES_LATE + 1) == (0, True) and offer(0, 1.1) == (1, True)  # this thread itself is late
    read = []
    wanted.wanted, wanted.offer = True, lambda key, came, row: read.append(row)
    assert offer(some) == (0, True) and len(read) == 1  # a trigger waits for them
    d.close()
    assert len(told) == 4 and not d.paused


# ---------------------------------------------------------------------- devices
def test_device_that_falls_silent_is_let_go_and_can_come_back(monkeypatch):
    monkeypatch.setattr(Link, "LOST_S", 0.1)
    silent, closed = [False], []

    def read(_driver):
        if silent[0]:
            raise RuntimeError("no answer")
        return {"x": 1}
    link = Link("Stage", lambda: types.SimpleNamespace(label="stage", close=lambda: closed.append(1)), read, 0.01)
    try:
        until(lambda: link.connected)
        silent[0] = True
        until(lambda: not link.connected)
        assert link.answered and link.state == {} and closed == [1] and "does not answer any more" in link.take_errors()[0]
        with pytest.raises(RuntimeError, match="not connected"):
            link.do(lambda d: 1, quiet=True).result(timeout=2)
        silent[0] = False
        link.reopen()
        until(lambda: link.connected)
        assert link.state == {"x": 1} and not link.error
    finally:
        link.close()


def test_connecting_again_leaves_the_others_as_they_are(start):
    e = start(not_connected=["stage"])
    e.set_gain(0, 33)
    until(lambda: e.links["detector"].state["gain"][0] == 33, e)
    e.connect_devices()
    e.wait_ready()
    time.sleep(0.3)
    assert e.links["detector"].state["gain"][0] == 33 and not e.links["stage"].connected


def test_opto_laser_without_an_answer_uses_no_stack_id(start, tmp_path):
    e = start()
    e.opto_plan = OptoPlan(events=[StimEvent(1.0, [], power_mw=5.0)])
    laser = e.links["laser"].driver

    def fails(_on):
        laser.set_emission = type(laser).set_emission.__get__(laser)
        raise RuntimeError("no answer")
    laser.set_emission = fails
    with pytest.raises(RuntimeError, match="Opto laser: no answer"):
        e.start_recording()
    assert e.state == "idle" and e.job is None and not list(Path(tmp_path).glob("ids/**/*.*"))
    time.sleep(0.2)
    assert not laser.emission


def test_light_limit_holds_while_the_laser_tunes(start):
    e = start()
    until(lambda: e.wavelength_nm, e)
    with pytest.raises(ValueError, match="outside"):
        e.set_wavelength(2000)
    e.cfg["power"].update(mw_at_full={800: 100, 860: 400, 930: 100, 1000: 200}, max_power_mw=50)
    e.set_power(20)  # 20 mW
    until(lambda: e.links["power"].state["percent"] == 20, e)
    with pytest.raises(ValueError, match="80.0 mW at 860"):  # on its way to 800 nm
        e.set_wavelength(800)
    e.set_wavelength(1000)
    with pytest.raises(ValueError, match="mW at 1000"):  # it is not there yet
        e.set_power(40)
    until(lambda: abs(e.wavelength_nm - 1000) < 1, e)


# ---------------------------------------------------------------------- stage
def test_z_series_comes_from_above_and_ends_where_it_began(start):
    e = start(stage_um_per_s=300.0)
    e.cfg["acquisition"]["type"] = "time_z"
    e.cfg["zseries"].update(start_um=160.0, stop_um=180.0, step_um=10.0, frames=3, repeats=2, interval_s=0, order="stacks", go_back=True)
    way, move = [], e._move_and_wait
    e._move_and_wait = lambda target, cancelled: way.append(target["z_fine"]) or move(target, cancelled)
    e.start_recording()
    r = e.wait_idle(30)
    assert r["problems"] == [] and way == [150, 160, 170, 180, 150, 160, 170, 180, 140, 150]
    assert e.position()["z_fine"] == pytest.approx(150, abs=0.01)  # idle only when it stands there


def test_a_stage_that_is_near_but_still_moves_has_not_arrived(start, monkeypatch):
    """It counted as there from 1 µm away, so a z series could end or begin a depth while the stage was moving."""
    e = start()
    seen = iter([{"z_fine": z} for z in (140.0, 149.3, 149.8, 150.0, 150.0, 150.0)])
    asked = []
    link = e.links["stage"]

    class Answer:
        def __init__(self, value):
            self.value = value

        def result(self, timeout=None):
            return self.value

    class Slow:
        def move_to(self, target):
            pass

        def follow(self):
            asked.append(next(seen))
            return asked[-1]
    monkeypatch.setattr(link, "do", lambda f, quiet=False, first=False: Answer(f(Slow())))
    assert e._move_and_wait({"z_fine": 150.0}, lambda: False)
    monkeypatch.undo()
    assert [a["z_fine"] for a in asked] == [140.0, 149.3, 149.8, 150.0]


def test_nothing_turns_by_itself_and_no_recording_on_the_way(start):
    e = start(stage_um_per_s=100.0)
    e.go({"rotation": 3.0})
    until(lambda: e.position()["rotation"] == 3, e)
    e.save_location("turned")
    e.go({"rotation": 0.0, "x": 40.0})
    until(lambda: e.position()["rotation"] == 0 and e.position()["x"] == 40, e)
    with pytest.raises(ValueError, match="3.0° farther to the right"):
        e.go_to(e.map.locations[0].at)
    e.go_to({"x": 0.0, "y": 0.0, "z_fine": 150.0, "rotation": 0.2})
    with pytest.raises(RuntimeError, match="still on its way"):
        e.start_recording()
    until(lambda: e._way is None, e)
    assert e.position()["x"] == pytest.approx(0, abs=1) and e.position()["rotation"] == 0


# ---------------------------------------------------------------------- drivers, with stand-ins for the hardware
class Port:
    """A serial port that answers what `reply(text)` gives."""

    def __init__(self, reply):
        self.reply, self.sent, self.answer = reply, [], b""

    def __call__(self, *a, **k):
        return self

    def reset_input_buffer(self): ...

    def write(self, data):
        self.sent.append(data.decode().strip())
        self.answer = self.reply(self.sent[-1]).encode("latin-1")

    def readline(self):
        return self.answer

    def read_until(self, _end):
        return self.answer

    def close(self): ...


@pytest.mark.usefixtures("first_checks_done")
def test_rotation_stage_ends_a_move_before_the_next(tmp_path, monkeypatch):
    import serial
    busy = [0]

    def reply(text):
        if text == "/1TR":
            busy[0] = 0
        elif text.startswith("/1A"):
            assert not busy[0]
            busy[0] = 1
        return "/0" + ("@" if busy[0] else "`") + ("100" if text == "/1?8" else "") + "\x03\r\n"
    port = Port(reply)
    monkeypatch.setattr(serial, "Serial", port)
    cfg = make(tmp_path)
    cfg["hardware"]["power"] = "rotation_stage"
    cfg["power"].update(com_port="COM5", zero_deg=0.0, counts_per_deg=100.0, motor=1, max_percent=100)
    power = drivers.connect({**cfg, "_simulate": False}, "power")[0]
    assert port.sent[-1] == "/1A0R"
    power.set_percent(100)
    assert port.sent[-3:] == ["/1TR", "/1?8", "/1A4500R"]


def test_tuneable_laser_that_answers_late(tmp_path, monkeypatch):
    import serial
    asked = {"*IDN?": 0, "SHUTter?": 0}

    def reply(text):
        if text in asked:
            asked[text] += 1
        return {"*IDN?": "Spectra Physics,MaiTai,1,2\n" if asked["*IDN?"] > 1 else "", "SHUTter?": str(int(asked["SHUTter?"] > 2)) + "\n",
                "WAVelength:MIN?": "690\n", "WAVelength:MAX?": "1040\n"}.get(text, "")
    port = Port(reply)
    monkeypatch.setattr(serial, "Serial", port)
    cfg = make(tmp_path)
    cfg["hardware"]["imaging_laser"] = "spectra_physics"
    cfg["imaging_laser"]["com_port"] = "COM6"
    laser = drivers.connect({**cfg, "_simulate": False}, "imaging_laser")[0]
    assert "MaiTai" in laser.label and port.sent[0] == ""
    laser.set_shutter(True)
    assert asked["SHUTter?"] == 3


def test_fpga_is_reset_before_its_registers_are_written_and_a_full_buffer_ends_the_scan(tmp_path, monkeypatch):
    import ctypes
    log, left = [], [0]

    class Timeout(Exception): ...

    def read(_session, _number, buffer, n, _timeout, remaining):
        a = np.frombuffer(buffer, np.int32)
        a[:] = np.arange(n) % 1000
        remaining.value = left[0]
    fifo = types.SimpleNamespace(_ctype_type=ctypes.c_int32, _session=1, _number=0, _read_func=read, stop=lambda: log.append("fifo stop"),
                                 configure=lambda n: log.append("configure") or n, start=lambda: log.append("fifo start"))

    class Registers(dict):
        def __missing__(self, k):
            return types.SimpleNamespace(write=lambda v: log.append(k))
    session = types.SimpleNamespace(registers=Registers(), fifos={"FIFO 5772": fifo}, close=lambda: None,
                                    **{k: (lambda k=k: log.append(k)) for k in ("abort", "reset", "run")})
    ni = types.ModuleType("nifpga")
    ni.Bitfile, ni.Session, ni.FifoTimeoutError = lambda p: types.SimpleNamespace(signature="S"), lambda *a, **k: session, Timeout
    monkeypatch.setitem(sys.modules, "nifpga", ni)
    cfg = make(tmp_path)
    cfg["acquisition"]["roi"] = None
    (tmp_path / "bit").write_text("")
    cfg["digitizer"].update(bitfile=str(tmp_path / "bit"), signature="S", packing="interleaved", cosine=[1], sine=[1], data_scaling=1)
    from pyris.drivers.digitizer.iris_fpga import IrisFpga
    d, plan = IrisFpga(cfg), make_plan(cfg)
    d.open()
    d.start(plan)
    assert log.index("reset") < log.index("samps-per-pix") and log[-1] == "run" and log.count("reset") == 1
    assert log.index("configure") < log.index("reset")  # making the buffer takes long, and the card gets ready from the reset on
    i, a = d.read(0.1)
    i2, b = d.read(0.1)
    assert (i, i2) == (0, 1) and a.shape == (2, *plan.shape) and a.dtype == np.int16 and a[1, 0, 0] == 1 and np.array_equal(a, b)
    left[0] = d.room - 10
    with pytest.raises(RuntimeError, match="buffer of the FPGA card is full"):
        d.read(0.1)
