"""Makes the .onnx file for the behaviour camera of pyRIS out of a network that was trained in DeepLabCut.

On the computer with DeepLabCut, in its environment, with the packages onnx and onnxruntime added:

    python export_model.py PROJECT/dlc-models-pytorch/iteration-0/.../train/pytorch_config.yaml  [--snapshot snapshot-best-080.pt] [--out eye.onnx] [--int8]

A network of the older DeepLabCut 2 (TensorFlow) works too. There the package tf2onnx is needed as well:

    python export_model.py PROJECT/dlc-models/iteration-0/.../train/pose_cfg.yaml  [--snapshot snapshot-200000] [--out eye.onnx] [--int8]

It takes the best snapshot if none is named, of DeepLabCut 2 the last one. --pupil names the body parts that lie on the edge of the pupil
(--pupil all: all of them), so that pyRIS gives the diameter of the pupil too. --int8 calculates with 8 bit numbers: about twice as fast
with the larger networks, and a little less exact. The program says how far the points of the new file are from those of DeepLabCut, and
how fast it is here.

The packages of DeepLabCut 2 are too old for --int8. Make the file there without it, and then, where newer ones of onnx and onnxruntime are:

    python export_model.py PROJECT/dlc-models/iteration-0/.../train/resnet_50-200000.onnx --int8

What works: networks for one animal without a detector ("bottom-up"), for example resnet_50, hrnet_w18, cspnext_s, cspnext_m. For the
processor of a rig take a small one: cspnext_s. How to train it: docs/behaviour-camera.md.
"""

import argparse
import json
import shutil
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np
import onnx
import onnxruntime
import yaml

MEAN, STD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)  # of ImageNet, as in DeepLabCut 3


# ------------------------------------------------------------------ DeepLabCut 3 (PyTorch)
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


def from_pytorch(cfg: dict, snapshot: Path, out: Path):
    """Writes the network to `out`. Gives what finds the points as DeepLabCut does, and the number that rows and columns must be a multiple of."""
    import torch
    from deeplabcut.pose_estimation_pytorch.models import PoseModel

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
            heads = self.model((colours - self.mean) / self.std)
            return self.model.get_predictions(heads)["bodypart"]["poses"][0, 0]  # [body parts x (x, y, likelihood)]

    model = PoseModel.build(cfg["model"])
    model.load_state_dict(torch.load(snapshot, map_location="cpu", weights_only=True)["model"])
    how = cfg["data"]["inference"]
    live = Live(model, how.get("normalize_images", True), how.get("scale_to_unit_range", False)).eval()
    torch.onnx.export(live, (torch.zeros((256, 320), dtype=torch.uint8),), str(out), input_names=["image"], output_names=["pose"],
                      dynamic_axes={"image": {0: "height", 1: "width"}}, opset_version=17, dynamo=False)

    def find(image):
        with torch.inference_mode():
            return live(torch.from_numpy(image)).numpy()

    pad = how.get("auto_padding") or {}
    return find, max(int(pad.get("pad_height_divisor") or 1), int(pad.get("pad_width_divisor") or 1))


