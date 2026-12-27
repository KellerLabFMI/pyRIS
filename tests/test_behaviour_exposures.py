"""The true times of the images of a behaviour camera, from the pulse that it gives for each exposure (engine/behaviour/exposures.py), which the auxiliary recorder
tells (engine/auxrec/edges.py)."""

import json
import time

import numpy as np
import pytest
from test_behaviour import make, until  # noqa: F401  make is a fixture
from test_start_signal import name  # noqa: F401  a fixture: of a piece of memory that no other test has

from pyris.engine.auxrec import edges
from pyris.engine.behaviour.exposures import Exposures, align
from pyris.engine.behaviour.film import Camera, _table

HZ = 10_000.0


# ------------------------------------------------------------------ which pulse belongs to which image
def camera(fps=125, seconds=20, exposure=0.004, way=0.009, jitter=0.002, seed=3):
    """(end of each exposure, when its image arrives): readout and transfer take longer than the time to the next image, as in fast cameras."""
    n = int(fps * seconds)
    off = 5 + np.arange(n) / fps + exposure
    return off, np.maximum.accumulate(off + way + np.random.default_rng(seed).exponential(jitter, n))


def test_each_image_gets_its_pulse_although_it_comes_after_the_next_one_began():
    off, arrived = camera()
    pulse, least, _ = align(np.arange(len(off)), arrived, off, 1 / 125, 0)
    assert np.array_equal(pulse, np.arange(len(off))) and least == pytest.approx(0.009, abs=1e-4)


def test_lost_images_are_found_with_and_without_the_number_of_the_driver():
    off, arrived = camera()
    for lost, told in (([700], True), ([700], False), ([700, 701, 1500], False)):
        there = np.setdiff1d(np.arange(len(off)), lost)
        number = there if told else np.arange(len(there))
        pulse, _, _ = align(number, arrived[there], off, 1 / 125, 0)
        wrong = np.flatnonzero(pulse != there)
        assert len(wrong) <= 1 * len(lost), lost  # an image that was late by itself may hide where exactly it was
        assert pulse[-1] == there[-1]


def test_a_busy_computer_is_no_lost_image():
    off, arrived = camera()
    arrived[1000:1100] = np.maximum(arrived[1000:1100], arrived[1100])  # 0.8 s of images come at once
    pulse, _, _ = align(np.arange(len(off)), arrived, off, 1 / 125, 0)
    assert np.array_equal(pulse, np.arange(len(off)))
    late = arrived.copy()
    late[-20:] += 0.05  # and at the end nobody knows yet: no guess
    assert np.array_equal(align(np.arange(len(off)), late, off, 1 / 125, 0)[0], np.arange(len(off)))


def test_if_the_first_pulse_was_not_seen_the_shortest_way_is_taken():
    off, arrived = camera(fps=30, way=0.012)
    pulse, _, first = align(np.arange(100, len(off)), arrived[100:], off[40:], 1 / 30, None)
    assert first == 60 and np.array_equal(pulse, np.arange(60, len(off) - 40))


# ------------------------------------------------------------------ what the recorder tells
class Board:
    """The recorder: a trigger and the pulses, from a clock of its own."""

    def __init__(self, teller, begins):
        self.tells = edges.EdgeTeller([edges.place(teller, n) for n in (edges.TRIGGER, "Camera 1")])
        self.tells.begin(HZ, 0.02)
        self.begins, self.at = begins, 0

    def feed(self, until, rise, starts, fps=125, exposure=0.004, low=False):
        t = self.begins + np.arange(self.at, n := int((until - self.begins) * HZ)) / HZ
        pulses = (t >= starts) & ((t - starts) * fps % 1 < exposure * fps)
        self.tells.feed(np.column_stack([t >= rise, pulses != low]), until + 0.001)
        self.at = n


@pytest.fixture
def board(name):  # noqa: F811
    return lambda begins: Board(name, begins)


@pytest.mark.parametrize("low", [False, True])
def test_the_exposures_count_from_the_start_signal_as_the_recorder_saw_it(name, board, low):  # noqa: F811
    now = time.perf_counter()
    b, e = board(now - 3), Exposures(name, "camera 1", low)
    e.begin(now - 2)  # the camera, a second after the recorder
    starts, rise = now - 1.95, now - 1.0
    for until_ in np.arange(now - 2.9, now, 0.1):
        b.feed(until_, rise, starts, low=low)
        e.look()
    came = starts + np.arange(200) / 125 + 0.015
    e.arrived([(n, t, int(t > rise), n - 117) for n, t in enumerate(came) if n != 150])
    m = e.match(1, rise + 0.002)  # this program saw the signal a little later
    first = next(r for r in m.rows if r.index >= 0)
    n = first.index + 117
    assert m.certain and m.by_board and m.without == 0 and [r.index + 117 for r in m.rows if r.index >= 0][-1] == 199
    assert first.on_ms == pytest.approx(1000 * (starts + n / 125 - rise), abs=0.2) and first.off_ms - first.on_ms == pytest.approx(4, abs=0.2)
    assert sum(r.index < 0 for r in m.rows) == 1 and m.exposure_ms == pytest.approx(4, abs=0.2)


def test_it_says_when_the_match_is_not_certain(name, board):  # noqa: F811
    now = time.perf_counter()
    b, e = board(now - 1), Exposures(name, "Camera 1")
    e.begin(now - 2)  # the camera ran before the recorder listened
    for until_ in np.arange(now - 0.95, now, 0.05):
        b.feed(until_, now + 9, now - 2)
        e.look()
    e.arrived([(n, now - 2 + n / 125 + 0.006, 1, n) for n in range(240)])
    m = e.match(1, now - 1.9)
    assert not m.certain and not m.by_board and m.without > 100
    b.tells.end()
    assert Exposures(name, "Camera 1").match(1, now) is None


