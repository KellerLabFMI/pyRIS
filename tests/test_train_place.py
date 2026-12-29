"""The training of a network that places a template (tools/quests/train_place.py). It needs PyTorch, which only a computer that trains has."""

import sys

import numpy as np
import pytest

from pyris.engine.config import REPO_ROOT
from pyris.engine.quests import files, placing, template

pytest.importorskip("timm")
torch = pytest.importorskip("torch")
pytest.importorskip("onnx")

SHAPE = (120, 160)


@pytest.fixture
def train_place(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO_ROOT / "tools" / "quests"))
    import train_choice
    import train_place
    monkeypatch.setattr(train_choice, "WEIGHTS", "file:///nowhere")  # it begins from nothing
    return train_place


def test_a_picture_becomes_points(train_place, tmp_path):
    placed = np.array([50, 8, 80, 60, 0], float)
    points = torch.from_numpy(placing.to_network(template.on_image(template.POINTS, placed), SHAPE))[None]

    class Bright(torch.nn.Module):
        def __init__(self, by):
            super().__init__()
            self.by = by

        def forward(self, image):
            at = train_place._middles(placing.WHOLE // 4, None)
            away = (at[None, None] - (points + self.by)[..., None]) / 0.03
            return (-away[:, :, 0, None, :] ** 2 / 2 - away[:, :, 1, :, None] ** 2 / 2) + 0 * image.mean()
    image = np.zeros(SHAPE, np.uint8)
    for by, good in ((0.0, True), (0.2, False)):
        file = tmp_path / f"{good}.onnx"
        train_place.export([Bright(0.0), Bright(by)], [50 / 160], file)
        found = placing.Network(file)(image)
        assert found.good is good
        if good:
            assert template.apart(found.placed, placed) < 0.01
    says = Bright(0.0)(torch.zeros(1))
    unit = torch.full((1, 1, 1), 0.3)
    for late in (False, True):  # it is worse if it is bright elsewhere
        assert train_place._error(says, points, unit, late) < train_place._error(Bright(0.2)(torch.zeros(1)), points, unit, late)


def test_images_as_they_could_look(train_place):
    y, x = np.mgrid[:placing.WHOLE, :placing.WHOLE]
    points = template.POINTS * np.exp(0.2j) + 0.05
    at = np.stack([points.real, points.imag], 1).astype(np.float32)
    spot = at[0] * placing.WHOLE / 2 + placing.WHOLE / 2 - 0.5  # the first point is bright
    image = np.exp(-((x - spot[0]) ** 2 + (y - spot[1]) ** 2) / 50).astype(np.float32)
    other = train_place.OTHER_SIDE[0]
    assert template.POINTS[other] == -template.POINTS[0].conjugate()
    for even in (False, True):
        images, there = train_place._varied(torch.from_numpy(np.repeat(image[None, None], 40, 0)), np.repeat(at[None], 40, 0), np.random.default_rng(1), even)
        mirrored = 0
        for one, p in zip(images[:, 0].numpy(), there.numpy()):
            z = p[:, 0] + 1j * p[:, 1]
            if (np.abs(p) > 0.9).any():
                continue
            row, column = np.unravel_index(one.argmax(), one.shape)
            bright = (column + 0.5) * 2 / placing.WHOLE - 1 + 1j * ((row + 0.5) * 2 / placing.WHOLE - 1)
            is_other = abs(z[other] - bright) < abs(z[0] - bright)
            assert min(abs(z[0] - bright), abs(z[other] - bright)) < 0.04
            assert template.fitted(z)[0][4] == 0  # the points stay in their order
            mirrored += is_other
        assert bool(mirrored) is even


def test_a_training(train_place, tmp_path, monkeypatch):
    monkeypatch.setattr(train_place, "STEPS", 1)
    monkeypatch.setattr(train_place, "BATCH", 2)
    labels, rng = tmp_path / "place-grid", np.random.default_rng(0)
    for n in range(14):
        placed = np.array([50 + n, 0, 80, 60, n % 2], float)
        q = files.Question("place-grid", "rig", f"r{n}", rng.integers(0, 255, (1, *SHAPE), np.uint8), place=f"mouse{n}", name=files.name_for(f"r{n}", 0))
        files.write(tmp_path, q)
        files.write_answer(tmp_path, q, files.Answer(by="Anna", said=np.array([files.YES]), placed=placed))
    assert {e.placed[4] for e in train_place.read(labels, even=True)} == {0} and {e.placed[4] for e in train_place.read(labels)} == {0, 1}
    said = []
    first = train_place.train(labels, None, tmp_path / "new", lambda k, n, words: said.append((k, n)), epochs=1, even=True)
    assert said == sorted(said) and said[-1][0] == said[-1][1] - 1
    assert first["before"] == "Always the usual place" and first["images_apart"] == 14
    network = placing.Network(tmp_path / "new" / "network.onnx")
    assert network.points(placing.prepared(np.zeros(SHAPE, np.uint8))).shape == (train_place.NETWORKS, len(template.POINTS), 3)
    assert train_place._in_use(tmp_path / "new" / "network.onnx") and train_place._in_use(REPO_ROOT / "tests" / "data" / "cells_small.onnx") is None
