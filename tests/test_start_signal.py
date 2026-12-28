"""The start signal from the trigger channel of the auxiliary recorder, for the behaviour camera on the same computer."""

import copy
import time
import types
import uuid
from pathlib import Path

import numpy as np
import pytest

from pyris.drivers import connect
from pyris.engine.auxrec import start_signal
from pyris.engine.auxrec.engine import AuxRecEngine
from pyris.engine.auxrec.settings import AUXREC
from pyris.engine.auxrec.start_signal import BEST_S, PLACES, Hearer, Teller
from pyris.engine.behaviour.settings import BEHAVIOUR

RATE = 1000.0


@pytest.fixture
def name():
    name = f"pyris-test-{uuid.uuid4().hex}"
    yield name
    for folder in ("/dev/shm", "/tmp"):
        for file in Path(folder).glob(f"{name}*"):
            file.unlink()


def until(done, seconds=30):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.005)


def block(*changes, n=50, high=False):
    out = np.full(n, high)
    for k in changes:
        out[k:] = ~out[k:]
    return out


# ------------------------------------------------------------------ what the recorder tells
def test_the_times_are_those_of_the_edges_also_if_a_block_comes_late(name):
    tells, hears = Teller(name), Hearer(name)
    tells.begin(RATE, 0.05)
    tells.feed(block(), now=100.05)  # its first sample was taken at 100.0
    assert hears.look(100.05) == ([(100.05, False, False)], 100.05, "", False)
    tells.feed(block(20), now=100.13)  # 30 ms late
    changes, known, problem, gap = hears.look(100.13)
    assert changes == [(pytest.approx(100.07), True, True)] and known == pytest.approx(100.10) and not problem and not gap
    tells.feed(block(10, 20, high=True), now=100.15)  # the 10 ms between two files
    changes, known, _, _ = hears.look(100.15)
    assert changes == [(pytest.approx(100.11), False, True), (pytest.approx(100.12), True, True)] and known == pytest.approx(100.15)
    assert hears.look(100.16) == ([], known, "", False)


@pytest.mark.parametrize("ppm", [-200, 200])
def test_a_board_whose_clock_runs_a_little_fast_or_slow_stays_in_time(name, ppm):
    tells, hears, late = Teller(name), Hearer(name), np.random.default_rng(0).exponential(0.003, 40000)
    tells.begin(RATE, 0.05)
    worst, before = 0.0, 0.0
    for k in range(40000):  # more than half an hour
        end = 100 + (k + 1) * 0.05 * (1 + ppm / 1e6)
        tells.feed(block(), now=end + late[k])
        known = hears.look(end + late[k])[1]
        assert before <= known <= end + late[k]
        worst, before = max(worst, abs(known - end)), known
    assert worst < 0.0005 + BEST_S * abs(ppm) / 1e6 + late[0]


def test_who_comes_later_hears_how_it_is_now(name):
    tells = Teller(name)
    tells.begin(RATE, 0.05)
    tells.feed(block(10), now=100.05)
    tells.feed(block(high=True), now=100.10)
    hears = Hearer(name)
    assert hears.look(100.10) == ([(pytest.approx(100.10), True, False)], pytest.approx(100.10), "", False)


def test_a_recorder_that_does_not_listen_or_was_ended_by_force_holds_up_nobody(name):
    hears = Hearer(name)
    assert hears.look(50.0) == ([], 50.0, Hearer.SILENT, False)  # it was never there
    tells = Teller(name)
    tells.begin(RATE, 0.05)
    assert hears.look(99.0)[1:3] == (99.0, Hearer.SILENT)  # no samples yet
    tells.feed(block(10), now=100.05)
    assert hears.look(100.5)[2] == "" and hears.look(102.0)[1:3] == (102.0, Hearer.SILENT) and hears.look(3.0)[2]  # 3.0: the computer was started again
    tells.feed(block(high=True), now=102.05)
    tells.end()
    assert hears.look(102.05)[2] == Hearer.SILENT
    tells.begin(RATE, 0.05)
    tells.feed(block(high=True), now=103.05)
    changes, _, problem, gap = hears.look(103.05)
    assert changes == [(pytest.approx(103.0), True, False)] and gap and not problem  # it may be another recording


def test_changes_that_were_not_fetched_in_time_are_told(name):
    tells, hears = Teller(name), Hearer(name)
    tells.begin(RATE, 0.05)
    tells.feed(block(), now=100.05)
    hears.look(100.05)
    tells.feed(block(*range(1, 49)), now=100.10)
    changes, _, _, gap = hears.look(100.10)
    assert gap and len(changes) == PLACES // 2


def test_only_one_recorder_tells_and_simulated_ones_tell_nothing(name):
    first, second = Teller(name), Teller(name)
    first.begin(RATE, 0.05)
    first.feed(block())
    with pytest.raises(RuntimeError, match="another recorder"):
        second.begin(RATE, 0.05)
    second.end()
    assert Hearer(name).look()[2] == ""  # the first one still does
    first.end()
    second.begin(RATE, 0.05)
    assert start_signal.name_for({}, True) == "" and start_signal.name_for({}, False) == start_signal.NAME


