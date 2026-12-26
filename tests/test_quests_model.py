"""Spine by me: the dendrites around a mark as solid shapes (engine/quests/model.py), from made-up images."""

import numpy as np
import pytest
from pyris.engine.quests.model import Model
from pyris.engine.twophoton import render
from pyris.engine.twophoton.sideviews import Sides

SIZE = (2.0, 0.2, 0.2)  # µm of a voxel
AT = np.array((20.0, 15.0, 15.0))


def lines(*those, noise=20.0) -> Sides:
    """Dendrites (z in µm, y in µm at x = 15, slope, brightness) from left to right, 8 µm long in z as the microscope blurs them."""
    z, y, x = np.meshgrid(*((np.arange(n) + 0.5) * d for n, d in zip((20, 150, 150), SIZE)), indexing="ij")
    light = 200 + np.random.default_rng(1).normal(0, noise, z.shape)
    for deep, at, slope, bright in those:
        light += bright * np.exp(-0.5 * (((y - at - slope * (x - 15)) / np.hypot(1, slope) / 0.35) ** 2 + ((z - deep) / 3.4) ** 2))
    return Sides({"averaged": light}, SIZE)


def far_from(model, deep, at, slope):
    """µm to the sides and in z between the way that lies nearest and this dendrite. The median: at the edge of the images a way may bend."""
    ways = [w + model.first_um for w in model.ways]
    return min((np.median(np.abs(w[:, 1] - at - slope * (w[:, 2] - 15))), np.median(np.abs(w[:, 0] - deep))) for w in ways)


def test_dendrites_are_found_where_they_are():
    those = (20.0, 16.5, 0.0, 3000), (12.0, 9.0, 0.4, 1500), (28.0, 21.0, -0.5, 1200)
    model = Model(lines(*those), AT)
    assert len(model.ways) == 3
    for deep, at, slope, _ in those:
        to_side, up = far_from(model, deep, at, slope)
        assert to_side < 0.15 and up < 1.5
    assert all(0.2 < r.mean() < 0.7 for r in model.widths)
    assert Model(lines(), AT).ways == []  # noise is no dendrite


def test_it_has_the_place_and_the_extent_of_the_hologram_beside_it():
    views = lines((20.0, 16.5, 0.0, 3000))
    model = Model(views, AT)
    mask = np.zeros((5, 60, 60), bool)
    mask[2, 28:32, 28:32] = True  # a spine around the place
    first = AT - (5.0, 3.0, 3.0)
    for short in (True, False):
        shapes = model.solid(short, [(7, mask, (2.0, 0.1, 0.1), first), (8, np.zeros_like(mask), (2.0, 0.1, 0.1), first)])
        scene, corner = views.scene(AT, "averaged", False, short, (200.0, 3000.0))
        assert shapes.extent_um == pytest.approx(scene.extent_um, rel=0.05)
        assert model.place(AT, short) == pytest.approx(render.place_of(scene, *(AT - corner)) * scene.cube_um, abs=0.05)
        spine, dendrite = shapes.balls[shapes.numbers == -7, :3], shapes.balls[shapes.numbers > 0]
        assert spine.mean(0) == pytest.approx(model.place(AT, short), abs=0.15) and set(shapes.numbers.tolist()) == {1, -7}
        assert dendrite[:, 1].mean() == pytest.approx(model.place(AT + (0, 1.5, 0), short)[1], abs=0.15)
        assert np.ptp(dendrite[:, 0]) > 16  # from edge to edge
