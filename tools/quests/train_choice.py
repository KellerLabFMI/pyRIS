"""Trains the network of a quest in which one of several answers is chosen for a whole image (engine/quests/own.py).

    train(labels, old, new, say)        called by trainer.py. By hand: python train_choice.py LABELS NEW_FOLDER [--old OLD.onnx] [--epochs N]

labels: the folder <quests>/choice-... with questions and answers (engine/quests/files.py); old: the network in use until now (.onnx), or None; new: a folder for
network.onnx, which engine/quests/choice.py reads.

It is a ResNet-18 that knows everyday photos already (timm, resnet18.a1_in1k, Apache 2.0; downloaded once), if the internet can be reached: then some ten images of
each answer are enough. It begins from there each time, with all images.

One of five places (recordings, or folders of images) is never trained with. On these the old and the new network are compared. As long as there is no network, each
place is once kept apart, in up to five trainings, and what they find is compared with always giving the most common answer: so all images count.
"""

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src")]

from pyris.engine.quests import choice, files, networks

EPOCHS, BATCH, RATE = 30, 16, 3e-4
FEWEST = 5  # images of an answer, to learn it
TURNS = 5  # trainings for the comparison, as long as there is no network
STARTS_FROM = "resnet18.a1_in1k"
WEIGHTS = "https://github.com/huggingface/pytorch-image-models/releases/download/v0.1-rsb-weights/resnet18_a1_0-d63eafa0.pth"  # the end is the beginning of its sha256
WAIT_S = 30  # for an answer of that server


@dataclass
class Example:
    place: str
    image: np.ndarray  # as choice.prepared() gives it
    chosen: str


def read(labels: Path, choices=()) -> list[Example]:
    """All questions with an answer; of several answers the newest counts. choices: those that the quest has now: others are not learned any more."""
    out = []
    for q, answers in files.answered(labels.parent, labels.name):
        chosen = answers[0].chosen
        if chosen and (not choices or chosen in choices or chosen in q.choices):
            out.append(Example(f"{q.setup}/{q.place or q.recording}", choice.prepared(q.image[0]), chosen))
    return out


def learned(examples: list[Example]) -> list[str]:
    """The answers with enough images."""
    return sorted(c for c, n in Counter(e.chosen for e in examples).items() if n >= FEWEST)


def counted(said: list[str], examples: list[Example]) -> dict:
    right = sum(a == e.chosen for a, e in zip(said, examples))
    n = len(examples)
    return {"right": right, "missed": n - right, "wrong": 0, "f1": round(right / n, 4) if n else 0.0}


def _varied(images, rng):
    """[image, 1, line, pixel] as it could look on another day: a little turned, nearer or farther, other light and more noise. Never flipped: left and right may be
    what is asked about."""
    import torch
    from torch.nn import functional
    n = len(images)
    angle, by = rng.uniform(-0.15, 0.15, n), np.exp(rng.uniform(-0.12, 0.12, n))
    turned = np.stack([np.stack([by * np.cos(angle), -by * np.sin(angle), rng.uniform(-0.08, 0.08, n)], 1),
                       np.stack([by * np.sin(angle), by * np.cos(angle), rng.uniform(-0.08, 0.08, n)], 1)], 1)
    at = functional.affine_grid(torch.from_numpy(turned.astype(np.float32)).to(images.device), images.shape, align_corners=False)
    images = functional.grid_sample(images, at, align_corners=False)

    def each(low, high):
        return torch.from_numpy(rng.uniform(low, high, (n, 1, 1, 1)).astype(np.float32)).to(images.device)
    images = images.clamp(min=0) ** torch.exp(each(-0.3, 0.3)) * each(0.8, 1.2) + each(-0.08, 0.08)
    return images + torch.randn_like(images) * each(0, 0.05)


