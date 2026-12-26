"""tools/deepd3/network.py, with which Quests trains the spine network: its files, and two networks as one. Needs torch."""

import sys
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("onnx")
sys.path.insert(0, str(Path(__file__).parents[1] / "tools" / "deepd3"))
import network


def test_two_networks_as_one(tmp_path):
    """The spines of the first, looking at one depth, and the dendrites that either of them sees."""
    onnxruntime = pytest.importorskip("onnxruntime")
    torch.manual_seed(2)
    spines, dendrites = network.Network(2, 1), network.Network(2, 3)
    assert network.save(network.Joined(spines, dendrites), tmp_path / "both", {}) < 1e-3
    both, x = network.load(tmp_path / "both.pt").eval(), torch.rand(2, 3, 64, 64) * 2 - 1
    with torch.no_grad():
        got, one, other = both(x), spines.eval()(x[:, 1:2]), dendrites.eval()(x)
    assert torch.allclose(got[:, 1], one[:, 1]) and torch.allclose(got[:, 0], torch.maximum(one[:, 0], other[:, 0])) and both.depths == 3
    session = onnxruntime.InferenceSession(str(tmp_path / "both.onnx"), providers=["CPUExecutionProvider"])
    seen = session.run(["spines"], {"image": x.permute(0, 2, 3, 1).numpy()})[0]
    assert np.abs(seen[..., 0] - got[:, 1].numpy()).max() < 1e-4
    with pytest.raises(ValueError, match="as many depths"):
        network.Joined(dendrites, spines)
