"""Makes the .onnx file for the behaviour camera of pyRIS out of a network that was trained in DeepLabCut 3 (PyTorch).

On the computer with DeepLabCut, in its environment, with the packages onnx and onnxruntime added:

    python export_model.py PROJECT/dlc-models-pytorch/iteration-0/.../train/pytorch_config.yaml  [--snapshot snapshot-best-080.pt] [--out eye.onnx] [--int8]

It takes the best snapshot if none is named. --int8 calculates with 8 bit numbers: about twice as fast with the larger networks, and a
little less exact. The program says how far the points of the new file are from those of DeepLabCut, and how fast it is here.

What works: networks for one animal without a detector ("bottom-up"), for example resnet_50, hrnet_w18, cspnext_s, cspnext_m. For the
processor of a rig take a small one: cspnext_s. How to train it: docs/behaviour-camera.md.
"""

import argparse
import json
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np
import onnx
import onnxruntime
import torch
import yaml
from deeplabcut.pose_estimation_pytorch.models import PoseModel

MEAN, STD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)  # of ImageNet, as in DeepLabCut


class Live(torch.nn.Module):
    """From the grey values of one image to the places of the body parts."""

    def __init__(self, model, normalize: bool, unit_range: bool):
        super().__init__()
        self.model = model
        mean, std = (MEAN, STD) if normalize else ((0,) * 3, (1,) * 3 if unit_range else (1 / 255,) * 3)
        self.register_buffer("mean", torch.tensor(mean).view(1, 3, 1, 1) * 255)
        self.register_buffer("std", torch.tensor(std).view(1, 3, 1, 1) * 255)

    def forward(self, image):  # uint8 [rows x columns]
        colours = image[None, None].float().expand(1, 3, -1, -1)
        out = self.model((colours - self.mean) / self.std)
        return self.model.get_predictions(out)["bodypart"]["poses"][0, 0]  # [body parts x (x, y, likelihood)]


def not_possible(cfg: dict) -> str:
    """Why this kind of network cannot be used, or an empty text."""
    meta, how = cfg["metadata"], cfg["data"]["inference"]
    if str(cfg.get("method", "bu")).lower() != "bu":
        return "it needs a detector for the animal first (top-down). Train one without: resnet_50, cspnext_s, hrnet_w18"
    if len(meta.get("individuals") or [""]) > 1 or meta.get("unique_bodyparts"):
        return "it is for several animals. The behaviour camera follows one"
    if set(cfg["model"]["heads"]) != {"bodypart"} or cfg["model"]["heads"]["bodypart"]["predictor"]["type"] != "HeatmapPredictor":
        return "it does not find each body part in a map of its own (HeatmapPredictor)"
    changes = [k for k in ("resize", "longest_max_size", "top_down_crop", "grayscale") if how.get(k)]
    return f"DeepLabCut changes its images before ({', '.join(changes)}), which pyRIS does not do" if changes else ""


def labelled_images(config: Path, most: int = 40) -> list:
    """Some of the images that were labelled for the training, as grey values."""
    for folder in config.parents:
        files = sorted((folder / "labeled-data").glob("*/*.png"))
        if files:
            return [cv2.imread(str(f), cv2.IMREAD_GRAYSCALE) for f in files[::max(1, len(files) // most)][:most]]
    return []


def fitting(image: np.ndarray, divisor: int) -> np.ndarray:
    """As engine/behaviour/model.py does it."""
    h, w = image.shape
    return np.pad(image, ((0, -h % divisor), (0, -w % divisor)))


def session(file, threads: int = 2):
    o = onnxruntime.SessionOptions()
    o.intra_op_num_threads, o.log_severity_level = threads, 3
    return onnxruntime.InferenceSession(str(file), o, providers=["CPUExecutionProvider"])


def in_8_bit(file: Path, images: list, divisor: int) -> None:
    from onnxruntime.quantization import CalibrationDataReader, QuantFormat, QuantType, quantize_static
    from onnxruntime.quantization.shape_inference import quant_pre_process

    class Images(CalibrationDataReader):
        left = [{"image": fitting(i, divisor)} for i in images]

        def get_next(self):
            return self.left.pop() if self.left else None

    with tempfile.TemporaryDirectory() as folder:
        before = Path(folder) / "before.onnx"
        quant_pre_process(str(file), str(before), skip_symbolic_shape=True)
        quantize_static(str(before), str(file), Images(), quant_format=QuantFormat.QDQ, per_channel=True, activation_type=QuantType.QUInt8,
                        weight_type=QuantType.QInt8, op_types_to_quantize=["Conv", "ConvTranspose"])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("config", type=Path, help="pytorch_config.yaml in the folder train of the network")
    p.add_argument("--snapshot", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--int8", action="store_true")
    a = p.parse_args()
    cfg = yaml.safe_load(a.config.read_text(encoding="utf-8"))
    if why := not_possible(cfg):
        raise SystemExit(f"This network cannot be used: {why}.")
    snapshot = a.snapshot or max([*a.config.parent.glob("snapshot-best-*.pt")] or a.config.parent.glob("snapshot-*.pt"), key=lambda f: f.stat().st_mtime)
    if not snapshot.exists():
        snapshot = a.config.parent / snapshot
    model = PoseModel.build(cfg["model"])
    model.load_state_dict(torch.load(snapshot, map_location="cpu", weights_only=True)["model"])
    how = cfg["data"]["inference"]
    live = Live(model, how.get("normalize_images", True), how.get("scale_to_unit_range", False)).eval()
    pad = how.get("auto_padding") or {}
    divisor = max(int(pad.get("pad_height_divisor") or 1), int(pad.get("pad_width_divisor") or 1))
    images = labelled_images(a.config) or [np.random.default_rng(0).integers(0, 255, (256, 320), np.uint8)]
    out = a.out or a.config.with_name(f"{cfg['net_type']}-{snapshot.stem.removeprefix('snapshot-')}{'-int8' if a.int8 else ''}.onnx")
    example = torch.from_numpy(fitting(images[0], 32))
    torch.onnx.export(live, (example,), str(out), input_names=["image"], output_names=["pose"],
                      dynamic_axes={"image": {0: "height", 1: "width"}}, opset_version=17, dynamo=False)
    if a.int8:
        in_8_bit(out, images, divisor)
    made = onnx.load(str(out))
    parts = [str(b) for b in cfg["metadata"]["bodyparts"]]
    onnx.helper.set_model_props(made, {"bodyparts": json.dumps(parts), "divisor": str(divisor), "network": cfg["net_type"] + (", 8 bit" if a.int8 else ""),
                                       "trained_on": json.dumps(list(images[0].shape[::-1])), "snapshot": snapshot.name})
    onnx.save(made, str(out))

    run, far, times = session(out), [], []
    for image in images:
        image = fitting(image, divisor)
        with torch.inference_mode():
            before = live(torch.from_numpy(image)).numpy()
        t = time.perf_counter()
        after = run.run(None, {"image": image})[0]
        times.append(1000 * (time.perf_counter() - t))
        sure = before[:, 2] > 0.6
        far += np.hypot(*(before - after)[sure, :2].T).tolist()
    print(f"{out}: {', '.join(parts)}; {out.stat().st_size / 1e6:.0f} MB, from {snapshot.name}")
    if far:
        print(f"Points against DeepLabCut: {np.median(far):.3f} px apart in the median, {max(far):.3f} px at most, in {len(images)} images")
    h, w = images[0].shape
    print(f"{np.median(times):.0f} ms for an image of {w} x {h} with 2 cores of this computer")


if __name__ == "__main__":
    main()
