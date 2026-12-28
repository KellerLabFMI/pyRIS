"""A network of DeepD3 in PyTorch, so that it can be trained further, and its files:

    .h5     as DeepD3 saves it (TensorFlow), read here without TensorFlow
    .pt     the weights, to go on from
    .onnx   for the 3D view of pyRIS

Needs: torch, numpy, h5py (for .h5), onnx, onnxruntime.

The network is that of DeepD3 (github.com/ankilab/DeepD3, deepd3/model/builder.py), Fernholz et al., PLoS Comput. Biol. 2024
(https://doi.org/10.1371/journal.pcbi.1011774), written again and changed: PyTorch in place of Keras. Copyright of the original: the authors of DeepD3
(Andreas M Kist and others). Licence: Apache 2.0, LICENSE-DeepD3.txt beside this file; its setup.py says GPLv3. Both fit the licence of pyRIS.
"""

from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

PX, SIDE = 0.135, 128  # µm of a pixel and pixels of an image, as in pyRIS (engine/twophoton/spines.py)
LEVELS = 4


class Layer(nn.Module):
    """Convolution, normalization, something added, activation."""

    def __init__(self, before: int, after: int):
        super().__init__()
        self.conv = nn.Conv2d(before, after, 3, padding=1, bias=False)
        self.norm = nn.BatchNorm2d(after, eps=1e-3, momentum=0.01)

    def forward(self, x, add=0):
        return F.silu(self.norm(self.conv(x)) + add)


class Network(nn.Module):
    """[n, depths, y, x], -1 to 1, to the probabilities (dendrites, spines) [n, 2, y, x] of the middle depth. The names are those of DeepD3."""

    def __init__(self, filters: int, depths: int = 1):
        super().__init__()
        self.filters, self.depths = filters, depths
        parts, before = {}, depths
        for i in range(LEVELS):
            n = filters * 2 ** i
            parts[f"enc_layer{i}_identity"] = nn.Conv2d(before, n, 1, bias=False)
            parts[f"enc_layer{i}_conv1"], parts[f"enc_layer{i}_conv2"] = Layer(before, n), Layer(n, n)
            before = n
        parts["latent_conv"] = Layer(before, 2 * before)
        for what in ("dendrites", "spines"):
            below = 2 * before
            for i in range(LEVELS, 0, -1):
                n = filters * 2 ** (i - 1)
                parts[f"{what}_dec_layer{i}_conv1"], parts[f"{what}_dec_layer{i}_conv2"] = Layer(below + n, n), Layer(n, n)
                below = n
            parts[what] = nn.Conv2d(below, 1, 1)
        self.parts = nn.ModuleDict(parts)

    def forward(self, x):
        p, beside, out = self.parts, [], []
        for i in range(LEVELS):
            x = p[f"enc_layer{i}_conv2"](p[f"enc_layer{i}_conv1"](x), p[f"enc_layer{i}_identity"](x))
            beside.append(x)
            x = F.max_pool2d(x, 2)
        x = p["latent_conv"](x)
        for what in ("dendrites", "spines"):
            y = x
            for i in range(LEVELS, 0, -1):
                y = torch.cat([F.interpolate(y, scale_factor=2.0, mode="nearest"), beside[i - 1]], 1)
                y = p[f"{what}_dec_layer{i}_conv2"](p[f"{what}_dec_layer{i}_conv1"](y))
            out.append(p[what](y))
        return torch.sigmoid(torch.cat(out, 1))


class Joined(nn.Module):
    """Two networks as one: the spines of the first, and the dendrites that either of them sees. pyRIS looks for spines only near a dendrite."""

    def __init__(self, spines: Network, dendrites: Network):
        super().__init__()
        if spines.depths > dendrites.depths:
            raise ValueError("The network for the dendrites has to look at as many depths as the one for the spines.")
        self.spines, self.dendrites, self.depths = spines, dendrites, dendrites.depths

    def forward(self, x):
        beside = (self.depths - self.spines.depths) // 2
        one, other = self.spines(x[:, beside:beside + self.spines.depths]), self.dendrites(x)
        return torch.cat([torch.maximum(one[:, :1], other[:, :1]), one[:, 1:]], 1)


