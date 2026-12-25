"""Makes one network for the 3D view of pyRIS out of two: the spines of the first, and the dendrites that either of them sees.

    python join.py spines.h5 dendrites.pt out.onnx

Each is a .h5 of DeepD3 or a .pt of network.py. pyRIS looks for spines only near a dendrite, so a network that follows dim dendrites better brings more
spines of the other one to light. How good the two are together: again.py and candidates.py count. Beside out.onnx: out.pt, to train them further together
(tools/quests/trainer.py --begin spines out.onnx). Needs what network.py needs.
"""

import argparse
from pathlib import Path

from network import PX, Joined, load, save


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("spines", type=Path)
    p.add_argument("dendrites", type=Path)
    p.add_argument("out", type=Path, help="name.onnx")
    p.add_argument("--z", type=float, default=2.0, help="µm between the depths that the networks were trained with")
    a = p.parse_args()
    if a.out.suffix != ".onnx" or a.out.exists():
        p.error(f"{a.out} has to be a new file that ends in .onnx")
    net = Joined(load(a.spines), load(a.dendrites))
    about = {"made_by": "pyRIS tools/deepd3", "um_per_px": PX, "um_per_z": a.z, "depths": net.depths, "trained_as": f"{a.spines.name}, dendrites also {a.dendrites.name}"}
    print(f"{a.out}: at most {save(net, a.out, about):.1e} from the probabilities of torch")


if __name__ == "__main__":
    main()