def _new_network(n: int, say):
    import socket

    import timm
    import torch
    net = timm.create_model(STARTS_FROM.partition(".")[0], pretrained=False, in_chans=1, num_classes=n)
    before = socket.getdefaulttimeout()
    socket.setdefaulttimeout(WAIT_S)
    try:
        known = torch.hub.load_state_dict_from_url(WEIGHTS, map_location="cpu", progress=False, check_hash=True, weights_only=True)
    except (OSError, RuntimeError) as error:  # no internet; or not the file that it should be
        say(f"The network that knows photos cannot be downloaded, so it begins from nothing, which needs more images: {error}")
    else:
        known["conv1.weight"] = known["conv1.weight"].sum(1, keepdim=True)  # grey in place of three colours
        net.load_state_dict({k: v for k, v in known.items() if not k.startswith("fc.")}, strict=False)
    finally:
        socket.setdefaulttimeout(before)

    class WithScale(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.net = net

        def forward(self, image):
            return self.net((image - 0.449) / 0.226)
    return WithScale()


def fitted(examples: list[Example], choices: list[str], epochs: int, tell):
    """A network that has learned from them. tell(epoch, words) before each epoch."""
    import torch
    torch.manual_seed(0)
    rng, device = np.random.default_rng(0), torch.device("cuda" if torch.cuda.is_available() else "cpu")
    examples = [e for e in examples if e.chosen in choices]
    x, y = np.stack([e.image for e in examples])[:, None], np.array([choices.index(e.chosen) for e in examples])
    often = 1 / np.bincount(y, minlength=len(choices)).clip(1)[y] ** 0.5  # rare answers more often, but not as often as the others: the few images would be learned by heart
    places = Counter(e.place for e in examples)
    often = often / np.array([places[e.place] for e in examples]) ** 0.5  # and no recording counts for all others, only because it has more images
    net = _new_network(len(choices), lambda words: tell(0, words)).to(device)
    optimizer = torch.optim.AdamW(net.parameters(), lr=RATE, weight_decay=0.02)
    loss_of, loss = torch.nn.CrossEntropyLoss(label_smoothing=0.05), float("nan")
    steps = max(4, len(y) // BATCH)
    for epoch in range(epochs):
        tell(epoch, f"{len(y)} images, error {loss:.3f}" if epoch else f"{len(y)} images")
        for group in optimizer.param_groups:
            group["lr"] = RATE * min(1.0, (epoch + 1) / 3, max(0.02, (epochs - epoch) / (epochs * 0.6)))
        net.train()
        losses = []
        for _ in range(steps):
            some = rng.choice(len(y), BATCH, p=often / often.sum())
            error = loss_of(net(_varied(torch.from_numpy(x[some]).to(device), rng)), torch.from_numpy(y[some]).to(device))
            optimizer.zero_grad()
            error.backward()
            optimizer.step()
            losses.append(error.item())
        loss = float(np.mean(losses))
    return net.eval()


def _says(net, examples: list[Example], choices: list[str]) -> list[str]:
    import torch
    device, out = next(net.parameters()).device, []
    with torch.no_grad():
        for k in range(0, len(examples), BATCH):
            out += net(torch.from_numpy(np.stack([e.image for e in examples[k:k + BATCH]])[:, None]).to(device)).argmax(1).tolist()
    return [choices[k] for k in out]


def export(net, choices: list[str], file: Path) -> None:
    import onnx
    import torch
    whole = torch.nn.Sequential(net, torch.nn.Softmax(1)).cpu().eval()
    torch.onnx.export(whole, torch.zeros(1, 1, choice.SIZE, choice.SIZE), str(file), input_names=["image"], output_names=["likely"], opset_version=17,
                      dynamic_axes={"image": {0: "n"}, "likely": {0: "n"}}, dynamo=False)
    made = onnx.load(str(file))
    onnx.helper.set_model_props(made, {"choices": json.dumps(choices), "made_by": "pyRIS tools/quests", "trained_as": STARTS_FROM})
    onnx.save(made, str(file))


def _in_groups(places: list[str]) -> list[set]:
    names = sorted(set(places))
    np.random.default_rng(0).shuffle(names)
    return [g for k in range(TURNS) if (g := set(names[k::TURNS]))]


def train(labels, old, new, say=lambda epoch, epochs, words: None, epochs: int = EPOCHS, choices=()) -> dict:
    """ValueError: why these answers are not enough."""
    labels, new, examples = Path(labels), Path(new), read(Path(labels), choices)
    apart = networks.kept_apart(e.place for e in examples)
    some, test = [e for e in examples if e.place not in apart], [e for e in examples if e.place in apart]
    known = learned(some)
    if len(known) < 2:
        have = ", ".join(f"{c}: {n}" for c, n in Counter(e.chosen for e in some).most_common()) or "none"
        raise ValueError(f"At least two answers with {FEWEST} images each are needed, beside the recordings that are kept apart. There are: {have}")
    groups = [] if old else _in_groups([e.place for e in examples])
    runs, about = len(groups) + 1, {}
    if old:
        network = choice.Network(old, 4)
        was = counted([network.of_prepared(e.image)[0] for e in test], test)
    else:
        said, common, asked = [], [], []
        for k, group in enumerate(groups):
            rest, those = [e for e in examples if e.place not in group], [e for e in examples if e.place in group]
            if len(there := learned(rest)) < 2:
                continue
            net = fitted(rest, there, epochs, lambda epoch, words, k=k: say(k * epochs + epoch, runs * epochs, f"comparison {k + 1} of {len(groups)}, {words}"))
            said += _says(net, those, there)
            common += [Counter(e.chosen for e in rest).most_common(1)[0][0]] * len(those)
            asked += those
        was, now = counted(common, asked), counted(said, asked)
        about["before"] = "Always the most common answer"
    net = fitted(some, known, epochs, lambda epoch, words: say((runs - 1) * epochs + epoch, runs * epochs, words))
    new.mkdir(parents=True, exist_ok=True)
    file = new / "network.onnx"
    export(net, known, file)
    if old:
        network = choice.Network(file, 4)
        now = counted([network.of_prepared(e.image)[0] for e in test], test)
    return {"network": file.name, "old": was, "new": now, "images": len(some), "images_apart": len(test) if old else len(asked), "choices": known,
            "apart": sorted(apart), **about}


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
