"""Learning at places in real recordings of which a person or other days have said if they show a spine (tools/deepd3/train.py --judged). Needs torch."""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("h5py")
pytest.importorskip("onnx")
sys.path.insert(0, str(Path(__file__).parents[1] / "tools" / "deepd3"))
import again
import network
import train

SIDE = 200


def recording(seed, dots, others):
    """[depth, y, x] with a bright dot at each of `dots`, (depth, y, x), noise everywhere, and the rows of again.labels(): the dots are there on other days, too,
    of the others nobody knows."""
    rng, (y, x) = np.random.default_rng(seed), np.mgrid[:SIDE, :SIDE]
    images = rng.normal(100, 3, (5, SIDE, SIDE)).astype(np.float32)
    for z, j, i in dots:
        images[z] += 120 * np.exp(-0.5 * ((y - j) ** 2 + (x - i) ** 2) / 6)
    return images, np.array([(*at, 1, 0.9, 0.9) for at in dots] + [(*at, 2, 0.7, 0.0) for at in others] + [(2, 5, 5, 2, 0.4, 0.4)], float)


@pytest.fixture
def places(tmp_path):
    """Two folders of places: spines that are there on other days, in three recordings, and what a person has said of another one. There, one place is kept for
    the test and one was not answered."""
    grid = [(z, 24 + 30 * j, 24 + 30 * i) for z in (1, 3) for j in range(6) for i in range(6)]
    rng = np.random.default_rng(5)
    for folder, names in (("days", ("one", "two", "three")), ("people", ("four",))):
        days = {}
        for k, name in enumerate(names):
            some = [grid[n] for n in rng.permutation(len(grid))[:24]]
            days[name] = recording(k + len(folder), some[:12], some[12:])
        again.as_judged(tmp_path / folder, days)
    about = json.loads((tmp_path / "people" / "candidates.json").read_text(encoding="utf-8"))
    answers = json.loads((tmp_path / "people" / "answers.json").read_text(encoding="utf-8"))
    for k, at in enumerate(some[12:]):
        about["places"].append({"id": f"none-{k}", "recording": "four", "test": False, "voxel": list(at)})
        answers[f"none-{k}"] = "no"
    about["places"][0]["test"] = True
    (tmp_path / "people" / "candidates.json").write_text(json.dumps(about), encoding="utf-8")
    answers[about["places"][1]["id"]] = "unsure"
    (tmp_path / "people" / "answers.json").write_text(json.dumps({k: {"answer": v} for k, v in answers.items()}), encoding="utf-8")
    return [(tmp_path / f, tmp_path / f / "answers.json") for f in ("days", "people")]


def test_every_folder_and_both_answers_have_the_same_share(places):
    judged = train.Judged(places)
    assert (judged.yes.sum(), (~judged.yes).sum()) == (3 * 12 + 10, 12)  # without the one for the test, and the one that was not answered
    assert len(train.Judged(places, ["two"]).yes) == len(judged.yes) - 12
    seen = []
    x, far, yes = judged.some(np.random.default_rng(0), 64, 3)
    assert x.shape == (64, 3, train.SIDE, train.SIDE) and x.min() == 0 and x.max() == 1 and yes.sum() == 32
    for image, away, is_one in zip(x, far, yes):
        j, i = np.unravel_index(away.argmin(), away.shape)
        assert away[j, i] < 0.8
        seen.append((image[1, max(0, j - 1):j + 2, max(0, i - 1):i + 2].mean(), is_one))  # the depth in the middle is that of the place
    high = np.array([v for v, _ in seen])
    assert high[yes].min() > high[~yes].max()
    with pytest.raises(SystemExit, match="at least 5"):
        train.Judged(places, ["one", "two", "three"])
    with pytest.raises(SystemExit, match="At least 5 .* only spines"):
        train.Judged(places[:1])


def test_a_mark_counts_at_the_place_and_elsewhere_nothing_may_change():
    far = torch.from_numpy(np.hypot(*(np.mgrid[:train.SIDE, :train.SIDE] - 60.0)).astype(np.float32))[None]
    before = torch.full((1, 2, train.SIDE, train.SIDE), 0.1)

    def value(yes, change=lambda p: None):
        got = before.clone()
        change(got)
        return float(train.judged_loss(got, before, far, torch.tensor([yes])))

    def mark(y, x, high):
        return lambda p: p[0, 1].__setitem__((slice(y - 2, y + 3), slice(x - 2, x + 3)), high)
    assert value(True, mark(60, 60, 0.95)) < value(True) - 1.5 and value(False, mark(60, 60, 0.01)) < value(False)
    assert value(False, mark(60, 60, 0.95)) > value(False) + 1
    assert value(True, mark(20, 100, 0.95)) > value(True)  # nobody has said that something is there


