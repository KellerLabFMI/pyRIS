"""Trains a network with the images in which body parts were clicked in pyRIS, and makes the .onnx file for the behaviour camera out of it.

    python train_clicked.py IMAGES --out face.onnx [--binning 2] [--region X Y WIDTH HEIGHT] [--network cspnext_s] [--epochs 300] [--any-direction]

IMAGES is the folder with the images and their table CollectedData_pyRIS.csv: data/behaviour_labels/<setup>_<ending> of pyRIS, or a copy of it. Binning and
region are those with which the network will be used live. Mostly nobody has to start this program: training_computer.py does it, for the images that
pyRIS sends over a shared folder.

About every eighth image is kept back from the training. How far the network is off in them, in pixels of the camera image, is written into <out>.json.
The project of DeepLabCut is left in the folder --work, by default beside the new file, where DeepLabCut can go on with it.

It runs in the environment of DeepLabCut 3, with the packages onnx and onnxruntime added, from any folder of a copy of pyRIS.
"""

import argparse
import json
import math
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import numpy as np
import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
from pyris.engine.behaviour import model  # noqa: E402
from pyris.engine.behaviour.labels import SCORER, TABLE, Labels, png  # noqa: E402
from pyris.engine.behaviour.small import in_the_small_image, small  # noqa: E402

BATCH = 8  # images in one step
STEPS = 4000  # with 30 clicked images, body parts were half as far off as after 1600
EPOCHS = 50, 1000  # at least and at most. In one epoch every image is seen twice (project)
LARGEST = 448  # pixels of a side that the network gets at a time in the training
GRID = 32  # pixels: the size of its largest cells, and of the steps in which it gets the images live (divisor in engine/behaviour/model.py)
VIDEO = "clicked"  # DeepLabCut wants the name of a video for each folder with images


def images_of(labels: Labels, region, binning: int) -> list[tuple[str, np.ndarray, dict]]:
    """[(file, small image, {body part: (x, y) in it})] of the images in which something was clicked. In the order of their names, as DeepLabCut
    counts them."""
    out = []
    for file, points in sorted(labels.read().items()):
        if not points:
            continue
        try:
            image = labels.image(file)
        except (OSError, ValueError) as error:
            print(f"Left out: {error}")
            continue
        seen = small(image, region, binning)
        places = in_the_small_image(np.array(list(points.values())), region, *image.shape[::-1], binning)
        there = {p: (x, y) for p, (x, y) in zip(points, places.tolist()) if -0.5 <= x < seen.shape[1] - 0.5 and -0.5 <= y < seen.shape[0] - 0.5}
        if there:
            out.append((file, seen, there))
    return out


def largest(images: list) -> tuple[int, int]:
    """(rows, columns) in which each image has room: they may come from several cameras."""
    return tuple(max(n) for n in zip(*(image.shape for _, image, _ in images)))


def kept_back(images: list) -> list[int]:
    """Which images the network does not see in the training: about every eighth, at least one. No body part loses its last image."""
    left, out = Counter(p for _, _, points in images for p in points), []
    for k in np.random.default_rng(0).permutation(len(images)).tolist():
        if len(out) < max(1, round(len(images) / 8)) and all(left[p] > 1 for p in images[k][2]):
            out.append(k)
            left.subtract(list(images[k][2]))
    return sorted(out) or [len(images) - 1]


def as_live(image: np.ndarray, more: int = 0) -> np.ndarray:
    """With black pixels at the right and at the bottom up to a multiple of GRID, as model.py gives it to the network, and more of them."""
    h, w = image.shape
    return np.pad(image, ((0, -h % GRID + more), (0, -w % GRID + more)))


