"""The behaviour camera: no image is lost whatever the tracking does, the files, and the places of the points. With simulated devices."""

import copy
import csv
import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time

import numpy as np
import pupil_points
import pytest
from test_notes import noted
from test_recorded import found_of

from pyris.drivers.behaviour_camera.imaqdx import ImaqdxCamera
from pyris.drivers.behaviour_camera.simulated import SimulatedBehaviourCamera
from pyris.engine.auxrec.follower import Follower
from pyris.engine.behaviour import frames as memory
from pyris.engine.behaviour import offline, trackers, video
from pyris.engine.behaviour.camera import Recorder
from pyris.engine.behaviour.engine import BehaviourEngine
from pyris.engine.behaviour.eyefile import EyeWriter, PointsWriter, TimesWriter, read_eye
from pyris.engine.behaviour.face import Face
from pyris.engine.behaviour.film import FilmReader
from pyris.engine.behaviour.frames import MANY, PLACES, Frames, Line
from pyris.engine.behaviour.model import PoseModel
from pyris.engine.behaviour.settings import BEHAVIOUR, NETWORKS, check, offered
from pyris.engine.behaviour.small import in_the_image, part_of, small
from pyris.engine.config import REPO_ROOT
from pyris.engine.playback import find_recordings

for library in ("av", "onnxruntime"):
    pytest.importorskip(library, reason="uv sync --extra behaviour-camera")
SAVE = {**BEHAVIOUR["save"], "format": "eye"}  # without losses, so that images can be compared


def settings(**tracking):
    cfg = copy.deepcopy(BEHAVIOUR)
    cfg["save"].update(SAVE)
    cfg["hardware"]["pulse_in"] = "none"  # test_behaviour_stimulation.py
    cfg["tracking"].update({"model": "example", **tracking})
    return cfg


def until(done, seconds=20, why="took too long"):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, why
        time.sleep(0.005)


