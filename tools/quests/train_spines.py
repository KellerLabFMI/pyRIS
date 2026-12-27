"""Trains a DeepD3 network further with the spines that people have judged in "Spine by me".

    train(labels, old, new, say)        called by trainer.py. By hand: python train_spines.py LABELS OLD.onnx NEW_FOLDER

labels: the folder <quests>/spines with questions and answers (engine/quests/files.py); old: the network in use, with its weights beside it (.pt);
new: a folder for network.onnx and network.pt.

What a person has confirmed, clicked or drawn is a spine, what was turned down is none. Where nothing is marked, there is no spine only if the person has
said that none is missing. What nobody has judged, or could tell, the network has to see as it did before: otherwise it forgets there what it knew. So do all
dendrites.

The answers also say which marks of a network are spines. From that a second look at each mark is learned (engine/twophoton/secondlook.py), for the new
network and for the one in use. It needs far fewer answers than a network, so mostly it is the one in use that gets better first.

One of five places in the brain is never learned from. There the network in use is compared with these two, by the same code with which pyRIS finds spines.
"""

import argparse
import copy
import dataclasses
import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools" / "deepd3")]

from pyris.engine.quests import files, networks
from pyris.engine.twophoton import secondlook, spines

NO, YES, UNKNOWN, TWICE = 0, 1, 2, 3  # TWICE: a second mark on one spine
BATCH, STEPS, EPOCHS, RATE = 32, 50, 60, 1e-4  # images in a step, steps in an epoch
NEAR_UM = 0.5  # a mark within this distance, and one depth at most, is this spine
EDGE = 4  # pixels: what is nearer to the edge of the image is not looked at
FEWEST = 5  # spines, and places without one
ENOUGH = 600  # marks for a second look: it learns five numbers


@dataclass
class Example:
    name: str
    place: str
    image: np.ndarray  # [depth, y, x], 0 to 1
    kind: np.ndarray  # the same voxels: NO, YES, UNKNOWN
    spots: list  # [(depth, y, x), YES or NO] of what was judged
    size_um: tuple
    z_um: np.ndarray


def read(labels: Path) -> list[Example]:
    """All questions with an answer; of several answers the newest counts."""
    out = []
    for q, answers in files.answered(labels.parent, labels.name):
        a = answers[0]
        if a.marks.shape != q.image.shape or min(q.um) <= 0 or len(q.z_um) != len(q.image):
            continue
        image = q.image.astype(np.float32)
        image = (image - image.min()) / max(float(np.ptp(image)), 1e-6)  # the darkest and the brightest of all depths, as pyRIS does it
        kind = np.full(image.shape, NO if a.whole else UNKNOWN, np.int8)
        spots = []
        for k, said in enumerate(a.said):
            if said == files.NO:
                kind[q.marks == k + 1] = NO
                spots.append((tuple(map(float, q.places[k])), NO))
        kind[a.left_out] = UNKNOWN
        kind[a.marks > 0] = YES
        for number in np.unique(a.marks[a.marks > 0]):  # confirmed, drawn or clicked: where it is brightest
            here = np.argwhere(a.marks == number)
            top = here[image[tuple(here.T)].argmax()]
            spots.append(((float(top[0]), *here[here[:, 0] == top[0]].mean(0)[1:].tolist()), YES))
        step = float(np.abs(np.diff(q.z_um)).mean())
        out += _in_tiles(Example(q.name, q.place or q.recording, image, kind, spots, (step, *q.um), np.asarray(q.z_um, float)))
    return out


