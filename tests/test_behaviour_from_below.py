"""The drawn mouse on a transparent floor (engine/behaviour/from_below.py), and the simulated camera under it."""

import copy
import math

import numpy as np
import pytest

from pyris.drivers.behaviour_camera.simulated import SimulatedBehaviourCamera
from pyris.engine.behaviour.from_below import PARTS, PAWS, STEP_S, Mouse
from pyris.engine.behaviour.settings import BEHAVIOUR


@pytest.mark.parametrize("size", [(640, 480), (744, 480), (320, 240)])
def test_it_stays_in_the_image_and_faces_every_direction(size):
    mouse, ways = Mouse(*size), set()
    for t in np.arange(0, 20, 0.05):
        at = mouse.truth(t)
        assert list(at) == list(PARTS) and all(0 <= x < size[0] and 0 <= y < size[1] for x, y in at.values())
        (x1, y1), (x0, y0) = at["snout"], at["tail_base"]
        ways.add(int(math.degrees(math.atan2(y1 - y0, x1 - x0)) % 360 // 30))
        for part in ("front", "hind"):  # seen from below, its left is clockwise from where it goes, in an image whose rows count downwards
            left, right = (np.subtract(at[f"{side}_{part}_paw"], (x0, y0)) for side in ("left", "right"))
            assert (x1 - x0) * (left[1] - right[1]) - (y1 - y0) * (left[0] - right[0]) > 0
    assert len(ways) == 12


def test_a_paw_stands_still_and_then_takes_a_step():
    mouse, times = Mouse(640, 480), np.arange(0, 4 * STEP_S, 0.001)
    for paw in PAWS:
        moved = np.hypot(*np.diff([mouse.truth(t)[paw] for t in times], axis=0).T)
        assert 0.5 < (moved < 1e-9).mean() < 0.7 and moved.max() < 2


def test_the_simulated_camera_shows_it():
    cfg = copy.deepcopy(BEHAVIOUR)
    cfg["simulation"].update(view="below", width=640, height=480, fps=125.0)
    camera = SimulatedBehaviourCamera(cfg)
    camera.open()
    camera.start()
    image, n, _ = camera.read()
    assert image.shape == (480, 640) and image.dtype == np.uint8
    for paw in PAWS:
        x, y = camera.truth(n)[paw]
        assert image[round(y), round(x)] > 180
