"""The second look at the marks of a spine network: what it asks, what it learns from answers, where it lies, and what the 3D view does with it."""

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from scipy import special
from test_twophoton_stack3d import NETWORK, matched, plan_for, recording

from pyris.engine.twophoton import reconstruct, secondlook, spines

UM = 0.135


def says(value=0.0, **weights):
    """A second look that always says the same, or goes by some of the numbers."""
    return secondlook.Look((0.0,) * 5, (1.0,) * 5, tuple(weights.get(name.replace(" ", "_"), 0.0) for name in secondlook.NUMBERS), value, 123)


class Drawing:
    """In place of a network: what is brighter than half is a dendrite, the rest is as much a spine as it is bright. It sees all two pixels too far right."""

    depths, um_per_z, input, outputs = 1, 0.0, "in", ["dendrite", "spine"]
    path = Path("drawing.onnx")

    def __init__(self):
        self.session, self.asked, self.about = self, [], {}

    def apart(self, um_per_z):
        return 1

    def run(self, _outputs, given):
        tiles = given["in"]
        self.asked.append(tiles)
        light = np.roll((tiles + 1) / 2, 2, 2)
        return [(light > 0.5).astype(np.float32), np.where(light > 0.5, 0, light)]


@pytest.mark.parametrize("shape", ((6, 300, 260), (6, 90, 100)))
def test_a_place_is_asked_in_mirror_images_and_in_the_depths_around_it(shape):
    images = np.zeros(shape, np.float32)
    images[2, 48:50, :] = 10  # a dendrite
    images[2, 60, 40], images[3, 60, 40] = 4, 2
    net = Drawing()
    (here, other, on_it, nearby, far), (nothing, *_, away) = secondlook.numbers(net, images, (2.0, UM, UM), [(2, 60, 40), (5, 20, 80)])
    assert net.asked[0].shape == (12, 64, 64, 1) and len(net.asked) == 2
    # two of the four images are mirrored: what the network sees too far right is there once too far left. In none is it where it belongs
    assert special.expit(here) == pytest.approx(0.2, abs=1e-3) and special.expit(other) == pytest.approx(0.1, abs=1e-3)
    assert on_it == 0 and nearby == 1 and far == pytest.approx(11 * UM, abs=1e-6)
    assert special.expit(nothing) < 0.01 and away == secondlook.SEEN


def test_it_learns_what_the_numbers_are_worth():
    rng = np.random.default_rng(0)
    x, tissue = rng.normal(0, 1, (240, 5)), np.repeat(np.arange(8), 30)
    yes = x[:, 0] - x[:, 4] + rng.normal(0, 0.7, 240) > 0
    look = secondlook.learned(x[:180], yes[:180], tissue[:180])
    likely = look.likely(x[180:])
    assert look.answers == 180 and ((likely > 0.5) == yes[180:]).mean() > 0.8 and ((likely > 0) & (likely < 1)).all()
    assert look.weights[0] > 0.5 > 0.4 > max(map(abs, look.weights[1:4])) and look.weights[4] < -0.5
    alone = secondlook.learned(x[:60], yes[:60], tissue[:60])  # of two places only: held strongly
    assert abs(alone.weights[0]) < abs(look.weights[0]) + 0.5


def test_it_lies_in_the_file_of_the_network(tmp_path):
    pytest.importorskip("onnxruntime")
    file = tmp_path / "network.onnx"
    shutil.copy(NETWORK, file)
    assert secondlook.of(spines.Network(file)) is None
    secondlook.put(file, says(1.0))
    secondlook.put(file, says(-0.5, spine=2.0))  # learned again from more answers
    net, before = spines.Network(file), spines.Network(NETWORK)
    assert secondlook.of(net) == says(-0.5, spine=2.0) and net.um_per_px == before.um_per_px and net.depths == before.depths
    image = np.random.default_rng(0).random((3, 128, 128), np.float32)
    for a, b in zip(net.planes(image, 1.0), before.planes(image, 1.0)):
        assert all(np.array_equal(p, q) for p, q in zip(a, b))
    assert file.read_bytes()[:NETWORK.stat().st_size] == NETWORK.read_bytes()


def written(**other):
    return json.dumps({"numbers": secondlook.NUMBERS, "side": secondlook.SIDE, "mean": [0] * 5, "spread": [1] * 5, "weights": [1] * 5, "constant": 0, **other})


@pytest.mark.parametrize("text", ("no JSON", written(numbers=["other"] * 5), written(weights=[1]), written(side=128)))
def test_one_of_another_version_is_not_used(text):
    assert secondlook.of(SimpleNamespace(about={secondlook.KEY: written()}, path=Path("a.onnx"))).weights == (1,) * 5
    with pytest.raises(ValueError, match="another version"):
        secondlook.of(SimpleNamespace(about={secondlook.KEY: text}, path=Path("a.onnx")))


def test_the_3d_view_looks_again_at_each_mark(tmp_path, monkeypatch):
    pytest.importorskip("onnxruntime")
    path, places = recording(tmp_path / "data")
    x0, y0, x1, y1 = region = 100, 40, 300, 200  # pixels of 0.1 µm
    places = [(z, y - y0 / 10, x - x0 / 10) for z, y, x in places if x0 / 10 < x < x1 / 10]
    files = [tmp_path / f"{name}.onnx" for name in ("all", "none")]
    for file, look in zip(files, (says(3.0), says(-3.0))):
        shutil.copy(NETWORK, file)
        secondlook.put(file, look)
    base = plan_for(path, region=region)

    def nothing(*_):
        pass
    images = tmp_path / "images"
    images.mkdir()
    reconstruct._read(base, images, lambda name: nothing)
    reconstruct._view(base, images, nothing)

    def found(network, **limits):
        plan, folder = reconstruct.replace_settings(reconstruct.replace(base, network=str(network)), **limits), tmp_path / f"with {network.stem}"
        if not folder.exists():
            shutil.copytree(images, folder)
            reconstruct._ask_network(plan, folder, nothing)
        return reconstruct._find(plan, folder, nothing)
    every, plain, none = found(files[0]), found(NETWORK), found(files[1])
    assert len(every["spines"]) == matched(every["spines"], places, 100 - 0.5) == len(places) > 5 and every["answers"] == 123
    assert np.allclose([s.probability for s in every["spines"]], special.expit(3.0)) and every["dendrites"][0].spines == len(places)
    assert not none["spines"] and none["left_out"]["spine not certain enough"] >= len(places) and none["dendrites"][0].spines == 0
    assert len(plain["spines"]) == len(places) and plain["answers"] == 0 and min(s.probability for s in plain["spines"]) > 0.98
    # with another limit no mark is asked about again
    monkeypatch.setattr(secondlook, "numbers", None)
    assert len(found(files[1], spine_likely=0.04)["spines"]) == len(places) and not found(files[0], spine_likely=0.96)["spines"]
    assert len(found(files[0], spine_peak=0.99)["spines"]) == len(places)  # that is the limit of networks without a second look
