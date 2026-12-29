"""Trains the network of a quest in which a template of ROIs is placed on an image (engine/quests/template.py, placing.py).

    train(labels, old, new, say)        called by trainer.py. By hand: python train_place.py LABELS NEW_FOLDER [--old OLD.onnx] [--epochs N]

labels: the folder <quests>/place-... with questions and answers; old: the network in use until now (.onnx), or None; new: a folder for network.onnx.

It learns where four points of the template are, from a ResNet-18 that knows photos already (as train_choice.py). An image counts as right if the template lies
within 3 % of its longer side of where a person has put it: about one square of a grid that is 30 squares wide.

Which recordings are compared, and that all are kept apart once as long as there is no network, is as in train_choice.py. There, the new network is compared with
always putting the template at the usual place, because on a rig where the head is fixed that is right quite often.
"""

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools" / "quests")]

import train_choice
from train_choice import BATCH, RATE

from pyris.engine.quests import files, networks, placing, template
from pyris.engine.quests.placing import WHOLE

EPOCHS, STEPS = 25, 12  # of one epoch, at least
FEWEST = 10  # images, to learn a place
RIGHT = 0.06  # units of the template, half of whose longer side is 1
TURN, SHIFT, ZOOM = 25.0, 0.12, 0.2  # so far the images are turned (degrees), moved (of half of the picture), and made larger or smaller


@dataclass
class Example:
    place: str
    image: np.ndarray  # as placing.prepared() gives it
    shape: tuple  # of the image itself
    placed: np.ndarray

    @property
    def points(self) -> np.ndarray:
        return placing.to_network(template.on_image(template.ANCHORS, self.placed), self.shape)

    @property
    def size(self) -> float:
        return float(np.hypot(*self.placed[:2])) / max(self.shape)


def read(labels: Path) -> list[Example]:
    """All images on which somebody has placed it; of several answers the newest counts."""
    return [Example(f"{q.setup}/{q.place or q.recording}", placing.prepared(q.image[0]), q.image.shape[1:], np.asarray(answers[0].placed, float))
            for q, answers in files.answered(labels.parent, labels.name) if template.is_place(answers[0].placed)]


def usual(examples: list[Example]) -> np.ndarray:
    """[4, (x, y)] where the four points mostly are."""
    return np.median([e.points for e in examples], 0)


def is_right(points: np.ndarray, e: Example) -> bool:
    return template.apart(template.fitted(placing.from_network(points, e.shape))[0], e.placed) <= RIGHT


def counted(points, examples: list[Example]) -> dict:
    right, n = sum(is_right(p, e) for p, e in zip(points, examples)), len(examples)
    return {"right": right, "missed": n - right, "wrong": 0, "f1": round(right / n, 4) if n else 0.0}


def _varied(images, points, rng):
    """The images as they could look on another day, and where the points are then. Never mirrored: which side is which is what the network has to see."""
    import torch
    from torch.nn import functional
    n = len(images)
    angle, by, shift = np.radians(rng.uniform(-TURN, TURN, n)), np.exp(rng.uniform(-ZOOM, ZOOM, n)), rng.uniform(-SHIFT, SHIFT, (n, 2))
    # grid_sample asks for each place in the new image where it was in the old one: old = by * turn * new + shift
    turn = np.stack([np.stack([by * np.cos(angle), -by * np.sin(angle)], 1), np.stack([by * np.sin(angle), by * np.cos(angle)], 1)], 1)
    at = functional.affine_grid(torch.from_numpy(np.concatenate([turn, shift[..., None]], 2).astype(np.float32)).to(images.device), images.shape, align_corners=False)
    images = functional.grid_sample(images, at, align_corners=False)
    points = np.einsum("nij,npj->npi", np.linalg.inv(turn), points - shift[:, None])

    def each(low, high):
        return torch.from_numpy(rng.uniform(low, high, (n, 1, 1, 1)).astype(np.float32)).to(images.device)
    images = images.clamp(min=0) ** torch.exp(each(-0.4, 0.4)) * each(0.7, 1.3) + each(-0.08, 0.08)
    return images + torch.randn_like(images) * each(0, 0.06), torch.from_numpy(points.astype(np.float32)).to(images.device)


def _new_network(say):
    """A picture for each of the four points, in which it is bright, and the middle of its light."""
    import torch
    from torch import nn
    from torch.nn import functional

    class Finder(nn.Module):
        def __init__(self):
            super().__init__()
            self.net = train_choice._new_network(1, say)
            self.sides = nn.ModuleList(nn.Conv2d(c, 64, 1) for c in (64, 128, 256, 512))
            self.mix = nn.Sequential(nn.Conv2d(64, 64, 3, padding=1), nn.BatchNorm2d(64), nn.ReLU(), nn.Conv2d(64, 64, 3, padding=1), nn.BatchNorm2d(64), nn.ReLU(),
                                     nn.Conv2d(64, len(template.ANCHORS), 1))
            n = WHOLE // 4
            self.register_buffer("at", (torch.arange(n) + 0.5) * 2 / n - 1)

        def forward(self, image):
            r = self.net.net
            x = r.maxpool(r.act1(r.bn1(r.conv1((image - 0.449) / 0.226))))
            found = []
            for layer, side in zip((r.layer1, r.layer2, r.layer3, r.layer4), self.sides):
                x = layer(x)
                found.append(side(x))
            up = found.pop()
            while found:
                up = functional.interpolate(up, scale_factor=2.0, mode="nearest") + found.pop()
            light = self.mix(up)
            light = torch.softmax(light.flatten(2), 2).reshape(light.shape)
            return torch.stack([(light.sum(2) * self.at).sum(2), (light.sum(3) * self.at).sum(2)], 2)
    return Finder()


