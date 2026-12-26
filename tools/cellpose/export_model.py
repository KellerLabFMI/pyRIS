"""Makes the .onnx file, with which pyRIS finds cells (data viewer, two-photon time series), out of a network of Cellpose 3.

On a computer with Cellpose 3, in its environment, with the packages onnx, onnxruntime and onnxscript added:

    python export_model.py cyto3 --out models/cells/cyto3.onnx          one that comes with Cellpose: it is loaded from its site the first time
    python export_model.py my_network --out models/cells/lab.onnx       one that was trained further

A copy that can be trained further is put beside it, with the ending .pth: keep the two together. The program says how far the results of the new file are from
those of Cellpose. The networks that come with Cellpose were trained with images under CC-BY-NC: not for commercial use, and not to be put into pyRIS.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from pyris.engine.twophoton.cells import PICTURES

TILE = 224  # as Cellpose 3 does it


def network_of(path, device="cpu"):
    """A network of Cellpose 3 of any size, from its file."""
    import torch
    from cellpose.resnet_torch import CPnet
    state = torch.load(path, map_location="cpu", weights_only=True)
    sizes = {int(m[1]): v.shape for k, v in state.items() if (m := re.fullmatch(r"downsample\.down\.res_down_(\d+)\.proj\.1\.weight", k))}
    if not sizes or "output.2.weight" not in state or len(state["output.2.weight"]) != 3:
        raise ValueError(f"{Path(path).name} is not a network of Cellpose 3 that finds cells")
    base = [sizes[0][1], *(sizes[k][0] for k in sorted(sizes))]
    net = CPnet(base, 3, 3)
    net.load_state_dict(state)
    return net.to(device).eval()


def export(net, out: Path, **about) -> float:
    """Writes the .onnx file, and its .pth beside it. Gives the largest difference of its results from those of the network, whose directions are up to 5 long."""
    import onnx
    import onnxruntime
    import torch

    class Cells(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.net = net

        def forward(self, image):
            return self.net(image)[0]
    device, net = net.device, net.cpu().eval()
    first = torch.zeros(1, net.nchan, TILE, TILE)
    whole = Cells().eval()
    torch.onnx.export(whole, (first,), str(out), input_names=["image"], output_names=["cells"], opset_version=17, dynamo=False)
    made = onnx.load(str(out))
    onnx.helper.set_model_props(made, {"cellpose": "3", "made_by": "pyRIS tools/cellpose", "diameter": f"{float(net.diam_mean):g}", **{k: str(v) for k, v in about.items() if v}})
    onnx.checker.check_model(made)
    onnx.save(made, str(out))
    torch.save(net.state_dict(), out.with_suffix(".pth"))
    session, rng, worst = onnxruntime.InferenceSession(str(out), providers=["CPUExecutionProvider"]), np.random.default_rng(0), 0.0
    for _ in range(4):
        x = np.zeros((1, net.nchan, TILE, TILE), np.float32)
        x[0, 0] = np.kron(rng.uniform(0, 1.2, (TILE // 8,) * 2), np.ones((8, 8))) + rng.normal(0, 0.1, (TILE, TILE))
        with torch.no_grad():
            want = whole(torch.from_numpy(x)).numpy()
        worst = max(worst, float(np.abs(session.run(None, {"image": x})[0] - want).max()))
    net.to(device)
    return worst


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("network", help="cyto3, or the file of a network that was trained with Cellpose 3")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--picture", choices=tuple(PICTURES), help="the image with which it was trained, or with which it is best (compare.py): pyRIS then gives it this one")
    a = p.parse_args()
    if a.out.suffix != ".onnx" or a.out.exists() or a.out.with_suffix(".pth").exists():
        p.error(f"{a.out} has to be a new .onnx file")
    path = Path(a.network)
    ready = not path.exists()
    if ready:
        from cellpose import models
        path = Path(models.model_path(a.network))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    try:
        worst = export(network_of(path), a.out, trained_as=Path(a.network).name, picture=a.picture, licence="CC-BY-NC, of the images of its training" if ready else "")
    except ValueError as error:
        p.error(str(error))
    print(f"{a.out}: at most {worst:.1e} from the results of Cellpose")
    if worst > 1e-2:
        for f in (a.out, a.out.with_suffix(".pth")):
            f.unlink()
        print("That is too much. The files were not kept.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
