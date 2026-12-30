"""Trains the network of a quest in which a template of ROIs is placed on an image (engine/quests/template.py, placing.py).

    train(labels, old, new, say)        called by trainer.py. By hand: python train_place.py LABELS NEW_FOLDER [--old OLD.onnx] [--epochs N]

labels: the folder <quests>/place-... with questions and answers; old: the network in use until now (.onnx), or None; new: a folder for network.onnx.

It learns where 25 points of the template are, from a ResNet-18 that knows photos already (as train_choice.py): for each one a picture that is bright where it is. What people
have placed is not exact, so in the second half of the training an answer that does not fit to the others pulls only a little. An image counts as right if the template
lies within 3 % of its longer side of where a person has put it: about one square of a grid that is 30 squares wide.

Two networks are trained in the end, which have to agree (placing.py). In the comparison there is one of each, to save time.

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

EPOCHS, STEPS = 200, 12  # of one epoch, at least
FEWEST = 10  # images, to learn a place
RIGHT = 0.06  # units of the template, half of whose longer side is 1
NETWORKS = 2
WIDE = 0.06  # units of the template: how blurred the bright place is that it learns
TURN, SHIFT, ZOOM = 25.0, 0.2, 0.3  # so far the images are turned (degrees), moved (of half of the picture), and made larger or smaller


OTHER_SIDE = np.abs(template.POINTS[:, None] + template.POINTS.conj()[None]).argmin(1)  # for each point, the one that is there in a mirror


@dataclass
class Example:
    place: str
    image: np.ndarray  # as placing.prepared() gives it
    shape: tuple  # of the image itself
    placed: np.ndarray

    @property
    def points(self) -> np.ndarray:
        return placing.to_network(template.on_image(template.POINTS, self.placed), self.shape)

    @property
    def size(self) -> float:
        return float(np.hypot(*self.placed[:2])) / max(self.shape)


def read(labels: Path, even: bool = False) -> list[Example]:
    """All images on which somebody has placed it; of several answers the newest counts. even: both sides are the same, so a mirrored one is not mirrored."""
    def lies(placed):
        return template.mirrored(placed) if even and placed[4] else np.asarray(placed, float)
    return [Example(f"{q.setup}/{q.place or q.recording}", placing.prepared(q.image[0]), q.image.shape[1:], lies(answers[0].placed))
            for q, answers in files.answered(labels.parent, labels.name) if template.is_place(answers[0].placed)]


def usual(examples: list[Example]) -> np.ndarray:
    """Where the points mostly are, as a network says it."""
    return np.concatenate([np.median([e.points for e in examples], 0), np.ones((len(template.POINTS), 1))], 1)[None]


def is_right(points: np.ndarray, e: Example) -> bool:
    return template.apart(placing.laid(points, e.shape)[0], e.placed) <= RIGHT


def counted(points, examples: list[Example]) -> dict:
    right, n = sum(is_right(p, e) for p, e in zip(points, examples)), len(examples)
    return {"right": right, "missed": n - right, "wrong": 0, "f1": round(right / n, 4) if n else 0.0}


def _varied(images, points, rng, even):
    """The images as they could look on another day, or with another camera, and where the points are then. Mirrored only if both sides are the same (even): else which side is
    which is what the network has to see."""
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
    images = images + torch.randn_like(images) * each(0, 0.06)
    for axes, by, those, so in (((2, 3), -1.0, slice(None), True), ((3,), np.array([-1.0, 1.0]), OTHER_SIDE, even)):
        some = rng.random(n) < 0.5 * so  # half of them back to front, and half of them mirrored
        images = torch.where(torch.from_numpy(some).to(images.device)[:, None, None, None], torch.flip(images, axes), images)
        points = np.where(some[:, None, None], points[:, those] * by, points)
    return images, torch.from_numpy(points.astype(np.float32)).to(images.device)


def _new_network(say):
    """A picture for each of the points: how likely it is there."""
    import torch
    from torch import nn
    from torch.nn import functional

    class Finder(nn.Module):
        def __init__(self):
            super().__init__()
            self.net = train_choice._new_network(1, say)
            self.sides = nn.ModuleList(nn.Conv2d(c, 96, 1) for c in (64, 128, 256, 512))
            self.mix = nn.Sequential(nn.Conv2d(96, 96, 3, padding=1), nn.BatchNorm2d(96), nn.ReLU(), nn.Conv2d(96, 96, 3, padding=1), nn.BatchNorm2d(96), nn.ReLU(),
                                     nn.Conv2d(96, len(template.POINTS), 1))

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
            return self.mix(up)
    return Finder()


def _middles(n: int, device):
    """Of the n pixels of such a picture, from -1 to 1."""
    import torch
    return (torch.arange(n, device=device) + 0.5) * 2 / n - 1


def _error(says, points, unit, late: bool):
    """says: the pictures; points: where they should be bright, [n, point, (x, y)]; unit: of the template. late: by then a wrong answer pulls no more than a little."""
    import torch
    at = _middles(says.shape[-1], says.device)
    away = (at[None, None] - points[..., None]) / (WIDE * unit)[..., None]  # [n, point, (x, y), pixel]
    should = torch.exp(-away[:, :, 0, None, :] ** 2 / 2 - away[:, :, 1, :, None] ** 2 / 2)
    should = (should / should.sum((2, 3), keepdim=True).clamp(min=1e-6)).flatten(2)
    likely = torch.log_softmax(says.flatten(2), 2)
    if late:
        hit = (likely.exp() * should / should.amax(2, keepdim=True).clamp(min=1e-6)).sum(2).clamp(1e-6, 1)
        error = 8 * (1 - hit ** 0.5)
    else:
        error = -(should * likely).sum(2)
    there = (points.abs() < 0.97).all(-1)  # the others are beyond the image
    return (error * there).sum() / there.sum().clamp(min=1)


def fitted(examples: list[Example], epochs: int, tell, even: bool = False, seed: int = 0):
    """A network that has learned from them. tell(epoch, words) before each epoch."""
    import torch
    torch.manual_seed(seed)
    rng, device = np.random.default_rng(seed), torch.device("cuda" if torch.cuda.is_available() else "cpu")
    x, y = np.stack([e.image for e in examples])[:, None], np.stack([e.points for e in examples])
    sizes = np.array([e.size * placing.SIZE * 2 / WHOLE for e in examples], np.float32)  # a unit of the template, as y is counted
    places = Counter(e.place for e in examples)
    often = 1 / np.array([places[e.place] for e in examples]) ** 0.5  # no recording counts for all others, only because it has more images
    net = _new_network(lambda words: tell(0, words)).to(device)
    old = {id(p) for p in net.net.parameters()}
    optimizer = torch.optim.AdamW([{"params": [p for p in net.parameters() if id(p) in old], "rate": RATE},
                                   {"params": [p for p in net.parameters() if id(p) not in old], "rate": 5 * RATE}], lr=RATE, weight_decay=0.02)
    half = device.type == "cuda"  # numbers of half the length: twice as fast there
    scaler = torch.amp.GradScaler("cuda", enabled=half)
    loss, steps = float("nan"), max(STEPS, len(y) // BATCH)
    for epoch in range(epochs):
        tell(epoch, f"{len(y)} images, error {loss:.3f}" if epoch else f"{len(y)} images")
        for group in optimizer.param_groups:
            group["lr"] = group["rate"] * min(1.0, (epoch + 1) / 3, max(0.02, (epochs - epoch) / (epochs * 0.6)))
        net.train()
        losses = []
        for _ in range(steps):
            some = rng.choice(len(y), BATCH, p=often / often.sum())
            images, points = _varied(torch.from_numpy(x[some]).to(device), y[some], rng, even)
            with torch.autocast(device.type, dtype=torch.float16, enabled=half):
                says = net(images)
            error = _error(says.float(), points, torch.from_numpy(sizes[some]).to(device)[:, None, None], epoch >= epochs // 2)
            optimizer.zero_grad()
            scaler.scale(error).backward()
            scaler.step(optimizer)
            scaler.update()
            losses.append(error.item())
        loss = float(np.mean(losses))
    return net.eval()


def joined(nets):
    """As placing.Network reads it: [n, network, point, (x, y, how sure)]. A point is the middle of the light around the brightest pixel."""
    import torch

    class Joined(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.nets = torch.nn.ModuleList(nets)
            self.register_buffer("at", _middles(WHOLE // 4, None))
            self.register_buffer("number", torch.arange(WHOLE // 4))

        def forward(self, image):
            return torch.stack([self.points(net(image)) for net in self.nets], 1)

        def points(self, says):
            n = WHOLE // 4
            light = torch.softmax(says.flatten(2), 2)
            top = light.argmax(2)
            near = ((self.number - (top % n)[..., None]).abs() <= 2, (self.number - torch.div(top, n, rounding_mode="floor")[..., None]).abs() <= 2)
            light = light.reshape(says.shape) * near[0][:, :, None, :] * near[1][:, :, :, None]
            sure = light.sum((2, 3))
            return torch.stack([(light.sum(2) * self.at).sum(2) / sure, (light.sum(3) * self.at).sum(2) / sure, sure], 2)
    return Joined().eval()


def _says(nets, examples: list[Example]) -> list[np.ndarray]:
    import torch
    device, out = next(nets[0].parameters()).device, []
    net = joined(nets).to(device)
    with torch.no_grad():
        for k in range(0, len(examples), BATCH):
            out += list(net(torch.from_numpy(np.stack([e.image for e in examples[k:k + BATCH]])[:, None]).to(device)).cpu().numpy())
    return out


def export(nets, sizes, file: Path) -> None:
    """sizes: of the template on each image that they have learned from, see Example.size."""
    import onnx
    import torch
    torch.onnx.export(joined([net.cpu() for net in nets]), torch.zeros(1, 1, WHOLE, WHOLE), str(file), input_names=["image"], output_names=["points"], opset_version=17,
                      dynamic_axes={"image": {0: "n"}, "points": {0: "n"}}, dynamo=False)
    made = onnx.load(str(file))
    onnx.helper.set_model_props(made, {"template_sizes": f"{min(sizes):.5f} {max(sizes):.5f}", "template_points": placing.POINTS, "made_by": "pyRIS tools/quests", "trained_as": train_choice.STARTS_FROM})
    onnx.save(made, str(file))


def _in_use(old) -> placing.Network | None:
    """None: it is from a pyRIS that asked for other points, so it is as if there were none."""
    try:
        return placing.Network(old, 4)
    except RuntimeError:
        return None


def train(labels, old, new, say=lambda epoch, epochs, words: None, epochs: int = EPOCHS, even: bool = False) -> dict:
    """even: both sides of the template are the same. ValueError: why these answers are not enough."""
    labels, new, examples = Path(labels), Path(new), read(Path(labels), even)
    apart = networks.kept_apart(e.place for e in examples)
    some, test = [e for e in examples if e.place not in apart], [e for e in examples if e.place in apart]
    if len(some) < FEWEST:
        raise ValueError(f"At least {FEWEST} images on which the template was placed are needed, beside the recordings that are kept apart. There are {len(some)}")
    network = _in_use(old) if old else None
    groups = [] if network else train_choice._in_groups([e.place for e in examples])
    runs, about = len(groups) + NETWORKS, {}
    if network:
        was = counted([network.points(e.image) for e in test], test)
    else:
        said, always, asked = [], [], []
        for k, group in enumerate(groups):
            rest, those = [e for e in examples if e.place not in group], [e for e in examples if e.place in group]
            if len(rest) < FEWEST:
                continue
            net = fitted(rest, epochs, lambda epoch, words, k=k: say(k * epochs + epoch, runs * epochs, f"comparison {k + 1} of {len(groups)}, {words}"), even)
            said += _says([net], those)
            always += [usual(rest)] * len(those)
            asked += those
        was, now = counted(always, asked), counted(said, asked)
        about["before"] = "Always the usual place"
    nets = [fitted(some, epochs, lambda epoch, words, k=k: say((len(groups) + k) * epochs + epoch, runs * epochs, f"network {k + 1} of {NETWORKS}, {words}"), even, k)
            for k in range(NETWORKS)]
    new.mkdir(parents=True, exist_ok=True)
    file = new / "network.onnx"
    export(nets, [e.size for e in some], file)
    if network:
        network = placing.Network(file, 4)
        now = counted([network.points(e.image) for e in test], test)
    return {"network": file.name, "old": was, "new": now, "images": len(some), "images_apart": len(test) if network else len(asked), "apart": sorted(apart), **about}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("labels", type=Path)
    p.add_argument("new", type=Path)
    p.add_argument("--old", type=Path)
    p.add_argument("--even", action="store_true", help="both sides of the template are the same")
    p.add_argument("--epochs", type=int, default=EPOCHS)
    a = p.parse_args()
    try:
        result = train(a.labels, a.old, a.new, lambda k, n, words: print(f"Epoch {k}/{n} {words}", flush=True), a.epochs, a.even)
    except ValueError as problem:
        p.error(str(problem))
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
