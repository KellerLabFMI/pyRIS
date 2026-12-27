"""The behaviour camera with much or little room on the computer. If images wait until they are saved, the live view and the tracking give way, and
all images are saved. If there are cores to spare, a network works on several images at the same time."""

import collections
import json
import math
import os
import queue
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from test_behaviour import lines, make, record, spot, until  # noqa: F401  make is a fixture
from test_behaviour_window import make as window  # noqa: F401  a fixture

from pyris.engine.behaviour import camera, model, tracking
from pyris.engine.behaviour.engine import DRAWN, BehaviourEngine
from pyris.engine.behaviour.eyefile import EyeWriter, read_eye
from pyris.engine.behaviour.frames import Frames, Line
from pyris.engine.behaviour.room import STEPS, Room


# ------------------------------------------------------------------ little room
def messages(room, begin: float, seconds: float, late_s: float, recording: bool = True) -> list[tuple[float, int]]:
    """As from the camera process, five per second: (time, level) of each step."""
    return [(round(t, 1), room.level) for n in range(round(5 * seconds)) if room.look(recording, t := begin + n / 5, late_s)]


def test_view_and_tracking_give_way_step_by_step_and_come_back():
    log = []
    room = Room(lambda words, level: log.append((level, words)))
    assert messages(room, 0, 60, 0.005) == [] and room.step == STEPS[0]  # as usual
    assert messages(room, 60, 0.4, 2.0) == messages(room, 61, 5, 0.005) == []  # after a short halt of the disk
    assert messages(room, 100, 5, 0.3) == [(100.6, 1), (101.2, 2), (101.8, 3)]  # late all the time
    assert [(step.view_hz, step.tracking_hz) for step in STEPS[::3]] == [(20, math.inf), (0, 0)]
    assert messages(room, 105, 35, 0.005) == [(115.0, 2), (125.2, 1), (135.4, 0)]
    assert [level for level, _ in log] == 3 * ["WARN"] + 3 * ["INFO"]
    assert "0.3 s" in log[2][1] and "paused from now on" in log[2][1] and "has caught up. Full live view" in log[5][1]


def test_a_step_up_that_was_too_early_is_tried_later_the_next_time():
    room = Room(lambda *_: None)
    tried, t = [], 0.0
    while len(tried) < 8:
        t += 0.2
        before = room.level
        if room.look(True, t, 0.2 if room.level == 0 else 0.005) and room.level < before:  # the full view is too much for this computer
            tried.append(t)
    assert np.diff(tried) == pytest.approx([20, 40, 80, 160, 320, 320, 320], abs=2)
    messages(room, t, 0.4, 0.005, recording=False)
    assert room.level == 0  # nothing is held back between two recordings
    assert [level for _, level in messages(room, t + 1, 1.2, 0.2)] == [1]
    assert messages(room, t + 3, 12, 0.005)[0][0] == pytest.approx(t + 12, abs=1)  # and the next one begins with the short time again


def test_how_long_images_waited_is_told_and_only_a_few_are_given_away(tmp_path, monkeypatch):
    class Slow(EyeWriter):
        def write(self, image, *times):
            time.sleep(0.5 if image[0, 0] == 30 else 0)
            super().write(image, *times)
    monkeypatch.setattr(camera, "EyeWriter", Slow)
    monkeypatch.setattr(camera.Recorder, "TOLD_S", 0.0)
    _, ended, everything, told = record(tmp_path, [(10.5, 60.5)], all_given=True)
    late = {m[1]["images"]: m[1]["late"] for m in told if m[0] == "now"}
    assert late[21] >= 0.5 > late[15] and ended[0]["saved"] == 50 and len(everything) == 60  # image 30 of the camera is number 21 of the recording
    _, ended, given, _ = record(tmp_path, [(10.5, 60.5)], give_every_s=math.inf)
    assert not given and ended[0]["saved"] == 50


