"""Pupil and whisker pad without a network (engine/behaviour/pupil.py): what is found, what is not guessed, and what the shift of the pad is measured from."""

import copy
import math
import queue
import threading

import numpy as np
import pytest
from numpy.lib.stride_tricks import sliding_window_view

from pyris.engine.behaviour import offline
from pyris.engine.behaviour.frames import Frames
from pyris.engine.behaviour.pupil import PadTracker, PupilTracker
from pyris.engine.behaviour.settings import BEHAVIOUR, check
from pyris.engine.behaviour.tracking import _Tracking

PAD = [10, 170, 76, 64]


def spot(x, y, d, size=(240, 320), eye=40, pupil=160, noise=4, ratio=1.0, seed=0):
    """An evenly bright ellipse of width d and height d * ratio, with soft edges."""
    yy, xx = np.mgrid[:size[0], :size[1]]
    r = np.hypot(xx - x, (yy - y) / ratio)
    image = eye + (pupil - eye) * np.clip(d / 2 - r + 0.5, 0, 1)
    return np.clip(image + np.random.default_rng(seed).normal(0, noise, size), 0, 255).round().astype(np.uint8)


def soft(image, times):
    """Out of focus: the edges become wider with each time."""
    v = image.astype(float)
    for _ in range(times):
        v = (v + sum(np.roll(v, n, axis) for n in (1, -1) for axis in (0, 1))) / 5
    return v


def skin(right=0, down=0):
    """An uneven surface that was shifted."""
    whole = sliding_window_view(np.random.default_rng(1).uniform(0, 255, (264, 344)), (5, 5)).mean((2, 3)).round().astype(np.uint8)
    return whole[10 - down:250 - down, 10 - right:330 - right]


# ------------------------------------------------------------------ pupil
@pytest.mark.parametrize("d", [16, 40, 90, 130])
def test_place_and_diameter_of_a_bright_pupil(d):
    p = PupilTracker().find(spot(150.3, 118.6, d))
    assert p.found and abs(p.x - 150.3) < 0.3 and abs(p.y - 118.6) < 0.3 and abs(p.diameter - d) < 0.7


def test_an_oval_pupil_has_two_axes():
    p = PupilTracker().find(spot(150, 120, 48, ratio=2 / 3))
    assert abs(p.long_axis - 48) < 1.5 and abs(p.short_axis - 32) < 1.5


@pytest.mark.parametrize("blur", [1, 50])
def test_fur_that_is_brighter_than_the_pupil(blur):
    """As in recordings of a mouse: bright fur at the side, the pupil an ellipse and not quite in focus."""
    image = soft(spot(165, 137, 78, size=(325, 366), eye=45, pupil=126, ratio=0.8), blur)
    fur = np.random.default_rng(3).uniform(60, 255, (33, 7)).repeat(10, 0).repeat(10, 1)[:325]
    image[:, 296:] = fur[:, :70]
    p = PupilTracker(min_diameter=12, max_diameter=150).find(image.round().astype(np.uint8))
    assert p.found and abs(p.x - 165) < 0.5 and abs(p.y - 137) < 0.5
    assert abs(p.diameter - 78 * 0.8 ** 0.5) < 1.5 and abs(p.short_axis / p.long_axis - 0.8) < 0.03


def test_no_pupil_is_said_and_not_guessed():
    dark = spot(150, 120, 40, pupil=40)
    black = spot(150, 120, 40, eye=100, pupil=30)
    lamp = spot(150, 120, 6, pupil=250)  # its reflection
    for image in (dark, black, lamp):
        p = PupilTracker(min_diameter=12).find(image)
        assert not p.found and math.isnan(p.x)


def test_how_much_of_the_outline_has_to_be_seen():
    """A lid comes down over a pupil that was seen before."""
    def lid(row):
        image = spot(150, 120, 60)
        image[:row] = 40
        return image

    def seen(row, least):
        tracker = PupilTracker(min_quality=least)
        assert tracker.find(lid(0)).quality > 0.95
        return tracker.find(lid(row))
    third = seen(112, 0.4)  # over the upper third
    assert 0.4 < third.quality < 0.8 and abs(third.x - 150) < 1 and abs(third.diameter - 60) < 3
    assert not seen(112, 0.9).found and not seen(140, 0.4).found