def lines(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def spot(x, y, d=24, size=(200, 300)):
    yy, xx = np.mgrid[:size[0], :size[1]]
    return (40 + 150 * np.clip(d / 2 - np.hypot(xx - x, yy - y) + 0.5, 0, 1)).round().astype(np.uint8)


# ------------------------------------------------------------------ small images
@pytest.mark.parametrize("binning", [1, 2, 3, 4, 7, 16])
@pytest.mark.parametrize("region", [None, [13, 5, 170, 120], [250, 150, 400, 400]])
def test_a_small_image_holds_the_means_of_the_pixels(binning, region):
    image = np.random.default_rng(0).integers(0, 256, (200, 300), np.uint8)
    x, y, w, h = part_of(region, 300, 200, binning)
    assert w % binning == h % binning == 0 and x + w <= 300 and y + h <= 200
    want = image[y:y + h, x:x + w].reshape(h // binning, binning, w // binning, binning).mean((1, 3))
    got = small(image, region, binning)
    assert got.dtype == np.uint8 and got.shape == want.shape and np.abs(got - want).max() <= 0.5


@pytest.mark.parametrize("binning, region", [(1, None), (2, None), (3, [40, 20, 200, 150]), (4, [41, 23, 201, 151])])
def test_a_point_is_given_at_its_place_in_the_camera_image(binning, region):
    tracker = trackers.load(settings(binning=binning, region=region)["tracking"], 300, 200)
    points, others = tracker.find(spot(131.4, 88.7))
    assert points.shape == (1, 3) and np.abs(points[0, :2] - (131.4, 88.7)).max() < 0.15 and points[0, 2] == 1 and not others


@pytest.mark.parametrize("binning", [1, 2, 3])
def test_the_tracker_without_a_network_gives_the_same_values_at_every_binning(binning):
    cfg = settings(method="pupil", binning=binning, region=[60, 30, 200, 150])
    cfg["tracking"]["pupil"]["pad"] = [0, 100, 100, 99]
    check(cfg)
    tracker = trackers.load(cfg["tracking"], 300, 200)
    points, others = tracker.find(spot(150.3, 98.6, 40))
    assert tracker.parts == ["pupil", "whisker_pad"] and np.abs(points[0, :2] - (150.3, 98.6)).max() < 0.4 and points[0, 2] > 0.9
    assert abs(dict(zip(tracker.others, others))["pupil_diameter"] - 40) < 1
    points, others = tracker.find(np.full((200, 300), 40, np.uint8))
    assert np.isnan(points[0, :2]).all() and points[0, 2] == 0 and np.isnan(others[0])


# ------------------------------------------------------------------ the pupil from points on its edge
def on_ellipse(degrees, x=80.0, y=60.0, long=44.0, short=36.0, angle=30.0):
    a, turn = np.radians(degrees), np.radians(angle)
    u, v = long / 2 * np.cos(a), short / 2 * np.sin(a)
    return np.stack([x + u * np.cos(turn) - v * np.sin(turn), y + u * np.sin(turn) + v * np.cos(turn)], 1)


def test_the_pupil_from_points_on_its_edge():
    assert trackers.through(on_ellipse(np.arange(0, 360, 60))) == pytest.approx((80, 60, 44, 36, 30))
    assert trackers.through(on_ellipse(np.arange(0, 360, 30), angle=-70)) == pytest.approx((80, 60, 44, 36, -70))
    for few in ([0, 120, 240], [10, 100, 190, 280], [0, 70, 200]):  # a circle
        assert trackers.through(on_ellipse(few, long=40, short=40)) == pytest.approx((80, 60, 40, 40, 0))
    noise = np.random.default_rng(3).normal(0, 0.5, (12, 2))
    assert trackers.through(on_ellipse(np.arange(0, 360, 30)) + noise)[:4] == pytest.approx((80, 60, 44, 36), abs=1)
    assert trackers.through(on_ellipse([0, 180])) is None and trackers.through(np.zeros((0, 2))) is None
    assert trackers.through(on_ellipse([0, 40, 80, 120])) is None  # all on one side: it would be a guess
    assert trackers.through(on_ellipse([0, 60, 120, 180])) is not None


def test_which_points_are_on_the_edge_of_the_pupil():
    on = trackers.on_the_edge
    parts = ["nose", "Pupil_left", "pupil_right", "pupil_top", "pupil_center", "pupil"]
    assert on(parts, None, None) == ["Pupil_left", "pupil_right", "pupil_top"]  # by their names
    assert on(parts, None, ["pupil_top", "nose", "pupil_left", "Pupil_left"]) == ["nose", "Pupil_left", "pupil_top"]  # as the file of the network says
    assert on(parts, None, []) == on(parts, [], None) == on(parts, ["nose", "pupil"], None) == [] and on(["a", "b", "c"], None, None) == []


@pytest.mark.parametrize("binning", [1, 2])
def test_a_network_with_points_on_the_edge_gives_the_same_values_as_the_other_method(binning):
    cfg = settings(binning=binning, region=[60, 30, 200, 150])["tracking"] | {"model": str(pupil_points.FILE)}
    tracker = trackers.load(cfg, 300, 200)
    assert tracker.parts == ["pupil", *pupil_points.PARTS] and tracker.about["pupil_points"] == pupil_points.EDGE
    points, others = tracker.find(spot(150.3, 98.6, 40))
    without = trackers.load(cfg | {"method": "pupil"}, 300, 200)
    assert tracker.others == (*without.others[:4], *Face.NAMES) and np.abs(points[0, :2] - (150.3, 98.6)).max() < binning and points[0, 2] == 1
    assert others[:3] == pytest.approx(without.find(spot(150.3, 98.6, 40))[1][:3], abs=2 + binning) and points[5, :2] == pytest.approx(points[0, :2])
    points, others = tracker.find(np.full((200, 300), 40, np.uint8))
    assert np.isnan(points[0, :2]).all() and points[0, 2] == 0 and np.isnan(others[:4]).all() and others[4] == 40  # as bright as where it was
    tracker.use(cfg | {"pupil_points": []})
    points, others = tracker.find(spot(150.3, 98.6, 40))
    assert tracker.parts == pupil_points.PARTS and points.shape == (5, 3) and len(others) == len(tracker.others) == 0


@pytest.mark.parametrize("binning", [1, 2])
def test_a_dark_pupil_is_found_if_that_is_said(binning):
    cfg = settings(method="pupil", binning=binning)
    cfg["tracking"]["pupil"].update(looks="dark", min_contrast=5)
    check(cfg)
    dark = 200 - spot(150.3, 98.6, 40)
    tracker = trackers.load(cfg["tracking"], 300, 200)
    points, others = tracker.find(dark)
    values = dict(zip(tracker.others, others))
    assert np.abs(points[0, :2] - (150.3, 98.6)).max() < 0.4 and values["pupil_diameter"] == pytest.approx(40, abs=1)
    assert values["pupil_brightness"] == pytest.approx(10, abs=1)
    cfg["tracking"]["pupil"]["looks"] = "bright"
    assert np.isnan(trackers.load(cfg["tracking"], 300, 200).find(dark)[1][0])


def test_the_direction_of_the_pupil_seen_from_the_side():
    yy, xx = np.mgrid[:200, :300].astype(float)
    a = np.radians(-35)
    u, v = (xx - 150) * np.cos(a) + (yy - 98) * np.sin(a), (yy - 98) * np.cos(a) - (xx - 150) * np.sin(a)
    image = np.where(np.hypot(u / 30, v / 22) < 1, 180, 40).astype(np.uint8)
    points, others = trackers.load(settings(method="pupil", binning=1)["tracking"], 300, 200).find(image)
    assert others[1:4] == pytest.approx((60, 44, -35), abs=1.5) and points[0, :2] == pytest.approx((150, 98), abs=0.5)


@pytest.mark.parametrize("saved", [None, [20, 10, 90, 60]])
def test_the_values_that_the_analysis_takes_from_all_images(saved):
    """As in find_saccades of calliopy: blink is the mean of 21 x 21 pixels at the pupil, facial_mov the mean of what four corners of 50 x 50 pixels gain."""
    images = np.random.default_rng(1).integers(0, 255, (12, 90, 130), np.uint8)
    places = [(np.nan, np.nan), (40.4, 30.5), (np.nan, np.nan), *[(60 + k, 5) for k in range(9)]]  # x, y. At last it is near the edge
    face = Face()
    bright, motion = np.array([face.measure(image, *at, n + (n > 7), saved) for n, (image, at) in enumerate(zip(images, places))]).T  # number 8 is missing
    assert np.isnan(bright[0]) and bright[1] == images[1, 21:42, 30:51].mean() and bright[2] == images[2, 21:42, 30:51].mean()  # where it was seen last
    assert np.array_equal(bright[3:], [images[n, :16, 47 + n:68 + n].mean() for n in range(3, 12)])
    x, y, w, h = saved or (0, 0, 130, 90)
    gain = np.clip(np.diff(images[:, y:y + h, x:x + w].astype(int), axis=0), 0, None)
    gain = np.mean([gain[:, r, c].sum((1, 2)) for r in (slice(50), slice(-50, None)) for c in (slice(50), slice(-50, None))], 0)
    assert np.isnan(motion[[0, 8]]).all() and np.array_equal(np.delete(motion, [0, 8]), np.delete(gain, 7))
    for number, part, there in ((13, [0, 0, 60, 49], False), (14, [0, 0, 60, 49], False), (15, saved, False), (16, saved, True)):  # too small, or another part
        assert np.isfinite(face.measure(images[number % 12], 40, 40, number, part)[1]) == there


def test_what_cannot_be_used_is_said(tmp_path, monkeypatch):
    for change in ({"binning": 0}, {"cores": -1}, {"max_rate_hz": -1}, {"method": "magic"}, {"region": [0, 0, 20, 20]}, {"region": [-1, 0, 200, 200]}, {"min_likelihood": 2},
                   {"pupil_points": "nose"}, {"pupil": {**BEHAVIOUR["tracking"]["pupil"], "looks": "red"}}):
        with pytest.raises(ValueError):
            check(settings(**change))
    cfg = settings()
    cfg["save"]["ending"] = "../x"
    with pytest.raises(ValueError):
        check(cfg)
    with pytest.raises(RuntimeError, match="There is no file"):
        trackers.load(settings()["tracking"] | {"model": str(tmp_path / "none.onnx")}, 300, 200)
    (tmp_path / "wrong.onnx").write_bytes(b"wrong")
    with pytest.raises(RuntimeError, match="export_model"):
        trackers.load(settings()["tracking"] | {"model": str(tmp_path / "wrong.onnx")}, 300, 200)
    monkeypatch.setitem(__import__("sys").modules, "onnxruntime", None)
    with pytest.raises(RuntimeError, match="uv sync --extra behaviour-camera"):
        trackers.load(settings()["tracking"], 300, 200)
    assert trackers.load(settings(on=False)["tracking"], 300, 200) is None


# ------------------------------------------------------------------ networks that come with pyRIS
def test_a_network_that_was_put_beside_them_is_offered_by_its_name(only_the_networks_of_pyris):
    assert offered() == NETWORKS
    (only_the_networks_of_pyris / "behaviour").mkdir()
    for name in ("lab-eye.onnx", "pupil.onnx", "notes.txt"):
        (only_the_networks_of_pyris / "behaviour" / name).touch()
    assert offered() == {**NETWORKS, "models/behaviour/lab-eye.onnx": "lab-eye.onnx"}


def test_every_network_that_comes_with_pyris_is_offered_and_can_be_used():
    kept = {line[1:] for line in (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines() if line.startswith("!/models/") and line.endswith(".onnx")}
    others = {"/models/widefield/cortex_grid.onnx"}  # tests/test_quests_place.py
    assert {f"/{file}" for file in NETWORKS} | others == kept and all((REPO_ROOT / file).is_file() for file in NETWORKS)
    for file in NETWORKS:
        net = PoseModel(file, 1)
        width, height = net.trained_on
        points = net.find(np.full((height - 5, width - 9), 60, np.uint8))
        assert points.shape == (len(net.parts), 3) and np.isfinite(points).all() and (points[:, 2] < 0.6).all(), file  # nothing is there


@pytest.mark.parametrize("x, y, diameter", [(150, 210, 60), (155, 200, 90)])
def test_the_pupil_network_finds_the_pupil_in_a_drawn_eye(x, y, diameter):
    yy, xx = np.mgrid[:431, :322].astype(float)
    image = np.full(xx.shape, 110.0)
    for (cx, cy, a, b, soft), grey in (((161, 215, 95, 125, 0.03), 50), ((x, y, diameter / 2, diameter / 2, 3 / diameter), 15)):  # the eye, the pupil
        inside = np.clip((1 - np.hypot((xx - cx) / a, (yy - cy) / b)) / (2 * soft) + 0.5, 0, 1)
        image += (grey - image) * inside
    image += np.random.default_rng(0).normal(0, 2, image.shape)
    tracker = trackers.load(settings(model="models/behaviour/pupil.onnx", binning=2, cores=1)["tracking"], 322, 431)
    points, others = tracker.find(image.round().astype(np.uint8))
    assert tracker.parts[0] == "pupil" and np.abs(points[0, :2] - (x, y)).max() < 7 and others[0] == pytest.approx(diameter, rel=0.12)


# ------------------------------------------------------------------ files and shared memory
def test_the_eye_file_has_the_format_of_the_labview_program(tmp_path):
    image = np.arange(12, dtype=np.uint8).reshape(3, 4)
    w = EyeWriter(tmp_path / "a.eye")
    w.write(image, 1.5, 1001.5)
    w.write(image + 1, 34.5, 1034.5)
    w.close()
    raw = (tmp_path / "a.eye").read_bytes()
    assert len(raw) == 2 * (72 + 12) and list(raw[72:84]) == list(range(12))  # along x first
    assert np.frombuffer(raw[:72], "<f8").tolist() == [1.5, 1001.5, -1, -1, 4, 3, -1, -1, -1]
    meta, images = read_eye(tmp_path / "a.eye")
    assert meta[1, 1] == 1034.5 and (images[1] == image + 1).all()
    with pytest.raises(FileExistsError):
        EyeWriter(tmp_path / "a.eye")
    (tmp_path / "b.eye").write_bytes(b"\0" * 500)
    with pytest.raises(ValueError):
        read_eye(tmp_path / "b.eye")


def film(n, h=120, w=160):
    """A scene without noise, that moves."""
    y, x = np.mgrid[:h, :w]
    return (110 + 60 * np.sin((x + 3 * n) / 17) + 40 * np.cos((y - n) / 11)).round().astype(np.uint8)


@pytest.mark.parametrize("size", [(120, 160), (121, 163)])
def test_a_video_gives_back_every_image_and_its_time(tmp_path, size):
    w = video.AviWriter(tmp_path / "S1-T5_eye.avi", tmp_path / "S1-T5_eye_times.csv", 33.3, 5)
    for n in range(40):
        w.write(film(n, *size), 10 * n + 0.5, 1000 + 10 * n, 2 * n)
    assert 0 < w.bytes < 0.2 * 40 * size[0] * size[1]
    w.close()
    (tmp_path / "S1-T5_eye.json").write_text(json.dumps({"image_size": size[::-1]}))
    times, images = video.read_images(tmp_path / "S1-T5_eye.avi")
    assert len(images) == 40 and images.shape == (40, *size) and images.rate == pytest.approx(33.3)
    assert times.tolist() == [[10 * n + 0.5, 1000 + 10 * n] for n in range(40)]
    assert [int(line["image"]) for line in lines(tmp_path / "S1-T5_eye_times.csv")] == list(range(0, 80, 2))
    for n in [*range(6), 30, 7, 8, 39, 0, 38, -1]:  # one after the other, and any one
        apart = np.abs(images[n].astype(int) - film(n % 40, *size))
        assert images[n].shape == size and apart.mean() < 1.5 and apart.max() < 12, n
        assert np.abs(images[n].astype(int) - film(n % 40 + 1, *size)).mean() > 3
    images.close()
    meta, again = read_eye(video.to_eye(tmp_path / "S1-T5_eye.avi"))
    assert (tmp_path / "S1-T5.eye").exists() and again.shape == (40, *size) and meta[:, :2].tolist() == times.tolist()
    with pytest.raises(FileExistsError):
        video.AviWriter(tmp_path / "S1-T5_eye.avi", tmp_path / "other.csv")
    with pytest.raises(FileExistsError):
        video.AviWriter(tmp_path / "other.avi", tmp_path / "S1-T5_eye_times.csv")
    assert not (tmp_path / "other.avi").exists()


@pytest.mark.parametrize("less, left", [(0, 30), (500, 29)])
def test_a_video_that_was_cut_off_can_be_read_and_gets_its_index(tmp_path, less, left):
    """As when the computer fails: the file as it was on the disk in the middle of the recording. less: bytes of the last image are missing."""
    w = video.AviWriter(tmp_path / "S1-T5_eye.avi", tmp_path / "S1-T5_eye_times.csv", 30, 5)
    for n in range(30):
        w.write(film(n), n, n, n)
    (tmp_path / "cut").mkdir()
    for name, less in (("S1-T5_eye.avi", less), ("S1-T5_eye_times.csv", 0)):
        data = (tmp_path / name).read_bytes()
        (tmp_path / "cut" / name).write_bytes(data[:len(data) - less])
    w.close()
    times, images = video.read_images(tmp_path / "cut" / "S1-T5_eye.avi")
    assert len(times) == len(images) == left and all(np.abs(images[n].astype(int) - film(n)).mean() < 1.5 for n in (0, 1, left - 1))
    images.close()
    whole = video.AviImages(video.repair(tmp_path / "cut" / "S1-T5_eye.avi"))
    first = video.AviImages(tmp_path / "S1-T5_eye.avi")
    assert whole._stream.frames == left and all((whole[n] == first[n]).all() for n in (3, left - 1, 0))
    whole.close()
    first.close()


def test_a_point_that_was_not_found_is_empty_in_the_file(tmp_path):
    w = PointsWriter(tmp_path / "p.csv", ["nose", "a, b"], ["size"])
    w.write(3, -1, 100, 1100, 12.34, np.array([[1.234, 2, 0.5], [np.nan, np.nan, 0]]), [np.nan])
    w.close()
    assert lines(tmp_path / "p.csv") == [{"image": "3", "saved": "", "ms": "100.000", "clock_ms": "1100.000", "delay_ms": "12.3", "nose_x": "1.23",
                                          "nose_y": "2.00", "nose_likelihood": "0.5", "a  b_x": "", "a  b_y": "", "a  b_likelihood": "0", "size": ""}]


def test_the_newest_image_is_taken_and_never_a_torn_one():
    frames = Frames(20000)
    other = Frames(*frames.shared)
    try:
        assert other.newest() is None
        stop = threading.Event()

        def write():
            n = 0
            while not stop.is_set():
                frames.put(np.full((100, 200), n % 251, np.uint8), n, n / 10, 1, n, n, np.full((2, 3), n), [n])
                n += 1
        t = threading.Thread(target=write)
        t.start()
        after, got = -1, 0
        end = time.monotonic() + 1
        while time.monotonic() < end:
            f = other.newest(after)
            if f is not None:
                assert f.count > after and f.image.min() == f.image.max() == f.number % 251 and (f.points == f.number).all() and f.others == [f.number]
                after, got = f.count, got + 1
        stop.set()
        t.join()
        assert got > PLACES and other.newest(int(frames._count[0])) is None
    finally:
        other.close()
        frames.close()


# ------------------------------------------------------------------ recording: which images are in which file
class Plan:
    """From which image on the signal is high: (10.5, 30.5) is image 10 to 29. Camera and signal go in step and not by a clock, so that a busy
    computer changes nothing: an image comes only when the signal has been read once more."""

    def __init__(self, high):
        self.high = high
        self.at = self.seen = self.shown = 0.0  # n + 0.5: before image n
        self.stopped = False  # the signal is not read any more


class Camera:
    width, height, label, stamp, clock = 8, 4, "test", None, None

    def __init__(self, plan, count=60, lose=(), fail=None):
        self.plan, self.count, self.lose, self.fail, self.n = plan, count, set(lose), fail, 0
        self.wait_before = lambda n: None

    def start(self):
        pass

    stop = start

    def read(self):
        while self.n in self.lose:
            self.n += 1
        n, self.n = self.n, self.n + 1
        if n == self.fail:
            raise RuntimeError("cable out")
        if n >= self.count:
            time.sleep(0.02)
            return None
        self.wait_before(n)
        self.plan.at = n + 0.5
        until(lambda: self.plan.shown >= n + 0.5 or self.plan.stopped)
        return np.full((4, 8), n, np.uint8), n, time.perf_counter()


class Signal:
    timed = False

    def __init__(self, plan):
        self.plan = plan

    def start(self):
        pass

    def read(self):
        plan = self.plan  # the program notes the time before it reads. So this says how it was when it was read before: later than the last image for sure
        plan.shown, plan.seen = plan.seen, plan.at
        return any(a <= plan.shown < b for a, b in plan.high)


def record(tmp_path, high, by_hand=(), save=None, stop_at=None, give_every_s=0.0, longest_s=0.0, all_given=False, follow=lambda frame: False, places=0, **camera):
    """all_given: an image comes only when the one before was given away. Else those are left out for which a slow computer has no time.
    follow(frame): whether the values of an image in the line are saved, in place of the tracking and the engine. places: of the line."""
    told, given = queue.Queue(), []
    plan = Plan(high)
    camera = Camera(plan, **camera)
    if all_given:
        camera.wait_before = lambda n: until(lambda: len(given) >= n)
    line, over = Line(camera.width * camera.height, places=places), threading.Event()

    def track():
        after = -1
        while not over.is_set():
            if (frame := line.next(after)) is None:
                time.sleep(0.001)
                continue
            after = frame.count
            if follow(frame):
                line.done(after)
    tracking = threading.Thread(target=track)
    tracking.start()
    r = Recorder(camera, Signal(plan), told.put, lambda *a, waits: given.append(a[1:]), line=line)
    r.SILENT_S, r.give_every_s, r.longest_s = 0.1, give_every_s, longest_s
    r.listen(tmp_path, {**SAVE, **(save or {})})
    for a, b in by_hand:
        until(lambda: plan.at >= a)
        r.by_hand = True
        until(lambda: plan.at >= b or not r.listening)
        r.by_hand = False
    if stop_at:
        until(lambda: plan.at >= stop_at)
        plan.stopped = True
        r.stop()
    r.join()
    over.set()
    tracking.join()
    line.close()
    told = [told.get() for _ in range(told.qsize())]
    return [m[1] for m in told if m[0] == "began"], [m[1] for m in told if m[0] == "ended"], given, told


def test_an_image_belongs_to_the_recording_while_the_signal_was_high(tmp_path):
    began, ended, given, told = record(tmp_path, [(10.5, 30.5), (33.5, 50.5)], all_given=True)
    for b, e, first, last in zip(began, ended, (10, 33), (30, 50)):
        meta, images = read_eye(tmp_path / f"{b['base']}.eye")
        assert list(images[:, 0, 0]) == list(range(first, last)) and e["images"] == e["saved"] == len(images) and not e["lost"]
        assert (meta[:, 0] >= 0).all() and (np.diff(meta, axis=0)[:, :2] > 0).all()
    assert len(began) == 2 and began[0]["seen"] and not began[0]["follows"] and began[1]["follows"] and began[0]["base"] != began[1]["base"]
    # what the tracking gets: every image that was saved says where it is in its file
    assert all(saved == index == n - {1: 10, 2: 33}[file] if file else saved == index == -1 for n, _, file, index, saved in given)
    assert [n for n, *_ in given] == list(range(60)) and {file for _, _, file, _, _ in given} == {0, 1, 2}


def test_lost_images_are_counted_and_the_camera_that_fails_ends_it(tmp_path):
    began, ended, _, told = record(tmp_path, [(5.5, 100)], lose=[20, 21], fail=40)
    images = read_eye(tmp_path / f"{began[0]['base']}.eye")[1]
    assert ended[0]["lost"] == 2 and list(images[:, 0, 0]) == [n for n in range(5, 40) if n not in (20, 21)]
    assert "cable out" in ended[0]["problems"][0] and ("error", "Not listening any more, the camera: cable out") in told and told[-1][0] == "stopped"


def test_a_recording_by_hand_ends_when_the_signal_rises(tmp_path):
    began, ended, _, _ = record(tmp_path, [(30.5, 40.5)], by_hand=[(10, 60)])
    assert [b["by_hand"] for b in began] == [True, False]
    a, b = (list(read_eye(tmp_path / f"{x['base']}.eye")[1][:, 0, 0]) for x in began)
    assert a[-1] == 29 and b == list(range(30, 40)) and not ended[1]["problems"]


def test_a_long_recording_by_hand_goes_on_in_a_new_file(tmp_path):
    """No image is lost or twice there. A recording of the signal is not divided here, but by the Main computer."""
    began, ended, given, _ = record(tmp_path, [(40.5, 59.5)], by_hand=[(5, 60)], longest_s=0.04, all_given=True)
    *hand, of_signal = began
    assert len(hand) > 1 and all(b["by_hand"] for b in hand) and not of_signal["by_hand"] and not any(e["problems"] for e in ended)
    files = [read_eye(tmp_path / f"{b['base']}.eye") for b in began]
    assert all((np.diff(images[:, 0, 0]) == 1).all() for _, images in files)
    assert [images[0, 0, 0] for _, images in files[1:]] == [images[-1, 0, 0] + 1 for _, images in files[:-1]] and files[-1][1][0, 0, 0] == 40
    assert all((meta[:, 0] >= 0).all() for meta, _ in files) and all(e["fall"] - b["rise"] >= 0.04 for b, e in zip(hand[:-1], ended))
    assert [e["fall"] for e in ended[:-2]] == [b["rise"] for b in hand[1:]] and {file for _, _, file, _, _ in given} == set(range(len(began) + 1))


def times_of(folder, base, ending="eye"):
    """Of a recording that does not keep every image: one line for each of them, in their order, and those in the file with the images are named one after the other.
    Gives the lines, and [which one of the recording] each image in that file is."""
    rows, file = lines(folder / f"{base}_{ending}_times.csv"), folder / f"{base}_few.{ending}"
    kept = [r for r in rows if r["saved"]]
    assert [int(r["image"]) for r in rows] == list(range(len(rows))) and [int(r["saved"]) for r in kept] == list(range(len(kept)))
    assert (np.diff([float(r["clock_ms"]) for r in rows]) > 0).all() and file.exists() == bool(kept)
    if kept:
        assert np.allclose(read_eye(file)[0][:, :2], [[float(r["ms"]), float(r["clock_ms"])] for r in kept], atol=0.001)
    return rows, [int(r["image"]) for r in kept]


def test_a_few_images_and_a_region_are_saved_if_that_is_chosen(tmp_path):
    save, followed = {"images": "some", "some_every_s": 0.05, "region": [2, 1, 4, 2], "ending": "body"}, []
    began, ended, given, _ = record(tmp_path, [(5.5, 45.5)], save=save, follow=lambda f: followed.append((f.image.shape, f.index, int(f.image[0, 0]))) or True, all_given=True)
    base = began[0]["base"]
    rows, kept = times_of(tmp_path, base, "body")
    meta, images = read_eye(tmp_path / f"{base}_few.body")
    assert images.shape[1:] == (2, 4) == ended[0]["size"][::-1] and [n - 5 for n in images[:, 0, 0]] == kept and kept[0] == 0 and len(kept) == ended[0]["saved"] > 1
    assert (np.diff(meta[:, 1]) >= 50).all() and len(rows) == ended[0]["images"] == 40 and ended[0]["instead"] == ended[0]["unsaved"] == 0
    assert followed == [((4, 8), k, k + 5) for k in range(40)]  # the tracking gets every image, and all of it
    assert [(index, saved) for _, _, file, index, saved in given if file] == [(k, -1) for k in range(40)]


def test_without_images_there_is_only_the_time_of_each(tmp_path):
    began, ended, given, _ = record(tmp_path, [(10.5, 50.5)], save={"images": "none"}, follow=lambda f: True, give_every_s=float("inf"))
    rows, kept = times_of(tmp_path, began[0]["base"])
    assert len(rows) == ended[0]["images"] == 40 and not kept and not given and ended[0]["saved"] == ended[0]["instead"] == ended[0]["unsaved"] == 0
    assert [p.name for p in tmp_path.iterdir()] == [f"{began[0]['base']}_eye_times.csv"]


@pytest.mark.parametrize("which", ["some", "none"])
def test_an_image_without_values_is_saved_itself(tmp_path, monkeypatch, which):
    """The tracking ends in the middle of the first recording. Both are complete all the same, and their images in the right order."""
    monkeypatch.setattr(memory, "WAIT_S", 0.5)
    taken = []
    began, ended, _, told = record(tmp_path, [(5.5, 30.5), (32.5, 45.5)], save={"images": which, "some_every_s": 1000.0}, follow=lambda f: taken.append(f) or len(taken) <= 10)
    for b, e, first, last in zip(began, ended, (5, 32), (30, 45)):
        rows, kept = times_of(tmp_path, b["base"])
        images = read_eye(tmp_path / f"{b['base']}_few.eye")[1]
        assert len(rows) == e["images"] == last - first and not e["unsaved"] and not e["problems"]
        assert [n - first for n in images[:, 0, 0]] == kept and len(kept) == e["saved"] == e["instead"] + (which == "some" and first == 5)
        assert set(range(10 if first == 5 else 0, last - first)) <= set(kept)
    assert len(kept) == 13 and [m[1]["file"] for m in told if m[0] == "ended"] == [1, 2]
    assert [m[0] for m in told if m[0] in ("began", "fell", "ended")] in (["began", "fell", "began", "ended", "fell", "ended"], ["began", "fell", "ended", "began", "fell", "ended"],
                                                                         ["began", "fell", "began", "fell", "ended", "ended"])


def test_the_oldest_image_is_saved_itself_when_the_line_is_full(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "WAIT_S", 60.0)
    read, go_on = Camera.read, threading.Event()

    def reads(self):
        if self.n == 40:
            go_on.set()
        return read(self)
    monkeypatch.setattr(Camera, "read", reads)
    began, ended, _, _ = record(tmp_path, [(10.5, 50.5)], save={"images": "none"}, follow=lambda f: go_on.wait(20), places=8)  # until then it hangs
    rows, kept = times_of(tmp_path, began[0]["base"])
    assert len(rows) == 40 and kept[:20] == list(range(20)) and len(kept) == ended[0]["instead"] < 40 and not ended[0]["problems"]


def test_a_recording_is_stopped_while_images_wait(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "WAIT_S", 0.5)
    began, ended, _, told = record(tmp_path, [(10.5, 100)], save={"images": "none"}, stop_at=30.5)
    rows, kept = times_of(tmp_path, began[0]["base"])
    assert len(rows) == len(kept) == ended[0]["images"] >= 20 and ended[0]["problems"] == ["ended before the signal went low: listening was stopped"] and told[-1][0] == "stopped"


@pytest.fixture
def given_up(monkeypatch):
    """A disk that fails is not waited for, as some seconds after Stop."""
    monkeypatch.setattr(Recorder, "LAST_S", -1)
    monkeypatch.setattr(Recorder, "_nobody_waits", lambda self: True)


def test_values_are_still_taken_when_the_few_images_cannot_be_written(given_up, tmp_path, monkeypatch):
    write, followed = EyeWriter.write, []

    def full(self, image, *times):
        if image[0, 0] >= 20:
            raise OSError("no space left")
        write(self, image, *times)
    monkeypatch.setattr(EyeWriter, "write", full)
    began, ended, _, told = record(tmp_path, [(5.5, 45.5)], save={"images": "some", "some_every_s": 1e-6}, follow=lambda f: followed.append(f.index) or True)
    assert followed == list(range(40)) and ended[0]["saved"] == 15 and ended[0]["unsaved"] == 25 and "no space left" in ended[0]["problems"][0]
    assert sum(m[0] == "error" and "images are being lost" in m[1] for m in told) == 1 and times_of(tmp_path, began[0]["base"])[1] == list(range(15))


def test_a_recording_as_a_video_holds_the_same_images(tmp_path):
    began, ended, given, _ = record(tmp_path, [(10.5, 50.5)], save={"format": "avi"})
    times, images = video.read_images(tmp_path / f"{began[0]['base']}_eye.avi")
    assert [round(images[n].mean()) for n in range(len(images))] == list(range(10, 50)) and ended[0]["saved"] == 40 and ended[0]["size"] == (8, 4)
    assert (np.diff(times[:, 1]) > 0).all() and {saved for *_, saved in given if saved >= 0} <= set(range(40))
    images.close()


def test_a_disk_that_is_given_up_is_told_and_the_rest_goes_on(given_up, tmp_path, monkeypatch):
    write = EyeWriter.write

    def full(self, image, *times):
        if image[0, 0] >= 20:
            raise OSError("no space left")
        write(self, image, *times)
    monkeypatch.setattr(EyeWriter, "write", full)
    began, ended, given, told = record(tmp_path, [(5.5, 40.5)], all_given=True)
    assert ended[0]["unsaved"] == 20 and ended[0]["saved"] == 15 and "no space left" in ended[0]["problems"][0]
    assert sum(m[0] == "error" for m in told if "images are being lost" in str(m[1])) == 1
    recorded, none = [(1, k) for k in range(15)] + [(1, -1)] * 20, (0, -1)  # -1: not saved
    assert [(file, saved) for _, _, file, _, saved in given] == [none] * 5 + recorded + [none] * 20


def test_after_stop_a_disk_that_fails_is_not_waited_for_for_ever(tmp_path, monkeypatch):
    def full(self, image, *times):
        raise OSError("no space left")
    monkeypatch.setattr(EyeWriter, "write", full)
    monkeypatch.setattr(Recorder, "LAST_S", 0.3)
    _, ended, _, told = record(tmp_path, [(5.5, 100)], stop_at=20.5)
    assert ended[0]["unsaved"] == ended[0]["images"] >= 15 and told[-1][0] == "stopped" and any(m[0] == "note" and "wait in memory" in m[1] for m in told)


def test_a_disk_that_is_too_slow_costs_images_and_not_the_recording(tmp_path, monkeypatch):
    write, read, taken, written = EyeWriter.write, Camera.read, [0], []

    def slow(self, image, *times):
        if image[0, 0] == 10:
            until(lambda: taken[-1] >= 35)
        write(self, image, *times)
        written.append(1)

    def quick(self):
        taken.append(self.n)
        if self.n == 40:
            until(lambda: len(written) >= 7)  # the disk has caught up, also on a slow computer: the last images are saved
        return read(self)
    monkeypatch.setattr(EyeWriter, "write", slow)
    monkeypatch.setattr(Camera, "read", quick)
    monkeypatch.setattr(Recorder, "WAITING_BYTES", 5 * 32)  # five images
    began, ended, given, told = record(tmp_path, [(10.5, 50.5)])
    saved = list(read_eye(tmp_path / f"{began[0]['base']}.eye")[1][:, 0, 0])
    assert saved[:7] == list(range(10, 17)) and saved[-1] == 49 and saved == sorted(saved)
    assert ended[0]["images"] == 40 and ended[0]["unsaved"] == 40 - len(saved) >= 18 and not ended[0]["lost"]
    assert [m[1] for m in told if m[0] == "error" and "no image" not in m[1]] == [f"{began[0]['base']}: images are being lost, writing them to the disk is too slow."]
    assert all(saved[place] == number for number, _, file, _, place in given if file and place >= 0)


# ------------------------------------------------------------------ the engine with its processes
@pytest.fixture
def make(tmp_path):
    made = []

    def make(first_s=0.4, high_s=1.0, period_s=2.5, tracking=None, save=None, listen=True, exposures=None, **simulation):
        cfg = settings(**(tracking or {}))
        cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"))
        cfg["training"]["labels_folder"] = str(tmp_path / "labels")
        cfg["simulation"].update(first_s=first_s, high_s=high_s, period_s=period_s, **simulation)
        cfg["save"].update(save or {})
        cfg["exposures"].update(exposures or {})
        e = BehaviourEngine(cfg)
        made.append(e)
        e.wait_ready()
        until(lambda: e.tracking_status != "loading")
        if listen:
            e.listen()
        return e
    yield make
    for e in made:
        e.shutdown()


def test_one_recording_per_signal_with_its_points(make, tmp_path):
    e = make(period_s=8.0)  # long: on a busy computer the third signal came before the end
    assert not e.startup().failed
    until(lambda: e.state == "recording" and e.latest() is not None and e.latest().points is not None)
    with pytest.raises(RuntimeError, match="during a recording"):
        e.set_tracking(binning=3)
    until(lambda: len(e.recordings) == 2)
    assert e.shutdown().failed == []
    assert [r["base"] for r in e.recordings] == ["S1-T1", "S1-T2"] and not any(r["problems"] for r in e.recordings)
    noted(e, "S1-T1", tmp_path / "data")
    assert sorted(p.name for p in (tmp_path / "data").iterdir()) == [f"S1-T{n}{end}" for n in (1, 2) for end in (".eye", "_eye.json", "_eye_points.csv")]
    meta, images = read_eye(tmp_path / "data" / "S1-T1.eye")
    rows, about = lines(tmp_path / "data" / "S1-T1_eye_points.csv"), json.loads((tmp_path / "data" / "S1-T1_eye.json").read_text())
    assert images.shape[1:] == (480, 744) and 28 <= len(images) == about["images"] == about["images_in_file"] <= 31 and about["images_lost"] == 0
    assert len(rows) == about["tracking"]["images"] > 5 and about["stack_id"] == 1 and about["started_by"] == "signal"
    assert all(float(r["clock_ms"]) == pytest.approx(meta[int(r["saved"]), 1], abs=0.001) for r in rows)  # each point belongs to its image
    cfg = settings()
    lamp = 0.5 * 744 + 0.05 * 480, 0.42 * 480  # the brightest spot in the simulated image
    assert abs(float(rows[5]["brightest_spot_x"]) - lamp[0]) < 1 and abs(float(rows[5]["brightest_spot_y"]) - lamp[1]) < 1
    again = offline.track(tmp_path / "data" / "S1-T1.eye", cfg["tracking"])["points"]
    assert all(np.allclose(again[int(r["saved"]), 0, :2], [float(r["brightest_spot_x"]), float(r["brightest_spot_y"])], atol=0.006) for r in rows)
    camera, = found_of("S1-T1", tmp_path / "data").sources  # the data viewer knows all of it
    assert camera.film.count == len(images) and camera.samples == len(rows) and camera.words == "Lined up by the start trigger" and not camera.problems
    assert camera.channels[:2] == [("Brightest spot x", "px"), ("Brightest spot y", "px")] and camera.span[1] == pytest.approx(about["seconds"], abs=0.1)


def test_the_files_of_a_recording_as_a_video(make, tmp_path):
    e = make(save={"format": "avi"}, period_s=60)
    until(lambda: e.recordings)
    e.shutdown()
    assert sorted(p.name for p in (tmp_path / "data").iterdir()) == ["S1-T1_eye.avi", "S1-T1_eye.json", "S1-T1_eye_points.csv", "S1-T1_eye_times.csv"]
    times, images = video.read_images(tmp_path / "data" / "S1-T1_eye.avi")
    about = json.loads((tmp_path / "data" / "S1-T1_eye.json").read_text())
    assert images.shape == (about["images"], 480, 744) and not e.recordings[0]["problems"] and about["saved"]["format"] == "avi" and about["image_size"] == [744, 480]
    assert images.rate == pytest.approx(30, abs=1.5) and (tmp_path / "data" / "S1-T1_eye.avi").stat().st_size < 0.35 * len(images) * 480 * 744
    rows = lines(tmp_path / "data" / "S1-T1_eye_points.csv")
    assert all(float(r["clock_ms"]) == pytest.approx(times[int(r["saved"]), 1], abs=0.001) for r in rows)
    images.close()
    # the points of the compressed images are those of the images of the camera
    again = offline.track(tmp_path / "data" / "S1-T1_eye.avi", settings()["tracking"])["points"]
    apart = [np.abs(again[int(r["saved"]), 0, :2] - [float(r["brightest_spot_x"]), float(r["brightest_spot_y"])]).max() for r in rows]
    assert len(apart) > 5 and max(apart) < 0.3
    camera, = found_of("S1-T1", tmp_path / "data").sources
    reader = FilmReader(camera)
    reader.want(1000)
    until(lambda: reader.camera.film.count or reader.error)
    assert not reader.error and camera.film.count == about["images"] and camera.film.size == (744, 480) and not camera.film.slow
    reader.close()


def test_without_the_library_for_videos_it_says_so_before_the_recording(make, monkeypatch):
    e = make(listen=False)
    monkeypatch.setitem(__import__("sys").modules, "av", None)
    with pytest.raises(RuntimeError, match="uv sync --extra behaviour-camera"):
        e.set_saving(format="avi")
    assert e.cfg["save"]["format"] == "eye"
    e.cfg["save"]["format"] = "avi"
    with pytest.raises(RuntimeError, match="uncompressed"):
        e.listen()
    e.set_saving(format="eye")
    e.listen()


def test_nothing_is_lost_while_the_tracking_is_much_too_slow(make, tmp_path):
    """The rule of the lab: raw data first. 200 images per second, and a tracking that takes far longer for one: it searches all of each image."""
    noise = EyeWriter(tmp_path / "film.eye")
    for n in range(12):
        noise.write(np.random.default_rng(n).integers(0, 255, (480, 640), np.uint8), n, n)
    noise.close()
    e = make(tracking={"method": "pupil", "binning": 1}, fps=200.0, file=str(tmp_path / "film.eye"), high_s=1.5, period_s=60)
    until(lambda: e.recordings)
    e.shutdown()
    about = json.loads((tmp_path / "data" / "S1-T1_eye.json").read_text())
    assert not e.recordings[0]["problems"] and about["images"] >= 285 and about["images_lost"] == 0
    assert 0 < about["tracking"]["images"] < 0.8 * about["images"]
    images = read_eye(tmp_path / "data" / "S1-T1.eye")[1]
    first = next(k for k in range(12) if (images[0] == read_eye(tmp_path / "film.eye")[1][k]).all())
    assert all((images[k] == read_eye(tmp_path / "film.eye")[1][(first + k) % 12]).all() for k in range(0, len(images), 17))


def test_a_computer_too_busy_for_the_tracking_is_told(make, monkeypatch):
    monkeypatch.setattr(BehaviourEngine, "STUCK_S", 0.3)
    e = make(period_s=60, listen=False)
    e._take = lambda *_: None  # no points come
    e.listen()
    until(lambda: e.tracking_state()[0] == "warning")
    until(lambda: e.recordings)
    assert e.recordings[0]["status"] == "Saved" and e.recordings[0]["images"] > 25 and not e.recordings[0]["followed"]
    until(lambda: any(level == "WARN" and "too busy to follow" in text for _, level, text in e.log))
    del e._take
    until(lambda: e.tracking_state()[1].endswith("after they arrive"))


def test_the_recording_goes_on_when_the_tracking_process_dies(make, tmp_path):
    e = make(high_s=120, period_s=150)
    until(lambda: (e.current() or {"images": 0})["images"] > 5)
    os.kill(e._tracking_process.pid, signal.SIGTERM)
    until(lambda: e.tracking_status == "failed")
    assert e.state == "recording" and "not touched" in e.tracking_error
    e.set_tracking(on=True)  # again, without stopping
    until(lambda: e.tracking_status == "ready", 60)  # a busy computer needs long to start a process
    since = e.current()["images"]
    until(lambda: (f := e.latest()) is not None and f.points is not None and f.index > since + 5)
    e.stop()
    until(lambda: e.recordings)
    meta, images = read_eye(tmp_path / "data" / "S1-T1.eye")
    about = json.loads((tmp_path / "data" / "S1-T1_eye.json").read_text())
    assert len(images) == about["images"] > since and about["images_lost"] == 0 and np.diff(meta[:, 1]).max() < 500
    assert int(lines(tmp_path / "data" / "S1-T1_eye_points.csv")[-1]["image"]) > since


def test_the_pupil_of_a_network_is_saved_and_its_points_can_be_chosen(make, tmp_path):
    e = make(tracking={"model": str(pupil_points.FILE), "binning": 1}, period_s=60, listen=False)
    assert e.tracker["parts"][0] == "pupil" and e.tracker["pupil_points"] == pupil_points.EDGE
    process = e._tracking_process
    e.set_tracking(pupil_points=[])
    until(lambda: e.tracker["parts"] == pupil_points.PARTS and not e.tracker["others"])
    e.set_tracking(pupil_points=None, min_likelihood=0.5)
    until(lambda: e.tracker["parts"][0] == "pupil" and e.tracking_status == "ready")
    e.listen()
    until(lambda: e.state == "recording" and e.latest() is not None and e.latest().file and e.latest().points is not None)
    for change in ({"pupil_points": []}, {"min_likelihood": 0.7}):  # the file has one meaning from its beginning to its end
        with pytest.raises(RuntimeError, match="during a recording"):
            e.set_tracking(**change)
    e.set_tracking(max_rate_hz=20.0)
    until(lambda: e.recordings)
    assert e._tracking_process is process and not e.recordings[0]["problems"]
    e.shutdown()
    rows, about = lines(tmp_path / "data" / "S1-T1_eye_points.csv"), json.loads((tmp_path / "data" / "S1-T1_eye.json").read_text())
    assert about["tracking"]["pupil_points"] == pupil_points.EDGE and len(rows) > 1
    low, high = 0.08 * 480, 0.26 * 480  # of the simulated pupil
    assert all(low < float(r["pupil_diameter"]) < high and abs(float(r["pupil_x"]) - float(r["nose_x"])) < 0.01 for r in rows)


def test_what_was_saved_is_kept_when_the_camera_process_dies(make, tmp_path):
    e = make(high_s=30, period_s=60)
    e.WAITS_S = ()  # by hand here
    until(lambda: (e.current() or {"images": 0})["images"] > 10)
    tracking = e._tracking_process
    os.kill(e._camera_process.pid, signal.SIGTERM)
    until(lambda: e.recordings)
    assert e.recordings[0]["base"] == "S1-T1" and "unexpectedly" in e.recordings[0]["problems"][0] and not e.listening and e.state == "idle"
    assert len(read_eye(tmp_path / "data" / "S1-T1.eye")[1]) > 10
    e.connect()
    until(lambda: e.ready and e._tracking_process is not None)
    assert not tracking.is_alive() and e._tracking_process is not tracking  # not one more beside it


@pytest.mark.parametrize("how", ["SIGKILL", "SIGSTOP"])
def test_the_next_recording_is_there_after_the_camera_process_died_or_hung(make, monkeypatch, how):
    if not hasattr(signal, how):
        pytest.skip("not on this system")
    monkeypatch.setattr("pyris.engine.hangs.EVERY_S", 0.1)
    e = make(high_s=30, period_s=60)
    e.WAITS_S = (0.1,) * 3
    until(lambda: (e.current() or {"images": 0})["images"] > 10)
    os.kill(e._camera_process.pid, getattr(signal, how))
    until(lambda: e.recordings and e.listening and e.state == "recording")
    assert "unexpectedly" in e.recordings[0]["problems"][0]
    assert any("does not answer" in text for *_, text in e.log) == (how == "SIGSTOP")
    e.stop()
    until(lambda: len(e.recordings) == 2)
    assert [p for p in e.recordings[1]["problems"] if "stopped" not in p] == []


def test_stop_after_the_camera_process_died_ends_the_tries_to_listen_again(make):
    e = make(high_s=30, period_s=60)
    e.WAITS_S = (0.5,) * 3
    e._camera_process.kill()
    until(lambda: not e.listening)
    e.stop()
    time.sleep(1)
    assert not e.listening and not e.starting


PROGRAM = """
import json, sys, time
from pyris.engine.behaviour.engine import BehaviourEngine
e = BehaviourEngine(json.loads(sys.argv[1]))
e.wait_ready()
while e.tracking_status == "loading":
    time.sleep(0.01)
e.listen()
e.record_by_hand(sys.argv[2] == "by hand")
while (e.current() or {"images": 0})["images"] < 10:
    time.sleep(0.01)
print("recording", flush=True)
time.sleep(600)
"""


@pytest.mark.parametrize("started, format", [("signal", "avi"), ("by hand", "eye"), ("signal", "few")])
def test_a_recording_goes_on_to_its_end_when_the_program_with_the_window_crashes(tmp_path, started, format):
    """few: not every image is saved. The tracking ends with the program, so from then on each one is."""
    cfg = settings(on=format == "few")
    cfg.update(save_folder=str(tmp_path / "data"), test_stack_id_folder=str(tmp_path / "ids"), min_free_disk_gb=0, _path=str(tmp_path / "rig.yaml"))
    cfg["simulation"].update(first_s=0.5 if started == "signal" else 600, high_s=6.0, period_s=10.0)
    cfg["save"].update({"images": "some"} if format == "few" else {"format": format})
    program = subprocess.Popen([sys.executable, "-c", PROGRAM, json.dumps(cfg), started], stdout=subprocess.PIPE, text=True)
    assert program.stdout.readline() == "recording\n"
    program.kill()
    program.wait()

    def saved_s():
        if format == "eye":
            return read_eye(next((tmp_path / "data").glob("behaviour_*.eye")))[0][-1, 0] / 1000
        try:
            return float(lines(next((tmp_path / "data").glob("behaviour_*_eye_times.csv")))[-1]["ms"]) / 1000
        except (TypeError, ValueError):  # its last line is being written
            return 0.0
    if started == "signal":
        until(lambda: saved_s() > 5)
    time.sleep(6)  # the next signal would come 4 s after the first one fell. A recording by hand has no end of its own: it ends at once
    end = saved_s()
    time.sleep(0.5)
    assert saved_s() == end and (end < 7 or started == "by hand")
    assert sorted(p.suffix for p in (tmp_path / "data").iterdir()) == {"avi": [".avi", ".csv"], "eye": [".eye"], "few": [".csv", ".csv", ".eye"]}[format]
    if format == "avi":
        times, images = video.read_images(next((tmp_path / "data").glob("*.avi")))
        assert len(times) == len(images) > 100
    elif format == "few":
        times, rows = (lines(next((tmp_path / "data").glob(f"*_eye_{what}.csv"))) for what in ("times", "points"))
        assert {r["image"] for r in times if not r["saved"]} <= {r["image"] for r in rows} and len(times) > 170 and all(r["saved"] for r in times[-100:])
    found, = find_recordings(tmp_path / "data", signals=True)  # in the data viewer
    camera, = found_of(found["base"], tmp_path / "data").sources
    assert list(found["signals"]) == ["Camera"] and camera.film.ends[1] == pytest.approx(end, abs=0.001)


def test_by_hand_without_a_signal_and_stopped_in_the_middle(make, tmp_path):
    e = make(first_s=60, listen=False)
    e.record_by_hand(True)
    until(lambda: (e.current() or {"images": 0})["images"] > 5)
    e.stop()
    until(lambda: e.recordings and e.state == "idle")
    r = e.recordings[0]
    assert r["base"].startswith("behaviour_") and r["stack_id"] is None and [p for p in r["problems"] if "stopped" not in p] == []
    assert json.loads((tmp_path / "data" / f"{r['base']}_eye.json").read_text())["started_by"] == "hand"


def test_a_recording_by_hand_keeps_to_the_limit_in_the_settings(make, tmp_path):
    e = make(first_s=60)
    e.cfg["storage"]["max_file_min"] = 1 / 60
    e.record_by_hand(True)
    until(lambda: len(e.recordings) >= 2)
    e.record_by_hand(False)
    until(lambda: e.state == "live" and not e._files)
    assert not any(r["problems"] for r in e.recordings) and all(1 <= r["seconds"] < 2 for r in e.recordings[:-1])
    clock = []
    for r in e.recordings:
        meta, points = read_eye(tmp_path / "data" / f"{r['base']}.eye")[0], tmp_path / "data" / f"{r['base']}_eye_points.csv"
        rows = lines(points) if points.exists() else []  # none: a very short last file, or a busy computer. It is told, and the images are saved
        assert len(meta) == r["images"] and len(rows) == r["followed"] and points.exists() == (r["followed"] > 0)
        assert r["followed"] or any(r["base"] in t and "too busy to follow" in t for *_, t in e.log)
        assert all(float(p["clock_ms"]) == pytest.approx(meta[int(p["saved"]), 1], abs=0.001) for p in rows)
        clock += list(meta[:, 1])
    assert any(r["followed"] for r in e.recordings)
    assert (np.diff(clock) > 0).all() and e.file_bytes_per_s == pytest.approx(744 * 480 * 30, rel=0.3)
    e.cfg["storage"]["limit_file"] = False
    e.record_by_hand(True)
    files = len(e.recordings)
    until(lambda: (e.current() or {"seconds": 0})["seconds"] > 1.5)
    assert len(e.recordings) == files


def test_an_older_file_is_never_written_over(make, tmp_path):
    (tmp_path / "data").mkdir()
    old = tmp_path / "data" / "S1-T1_eye.json"
    old.write_text("old")
    e = make()
    until(lambda: e.recordings)
    r = e.recordings[0]
    assert old.read_text() == "old" and r["base"].startswith("behaviour_") and "already" in r["problems"][0]
    assert (tmp_path / "data" / f"{r['base']}.eye").exists()


def test_what_is_saved_can_be_changed_from_one_recording_to_the_next(make, tmp_path):
    e = make(high_s=1.0, period_s=2.0)
    until(lambda: e.state == "recording")
    e.set_saving(region=[100.4, 50, 300, 200], ending="body")  # this one stays as it is
    with pytest.raises(ValueError):
        e.set_saving(images="nothing")
    until(lambda: len(e.recordings) == 2)
    assert read_eye(tmp_path / "data" / "S1-T1.eye")[1].shape[1:] == (480, 744) and read_eye(tmp_path / "data" / "S1-T2.body")[1].shape[1:] == (200, 300)
    assert json.loads((tmp_path / "data" / "S1-T1_eye.json").read_text())["saved"]["region"] is None
    assert json.loads((tmp_path / "data" / "S1-T2_body.json").read_text())["saved"]["region"] == [100, 50, 300, 200]
    camera, = found_of("S1-T2", tmp_path / "data").sources
    assert camera.label == "Behaviour camera, body" and camera.corner == (100, 50) and camera.film.size == (300, 200)


def test_without_a_network_it_records_only(make, tmp_path):
    e = make(tracking={"on": False})
    until(lambda: e.recordings)
    assert e.tracking_state() == ("idle", "Off") and not e.recordings[0]["problems"] and e.latest().points is None
    assert not (tmp_path / "data" / "S1-T1_eye_points.csv").exists()
    camera, = found_of("S1-T1", tmp_path / "data").sources
    assert camera.film and not camera.channels


def test_a_signal_that_was_not_watched_for_a_moment_gives_no_second_number():
    told = {"now": None}
    f = Follower(lambda: told["now"])
    f.restart()
    f.look_before()
    told["now"] = {"stack_ids": [5, 6, 7], "recording": "S1-T5", "written": "x"}
    first = f.rise(False, True)
    assert first.done.wait(10) and first.number == 5
    first.fell.set()
    f.may_have_missed("the computer was busy")
    second = f.rise(True, True)
    second.fell.set()
    assert second.done.wait(10) and second.number is None and second.why == "the computer was busy, probably S1-T6 or S1-T7"
    told["now"] = {**told["now"], "stack_ids": [5, 6, 7, 8], "file_min": 5.0}
    third = f.rise(True, True)  # a number that is new just after a rise belongs to this rise
    assert third.done.wait(10) and third.number == 8


# ------------------------------------------------------------------ recorded files, cameras
def test_recorded_files_are_followed_again_and_can_be_played(tmp_path, capsys):
    w = EyeWriter(tmp_path / "S1-T9.eye")
    for n in range(12):
        w.write(spot(150 + n, 120, 40), 33.0 * n, 1000 + 33.0 * n)
    w.close()
    before = (tmp_path / "S1-T9.eye").read_bytes()
    for how in (["--model", "example"], ["--pupil"], ["--model", str(pupil_points.FILE), "--pupil-points", *pupil_points.EDGE[:3]]):
        out = tmp_path / str(len(how))
        offline.main([str(tmp_path / "S1-T9.eye"), "--binning", "2", *how, "--out", str(out)])
        rows = lines(out / "S1-T9_eye_tracked.csv")
        assert [float(next(v for k, v in r.items() if k.endswith("_x"))) for r in rows] == pytest.approx(np.arange(150, 162), abs=0.6)
        assert found_of("S1-T9", out).files
    assert "12 images" in capsys.readouterr().out and (tmp_path / "S1-T9.eye").read_bytes() == before
    few, times = EyeWriter(tmp_path / "S1-T8_few.eye"), TimesWriter(tmp_path / "S1-T8_eye_times.csv")
    for n in range(12):
        if n in (0, 6, 7):
            few.write(spot(150 + n, 120, 40), 33.0 * n, 1000 + 33.0 * n)
        times.write((0, 6, 7).index(n) if n in (0, 6, 7) else -1, n, 33.0 * n, 1000 + 33.0 * n)
    few.close()
    times.close()
    offline.main([str(tmp_path / "S1-T8_few.eye"), "--pupil"])
    rows = lines(tmp_path / "S1-T8_eye_tracked.csv")
    assert [(r["image"], r["saved"], bool(r["face_motion"])) for r in rows] == [("0", "0", False), ("6", "1", False), ("7", "2", True)]
    assert [float(r["pupil_x"]) for r in rows] == pytest.approx([150, 156, 157], abs=0.6) and rows[1]["clock_ms"] == "1198.000"
    cfg = settings()
    cfg["simulation"].update(file=str(tmp_path / "S1-T9.eye"), fps=500.0)
    camera = SimulatedBehaviourCamera(cfg)
    camera.open()
    camera.start()
    got = [camera.read() for _ in range(13)]
    assert (camera.width, camera.height) == (300, 200) and (got[12][0] == got[0][0]).all() and [n for _, n, _ in got] == list(range(13))


@pytest.mark.parametrize("kind, off", [("avi", 0.5), ("eye", 0.0011)])  # .eye: the last of three decimals can be rounded the other way
def test_the_values_beside_the_video_are_those_that_are_found_in_it_afterwards(make, tmp_path, kind, off):
    """Video and values in parallel, as it comes: both can be compared before the video is left out."""
    assert (BEHAVIOUR["save"]["images"], BEHAVIOUR["save"]["format"]) == ("all", "avi")
    e = make(tracking={"method": "pupil"}, save={"format": kind}, high_s=2.0, period_s=20.0)
    until(lambda: e.recordings)
    video_file = tmp_path / "data" / ("S1-T1_eye.avi" if kind == "avi" else "S1-T1.eye")
    offline.main([str(video_file), "--pupil", "--binning", str(e.cfg["tracking"]["binning"])])
    live, after = ({r["image"]: r for r in lines(tmp_path / "data" / f"S1-T1_eye_{name}.csv")} for name in ("points", "tracked"))
    assert len(after) == e.recordings[0]["images"] > 50 and len(live) > 5 and live.keys() <= after.keys()
    for name in ("pupil_x", "pupil_y", "pupil_diameter"):
        assert [float(r[name]) for r in live.values()] == pytest.approx([float(after[n][name]) for n in live], abs=off)
    if kind == "eye":  # these two follow each grey value
        for name in ("eye_brightness", "face_motion"):
            both = [(float(r[name]), float(after[n][name])) for n, r in live.items() if r[name] and after[n][name]]
            assert len(both) > 3 and all(a == pytest.approx(b, abs=0.001) for a, b in both)


def test_the_simulated_eye_is_followed():
    cfg = settings(method="pupil", binning=2)
    cfg["simulation"].update(width=372, height=240)
    camera = SimulatedBehaviourCamera(cfg)
    camera.open()
    tracker, off = trackers.load(cfg["tracking"], 372, 240), []
    for n in range(0, 600, 5):
        points, others = tracker.find(camera.draw(n))
        truth = camera.truth(n)
        off.append((points[0, 0] - truth["x"], points[0, 1] - truth["y"], others[0] - truth["diameter"]))
    assert np.isfinite(off).all(1).mean() > 0.95 and np.abs(np.nanmedian(off, axis=0)).max() < 0.7


def test_the_real_camera_without_its_name_is_an_error():
    with pytest.raises(RuntimeError, match="No camera is named"):
        ImaqdxCamera(settings()).open()


def test_kinds_of_images_of_the_real_camera():
    c = ImaqdxCamera(settings())
    c.width, c.height = 4, 2
    gray = np.arange(8, dtype=np.uint8)
    pairs = np.stack([gray, np.full(8, 128, np.uint8)], axis=1)
    for name, data in (("Mono 8", gray), ("YUY2", pairs.ravel()), ("UYVY", pairs[:, ::-1].ravel())):
        c._format = name
        assert (c._gray(data) == gray.reshape(2, 4)).all()
    c._format = "Mono 16"
    with pytest.raises(RuntimeError, match="cannot be used"):
        c._gray(np.zeros(16, np.uint8))


def test_points_in_the_image():
    assert in_the_image(np.array([[0, 0, 1.0]]), None, 100, 100, 1).tolist() == [[0, 0, 1]]
    assert in_the_image(np.array([[0, 0, 1.0]]), [10, 20, 64, 64], 100, 100, 4).tolist() == [[11.5, 21.5, 1]]


# ------------------------------------------------------------------ not every image is saved
def test_the_line_first_in_first_out(monkeypatch):
    line = Line(64, places=8)
    other = Line(*line.shared)

    def put(n, t=None):
        return line.put(np.full((8, 8), n, np.uint8), n, time.perf_counter() if t is None else t, 1, n, waits=True)
    try:
        assert line.places == other.places == 8 and other.next() is None
        t = time.perf_counter()
        assert [put(n, t) for n in range(4)] == [0, 1, 2, 3]
        assert [other.next(k).image[0, 0] for k in (-1, 0, 1, 2)] == [0, 1, 2, 3] and other.next(3) is None and other.next().waits
        assert not any(line.is_done(n) or line.must_go(n, t) for n in range(4))
        other.done(0), other.done(2)
        assert [line.is_done(n) for n in range(4)] == [True, False, True, False] and other.next().number == 1 and other.next(1).number == 3
        for n in range(4, 8):
            put(n)
        assert line.must_go(0, t) and not line.must_go(1, t) and (line.image(1) == 1).all() and line.image(1).shape == (8, 8)  # the next one needs the place of 0
        assert put(8) == 8 and not line.is_done(8) and line.must_go(1, t)
        other.done(0)  # too late: 8 has this place now
        assert not line.is_done(8) and other.next(5).number == 6 and other.next().number == 3  # 1 has less than a quarter of the line before it
        monkeypatch.setattr(memory, "WAIT_S", 0.0)
        assert other.next() is None and line.must_go(8, t)  # it has waited too long
    finally:
        other.close()
        line.close()
    for pixels, places in ((744 * 480, MANY), (5000 * 5000, PLACES)):
        line = Line(pixels)
        assert line.places == places
        line.close()


PUPIL = {"method": "pupil", "pupil": {**BEHAVIOUR["tracking"]["pupil"], "pad": [0, 380, 200, 100]}}


def picture(k):
    """Its first pixel says which one it is, and so does the place of the bright spot: (12 + k / 2, 20)."""
    image = np.full((96, 128), k, np.uint8)
    image[17:24, 9 + k // 2:16 + k // 2] = 255
    return image


@pytest.fixture
def pictures(tmp_path):
    """For simulation.file: 150 of them, over and over."""
    writer = EyeWriter(tmp_path / "film.eye")
    for k in range(150):
        writer.write(picture(k), k, k)
    writer.close()
    return str(tmp_path / "film.eye")


def of_the_pictures(folder, base="S1-T1"):
    """(what its .json says, the lines with the values, {which image of the recording: which one in the file}) of a recording that does not keep every image.
    Of each image there are the values or the image itself."""
    about, times = json.loads((folder / f"{base}_eye.json").read_text()), lines(folder / f"{base}_eye_times.csv")
    rows = lines(folder / f"{base}_eye_points.csv") if (folder / f"{base}_eye_points.csv").exists() else []
    assert [int(r["image"]) for r in times] == list(range(about["images"])) and np.all(np.diff([float(r["clock_ms"]) for r in times]) > 0)
    kept = {int(r["image"]): int(r["saved"]) for r in times if r["saved"]}
    assert list(kept.values()) == list(range(about["images_in_file"])) and about["images_lost"] == about["images_not_saved"] == 0
    if kept:
        meta, images = read_eye(folder / f"{base}_few.eye")
        assert len(images) == len(kept) and all(meta[k, 1] == pytest.approx(float(times[n]["clock_ms"]), abs=0.001) for n, k in kept.items())
        first = int(images[0, 0, 0]) - next(iter(kept))
        assert all((images[k] == picture((first + n) % 150)).all() for n, k in kept.items())  # the right ones
    valued = {int(r["image"]) for r in rows}
    assert valued | set(kept) == set(range(about["images"])) and about["images_without_values"] == about["images"] - len(valued) <= about["images_instead_of_values"]
    assert all((r["ms"], r["clock_ms"]) == (times[int(r["image"])]["ms"], times[int(r["image"])]["clock_ms"]) for r in rows)
    return about, rows, kept


def test_only_the_values_are_saved(make, tmp_path):
    e = make(tracking=PUPIL, save={"images": "none", "format": "avi"}, period_s=20.0)
    until(lambda: e.state == "recording")
    assert e.current()["saved"] == "none" and 0 < e.file_bytes_per_s < 1e4
    until(lambda: e.recordings)
    assert not e.recordings[0]["problems"] and e.recordings[0]["bytes"] > 1000
    data = tmp_path / "data"
    rows, times, about = lines(data / "S1-T1_eye_points.csv"), lines(data / "S1-T1_eye_times.csv"), json.loads((data / "S1-T1_eye.json").read_text())
    assert about["images"] == len(times) > 20 and about["saved"]["images"] == "none" and about["images_without_values"] <= about["images_instead_of_values"] == about["images_in_file"]
    names = {p.name for p in data.iterdir() if p.name.startswith("S1-T1_")} - {"S1-T1_few.eye"}  # it is only there if this computer was too busy for some images
    assert names == {"S1-T1_eye.json", "S1-T1_eye_points.csv", "S1-T1_eye_times.csv"}
    assert all(r[c] for r in rows for c in ("pupil_x", "pupil_y", "pupil_diameter", "whisker_pad_x", "whisker_pad_y", "eye_brightness")) and not any(r["saved"] for r in rows)
    assert about["tracking"]["others"] == [*trackers.SHAPE, "pupil_brightness", "whisker_pad_motion", *Face.NAMES]
    camera, = found_of("S1-T1", data).sources
    assert camera.samples == len(rows) > 5 and not camera.problems
    assert [(r["base"], list(r["signals"])) for r in find_recordings(data, signals=True)] == [("S1-T1", ["Camera"])]  # listed, also without any image


def test_the_movement_of_the_face_is_the_one_in_the_saved_part(make, tmp_path, pictures):
    e = make(tracking={"method": "pupil"}, save={"images": "none"}, file=pictures, period_s=20.0, listen=False)
    e.set_saving(region=[60, 40, 64, 52])  # there every image is brighter by 1 than the one before, only the first one is darker than the last one
    e.listen()
    until(lambda: e.recordings)
    rows = lines(tmp_path / "data" / "S1-T1_eye_points.csv")
    motion = [r["face_motion"] for before, r in zip(rows, rows[1:]) if int(r["image"]) == int(before["image"]) + 1]
    assert len(motion) > 5 and motion.count("2500.000") >= len(motion) - 1 and set(motion) <= {"2500.000", "0.000"}


def test_a_few_images_are_saved_and_the_values_of_all(make, tmp_path, pictures):
    e = make(tracking={"min_likelihood": 0.0}, save={"images": "some", "some_every_s": 0.5}, file=pictures, high_s=2.0, period_s=20.0)
    until(lambda: e.state == "recording")
    assert e.current()["saved"] == "some" and 0 < e.file_bytes_per_s < 1e5
    until(lambda: e.recordings)
    e.shutdown()
    data = tmp_path / "data"
    about, rows, kept = of_the_pictures(data)
    assert not about["problems"] and about["images"] > 50 and 0 in kept and len(rows) > 5
    due = [n for n in kept if n not in {int(r["image"]) for r in rows}] if about["images_instead_of_values"] else list(kept)
    assert about["images_instead_of_values"] or 4 <= len(due) <= 5 and all(12 <= d <= 18 for d in np.diff(due))
    look = found_of("S1-T1", data)
    camera, = look.sources  # in the data viewer each point is at its image
    assert camera.few and camera.film.count == len(kept) and camera.samples == len(rows) and {p.name for p in look.files} == {p.name for p in data.iterdir()}
    images, valued = read_eye(data / "S1-T1_few.eye")[1], {int(r["image"]) for r in rows}
    for n, k in kept.items():
        at = camera.points(k)[0][0, :2]
        assert np.allclose(at, (12 + int(images[k, 0, 0]) // 2, 20), atol=1) if n in valued else np.isnan(at).all()
    assert [(r["base"], list(r["signals"])) for r in find_recordings(data, signals=True)] == [("S1-T1", ["Camera"])]


@pytest.mark.parametrize("which", ["some", "none"])
def test_when_the_tracking_dies_the_images_are_saved_from_then_on(make, tmp_path, pictures, monkeypatch, which):
    monkeypatch.setattr(BehaviourEngine, "MANY_INSTEAD", 0)  # on a busy computer there are so many images before and after that these are few
    e = make(save={"images": which}, file=pictures, high_s=120, period_s=150)
    until(lambda: len(e._points) > 10 and e.current())
    e._tracking_process.kill()
    until(lambda: e.tracking_status == "failed")
    assert e.tracking_error == "The tracking has ended unexpectedly. All images are saved from now on."
    until(lambda: e.current()["instead"] > 10)
    e.set_tracking(on=True)  # again, without stopping
    until(lambda: e.tracking_status == "ready", 60)
    since = e.current()["images"]
    until(lambda: any(p[0] > e._current.rise + since / 30 for p in list(e._points)))
    e.stop()
    until(lambda: e.recordings)
    about, rows, kept = of_the_pictures(tmp_path / "data")
    assert about["images_instead_of_values"] > 10 and int(rows[-1]["image"]) > since and e.recordings[0]["status"] == "Problem"  # only because it was stopped
    assert len(about["problems"]) == 1 and "listening was stopped" in about["problems"][0]
    until(lambda: any(level == "WARN" and "were saved for want of their values" in text for _, level, text in e.log))  # it is said last


def test_values_that_cannot_be_written_are_saved_as_images(make, tmp_path, pictures, monkeypatch):
    write = PointsWriter.write

    def full(self, *values):
        if self.lines == 10:
            raise OSError(28, "No space left on device")
        write(self, *values)
    monkeypatch.setattr(PointsWriter, "write", full)
    e = make(save={"images": "none"}, file=pictures, high_s=2.0, period_s=20.0)
    until(lambda: e.recordings)
    about, rows, kept = of_the_pictures(tmp_path / "data")
    assert len(rows) == 10 and len(kept) >= about["images"] - 10 > 40 and "the points could not be written" in about["problems"][0]


@pytest.mark.parametrize("save", [{"images": "some", "format": "avi"}, {"images": "none"}])
def test_the_images_are_saved_as_long_as_nothing_gives_the_values(make, tmp_path, save):
    e = make(tracking=PUPIL, save=save, period_s=4.0, listen=False)
    assert e.gives_values
    e._tracking_process.kill()
    until(lambda: e.tracking_status == "failed")
    e.listen()
    until(lambda: e.recordings)
    ending = "_eye.avi" if "format" in save else ".eye"
    images = video.read_images(tmp_path / "data" / f"S1-T1{ending}")[1]
    assert len(images) == e.recordings[0]["images"] > 20 and any("so all images are saved" in text for _, _, text in e.log)
    e.set_tracking()  # it is started again
    until(lambda: e.tracking_status == "ready" and e.state == "live" and not e._files)  # one that began before is in the list
    done = len(e.recordings)
    until(lambda: len(e.recordings) > done)
    assert not e.recordings[-1]["problems"] and not (tmp_path / "data" / f"{e.recordings[-1]['base']}{ending}").exists()


@pytest.mark.parametrize("tracking", [{"on": False}, {"model": ""}])
def test_without_anything_to_follow_all_images_are_saved(make, tmp_path, tracking):
    e = make(tracking=tracking, save={"images": "some"})
    assert not e.gives_values
    until(lambda: e.recordings)
    assert not e.recordings[0]["problems"] and len(read_eye(tmp_path / "data" / "S1-T1.eye")[1]) == e.recordings[0]["images"] > 20
    assert not any(level == "WARN" for _, level, _ in e.log)


def test_the_example_network_gives_no_values_of_a_real_camera(make):
    e = make(listen=False)
    assert e.gives_values
    e.cfg["hardware"]["behaviour_camera"] = "imaqdx"
    assert not e.gives_values and e._saving()["images"] == "all"
    e.cfg["tracking"]["clicked"] = ["snout"]
    assert e.gives_values


def test_the_values_of_a_recording_may_come_before_it_is_known(make):
    e = make(listen=False, tracking=PUPIL)
    e._take(5, 0, -1, 1.0, 1.0, 1.0, np.zeros((2, 3)), (0.0,) * 6, 0)
    assert [v[0] for v in e._early] == [5] and not e._line.is_done(0)