# ------------------------------------------------------------------ DeepLabCut 2 (TensorFlow)
def from_tensorflow(config: Path, snapshot: Path, out: Path):
    """As from_pytorch, for a network that was trained in DeepLabCut 2."""
    import tensorflow.compat.v1 as tf
    import tf2onnx
    from deeplabcut.pose_estimation_tensorflow.config import load_config
    from deeplabcut.pose_estimation_tensorflow.nnets import PoseNetFactory

    cfg = load_config(str(config))
    graph = tf.Graph()
    with graph.as_default():
        image = tf.placeholder(tf.uint8, [None, None], "image")
        colours = tf.tile(tf.cast(image, tf.float32)[None, :, :, None], [1, 1, 1, 3])
        heads = PoseNetFactory.create(cfg).get_net(colours)
        likelihood, shift = tf.sigmoid(heads["part_pred"][0]), heads["locref"][0] * cfg["locref_stdev"]
        rows, columns, parts = tf.shape(likelihood)[0], tf.shape(likelihood)[1], int(cfg["num_joints"])
        likelihood, shift = tf.reshape(likelihood, [rows * columns, parts]), tf.reshape(shift, [rows * columns, parts, 2])
        best = tf.argmax(likelihood, axis=0, output_type=tf.int32)  # of each body part, the place where it is most likely
        which = tf.stack([best, tf.range(parts)], axis=1)
        place = tf.cast(tf.stack([best % columns, best // columns], axis=1), tf.float32)
        tf.concat([cfg["stride"] * (place + 0.5) + tf.gather_nd(shift, which), tf.gather_nd(likelihood, which)[:, None]], axis=1, name="places")
        session = tf.Session(graph=graph)
        tf.train.Saver().restore(session, str(snapshot))
        fixed = tf.graph_util.convert_variables_to_constants(session, graph.as_graph_def(), ["places"])
    made, _ = tf2onnx.convert.from_graph_def(fixed, input_names=["image:0"], output_names=["places:0"], opset=17,
                                             tensors_to_rename={"image:0": "image", "places:0": "pose"})
    for node in made.graph.node:  # every second value: "same" gives a padding below 0 there, which ONNX Runtime does not take in all cases
        settings = {s.name: s for s in node.attribute}
        if node.op_type == "MaxPool" and list(settings["kernel_shape"].ints) == [1, 1]:
            settings["auto_pad"].s = b"VALID"
    onnx.save(made, str(out))
    return lambda image: session.run("places:0", {"image:0": image}), 1


# ------------------------------------------------------------------ both
def labelled_images(config: Path, most: int = 40) -> list:
    """Some of the images that were labelled for the training, as grey values."""
    for folder in config.resolve().parents:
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


def moved_on_the_grid(run, images: list, divisor: int) -> list[float]:
    """For each body part, how far its sure points move (median) if the image lies on the grid of the network in another way: some pixels of its
    left and upper edge are cut off. nan: it was never sure."""
    far = []
    for image in images[:10]:
        before = run(fitting(image, divisor))
        for cut in (3, 7, 11):
            after = run(fitting(image[cut:, cut:], divisor))
            sure = (before[:, 2] > 0.6) & (after[:, 2] > 0.6)
            far.append(np.where(sure, np.hypot(*(after[:, :2] + cut - before[:, :2]).T), np.nan))
    return [float(np.median(d[~np.isnan(d)])) if (~np.isnan(d)).any() else float("nan") for d in np.transpose(far)]


def half_the_size(made) -> None:
    """The weights in the file as 16 bit numbers. They become 32 bit again when it is opened, so that it is as fast as before. The points move by
    some thousandths of a pixel."""
    turned = []
    for w in made.graph.initializer:
        values = onnx.numpy_helper.to_array(w)
        if values.dtype == np.float32 and values.size >= 256 and np.abs(values).max() < np.finfo(np.float16).max:
            turned.append(onnx.helper.make_node("Cast", [w.name + "_16"], [w.name], to=onnx.TensorProto.FLOAT))
            w.CopyFrom(onnx.numpy_helper.from_array(values.astype(np.float16), w.name + "_16"))
    nodes = [*turned, *made.graph.node]
    del made.graph.node[:]
    made.graph.node.extend(nodes)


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


def from_deeplabcut(a, images: list) -> tuple:
    """(the new file, what finds the points as DeepLabCut does, the divisor, the notes for the file, what it was made from)"""
    cfg, folder, older = yaml.safe_load(a.config.read_text(encoding="utf-8")), a.config.parent, a.config.name == "pose_cfg.yaml"
    if older:
        snapshot = a.snapshot or max((f.with_suffix("") for f in folder.glob("snapshot-*.index")), key=lambda f: int(f.name.split("-")[-1]))
        parts = cfg["all_joints_names"]
        if "multi-animal" in str(cfg.get("dataset_type")):
            raise SystemExit("This network cannot be used: it is for several animals. The behaviour camera follows one.")
    else:
        if why := not_possible(cfg):
            raise SystemExit(f"This network cannot be used: {why}.")
        snapshot = a.snapshot or max([*folder.glob("snapshot-best-*.pt")] or folder.glob("snapshot-*.pt"), key=lambda f: f.stat().st_mtime)
        parts = cfg["metadata"]["bodyparts"]
    parts = [str(b) for b in parts]
    edge = parts if a.pupil == ["all"] else a.pupil
    if unknown := set(edge or ()) - set(parts):
        raise SystemExit(f"The network has no body part {', '.join(sorted(unknown))}. It has {', '.join(parts)}.")
    if snapshot.parent == Path():
        snapshot = folder / snapshot
    out = a.out or folder / f"{cfg['net_type']}-{snapshot.stem.removeprefix('snapshot-')}{'-int8' if a.int8 else ''}.onnx"
    find, divisor = from_tensorflow(a.config, snapshot, out) if older else from_pytorch(cfg, snapshot, out)
    notes = {"bodyparts": json.dumps(parts), "divisor": str(divisor), "network": cfg["net_type"], "snapshot": snapshot.name}
    if images:
        notes["trained_on"] = json.dumps(list(images[0].shape[::-1]))
    if edge:
        notes["pupil"] = json.dumps(edge)
    return out, find, divisor, notes, snapshot.name


def again(a) -> tuple:
    """The same for a file that this program has made, which is to be in 8 bit."""
    if not a.int8:
        raise SystemExit(f"{a.config.name} can be used as it is. Only --int8 can be added.")
    out = a.out or a.config.with_name(f"{a.config.stem}-int8.onnx")
    shutil.copy(a.config, out)
    run = session(a.config)
    notes = dict(run.get_modelmeta().custom_metadata_map)
    return out, lambda image: run.run(None, {"image": image})[0], int(notes["divisor"]), notes, a.config.name


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("config", type=Path, help="pytorch_config.yaml (DeepLabCut 3) or pose_cfg.yaml (DeepLabCut 2) in the folder train of the network, "
                                             "or for --int8 a file that this program has made of it")
    p.add_argument("--snapshot", type=Path)
    p.add_argument("--out", type=Path)
    p.add_argument("--pupil", nargs="+", metavar="PART", help="body parts on the edge of the pupil, or all")
    p.add_argument("--int8", action="store_true")
    a = p.parse_args()
    images = labelled_images(a.config)
    if a.int8 and not images:
        raise SystemExit("For --int8 the labelled images are needed: the file has to be in the folder of the DeepLabCut project.")
    out, as_before, divisor, notes, source = again(a) if a.config.suffix == ".onnx" else from_deeplabcut(a, images)
    if a.int8:
        in_8_bit(out, images, divisor)
        notes["network"] += ", 8 bit"
    made = onnx.load(str(out))
    half_the_size(made)
    onnx.helper.set_model_props(made, notes)
    onnx.save(made, str(out))

    run, far, times = session(out), [], []
    images = images or [np.random.default_rng(0).integers(0, 255, (256, 320), np.uint8)]
    for image in images:
        image = fitting(image, divisor)
        before = as_before(image)
        t = time.perf_counter()
        after = run.run(None, {"image": image})[0]
        times.append(1000 * (time.perf_counter() - t))
        sure = before[:, 2] > 0.6
        far += np.hypot(*(before - after)[sure, :2].T).tolist()
    print(f"{out}: {', '.join(json.loads(notes['bodyparts']))}; {out.stat().st_size / 1e6:.0f} MB, from {source}")
    if far:
        print(f"Points against {source if a.config.suffix == '.onnx' else 'DeepLabCut'}: {np.median(far):.3f} px apart in the median, {max(far):.3f} px at most, in {len(images)} images")
    moved = {name: d for name, d in zip(json.loads(notes["bodyparts"]), moved_on_the_grid(lambda image: run.run(None, {"image": image})[0], images, divisor))
             if d == d}
    if moved:
        most = max(moved, key=moved.get)
        words = " That is much: were the images in the training larger than its crop_sampling? See docs/behaviour-camera.md" if moved[most] > 1.5 else ""
        print(f"If some pixels are cut off at the edge of the image, the points move by {np.median(list(moved.values())):.1f} px (median), {most} the most: "
              f"{moved[most]:.1f} px.{words}")
    h, w = images[0].shape
    print(f"{np.median(times):.0f} ms for an image of {w} x {h} with 2 cores of this computer")


if __name__ == "__main__":
    main()