# ------------------------------------------------------------------ the camera goes by it
def test_images_belong_to_the_recording_by_the_time_of_the_edges(name, tmp_path):
    """The recorder tells 50 ms later, and meanwhile images come."""
    from pyris.engine.behaviour.camera import Recorder
    from pyris.engine.behaviour.eyefile import read_eye

    class Camera:
        n, stamp, clock = 0, None, None

        def start(self):
            pass
        stop = start

        def read(self):
            time.sleep(0.004)
            self.n += 1
            times.append(time.perf_counter())
            return np.full((4, 8), self.n % 250, np.uint8), self.n, times[-1]

    times, told, given = [], [], []
    trigger, _, _ = connect({"hardware": {"trigger_in": "recorder-start-signal"}, "_start_signal": name}, "trigger_in")
    r = Recorder(Camera(), trigger, told.append, lambda *a, waits: given.append(a))
    r.UNHEARD_S = 0.3
    tells = Teller(name)
    tells.begin(RATE, 0.05)
    zero = time.perf_counter()
    signal = block(230, 780, 790, 1210, n=1500)
    r.listen(tmp_path, {**BEHAVIOUR["save"], "format": "eye"})
    for k in range(0, 1500, 50):
        while time.perf_counter() < zero + (k + 50) / RATE:
            time.sleep(0.001)
        tells.feed(signal[k:k + 50])
    until(lambda: sum(m[0] == "ended" for m in told) == 2)
    began, ended = ([m[1] for m in told if m[0] == what] for what in ("began", "ended"))
    for b, e, rise, fall in zip(began, ended, (0.230, 0.790), (0.780, 1.210)):
        assert b["seen"] and rise <= b["rise"] - zero < rise + 0.02 and fall <= e["fall"] - zero < fall + 0.02
        images = read_eye(tmp_path / f"{b['base']}.eye")[1]
        want = [n for n, t in enumerate(times, 1) if b["rise"] <= t < e["fall"]]
        assert [int(i[0, 0]) for i in images] == [n % 250 for n in want] and not e["problems"] and len(want) > 20
    assert began[1]["follows"] and len(given) > 0.5 * len(times)  # the picture and the tracking get them although they come in groups
    # the recorder is closed: it is told, and what runs goes on
    tells.feed(block(5))
    until(lambda: len([m for m in told if m[0] == "began"]) == 3)
    tells.end()
    until(lambda: ("signal", Hearer.SILENT) in told)
    n = r.camera.n
    until(lambda: r.camera.n > n + 30)
    assert sum(m[0] == "ended" for m in told) == 2 and r.listening
    tells.begin(RATE, 0.05)
    until(lambda: tells.feed(block()) or sum(m[0] == "ended" for m in told) == 3)
    until(lambda: tells.feed(block()) or told[-1] == ("signal", "") or ("signal", "") in told)
    r.stop()
    r.join()
    assert not any(m[0] == "error" for m in told)


def test_the_camera_records_with_the_recorder_beside_it(name, tmp_path, monkeypatch):
    for library in ("av", "onnxruntime"):
        pytest.importorskip(library, reason="uv sync --extra behaviour-camera")
    from pyris.engine.behaviour.engine import BehaviourEngine
    aux, eye = copy.deepcopy(AUXREC), copy.deepcopy(BEHAVIOUR)
    for cfg in (aux, eye):
        cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0, _start_signal=name)
    aux["simulation"].update(first_s=4.0, high_s=2.0, period_s=60.0)
    aux["analog_in"]["block_ms"] = 20.0
    eye["hardware"].update(trigger_in="recorder-start-signal", pulse_in="none")
    eye["training"]["labels_folder"] = str(tmp_path / "labels")
    camera = BehaviourEngine(eye)
    monkeypatch.setattr(AuxRecEngine, "PROCESS", False)
    recorder = AuxRecEngine(aux)
    try:
        camera.wait_ready()
        recorder.wait_ready()
        camera.listen()
        until(lambda: camera.signal_lost)  # the recorder does not listen yet
        recorder.listen()
        until(lambda: camera._current is not None)
        f = camera._current
        rise = recorder.device._t0 + 4.0
        assert -0.001 < f.rise - rise < 0.05 and not camera.signal_lost
        until(lambda: camera.recordings)
        r = camera.recordings[0]
        assert r["images"] in range(55, 63) and r["seconds"] == pytest.approx(2.0, abs=0.06) and [p for p in r["problems"] if "stack ID" not in p] == []
    finally:
        camera.shutdown()
        recorder.shutdown()


def test_a_recorder_that_cannot_tell_records_all_the_same(name, tmp_path, monkeypatch):
    def feed(self, high, now=None):
        raise OSError("no memory")
    monkeypatch.setattr(Teller, "feed", feed)
    cfg = copy.deepcopy(AUXREC)
    cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0, _start_signal=name)
    cfg["simulation"].update(first_s=2.0, high_s=3.0, period_s=60.0, speed=10.0)
    monkeypatch.setattr(AuxRecEngine, "PROCESS", False)
    e = AuxRecEngine(cfg)
    try:
        e.wait_ready()
        e.listen()
        until(lambda: e.recordings)
        assert not e.recordings[0]["problems"] and sum("not told to the behaviour camera any more: no memory" in text for *_, text in e.log) == 1
    finally:
        e.shutdown()


def test_the_window_says_that_the_signal_is_not_known():
    engine = types.SimpleNamespace(log=[], signal_lost="", _current=None)
    from pyris.engine.behaviour.engine import BehaviourEngine
    engine._msg = lambda text, level="INFO": engine.log.append((level, text))
    BehaviourEngine._from_camera(engine, "signal", Hearer.SILENT)
    assert engine.signal_lost == Hearer.SILENT and engine.log[0][0] == "ERROR" and "are missed meanwhile" in engine.log[0][1]
    BehaviourEngine._from_camera(engine, "signal", "")
    assert not engine.signal_lost and engine.log[1] == ("INFO", "The start signal is known again.")
