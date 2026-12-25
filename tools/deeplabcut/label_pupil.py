"""Labels the pupil in the videos of a DeepLabCut project, so that nobody has to do it by hand.

    python label_pupil.py PROJECT/config.yaml [VIDEO ...] [--dark] [--images 40] [--model eye.onnx]

1. Make the project in DeepLabCut, with videos from training_video.py. Give it the body parts pupil_1 to pupil_8 (or another number of them, at
   least 3): points on the edge of the pupil, the first at its right, the others clockwise. And any other body parts that you need.
2. Run this program. It finds the pupil with the tracker of pyRIS that needs no training (--dark: an infrared lamp lights the eye, and the
   pupil is darker than the iris), or with --model with a network that was trained before (a file from export_model.py). It takes only images in
   which it is sure and which agree with those before and after them, at all places and sizes of the pupil.
3. Look at the labels in DeepLabCut, and label the other body parts in the same images. Then train as always.

Without names of videos it takes all of the project. Images that are labelled already are not touched. Runs in the environment of
DeepLabCut, from any folder of a copy of pyRIS.
"""

import argparse
import copy
import re
import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from pyris.engine.behaviour import trackers  # noqa: E402
from pyris.engine.behaviour.settings import BEHAVIOUR  # noqa: E402

SURE = 0.8  # likelihood, at least
STEADY = 0.05  # change of the diameter from one image to the next, as part of it, at most


def images(video: Path):
    source = cv2.VideoCapture(str(video))
    if not source.isOpened():
        raise SystemExit(f"{video} cannot be read")
    while (got := source.read())[0]:
        yield got[1][:, :, 0]


def outline(x, y, long, short, angle, n: int) -> np.ndarray:
    """n points on the ellipse, seen from its middle at equal angles: the first to the right, then clockwise."""
    to, turn = np.arange(n) * 2 * np.pi / n, np.radians(angle)
    r = 0.5 * long * short / np.hypot(short * np.cos(to - turn), long * np.sin(to - turn))
    return np.stack([x + r * np.cos(to), y + r * np.sin(to)], 1)


def choose(found: np.ndarray, n: int) -> list[int]:
    """Of the images (x, y, diameter, likelihood), n that are sure: half of them as different as possible, the others by chance."""
    d = found[:, 2]
    change = np.abs(np.diff(d, prepend=np.nan, append=np.nan))
    steady = np.fmax(change[:-1], change[1:]) < STEADY * d  # NaN is not
    good = np.flatnonzero((found[:, 3] >= SURE) & steady & np.isfinite(change[:-1] + change[1:]))
    if not len(good):
        return []
    v = found[good, :3]
    v = (v - v.mean(0)) / (v.std(0) + 1e-9)
    chosen = [int(np.hypot(*v.T[:2]).argmin())]
    far = np.linalg.norm(v - v[chosen[0]], axis=1)
    while len(chosen) < min(n - n // 2, len(good)):
        chosen.append(int(far.argmax()))
        far = np.minimum(far, np.linalg.norm(v - v[chosen[-1]], axis=1))
    rest = np.setdiff1d(np.arange(len(good)), chosen)
    chosen += np.random.default_rng(0).choice(rest, min(n - len(chosen), len(rest)), replace=False).tolist()
    return sorted(int(k) for k in good[chosen])


def label(video: Path, folder: Path, scorer: str, parts: list[str], points: list[str], tracking: dict, n: int) -> str:
    if folder.exists() and any(folder.glob("CollectedData_*")):
        return "has labels already, it was not touched"
    tracker, found = None, []
    for image in images(video):
        if tracker is None:
            tracker = trackers.load(tracking, *image.shape[::-1])
            if trackers.PUPIL not in tracker.parts or not tracker.others:
                raise SystemExit(f"{tracker.about['name']} does not find the edge of a pupil. Export it again with --pupil, see export_model.py")
            at = tracker.parts.index(trackers.PUPIL)
        places, others = tracker.find(image)
        found.append((*places[at, :2], *others[:4], places[at, 2]))
    found = np.array(found)
    chosen = choose(found[:, [0, 1, 2, 6]], n)
    share = f"pupil found in {100 * np.isfinite(found[:, 2]).mean():.0f} % of {len(found)} images"
    if not chosen:
        return f"{share}, in none of them for sure: nothing was labelled"
    folder.mkdir(parents=True, exist_ok=True)
    table = pd.DataFrame(np.nan, index=pd.MultiIndex.from_tuples([("labeled-data", folder.name, f"img{k:05d}.png") for k in chosen]),
                         columns=pd.MultiIndex.from_product([[scorer], parts, ["x", "y"]], names=["scorer", "bodyparts", "coords"]))
    table[[(scorer, p, c) for p in points for c in "xy"]] = [outline(*found[k, [0, 1, 3, 4, 5]], len(points)).ravel() for k in chosen]
    wanted = set(chosen)
    for k, image in enumerate(images(video)):
        if k in wanted:
            cv2.imwrite(str(folder / f"img{k:05d}.png"), image)
    table.to_csv(folder / f"CollectedData_{scorer}.csv")
    table.to_hdf(folder / f"CollectedData_{scorer}.h5", key="df_with_missing", mode="w")
    return f"{share}, {len(chosen)} images labelled, diameters of {found[chosen, 2].min():.0f} to {found[chosen, 2].max():.0f} pixels"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("config", type=Path)
    p.add_argument("videos", type=Path, nargs="*")
    p.add_argument("--images", type=int, default=40, help="of each video")
    p.add_argument("--dark", action="store_true")
    p.add_argument("--contrast", type=float, help="of the pupil against what is around it, at least, in grey levels")
    p.add_argument("--smallest", type=float, default=8, help="diameter in pixels")
    p.add_argument("--largest", type=float, default=150)
    p.add_argument("--model", type=Path)
    a = p.parse_args()
    cfg = yaml.safe_load(a.config.read_text(encoding="utf-8"))
    parts = [str(b) for b in cfg["bodyparts"]]
    points = sorted((b for b in parts if re.fullmatch(r"pupil_\d+", b)), key=lambda b: int(b.split("_")[1]))
    if len(points) < 3:
        raise SystemExit("The project needs at least 3 body parts named pupil_1, pupil_2, pupil_3 and so on: points on the edge of the pupil. "
                         "Add them to its config.yaml.")
    tracking = copy.deepcopy(BEHAVIOUR["tracking"])
    tracking.update(method="network" if a.model else "pupil", model=str(a.model or ""), binning=1)
    tracking["pupil"].update(looks="dark" if a.dark else "bright", min_contrast=a.contrast or (5 if a.dark else 10), min_diameter=a.smallest, max_diameter=a.largest)
    for video in a.videos or [Path(v) for v in cfg["video_sets"]]:
        print(f"{video.name}: {label(video, a.config.parent / 'labeled-data' / video.stem, cfg['scorer'], parts, points, tracking, a.images)}", flush=True)


if __name__ == "__main__":
    main()
