"""The electrodes of the EEG probe are found in a made-up image of a brain."""

import numpy as np
import pytest

from pyris.engine.brainalign import Stopped
from pyris.engine.quests import electrodes, recipe, template

AT = electrodes._middles(electrodes.probe()) * electrodes.probe().mm / 2


def brain(size=93.0, turn=5.0, height=1108, width=1220, discs=len(AT), seed=0):
    """(image, px per mm and direction, where the zero of AT is)"""
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[:height, :width]
    z = x + 0.5 + 1j * (y + 0.5)
    middle, a = complex(width, height) / 2, size * np.exp(1j * np.radians(turn))
    b = middle - a * AT.mean()
    light = 1500 * (1 + 0.3 * np.sin(x / 130) * np.cos(y / 170)) / (1 + np.exp((abs(z - middle) - 0.43 * width) / 15))
    for q in a * AT[:discs] + b:
        light *= 1 - 0.8 * (abs(z - q) < 0.25 * size)
    return rng.normal(light + 100, 30).clip(0, 65535).astype(np.uint16), a, b


@pytest.mark.parametrize("how", ({}, {"turn": 172}, {"size": 46, "height": 554, "width": 610}, {"size": 160, "turn": -14, "height": 2048, "width": 2048}))
def test_found(how):
    image, a, b = brain(**how)
    got = electrodes.find(image, AT)
    assert got.seen >= 29 and got.off < 0.01
    assert abs(got.a * AT + got.b - a * AT - b).max() < 0.02 * abs(a)  # 0.02 mm, also at the front and the back


@pytest.mark.parametrize("how", ({"discs": 0}, {"discs": 20}, {"discs": 0, "height": 60, "width": 60}))
def test_not_there(how):
    assert electrodes.find(brain(**how)[0], AT) is None


def test_nothing_to_see():
    assert electrodes.find(np.zeros((500, 500)), AT) is None and electrodes.find(np.full((500, 500), np.nan), AT) is None


@pytest.mark.parametrize("mirrored", (False, True))
def test_the_grid_lies_on_bregma(mirrored):
    image, a, b = brain()
    grid = template.made(recipe.rois(recipe.Recipe("Grid", grid=recipe.Grid(4, 4, 0.4, 0.1), marks=(("Bregma", 0, 0),))), 1.0)
    lies = electrodes.on(image, grid, mirrored)
    mark = complex(*dict(grid.marks)["Bregma"])
    probe = electrodes.probe()
    bregma = a * complex(*dict(probe.marks)["Bregma"]) * probe.mm / 2 + b
    assert abs(complex(*lies[:2]) * (-mark.conjugate() if mirrored else mark) + complex(*lies[2:4]) - bregma) < 2 and lies[4] == mirrored
    assert abs(complex(*lies[:2])) == pytest.approx(abs(a) * grid.mm / 2, rel=0.01)


def test_stops():
    with pytest.raises(Stopped):
        electrodes.find(brain()[0], AT, stop=lambda: True)


def test_no_place_on_the_brain():
    with pytest.raises(ValueError):
        electrodes.on(brain()[0], template.made([("a", [(0, 0), (1, 0), (1, 1)])]))