def fitted(examples: list[Example], epochs: int, tell):
    """A network that has learned from them. tell(epoch, words) before each epoch."""
    import torch
    torch.manual_seed(0)
    rng, device = np.random.default_rng(0), torch.device("cuda" if torch.cuda.is_available() else "cpu")
    x, y = np.stack([e.image for e in examples])[:, None], np.stack([e.points for e in examples])
    sizes = np.array([e.size * placing.SIZE * 2 / WHOLE for e in examples], np.float32)  # a unit of the template, as y is counted
    places = Counter(e.place for e in examples)
    often = 1 / np.array([places[e.place] for e in examples]) ** 0.5  # no recording counts for all others, only because it has more images
    net = _new_network(lambda words: tell(0, words)).to(device)
    old = {id(p) for p in net.net.parameters()}
    optimizer = torch.optim.AdamW([{"params": [p for p in net.parameters() if id(p) in old], "rate": RATE},
                                   {"params": [p for p in net.parameters() if id(p) not in old], "rate": 5 * RATE}], lr=RATE, weight_decay=0.02)
    loss, steps = float("nan"), max(STEPS, len(y) // BATCH)
    for epoch in range(epochs):
        tell(epoch, f"{len(y)} images, off by {loss:.3f}" if epoch else f"{len(y)} images")
        for group in optimizer.param_groups:
            group["lr"] = group["rate"] * min(1.0, (epoch + 1) / 3, max(0.02, (epochs - epoch) / (epochs * 0.6)))
        net.train()
        losses = []
        for _ in range(steps):
            some = rng.choice(len(y), BATCH, p=often / often.sum())
            images, points = _varied(torch.from_numpy(x[some]).to(device), y[some], rng)
            unit = torch.from_numpy(sizes[some]).to(device)[:, None, None]
            error = torch.nn.functional.smooth_l1_loss(net(images) / unit, points / unit, beta=0.1)
            optimizer.zero_grad()
            error.backward()
            optimizer.step()
            losses.append(error.item())
        loss = float(np.mean(losses))
    return net.eval()


def _says(net, examples: list[Example]) -> list[np.ndarray]:
    import torch
    device, out = next(net.parameters()).device, []
    with torch.no_grad():
        for k in range(0, len(examples), BATCH):
            out += list(net(torch.from_numpy(np.stack([e.image for e in examples[k:k + BATCH]])[:, None]).to(device)).cpu().numpy())
    return out


def export(net, examples: list[Example], file: Path) -> None:
    import onnx
    import torch
    torch.onnx.export(net.cpu().eval(), torch.zeros(1, 1, WHOLE, WHOLE), str(file), input_names=["image"], output_names=["points"], opset_version=17,
                      dynamic_axes={"image": {0: "n"}, "points": {0: "n"}}, dynamo=False)
    made, sizes = onnx.load(str(file)), [e.size for e in examples]
    onnx.helper.set_model_props(made, {"template_sizes": f"{min(sizes):.5f} {max(sizes):.5f}", "made_by": "pyRIS tools/quests", "trained_as": train_choice.STARTS_FROM})
    onnx.save(made, str(file))


def train(labels, old, new, say=lambda epoch, epochs, words: None, epochs: int = EPOCHS) -> dict:
    """ValueError: why these answers are not enough."""
    labels, new, examples = Path(labels), Path(new), read(Path(labels))
    apart = networks.kept_apart(e.place for e in examples)
    some, test = [e for e in examples if e.place not in apart], [e for e in examples if e.place in apart]
    if len(some) < FEWEST:
        raise ValueError(f"At least {FEWEST} images on which the template was placed are needed, beside the recordings that are kept apart. There are {len(some)}")
    groups = [] if old else train_choice._in_groups([e.place for e in examples])
    runs, about = len(groups) + 1, {}
    if old:
        network = placing.Network(old, 4)
        was = counted([network.points(e.image) for e in test], test)
    else:
        said, always, asked = [], [], []
        for k, group in enumerate(groups):
            rest, those = [e for e in examples if e.place not in group], [e for e in examples if e.place in group]
            if len(rest) < FEWEST:
                continue
            net = fitted(rest, epochs, lambda epoch, words, k=k: say(k * epochs + epoch, runs * epochs, f"comparison {k + 1} of {len(groups)}, {words}"))
            said += _says(net, those)
            always += [usual(rest)] * len(those)
            asked += those
        was, now = counted(always, asked), counted(said, asked)
        about["before"] = "Always the usual place"
    net = fitted(some, epochs, lambda epoch, words: say((runs - 1) * epochs + epoch, runs * epochs, words))
    new.mkdir(parents=True, exist_ok=True)
    file = new / "network.onnx"
    export(net, some, file)
    if old:
        network = placing.Network(file, 4)
        now = counted([network.points(e.image) for e in test], test)
    return {"network": file.name, "old": was, "new": now, "images": len(some), "images_apart": len(test) if old else len(asked), "apart": sorted(apart), **about}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("labels", type=Path)
    p.add_argument("new", type=Path)
    p.add_argument("--old", type=Path)
    p.add_argument("--epochs", type=int, default=EPOCHS)
    a = p.parse_args()
    try:
        result = train(a.labels, a.old, a.new, lambda k, n, words: print(f"Epoch {k}/{n} {words}", flush=True), a.epochs)
    except ValueError as problem:
        p.error(str(problem))
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
