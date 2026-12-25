"""Makes one network for the 3D view of pyRIS out of two: the spines of the first, and the dendrites that either of them sees.

    python join.py spines.h5 dendrites.pt out.onnx

Each is a .h5 of DeepD3 or a .pt of train.py. pyRIS looks for spines only near a dendrite, so a network that follows dim dendrites better brings more
spines of the other one to light. How good the two are together: again.py and candidates.py count. Needs what train.py needs.
"""

import argparse
from pathlib import Path

import torch
from train import PX, Network, of_keras, write_onnx


def read(path: Path, depths: int = 3) -> Network:
    if path.suffix != ".pt":
        return of_keras(path, depths)
    kept = torch.load(path, map_location="cpu", weights_only=True)
    net = Network(kept["filters"], kept["depths"])
    net.load_state_dict(kept["weights"])
    return net


class Joined(torch.nn.Module):
    """As train.Network: [n, depths, y, x] to (dendrites, spines)."""

    def __init__(self, spines: Network, dendrites: Network):
        super().__init__()
        self.spines, self.dendrites, self.depths = spines, dendrites, dendrites.depths

    def forward(self, x):
        middle, some = self.depths // 2, self.spines.depths // 2
        one, other = self.spines(x[:, middle - some:middle + some + 1]), self.dendrites(x)
        return torch.cat([torch.maximum(one[:, :1], other[:, :1]), one[:, 1:]], 1)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("spines", type=Path)
    p.add_argument("dendrites", type=Path)
    p.add_argument("out", type=Path, help="name.onnx")
    p.add_argument("--z", type=float, default=2.0, help="µm between the depths that the networks were trained with")
    a = p.parse_args()
    if a.out.suffix != ".onnx" or a.out.exists():
        p.error(f"{a.out} has to be a new file that ends in .onnx")
    net = Joined(read(a.spines, 1), read(a.dendrites))
    if net.spines.depths > net.depths:
        p.error("the network for the dendrites has to look at as many depths as the other one")
    off = write_onnx(net, a.out, {"made_by": "pyRIS tools/deepd3", "um_per_px": PX, "um_per_z": a.z, "depths": net.depths, "trained_as": f"{a.spines.name}, dendrites also {a.dendrites.name}"})
    print(f"{a.out}: at most {off:.1e} from the probabilities of torch")


if __name__ == "__main__":
    main()