def _in_tiles(e: Example) -> list[Example]:
    """A longer piece of a dendrite, which somebody has seen in a headset, is some images high and wide. Those of them in which something is known."""
    n, (h, w) = spines.TILE, e.image.shape[1:]
    if (h, w) == (n, n) or h % n or w % n:
        return [e]
    out = []
    for y in range(0, h, n):
        for x in range(0, w, n):
            here = slice(None), slice(y, y + n), slice(x, x + n)
            spots = [((at[0], at[1] - y, at[2] - x), what) for at, what in e.spots if 0 <= at[1] - y < n and 0 <= at[2] - x < n]
            if spots or (e.kind[here] != UNKNOWN).any():
                out.append(dataclasses.replace(e, name=f"{e.name}-{y // n}{x // n}", image=e.image[here], kind=e.kind[here], spots=spots))
    return out


def _inside(at, shape) -> bool:
    """The first and the last depth are only there to look at."""
    return 0.5 <= at[0] <= shape[0] - 1.5 and all(EDGE <= v <= n - 1 - EDGE for v, n in zip(at[1:], shape[1:]))


def judged(found: list, e: Example) -> tuple[list, int]:
    """found: [(depth, y, x)] of the marks of a network. What each one is (YES, NO, TWICE, UNKNOWN), and how many spines have none."""
    size, what, missed = np.array(e.size_um[1:]), [None] * len(found), 0

    def away(k, at):
        return float(np.hypot(*((np.subtract(found[k][1:], at[1:])) * size))) if abs(found[k][0] - at[0]) <= 1.01 else np.inf
    for at, is_one in sorted(e.spots, key=lambda s: -s[1]):  # the spines choose first
        near = min((k for k, known in enumerate(what) if known is None), key=lambda k: away(k, at), default=None)
        hit, counts = near is not None and away(near, at) <= NEAR_UM, _inside(at, e.image.shape)
        if hit:
            what[near] = is_one if counts else UNKNOWN
        missed += is_one == YES and counts and not hit
    for k, at in enumerate(found):
        if what[k] is None:
            kind = e.kind[tuple(int(np.clip(round(v), 0, n - 1)) for v, n in zip(at, e.image.shape))] if _inside(at, e.image.shape) else UNKNOWN
            what[k] = TWICE if kind == YES else int(kind)
    return what, missed


def compared(found: list, e: Example) -> dict:
    """How many spines have a mark, how many have none, and marks where there is no spine."""
    what, missed = judged(found, e)
    return {"right": what.count(YES), "missed": missed, "wrong": what.count(NO) + what.count(TWICE)}


def marks(net: spines.Network, e: Example, again=None) -> list:
    """[(depth, y, x)] of the spines that pyRIS finds with this network in this image."""
    dendrite, spine = (np.stack(p) for p in zip(*net.planes(e.image, e.size_um[0])))
    limits = spines.Settings(min_dendrite_um3=1.0)  # only a piece of the dendrite is in the image
    got, order = spines.find(dendrite, spine, e.image, e.size_um, e.z_um, limits, again=again), np.argsort(e.z_um)
    return [(float(np.interp(s.z_um, e.z_um[order], order)), s.y_um / e.size_um[1] - 0.5, s.x_um / e.size_um[2] - 0.5) for s in got.spines]


def measured(net: spines.Network, examples: list[Example]) -> dict:
    """What pyRIS finds with this network, and with its second look if it has one, in these images."""
    look, total = secondlook.of(net), dict.fromkeys(("right", "missed", "wrong"), 0)
    for e in examples:
        for key, n in compared(marks(net, e, look and secondlook.Again(net, look, e.image, e.size_um)), e).items():
            total[key] += n
    many = 2 * total["right"] + total["missed"] + total["wrong"]
    return {**total, "f1": round(2 * total["right"] / many, 4) if many else 1.0}


def _asked(net: spines.Network, e: Example) -> tuple[list, list]:
    """All marks that a second look would be taken at, and the voxel of each."""
    voxels = []

    def yes(voxel):
        voxels.append(voxel)
        return 1.0
    return marks(net, e, yes), voxels