def of_keras(path: Path, depths: int = 1) -> Network:
    """A network that was trained in DeepD3 (.h5). Of several depths it uses only the middle one until it has learned more."""
    import h5py
    found = {}
    with h5py.File(path, "r") as f:
        f.get("model_weights", f).visititems(lambda name, x: found.update({tuple(name.split("/")[-2:]): x[()]}) if isinstance(x, h5py.Dataset) else None)

    def take(layer, kind):
        if (layer, f"{kind}:0") not in found:
            raise ValueError(f"{path.name} is not a network of DeepD3 as it is made now: no {layer} {kind}. It has: {', '.join(sorted({a for a, _ in found}))}")
        return torch.from_numpy(found[layer, f"{kind}:0"].astype(np.float32))
    net = Network(take("enc_layer0_conv1", "kernel").shape[3], depths)

    def put(conv, layer):
        kernel = take(layer, "kernel").permute(3, 2, 0, 1)
        if conv.weight.shape[1] != kernel.shape[1]:  # it sees the image: the depths beside have no weight yet
            wide = torch.zeros_like(conv.weight)
            wide[:, depths // 2] = kernel[:, 0]
            kernel = wide
        conv.weight.data.copy_(kernel)
    for name, part in net.parts.items():
        if isinstance(part, Layer):
            put(part.conv, name)
            for mine, kind in ((part.norm.weight, "gamma"), (part.norm.bias, "beta"), (part.norm.running_mean, "moving_mean"), (part.norm.running_var, "moving_variance")):
                mine.data.copy_(take(name + "_BN", kind))
        else:
            put(part, name)
            if part.bias is not None:
                part.bias.data.copy_(take(name, "bias"))
    return net


PARTS = "spines", "dendrites"  # of a joined one


def _kept(net: Network | Joined) -> dict:
    if isinstance(net, Joined):
        return {part: _kept(getattr(net, part)) for part in PARTS}
    return {"filters": net.filters, "depths": net.depths, "weights": {name: v.cpu() for name, v in net.state_dict().items()}}


def _made(kept: dict) -> Network | Joined:
    if "weights" not in kept:
        return Joined(*(_made(kept[part]) for part in PARTS))
    net = Network(kept["filters"], kept["depths"])
    net.load_state_dict(kept["weights"])
    return net


def load(path: Path) -> Network | Joined:
    """From .pt or .h5."""
    path = Path(path)
    return of_keras(path) if path.suffix == ".h5" else _made(torch.load(path, map_location="cpu", weights_only=True))


def save(net: Network | Joined, path: Path, about: dict) -> float:
    """path.onnx and path.pt. Gives how far the probabilities of the .onnx are from those of torch."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(_kept(net), path.with_suffix(".pt"))
    return write_onnx(net, path.with_suffix(".onnx"), about)


class ForPyris(nn.Module):
    """With images [n, y, x, depths], and each answer [n, y, x, 1], as in the files that export_model.py makes."""

    def __init__(self, net):
        super().__init__()
        self.net = net

    def forward(self, image):
        both = self.net(image.permute(0, 3, 1, 2))
        return both[:, 0:1].permute(0, 2, 3, 1), both[:, 1:2].permute(0, 2, 3, 1)


def write_onnx(net: Network | Joined, path: Path, about: dict) -> float:
    """Gives how far its probabilities are from those of torch."""
    import onnx
    import onnxruntime
    net = net.cpu().eval()
    x = torch.rand(2, SIDE, SIDE, net.depths) * 2 - 1
    any_size = {0: "n", 1: "y", 2: "x"}
    torch.onnx.export(ForPyris(net).eval(), (x,), str(path), input_names=["image"], output_names=["dendrites", "spines"], opset_version=18,
                      dynamic_axes={k: any_size for k in ("image", "dendrites", "spines")}, dynamo=False)
    made = onnx.load(str(path))
    onnx.helper.set_model_props(made, {k: str(v) for k, v in about.items()})
    onnx.save(made, str(path))
    session, worst = onnxruntime.InferenceSession(str(path), providers=["CPUExecutionProvider"]), 0.0
    for shape in ((2, SIDE, SIDE), (1, 2 * SIDE, SIDE + 32)):
        x = torch.rand(*shape, net.depths) * 2 - 1
        with torch.no_grad():
            want = ForPyris(net)(x)
        worst = max(worst, *(float(np.abs(a - b.numpy()).max()) for a, b in zip(session.run(["dendrites", "spines"], {"image": x.numpy()}), want)))
    return worst