def test_a_recording_that_does_not_keep_up_has_all_images(make, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(Room, "LATE_S", -1.0)  # every image is late
    monkeypatch.setattr(Room, "HOLD_S", 0.2)
    e = make(high_s=4.0, period_s=60)
    until(lambda: e.state == "recording" and e.latest() is not None and e.latest().points is not None)
    until(lambda: e.room.level == 3)
    assert e.tracking_state() == ("warning", "Paused, so that the recording can catch up")
    time.sleep(0.3)
    shown = e.latest().number
    time.sleep(0.5)
    assert e.latest().number == shown and e.state == "recording"  # the window gets nothing either
    until(lambda: e.recordings)
    until(lambda: e.room.level == 0 and e.latest().number > shown and e.latest().points is not None)  # at once after the recording
    assert e.tracking_state()[0] == "ok"
    e.shutdown()
    about = json.loads((tmp_path / "data" / "S1-T1_eye.json").read_text())
    assert about["images"] == about["images_in_file"] == len(read_eye(tmp_path / "data" / "S1-T1.eye")[1]) > 100 and not about["problems"]
    assert 0 < about["tracking"]["images"] < 0.6 * about["images"]
    assert sum("Images waited" in text for _, _, text in e.log) == 3


def test_the_window_shows_less_and_says_why(window):  # noqa: F811
    w = window(first_s=60)
    w.until(lambda: w.image._frame is not None and w.image._frame.shape == (480, 744) and len(w.points.data) == 1)
    place = w.points.data[0]["x"]
    assert w.room_state.isHidden()
    room = w.engine.room
    room.look = lambda *_: False  # the step stays as it is set here
    room.level = 2
    w.until(lambda: w.image._frame.shape == (120, 186))
    assert w.image._rect.width() == 744 and w.image._rect.height() == 480 and w.points.data[0]["x"] == pytest.approx(place, abs=2)
    assert w.room_state.isVisible() and w.room_state.text() == "The recording goes first. Live view once per second, tracking 5 times per second"
    room.level = 3
    w.until(lambda: "paused" in w.room_state.text())
    count = w._count
    w.until(lambda: w.engine._images.newest(count[0] + 20) is not None)
    assert w._count == count
    room.level = 0
    w.until(lambda: w._count != count and w.image._frame.shape == (480, 744) and w.room_state.isHidden())


# ------------------------------------------------------------------ cores to spare
def test_how_many_cores_a_network_uses(monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 16)
    assert [model.cores_for(n) for n in (0, 1, 2, 30)] == [14, 1, 2, 30]
    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    assert model.cores_for(0) == 1
    assert [model.PoseModel("example", n).at_a_time for n in (1, 2, 5)] == [1, 2, 5]


def test_few_images_have_help_and_many_get_one_thread_each():
    net, used, go_on = model.PoseModel("example", 5), [], threading.Event()

    class Session:
        def __init__(self, name):
            self.name = name

        def run(self, _, image):
            used.append(self.name)
            assert go_on.wait(10)
            return [np.zeros((1, 3))]
    net._helped, net._alone = Session("helped"), Session("alone")
    threads = [threading.Thread(target=net.find, args=(spot(40, 150),)) for _ in range(5)]
    for n, t in enumerate(threads):
        t.start()
        while len(used) <= n:
            time.sleep(0.001)
    go_on.set()
    for t in threads:
        t.join()
    net.find(spot(40, 150))
    assert used == 3 * ["helped"] + 2 * ["alone"] + ["helped"] and net._at_work == 0


def test_a_network_finds_the_same_in_several_images_at_the_same_time():
    net = model.PoseModel("example", 6)
    images = [spot(40 + 3 * n, 150 - 2 * n) for n in range(60)]
    alone = [net.find(image) for image in images]
    found = [None] * len(images)

    def work(k):
        for n in range(k, len(images), 6):
            found[n] = net.find(images[n])
    threads = [threading.Thread(target=work, args=(k,)) for k in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(np.array_equal(a, b) for a, b in zip(alone, found))


def test_the_plots_of_a_fast_camera_get_fewer_points_over_the_whole_time():
    points = [(1000 + n / 150, 5.0, 4.0, np.array([[n, 0, 1.0]]), ()) for n in range(150 * 130)]
    engine = SimpleNamespace(_lock=threading.Lock(), _points=points, tracker={"parts": ["snout"], "others": []})
    t, places, others = BehaviourEngine.values(engine, 120)
    assert len(t) == len(places) == len(others) <= DRAWN + 1 and t[-1] == 0 and -120 <= t[0] < -119.8 and np.diff(t).max() < 0.08
    assert places[-1][0, 0] == len(points) - 1 and np.allclose(places[:, 0, 0] / 150 + 1000 - points[-1][0], t)
    later = SimpleNamespace(_lock=threading.Lock(), _points=points[:-3], tracker=engine.tracker)
    assert len(set(places[:, 0, 0]) & set(BehaviourEngine.values(later, 120)[1][:, 0, 0])) >= len(t) - 3  # the same ones a moment before
    assert len(BehaviourEngine.values(engine, 10)[0]) == 1501  # all of them


class Slow:
    """A tracker that needs 0.1 s for an image; for every third one 0.15 s."""
    parts, others, about, at_a_time = ["nose"], (), {"name": "slow"}, 4

    def __init__(self):
        self.now, self.at_work, self.placed, self._lock = 0, collections.Counter(), [], threading.Lock()

    def look(self, image):
        with self._lock:
            self.now += 1
            self.at_work[self.now] += 1
        time.sleep(0.15 if image[0, 0] % 3 == 0 else 0.1)
        with self._lock:
            self.now -= 1
        return int(image[0, 0])

    def place(self, image, seen, number, saved):
        assert seen == image[0, 0]
        self.placed.append(seen)
        return np.array([[seen, 0, 1.0]]), ()


@pytest.fixture
def slow():
    """tracking._Tracking with the tracker above, as in its process. told: its messages."""
    t = tracking._Tracking(Frames(64), Line(64, places=40), Frames(64), threading.Semaphore(0), queue.Queue())
    t.tracker, t.threads, t.told = Slow(), tracking.ThreadPoolExecutor(4), lambda: [t.messages.get() for _ in range(t.messages.qsize())]
    yield t
    t.end_threads()
    for memory in (t.images, t.line, t.results):
        memory.close()


@pytest.mark.parametrize("most", [math.inf, 1])
def test_more_images_are_followed_with_several_at_the_same_time_and_their_points_stay_in_order(slow, most):
    t, images, new = slow, slow.images, slow.new_image
    t.most = most
    end = threading.Event()

    def camera_process():
        for n in range(60):  # 60 per second
            images.put(np.full((8, 8), n, np.uint8), n, time.perf_counter(), 1, n, n)
            new.release()
            time.sleep(1 / 60)
        end.set()
    began = time.perf_counter()
    threading.Thread(target=camera_process).start()
    while not end.is_set() or t.work:
        new.acquire(timeout=0.05)
        t.finish()
        if not end.is_set():
            t.begin()
    one_by_one = 10 * (time.perf_counter() - began)  # so many images at most, because each one takes 0.1 s. It is more on a slow computer
    points = [value for _, value in t.told()]
    order = [index for _, index, *_ in points]
    assert order == sorted(set(order)) == t.tracker.placed and [p[6][0, 0] for p in points] == order  # each point belongs to its image
    assert 5 < len(order) <= one_by_one if most == 1 else min(one_by_one, 50) < len(order) <= 4 * one_by_one
    assert max(t.tracker.at_work) == min(most, 4)
    assert all(p[5] >= 100 and p[8] == -1 for p in points) and t.results.newest().index == order[-1]


def test_a_tracker_that_fails_is_told_and_the_others_images_are_forgotten(slow):
    t = slow
    t.tracker.place = lambda *_: 1 / 0
    for n in range(3):
        t.images.put(np.full((8, 8), n, np.uint8), n, time.perf_counter())
        t.begin()
    assert len(t.work) == 3
    t.finish(all_of_them=True)
    assert t.tracker is None and not t.work and t.told() == [("failed", "division by zero")]
    t.begin()
    assert not t.work


def test_images_in_the_line_are_followed_one_after_the_other_before_the_newest_one(slow):
    t = slow

    def put(n, waits):
        image, now = np.full((8, 8), n, np.uint8), time.perf_counter()
        if waits:
            assert t.line.put(image, n, now, 1, n, waits=True) == n
        t.images.put(image, n, now, 1, n, waits=waits)
    for n in range(12):  # all at once
        put(n, True)
    end = time.monotonic() + 30
    while (len(t.tracker.placed) < 12 or t.work) and time.monotonic() < end:
        t.begin()
        t.new_image.acquire(timeout=0.05)
        t.finish()
    points = [value for _, value in t.told()]
    assert t.tracker.placed == list(range(12)) == [p[1] for p in points] == [p[8] for p in points]
    assert not any(t.line.is_done(n) for n in range(12))  # the engine says that, once the values are in the file
    t.begin()
    assert not t.work  # the newest image is the last one of the line
    put(12, False)
    t.begin()
    t.finish(all_of_them=True)
    assert t.tracker.placed[-1] == 12 and t.told()[0][1][8] == -1


def test_what_the_highest_rate_leaves_out_does_not_wait_for_values(slow):
    t, now = slow, time.perf_counter()
    t.least_s = 0.8 / 10
    for n in range(12):  # 30 per second
        t.line.put(np.full((8, 8), n, np.uint8), n, now + n / 30, 1, n, waits=True)
    while t.after_line < 11 or t.work:
        t.begin()
        t.finish(all_of_them=True)
    assert t.tracker.placed == [0, 3, 6, 9] and [n for n in range(12) if not t.line.is_done(n)] == [0, 3, 6, 9]


def test_the_tracking_does_not_give_way_if_not_every_image_is_saved():
    room = Room(lambda *_: None)
    room.keep_tracking = True
    for level in range(4):
        room.level = level
        assert room.step.tracking_hz == math.inf and "tracking 5 times" not in room.step.words


def test_a_recording_of_values_begins_while_the_tracking_gives_way(make, tmp_path):  # noqa: F811
    """As when another program records: the tracking goes on from its first image, and the log says it."""
    e = make(first_s=60, save={"images": "none"})
    e.room.look = lambda *_: False  # the step stays as it is set here
    e.room.level = 3
    e._make_room()
    assert e.tracking_status == "ready" and e.room.step == STEPS[3]
    e.record_by_hand(True)
    until(lambda: (e.current() or {"images": 0})["images"] > 10)
    assert e.room.step.tracking_hz == math.inf
    e.record_by_hand(False)
    until(lambda: e.recordings)
    e.shutdown()
    assert "This recording needs the values of every image, so the tracking goes on. Live view paused from now on." in [text for *_, text in e.log]
    assert lines(tmp_path / "data" / f"{e.recordings[0]['base']}_eye_points.csv")
