"""One animal in an arena, seen from above: place, speed and direction equal what the simulated camera has drawn."""

import copy
import csv

import numpy as np
import pytest

from pyris.drivers.behaviour_camera.simulated import SimulatedBehaviourCamera
from pyris.engine.behaviour import offline, trackers
from pyris.engine.behaviour.arena import VALUES, Arena
from pyris.engine.behaviour.eyefile import EyeWriter
from pyris.engine.behaviour.settings import BEHAVIOUR, check

FPS = 30.0


def settings(**arena):
    cfg = copy.deepcopy(BEHAVIOUR)
    cfg["tracking"].update(method="arena", binning=2)
    cfg["tracking"]["arena"].update(arena)
    return cfg


def camera(cfg):
    c = SimulatedBehaviourCamera(cfg)
    c.open()
    return c


def follow(cfg, images, fps=FPS):
    images = list(images)
    tracker = trackers.load(cfg["tracking"], images[0].shape[1], images[0].shape[0])
    points, values = [], []
    for n, image in enumerate(images):
        tracker.t = 100 + n / fps
        p, v = tracker.find(image)
        points.append(p)
        values.append(v)
    return np.array(points), np.array(values, float)


def apart(a, b):
    """Of two directions in degrees."""
    return np.abs((np.asarray(a) - b + 180) % 360 - 180)


def test_place_speed_and_direction():
    cfg = settings()
    c = camera(cfg)
    true = [c.mouse(n) for n in range(400)]
    points, values = follow(cfg, (c.draw(n) for n in range(400)))
    x, y = np.array([(m["x"], m["y"]) for m in true]).T
    assert np.isfinite(points[:, 0]).all()  # from the first image on, before it has moved
    assert np.hypot(points[:, 0, 0] - x, points[:, 0, 1] - y).max() < 0.1 * true[0]["long"]  # its drawn body is wider behind
    per_cm = c.width / 40
    assert np.abs(values[:, 0] - x / per_cm).max() < 0.8 and np.abs(values[:, 1] - y / per_cm).max() < 0.8
    speed = np.hypot(np.gradient(x), np.gradient(y)) * FPS / per_cm
    assert np.nanmax(np.abs(values[20:, 2] - speed[16:-4])) < 2.5  # the speed is that of a moment ago: SPEED_S / 2
    way = np.array([m["direction"] for m in true])
    assert np.nanpercentile(apart(values[30:, 3], way[30:]), 99) < 12 and np.isfinite(values[30:, 3]).all()
    front = points[30:, 1, :2] - points[30:, 0, :2]
    assert apart(np.degrees(np.arctan2(front[:, 1], front[:, 0])), way[30:]).max() < 15


def test_an_animal_that_sits_still_stays_found():
    cfg = settings()
    c = camera(cfg)
    walks = [c.draw(n) for n in range(60)]
    points, values = follow(cfg, walks + [c.draw(59)] * 400, fps=1)  # nearly 7 minutes
    m = c.mouse(59)
    assert np.hypot(*(points[-1, 0, :2] - (m["x"], m["y"]))) < 5 and values[-1, 2] < 0.1


def test_what_does_not_move_is_not_the_animal():
    """A dark object as large as the mouse was there first."""
    cfg = settings()
    c = camera(cfg)
    images = [c.draw(n) for n in range(150)]
    for image in images:
        image[20:80, 660:720] = 50
    points, _ = follow(cfg, images)
    m = c.mouse(149)
    assert np.hypot(*(points[-1, 0, :2] - (m["x"], m["y"]))) < 15


def test_an_empty_arena_and_a_switched_light():
    cfg = settings()
    c = camera(cfg)
    empty = [c._still + c._noise[n % 7] for n in range(20)]
    points, values = follow(cfg, empty)
    assert np.isnan(points[:, :, :2]).all() and not points[:, :, 2].any() and np.isnan(values).all()
    brighter = [np.clip(c.draw(n).astype(int) + (60 if n >= 30 else 0), 0, 255).astype(np.uint8) for n in range(60)]
    points, _ = follow(cfg, brighter)
    m = c.mouse(59)
    assert np.hypot(*(points[-1, 0, :2] - (m["x"], m["y"]))) < 15


def test_a_bright_animal_in_a_part_of_the_image():
    cfg = settings(looks="bright", width_cm=20.0)
    dark = camera(settings())
    cfg["tracking"]["region"] = [100, 60, 372, 360]
    points, values = follow(cfg, (255 - dark.draw(n) for n in range(240, 420)))  # it comes in from the right
    inside = [k for k in range(240, 420) if 190 < dark.mouse(k)["x"] < 380 and 150 < dark.mouse(k)["y"] < 330]
    assert len(inside) > 10
    for k in inside:
        m = dark.mouse(k)
        assert np.hypot(*(points[k - 240, 0, :2] - (m["x"], m["y"]))) < 15
        assert values[k - 240, 0] == pytest.approx((m["x"] - 100) / 372 * 20, abs=1)
    there = np.isfinite(values[:, 0])
    assert there.any() and (values[there, 0] >= 0).all() and (values[there, 0] <= 20).all()


def test_without_the_time_of_the_images_there_is_no_speed():
    cfg = settings()
    c, t = camera(cfg), trackers.load(cfg["tracking"], 744, 480)
    for n in range(5):
        points, values = t.find(c.draw(n))
    assert np.isfinite(points[0]).all() and np.isfinite(values[:2]).all() and np.isnan(values[2])


@pytest.mark.parametrize("wrong", [{"looks": "grey"}, {"width_cm": 5.0}, {"length_cm": 0.0}, {"min_contrast": 0}])
def test_settings_that_cannot_be(wrong):
    check(settings())
    with pytest.raises(ValueError):
        check(settings(**wrong))


def test_it_keeps_up_with_the_camera():
    import time
    cfg = settings()
    c = camera(cfg)
    images = [c.draw(n) for n in range(60)]
    tracker = Arena(cfg["tracking"], c.width, c.height)
    took = []
    for image in images:
        begin = time.process_time()
        tracker.place(image, None)
        took.append(time.process_time() - begin)
    assert np.median(took) < 0.1  # about 15 ms: enough for 30 images per second also on a slow computer


def test_a_recorded_film_is_followed_again(tmp_path):
    c = camera(settings())
    file = tmp_path / "S1-T5.eye"
    w = EyeWriter(file)
    for n in range(60):
        w.write(c.draw(n), 1000 * n / FPS, 1000 * n / FPS, n)
    w.close()
    offline.main([str(file), "--arena", "40", "--binning", "2"])
    rows = list(csv.DictReader(open(tmp_path / "S1-T5_eye_tracked.csv")))
    assert len(rows) == 60 and set(VALUES) <= set(rows[0]) and float(rows[50]["speed"]) > 1
    assert abs(float(rows[-1]["body_x"]) - c.mouse(59)["x"]) < 15