def test_a_network_learns_from_real_images_alone(places, tmp_path):
    """--only-judged, from a small network that knows nothing but how bright the images are. In a process of its own, as it is used: on Windows without a
    graphics card, torch crashed in a training after another test had made an .onnx file in the same process."""
    torch.manual_seed(1)
    net = network.Network(4, 1)
    for part in net.modules():
        if isinstance(part, torch.nn.BatchNorm2d):
            part.momentum = 0.3
    x, _, _ = train.Judged(places).some(np.random.default_rng(1), 32, 1)
    with torch.no_grad():
        for _ in range(12):  # layer after layer
            net.train()(torch.from_numpy(x) * 2 - 1)
    torch.save({"filters": 4, "depths": 1, "weights": net.state_dict()}, tmp_path / "start.pt")
    simulated = tmp_path / "simulated"
    simulated.mkdir()
    rng = np.random.default_rng(0)
    np.save(simulated / "images.npy", rng.random((10, 7, train.SIDE, train.SIDE)).astype(np.float16))
    np.save(simulated / "masks.npy", np.zeros((10, 7, 2, train.SIDE, train.SIDE), np.uint8))
    np.save(simulated / "spines.npy", np.array([(6.0, 8.0, 8.0, 0, 0, 0, 0, 0, k, 1) for k in range(10)]))
    judged = [w for f in places for w in ("--judged", *f)]
    out = tmp_path / "out" / "new.onnx"
    words = map(str, (train.__file__, tmp_path / "start.pt", simulated, out, *judged, "--only-judged", "--steps", 100, "--rate", 0.02))
    said = subprocess.run([sys.executable, *words], capture_output=True, text=True, timeout=600)
    assert said.returncode == 0, said.stderr[-3000:]
    about = json.loads(out.with_suffix(".json").read_text())
    assert about["judged_places"] == 58 and about["difference of the .onnx"] < 1e-3 and about["steps"] == 100
    kept = torch.load(out.with_suffix(".pt"), weights_only=True)
    net.load_state_dict(kept["weights"])
    x, far, yes = train.Judged(places).some(np.random.default_rng(9), 40, 1)
    with torch.no_grad():
        got = net.eval()(torch.from_numpy(x) * 2 - 1)[:, 1].numpy()
    high = np.array([p[f <= 0.35 / train.PX].max() for p, f in zip(got, far)])
    assert np.median(high[yes]) > np.median(high[~yes]) + 0.2, (high[yes], high[~yes])


def test_two_networks_become_one(tmp_path, monkeypatch):
    """The spines of the first, looking at one depth, and the dendrites that either of them sees (join.py)."""
    import join
    torch.manual_seed(2)
    spines, dendrites = network.Network(2, 1), network.Network(2, 3)
    network.save(spines, tmp_path / "spines", {}), network.save(dendrites, tmp_path / "dendrites", {})
    monkeypatch.setattr(sys, "argv", ["join.py", *(str(tmp_path / name) for name in ("spines.pt", "dendrites.pt", "both.onnx"))])
    join.main()
    both, x = network.load(tmp_path / "both.pt").eval(), torch.rand(2, 3, 64, 64) * 2 - 1
    with torch.no_grad():
        got, one, other = both(x), spines.eval()(x[:, 1:2]), dendrites.eval()(x)
    assert torch.allclose(got[:, 1], one[:, 1]) and torch.allclose(got[:, 0], torch.maximum(one[:, 0], other[:, 0])) and both.depths == 3
    session = pytest.importorskip("onnxruntime").InferenceSession(str(tmp_path / "both.onnx"), providers=["CPUExecutionProvider"])
    seen = session.run(["spines"], {"image": x.permute(0, 2, 3, 1).numpy()})[0]
    assert np.abs(seen[..., 0] - got[:, 1].numpy()).max() < 1e-4
    with pytest.raises(ValueError, match="as many depths"):
        network.Joined(dendrites, spines)
