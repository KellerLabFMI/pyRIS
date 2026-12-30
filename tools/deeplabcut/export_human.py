"""Makes the .onnx file with which the data viewer follows the body parts of people (engine/human/pose.py) out of DeepLabCut's ready-made network.

On a computer with DeepLabCut 3, in its environment, with the packages onnx and onnxruntime added:

    python export_human.py  [--out human.onnx] [--compare video.mp4]

The network is rtmpose-x_simcc-body7 of huggingface.co/DeepLabCut/HumanBody (Apache-2.0): 17 body parts of one person. It is loaded from there (198 MB) unless the
two files are in the folder --files. With --compare the program says how far the points of the new file are from those of PyTorch, on images of this video.
"""

import argparse
from pathlib import Path

import numpy as np
import torch
from deeplabcut.pose_estimation_pytorch.config import read_config_as_dict
from deeplabcut.pose_estimation_pytorch.models import PoseModel

NAME = "rtmpose-x_simcc-body7"
WIDE, HIGH = 288, 384
MEAN, SPREAD = np.array([123.675, 116.28, 103.53]), np.array([58.395, 57.12, 57.375])


class Net(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, image):
        out = self.model(image)["bodypart"]
        return out["x"], out["y"]


def images_of(video, count=12):
    """Evenly spread over the video, the whole image with grey beside it."""
    import cv2
    film = cv2.VideoCapture(str(video))
    for k in np.linspace(0, film.get(cv2.CAP_PROP_FRAME_COUNT) - 1, count).astype(int):
        film.set(cv2.CAP_PROP_POS_FRAMES, int(k))
        ok, image = film.read()
        if ok:
            by = max(image.shape[1] / WIDE, image.shape[0] / HIGH)
            small = cv2.resize(image[..., ::-1], (round(image.shape[1] / by), round(image.shape[0] / by)), interpolation=cv2.INTER_AREA)
            full = np.tile(MEAN, (HIGH, WIDE, 1))
            y, x = (HIGH - small.shape[0]) // 2, (WIDE - small.shape[1]) // 2
            full[y:y + small.shape[0], x:x + small.shape[1]] = small
            yield ((full - MEAN) / SPREAD).transpose(2, 0, 1)[None].astype(np.float32)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", default="human.onnx")
    p.add_argument("--files", help=f"folder with {NAME}.pt and {NAME}_pytorch_config.yaml")
    p.add_argument("--compare", help="a video with one person")
    a = p.parse_args()
    if a.files:
        weights, about = Path(a.files) / f"{NAME}.pt", Path(a.files) / f"{NAME}_pytorch_config.yaml"
    else:
        from huggingface_hub import hf_hub_download
        weights, about = (hf_hub_download("DeepLabCut/HumanBody", n) for n in (f"{NAME}.pt", f"{NAME}_pytorch_config.yaml"))
    model = PoseModel.build(read_config_as_dict(about)["model"])
    model.load_state_dict(torch.load(weights, map_location="cpu", weights_only=True)["model"])
    net = Net(model).eval()
    torch.onnx.export(net, torch.zeros(1, 3, HIGH, WIDE), a.out, input_names=["image"], output_names=["x", "y"], opset_version=17, dynamo=False)
    print(f"written: {a.out}")
    if a.compare:
        import onnxruntime
        new, far, scores = onnxruntime.InferenceSession(a.out, providers=["CPUExecutionProvider"]), [], []
        for image in images_of(a.compare):
            with torch.inference_mode():
                x, y = (v.numpy()[0] for v in net(torch.from_numpy(image)))
            u, v = (w[0] for w in new.run(None, {"image": image}))
            far.append(np.hypot(x.argmax(1) - u.argmax(1), y.argmax(1) - v.argmax(1)) / 2)
            scores.append(np.abs(np.minimum(x.max(1), y.max(1)) - np.minimum(u.max(1), v.max(1))))
        print(f"{len(far)} images: the points are {np.mean(far):.3f} pixels from those of PyTorch in the mean, {np.max(far):.1f} at most (of {WIDE} x {HIGH}); "
              f"the likelihoods differ by {np.max(scores):.4f} at most")


if __name__ == "__main__":
    main()