def project(folder: Path, images: list, parts: list[str], back: list[int], network: str) -> Path:
    """A project of DeepLabCut with these images. Gives the pytorch_config.yaml of its network.

    Each image is there twice: as the network will get it live, and with a cell more on both sides, out of which DeepLabCut takes a part of the
    first size at another place each time (how_to_train). So the network learns the body parts as they lie on its grid live, also those at the edge
    of the image, and all other places within a cell too. With the images alone it would know them only at one place of a cell, and be several
    pixels off live, where the image lies on the grid in another way."""
    import deeplabcut
    import pandas as pd

    here = folder / "labeled-data" / VIDEO
    here.mkdir(parents=True)
    files = []  # in the order of their names, as DeepLabCut counts them
    for k, (file, image, points) in enumerate(images):
        for name, more in ((file, 0), (f"{Path(file).stem}_moved.png", GRID)):
            (here / name).write_bytes(png(as_live(image, more)))
            files.append((name, k, points))
    files.sort()
    table = pd.DataFrame([[v for p in parts for v in points.get(p, (np.nan, np.nan))] for _, _, points in files],
                         pd.MultiIndex.from_tuples([("labeled-data", VIDEO, name) for name, _, _ in files]),
                         pd.MultiIndex.from_product([[SCORER], parts, ["x", "y"]], names=["scorer", "bodyparts", "coords"]))
    table.to_csv(here / TABLE)
    table.to_hdf(here / Path(TABLE).with_suffix(".h5"), key="df_with_missing", mode="w")
    seen, test = ([n for n, (_, k, _) in enumerate(files) if (k in back) == kept] for kept in (False, True))
    h, w = largest(images)
    config = folder / "config.yaml"
    config.write_text(yaml.safe_dump({
        "Task": "clicked", "scorer": SCORER, "date": time.strftime("%Y%m%d"), "multianimalproject": False, "identity": None, "engine": "pytorch",
        "project_path": str(folder), "video_sets": {str(folder / "videos" / f"{VIDEO}.avi"): {"crop": f"0, {w}, 0, {h}"}},
        "bodyparts": parts, "start": 0, "stop": 1, "numframes2pick": 20, "skeleton": [], "skeleton_color": "black", "pcutoff": 0.6, "dotsize": 8,
        "alphavalue": 0.7, "colormap": "rainbow", "TrainingFraction": [round(len(seen) / len(files), 2)], "iteration": 0,
        "default_net_type": network, "default_augmenter": "albumentations", "snapshotindex": -1, "detector_snapshotindex": -1, "batch_size": BATCH,
        "detector_batch_size": 1, "cropping": False, "x1": 0, "x2": w, "y1": 0, "y2": h, "corner2move2": [50, 50], "move2corner": True}, sort_keys=False),
        encoding="utf-8")
    deeplabcut.create_training_dataset(str(config), Shuffles=[1], trainIndices=[seen], testIndices=[test], net_type=network, userfeedback=False)
    return next(folder.glob("dlc-models-pytorch/iteration-0/*/train/pytorch_config.yaml"))


def seen_at_a_time(side: int) -> int:
    """How much of a side of the images the network gets at a time in the training: all of it, as live, if it is not too large."""
    return min(LARGEST, side + -side % GRID)


