"""Trains the network for body parts with what people have clicked in "Say cheese".

    train(labels, old, new, say)        called by trainer.py. By hand: python train_body_parts.py LABELS NEW_FOLDER [--old OLD.onnx] [--epochs N]

labels: the folder <quests>/pose, or that of a quest of the lab itself (pose-...), with questions and answers (engine/quests/files.py); old: the network in use until now (.onnx), or None: then those that
come with pyRIS, for its own quest only; new: a folder for network.onnx.

The images of all cameras are trained together, so that one network knows them all. DeepLabCut does it, as for the body parts that are clicked beside the
behaviour camera (tools/deeplabcut/train_clicked.py). It begins anew each time, with all images.

One of five recordings is never trained with. On these the old and the new network are compared, by the same code with which pyRIS finds body parts.
"""

import argparse
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools" / "deeplabcut")]

from pyris.engine.behaviour import model
from pyris.engine.behaviour.labels import Labels
from pyris.engine.quests import files, networks

NEAR = 0.03  # of the diagonal of an image: a point within it is right, and the nearer the better
SURE = 0.6  # likelihood of a point that pyRIS shows (tracking.min_likelihood)
FEWEST = 10  # images to train with
EDGE = "pupil_"  # points with such a name are one body part together


@dataclass
class Example:
    name: str
    setup: str
    recording: str
    image: np.ndarray  # [y, x], uint8
    points: dict  # {body part: (x, y)} of those that can be seen
    hidden: set  # those that cannot


def read(labels: Path) -> list[Example]:
    """All questions with an answer; of several answers the newest counts."""
    out, seen = [], {}
    for q, answers in files.answered(labels.parent, labels.name):
        a = answers[0]
        said = dict(zip(a.parts, a.said.tolist()))
        points = {p: (float(x), float(y)) for p, (y, x) in zip(a.parts, a.places) if said[p] == files.YES and np.isfinite((x, y)).all()}
        seen.setdefault(q.setup, set()).update(points)
        out.append((set(said) - {p for p, v in said.items() if v == files.NOT_ASKED},
                    Example(q.name, q.setup, q.place or q.recording, np.asarray(q.image[0], np.uint8), points, {p for p, v in said.items() if v == files.UNSURE})))
    # a body part that this camera shows, but that was not asked about in this image, would be learned as one that is not there
    return [e for asked, e in out if not seen[e.setup] - asked]


def kept_apart(examples: list[Example]) -> set:
    """As for the other networks. But of each camera at least one recording is trained with: nobody could expect that a network knows its view otherwise."""
    of = {}
    for e in examples:
        of.setdefault(e.setup, set()).add(e.recording)
    apart = networks.kept_apart(e.recording for e in examples)
    for recordings in of.values():
        if recordings <= apart:
            apart.discard(max(recordings))
    if not apart:
        raise ValueError("Each camera has only one recording with answers. A second one is needed for the comparison of the networks.")
    return apart


def compared(found: dict, e: Example) -> dict:
    """found: {body part: (x, y, likelihood)}. The points on the edge of the pupil count as one body part together."""
    out = dict.fromkeys(("right", "missed", "wrong", "close"), 0.0)
    near = NEAR * math.hypot(*e.image.shape)
    edge = sum(p.startswith(EDGE) for p in (*e.points, *e.hidden)) or 1
    for part in (*e.points, *e.hidden):
        weight = 1 / edge if part.startswith(EDGE) else 1.0
        x, y, sure = found.get(part, (math.nan, math.nan, 0.0))
        away = math.dist((x, y), e.points[part]) / near if part in e.points and sure >= SURE else math.inf
        out["right"] += weight * (away <= 1)
        out["close"] += weight * max(0.0, 1 - away)
        out["missed"] += weight * (part in e.points and not away <= 1)
        out["wrong"] += weight * (sure >= SURE and not away <= 1)
    return out


def measured(files_: list, examples: list[Example]) -> dict:
    """What pyRIS finds with these networks: each one the body parts that those before it do not know. f1 also says how close the points are: a network
    that finds all of them can still become better."""
    nets, total = [model.PoseModel(str(Path(f).resolve())) for f in files_], dict.fromkeys(("right", "missed", "wrong", "close"), 0.0)
    for e in examples:
        found = {}
        for net in nets:
            found = {**dict(zip(net.parts, net.find(e.image).tolist())), **found}
        for key, n in compared(found, e).items():
            total[key] += n
    many = total["close"] + total["right"] + total["missed"] + total["wrong"]
    return {**{k: round(n, 1) for k, n in total.items()}, "f1": round(2 * total["close"] / many, 4) if many else 1.0}


def train(labels, old, new, say=lambda epoch, epochs, words: None, epochs: int | None = None) -> dict | None:
    """DeepLabCut prints how far it is ("Epoch 3/100"); say() is only called before and after."""
    import train_clicked
    new, examples = Path(new), read(Path(labels))
    apart = kept_apart(examples)
    some = [e for e in examples if e.recording not in apart and e.points]
    test = [e for e in examples if e.recording in apart]
    if len(some) < FEWEST:
        raise ValueError(f"At least {FEWEST} images in which body parts can be seen are needed; there are {len(some)}.")
    images = Labels(new / "images")
    for e in some:
        images.put(f"{e.setup}__{e.name}.png", e.points, e.image)
    if say(0, 1, f"{len(some)} images") is False:
        return None
    network, before = new / "network.onnx", sys.argv
    sys.argv = ["train_clicked.py", str(images.folder), "--out", str(network), "--work", str(new / "deeplabcut"), *(["--epochs", str(epochs)] if epochs else [])]
    try:
        train_clicked.main()
    finally:
        sys.argv = before
    was, now = (measured(networks.with_those_of_pyris(f, Path(labels).name), test) for f in (old, network))
    return {"network": network.name, "old": was, "new": now, "better": networks.clearly_better(was, now), "images": len(some), "images_apart": len(test),
            "parts": sorted({p for e in some for p in e.points}), "apart": sorted(apart)}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("labels", type=Path)
    p.add_argument("new", type=Path)
    p.add_argument("--old", type=Path)
    p.add_argument("--epochs", type=int)
    a = p.parse_args()
    try:
        result = train(a.labels, a.old, a.new, epochs=a.epochs)
    except ValueError as problem:
        p.error(str(problem))
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