# ------------------------------------------------------------------ whisker pad
def test_the_whisker_pad_is_followed():
    pads = PadTracker(PAD)
    zero, moved = pads.find(skin()), pads.find(skin(right=-4, down=3))
    assert abs(moved.x - zero.x + 4) < 0.1 and abs(moved.y - zero.y - 3) < 0.1
    assert math.isnan(zero.motion) and moved.motion > 1
    pads.set_reference(None)
    assert pads.find(skin(right=-4, down=3))[:3] == pytest.approx((zero.x, zero.y, 1), abs=0.01)
    pads.set_reference(skin())
    assert pads.find(skin(right=-4, down=3))[:2] == pytest.approx(moved[:2])


@pytest.fixture
def follow():
    """The tracking without a process of its own."""
    images, results, told = Frames(240 * 320), Frames(240 * 320), queue.Queue()
    t = _Tracking(images, results, threading.Semaphore(0), told)

    def place(image) -> tuple:
        """Of the whisker pad in this image."""
        images.put(image, place.number, float(place.number))
        place.number += 1
        t.begin()
        t.finish(all_of_them=True)
        return tuple(results.newest().points[1, :2])
    place.number = 0

    def use(on=True, **pupil):
        cfg = copy.deepcopy(BEHAVIOUR)
        cfg["tracking"].update(on=on, method="pupil", binning=1)
        cfg["tracking"]["pupil"].update({"pad": PAD, **pupil})
        check(cfg)
        t.use({**cfg["tracking"], "labels": ("", 0)}, (320, 240))
        last = [told.get() for _ in range(told.qsize())][-1]
        assert last[0] == ("ready" if on else "off"), last
    yield t, use, place
    t.end_threads()
    images.close()
    results.close()


def test_the_shift_of_the_whisker_pad_goes_on_from_the_same_reference(follow):
    t, use, place = follow
    use()
    zero = place(skin())
    moved = zero[0] + 5, zero[1] + 2
    assert place(skin(right=5, down=2)) == pytest.approx(moved, abs=0.1)
    use(min_contrast=5)  # another setting: the tracker is made anew
    assert place(skin(right=5, down=2)) == pytest.approx(moved, abs=0.1)
    use(on=False)  # as during a recording, where nothing else can be changed
    use()
    assert place(skin(right=5, down=2)) == pytest.approx(moved, abs=0.1)
    t.new_reference()  # the button
    assert place(skin(right=5, down=2)) == pytest.approx(zero, abs=0.01)
    assert place(skin()) == pytest.approx((zero[0] - 5, zero[1] - 2), abs=0.1)
    use(pad=[100, 100, 80, 64])  # another place
    assert place(skin(right=5, down=2)) == pytest.approx((100 + 79 / 2, 100 + 63 / 2), abs=0.01)


# ------------------------------------------------------------------ recorded files
def test_the_settings_for_recorded_files(tmp_path, monkeypatch, capsys):
    used = []
    monkeypatch.setattr(offline, "track", lambda file, settings, out: used.append((file.name, settings, out.name)) or
                        {"images": 1, "ms": 1.0, "points": np.array([[(150, 120, 0.9), (48, 202, 0.2)]]), "parts": ["pupil", "whisker_pad"]})
    offline.main([str(tmp_path / "S1-T1.eye"), "--pupil", "--smallest", "20", "--outline", "0.7", "--pad", *map(str, PAD)])
    offline.main([str(tmp_path / "S1-T1.eyeR"), "--pupil", "--dark", "--contrast", "5", "--largest", "90"])
    (_, first, out), (_, second, other) = used
    assert (out, other) == ("S1-T1_eye_tracked.csv", "S1-T1_eyeR_tracked.csv") and first["method"] == "pupil"
    defaults = BEHAVIOUR["tracking"]["pupil"]
    assert first["pupil"] == {**defaults, "min_diameter": 20, "min_quality": 0.7, "pad": PAD}
    assert second["pupil"] == {**defaults, "looks": "dark", "min_contrast": 5, "max_diameter": 90}
    assert "100 % pupil, 0 % whisker_pad" in capsys.readouterr().out
    with pytest.raises(ValueError, match="outline"):
        offline.main([str(tmp_path / "S1-T1.eye"), "--pupil", "--outline", "2"])