def how_to_train(config: Path, epochs: int, width: int, height: int, any_direction: bool = False) -> dict:
    """Our settings into the pytorch_config.yaml. Gives all of it. any_direction: the animal can face any direction. The images are then turned by any angle, but never
    mirrored: that would exchange its left and its right."""
    cfg = yaml.safe_load(config.read_text(encoding="utf-8"))
    how = cfg["data"]["train"]
    how["crop_sampling"].update(width=seen_at_a_time(width), height=seen_at_a_time(height))
    if how.get("affine"):
        how["affine"]["scaling"] = [0.8, 1.25]  # the camera is always as far away; DeepLabCut's own are 0.5 and 1.25
    if any_direction:
        how["affine"] = {**(how.get("affine") or {"scaling": [0.8, 1.25], "translation": 0}), "p": 0.9, "rotation": 180}
        how["hflip"] = False
    run = cfg["runner"]
    run["eval_interval"] = run["snapshots"]["save_epochs"] = max(1, epochs // 10)
    run["snapshots"]["max_snapshots"] = 1
    run["scheduler"]["params"]["milestones"] = [int(0.8 * epochs), int(0.95 * epochs)]
    cfg["train_settings"].update(batch_size=BATCH, epochs=epochs)
    config.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    return cfg


def without_a_start(cfg: dict, folder: Path) -> Path | None:
    """DeepLabCut begins with a network that has learned to see in other pictures, and downloads it. If it cannot: a file with one that has learned
    nothing yet, to begin with that."""
    import torch
    from deeplabcut.pose_estimation_pytorch.models import PoseModel

    try:
        PoseModel.build(cfg["model"], pretrained_backbone=True)  # it is kept for the training
        return None
    except Exception as error:
        print(f"The network to begin with cannot be downloaded, so the training begins with nothing: {str(error).splitlines()[0]}")
    file = folder / "nothing.pt"
    torch.save({"model": PoseModel.build(cfg["model"]).state_dict(), "metadata": {"epoch": 0}}, file)
    return file


def off(network: Path, images: list, binning: int) -> dict[str, list[float]]:
    """{body part: how far it is off in each image, in pixels of the camera image}, found with the same code as on the rig."""
    net = model.PoseModel(str(network))
    out: dict[str, list[float]] = {}
    for _, image, points in images:
        found = net.find(image)
        for part, at in points.items():
            out.setdefault(part, []).append(binning * math.dist(found[net.parts.index(part), :2], at))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("images", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--binning", type=int, default=1)
    p.add_argument("--region", type=int, nargs=4, metavar=("X", "Y", "WIDTH", "HEIGHT"))
    p.add_argument("--network", default="cspnext_s", help="of DeepLabCut, one without a detector. cspnext_s is the fastest")
    p.add_argument("--epochs", type=int, help="how often each image is seen; if not given, so often that it is enough")
    p.add_argument("--any-direction", action="store_true", help="the animal can face any direction, as seen from below or above")
    p.add_argument("--work", type=Path, help="an empty folder, or one that does not exist yet")
    a = p.parse_args()
    a.out = a.out.resolve()  # PoseModel looks for others beside pyRIS
    images = images_of(Labels(a.images), a.region, a.binning)
    if len(images) < 2:
        raise SystemExit(f"At least 2 images are needed in which body parts were clicked. {a.images} has {len(images)}.")
    parts = [part for part in Labels(a.images).parts() if any(part in points for _, _, points in images)]
    a.out.parent.mkdir(parents=True, exist_ok=True)
    folder = (a.work or Path(tempfile.mkdtemp(prefix=f"{a.out.stem}_", dir=a.out.parent))).resolve()
    if folder.is_dir() and any(folder.iterdir()):
        raise SystemExit(f"{folder} is not empty.")

    import deeplabcut
    began, back = time.monotonic(), kept_back(images)
    epochs = a.epochs or min(max(math.ceil(STEPS / math.ceil(2 * (len(images) - len(back)) / BATCH)), EPOCHS[0]), EPOCHS[1])
    h, w = largest(images)
    print(f"{len(images)} images of {w} x {h} with {', '.join(parts)}. {len(back)} of them are kept back. {a.network}, {epochs} epochs")
    config = project(folder, images, parts, back, a.network)
    begin = without_a_start(how_to_train(config, epochs, w, h, a.any_direction), folder)
    deeplabcut.train_network(str(folder / "config.yaml"), shuffle=1, **({"snapshot_path": str(begin)} if begin else {}))

    # the last one, not the one that did best with the images kept back: these are to say how good it is with images that had no influence
    last = max(config.parent.glob("snapshot-*.pt"), key=lambda f: int(f.stem.split("-")[-1]))
    subprocess.run([sys.executable, str(HERE / "export_model.py"), str(config), "--snapshot", str(last), "--out", str(a.out)], check=True)
    far = off(a.out, [images[k] for k in back], a.binning)
    about = {"off_px": round(float(np.median(sum(far.values(), []))), 1), "off_px_of": {part: round(float(np.median(v)), 1) for part, v in far.items()},
             "kept_back": len(back), "network": a.network, "any_direction": a.any_direction, "epochs": epochs, "minutes": round((time.monotonic() - began) / 60, 1)}
    a.out.with_suffix(".json").write_text(json.dumps(about, indent=1), encoding="utf-8")
    print(f"In the {len(back)} images kept back, off by {about['off_px']} px (median): " + ", ".join(f"{part} {v}" for part, v in about["off_px_of"].items()))


if __name__ == "__main__":
    main()