def look_again(net: spines.Network, examples: list[Example]) -> secondlook.Look | None:
    """Learned from the marks of this network that people called a spine, and from those that they turned down. None: there are too few of them."""
    x, yes, place = [], [], []
    for k in np.random.default_rng(0).permutation(len(examples)):
        e = examples[k]
        found, voxels = _asked(net, e)
        some = [(at, what == YES) for what, at in zip(judged(found, e)[0], voxels) if what in (YES, NO)]
        if some:
            x.append(secondlook.numbers(net, e.image, e.size_um, [at for at, _ in some]))
            yes += [is_one for _, is_one in some]
            place += [e.place] * len(some)
        if len(yes) >= ENOUGH:
            break
    return secondlook.learned(np.concatenate(x), yes, place) if FEWEST <= sum(yes) <= len(yes) - FEWEST else None


class Batches:
    def __init__(self, examples: list[Example], depths: int = 1, um_per_z: float = 0.0, seed: int = 0):
        """Every image as often as others, but half of a batch are depths with something that was judged. depths: so many the network gets at once, as far
        apart as in its first training (um_per_z), as pyRIS gives them to it."""
        self.rng, self.examples = np.random.default_rng(seed), examples
        self.beside = [max(1, round(um_per_z / e.size_um[0])) * np.arange(-(depths // 2), depths // 2 + 1) for e in examples]
        self.all = [(k, d) for k, e in enumerate(examples) for d in range(1, len(e.image) - 1) if (e.kind[d] != UNKNOWN).any()]
        self.judged = [(k, d) for k, d in self.all if (examples[k].kind[d] == YES).any() or any(round(at[0]) == d for at, _ in examples[k].spots)]

    def next(self, n: int):
        """(images [n, depths, y, x] from 0 to 1, what is where in the one in the middle [n, y, x])"""
        x, kind = [], []
        for i in range(n):
            pool = self.judged if i % 2 and self.judged else self.all
            k, d = pool[self.rng.integers(len(pool))]
            e, turn, flip = self.examples[k], int(self.rng.integers(4)), self.rng.random() < 0.5
            pair = e.image[np.clip(d + self.beside[k], 0, len(e.image) - 1)], e.kind[d]
            a, b = (np.flip(v, -1) if flip else v for v in (np.rot90(v, turn, (-2, -1)) for v in pair))
            x.append(np.minimum(a * np.exp(self.rng.uniform(np.log(0.3), np.log(1.3))), 1))  # beside something brighter, or too bright
            kind.append(b)
        return np.stack(x).astype(np.float32), np.stack(kind).astype(np.int64)


def error(got, before, kind):
    """got, before: [n, (dendrite, spine), y, x] now and at the start."""
    got = got.clamp(1e-5, 1 - 1e-5)
    spine, known, want = got[:, 1], (kind != UNKNOWN).float(), (kind == YES).float()
    entropy = -((4 * want * spine.log() + (1 - want) * (1 - spine).log()) * known).sum() / known.sum().clamp(min=1)
    dice = 1 - (2 * (want * spine).sum() + 1) / (((want + spine) * known).sum() + 1)
    changed = before * (before.clamp(1e-5, 1 - 1e-5) / got).log() + (1 - before) * ((1 - before).clamp(1e-5, 1 - 1e-5) / (1 - got)).log()  # 0: as before
    return entropy + dice + changed[:, 0].mean() + (changed[:, 1] * (1 - known)).sum() / (1 - known).sum().clamp(min=1)


class OnCard(spines.Network):
    """A network of which the .onnx file and the one in PyTorch are at hand, asked on the graphics card: a second look asks a dozen times for each mark."""

    def __init__(self, file: Path, net):
        super().__init__(file)
        self.net, self.session = net, self

    def run(self, _outputs, given) -> list:
        import torch
        with torch.no_grad():
            both = self.net(torch.from_numpy(given[self.input]).to(next(self.net.parameters()).device).permute(0, 3, 1, 2)).cpu().numpy()
        return [both[:, k, ..., None] for k in (0, 1)]


def train(labels, old, new, say=lambda epoch, epochs, words: None, epochs: int = EPOCHS) -> dict | None:
    """say() is called before each epoch; if it gives False, the training ends there and nothing is written (None)."""
    import torch
    from network import PX, load, save
    from torch import nn
    old, new = Path(old), Path(new)
    weights = next((f for end in (".pt", ".h5") if (f := old.with_suffix(end)).is_file()), None)
    if weights is None:
        raise ValueError(f"{old.with_suffix('.pt').name} is missing beside {old.name}: without it the network cannot be trained further.")
    examples = read(Path(labels))
    apart = networks.kept_apart(e.place for e in examples)
    some, test = [e for e in examples if e.place not in apart], [e for e in examples if e.place in apart]
    yes, no = (sum(what == kind for e in some for _, what in e.spots) for kind in (YES, NO))
    if yes < FEWEST or not (no >= FEWEST or any((e.kind == NO).any() for e in some)):
        raise ValueError(f"At least {FEWEST} spines and {FEWEST} places without one are needed; there are {yes} and {no}.")
    if not any(e.spots for e in test):
        raise ValueError("Nothing was judged in the recordings that are kept apart for the comparison.")
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    torch.manual_seed(0)
    net = load(weights).to(device)
    um_per_z = spines.Network(old).um_per_z
    first, batches = copy.deepcopy(net).eval(), Batches(some, net.depths, um_per_z)
    adam, off = torch.optim.Adam(net.parameters(), lr=RATE), float("nan")
    for epoch in range(epochs):
        if say(epoch, epochs, f"{len(some)} images, error {off:.3f}" if epoch else f"{len(some)} images") is False:
            return None
        for group in adam.param_groups:
            group["lr"] = RATE * min(1.0, (epoch + 1) / 5) * (0.5 + 0.5 * np.cos(np.pi * epoch / epochs))
        net.train()
        for part in net.modules():
            if isinstance(part, nn.BatchNorm2d):
                part.eval()  # few images: the usual brightness of the layers stays as it was learned
        values = []
        for _ in range(STEPS):
            x, kind = (torch.from_numpy(v).to(device) for v in batches.next(BATCH))
            x = x * 2 - 1
            adam.zero_grad(set_to_none=True)
            with torch.no_grad():
                before = first(x)
            value = error(net(x), before, kind)
            value.backward()
            adam.step()
            values.append(float(value.detach()))
        off = float(np.mean(values))
    if say(epochs, epochs, "Comparing with the network before") is False:
        return None
    differs = save(net, new / "network", {"made_by": "pyRIS tools/quests", "um_per_px": PX, "um_per_z": um_per_z, "depths": net.depths, "trained_as": old.stem})
    if differs > 1e-2:
        raise ValueError(f"The new .onnx file differs from the network by {differs:.1e}.")
    shutil.copyfile(old, new / "before.onnx")
    shutil.copyfile(weights, new / f"before{weights.suffix}")
    was, found = measured(OnCard(old, first), test), {}
    for name, its in (("network", net.to(device).eval()), ("before", first)):
        file = new / f"{name}.onnx"
        look = look_again(OnCard(file, its), some)
        if look:
            secondlook.put(file, look)
        if look or name == "network":
            found[name] = {"network": file.name, "new": measured(OnCard(file, its), test), "answers_again": look.answers if look else 0}
    best = max(found.values(), key=lambda f: (networks.clearly_better(was, f["new"]), f["new"]["f1"]))
    if best["network"] == "before.onnx":
        best["called"] = "The same network with a second look at each mark"
    return {**best, "old": was, "better": networks.clearly_better(was, best["new"]), "images": len(some), "images_apart": len(test), "spines": yes, "none": no,
            "apart": sorted(apart), "error": round(off, 4)}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("labels", type=Path)
    p.add_argument("old", type=Path)
    p.add_argument("new", type=Path)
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