def test_the_recorder_tells_its_digital_channels(name, tmp_path):  # noqa: F811
    from pyris.engine.auxrec.engine import AuxRecEngine
    from pyris.engine.auxrec.settings import AUXREC
    cfg = json.loads(json.dumps(AUXREC))
    cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0, _start_signal=name)
    cfg["channels"].append({"name": "BehCamExp", "input": "ai2", "values": "[0 5]", "key": "[off, on]", "description": ""})  # simulated: 0.8 s of every 6 s
    cfg["simulation"].update(first_s=0.2)
    e = AuxRecEngine(cfg)
    try:
        e.wait_ready()
        hears, trigger = (edges.EdgeHearer(edges.place(name, n)) for n in ("BehCamExp", edges.TRIGGER))
        assert hears.look()[3]
        e.listen()
        until(lambda: hears.heard(time.perf_counter()) and hears.times[0] > 1000)  # samples
        (told, known, since, problem), (rises, *_) = hears.look(), trigger.look()
        assert problem == "" and told.samples.tolist() == [800] and told.up.tolist() == [False] and rises.samples.tolist() == [200]
        assert known > told.times[0] > since and hears.look()[2] is None
        e.stop()
        until(lambda: hears.look()[3])
    finally:
        e.shutdown()


def test_a_long_time_without_a_recording_is_let_go(name, board, monkeypatch):  # noqa: F811
    from pyris.engine.behaviour import exposures
    monkeypatch.setattr(exposures, "KEPT", 40)
    now = time.perf_counter()
    b, e = board(now - 3), Exposures(name, "Camera 1")
    e.begin(now - 2)
    b.feed(now, now - 1, now - 1.95)
    e.look()
    images = [(n, now - 1.95 + n / 125 + 0.012, 0, -1) for n in range(200)]
    e.arrived(images)
    e.tidy()
    assert len(e._number) < 40 and e.match(1, now) is None
    e.arrived([(n, now - 1.95 + n / 125 + 0.012, 1, n - 200) for n in range(200, 238)])
    m = e.match(1, now - 1)
    assert m.certain and m.rows[0].on_ms == pytest.approx(1000 * (-0.95 + 200 / 125), abs=0.2)


# ------------------------------------------------------------------ in a recording
@pytest.mark.parametrize("images", ["all", "some"])
def test_a_recording_has_the_exposures_of_its_images(make, tmp_path, images):  # noqa: F811
    pytest.importorskip("av", reason="uv sync --extra behaviour-camera")
    e = make(first_s=0.8, period_s=30, lose_frames=[40], save={"format": "avi", "images": images, "some_every_s": 0.5}, exposures={"channel": "Camera 1"})
    until(lambda: e.exposure_state()[0] == "ok")
    until(lambda: e.recordings)
    data = tmp_path / "data"
    about, rows = json.loads((data / "S1-T1_eye.json").read_text()), _table(data / "S1-T1_eye_exposures.csv")
    assert about["exposures"]["certain"] and about["exposures"]["without_image"] == 1 and about["exposures"]["exposure_ms"] == pytest.approx(10, abs=0.3)
    there = np.isfinite(rows["image"])
    assert there.sum() == about["images"] and np.allclose(np.diff(rows["on_ms"]), 1000 / 30, atol=0.3)
    delay = (rows["arrived_ms"] - rows["off_ms"])[there]
    assert delay.min() > 20 and np.array_equal(rows["image"][there], np.arange(about["images"]))
    camera = Camera(data / "S1-T1_eye.json")
    camera.film.open(lambda: None)
    saved = _table(data / "S1-T1_eye_times.csv")
    of = saved["image"][np.isfinite(saved["saved"])].astype(int)  # the images in the file
    assert camera.few == (images == "some") and camera.film.count == len(of) > 1 and (len(of) == about["images"]) == (images == "all")
    assert [camera.film.at(k) for k in range(len(of))] == pytest.approx(rows["on_ms"][there][of] / 1000, abs=1e-6)
    camera.film.close()


def test_an_uncompressed_recording_is_at_its_exposures_too(make, tmp_path):  # noqa: F811
    e = make(first_s=0.8, period_s=30, lose_frames=[40], save={"format": "eye"}, exposures={"channel": "Camera 1"})
    until(lambda: e.exposure_state()[0] == "ok")
    until(lambda: e.recordings)
    about = tmp_path / "data" / "S1-T1_eye.json"
    rows, told = _table(about.with_name("S1-T1_eye_exposures.csv")), json.loads(about.read_text())
    there = np.isfinite(rows["image"])

    def times():
        film = Camera(about).film
        film.open()
        at = [film.at(k) for k in range(film.count)]
        film.close()
        return at
    assert len(times()) == told["images"] > 1 and times() == pytest.approx(rows["on_ms"][there] / 1000, abs=1e-6)
    about.write_text(json.dumps({**told, "images": told["images"] + 1, "images_not_saved": 1}))  # nobody knows which one is missing
    assert times() == pytest.approx(rows["arrived_ms"][there] / 1000, abs=1e-5)


def test_without_pulses_the_recording_is_complete_and_says_so(make, tmp_path, monkeypatch):  # noqa: F811
    e = make(first_s=0.8, period_s=30, exposure_ms=0.0, exposures={"channel": "Camera 1"})
    until(lambda: e.recordings)
    done, = e.recordings
    assert done["images"] > 20 and any("no exposure pulses" in p for p in done["problems"])
    assert not (tmp_path / "data" / "S1-T1_eye_exposures.csv").exists() and e.exposure_state()[0] in ("warning", "idle")
