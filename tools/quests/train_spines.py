"""Trains a DeepD3 network further with the spines that people have judged in "Spine by me".

    train(labels, old, new, say)        called by trainer.py. By hand: python train_spines.py LABELS OLD.onnx NEW_FOLDER

labels: the folder <quests>/spines with questions and answers (engine/quests/files.py); old: the network in use, with its weights beside it (.pt);
new: a folder for network.onnx and network.pt.

What a person has confirmed, clicked or drawn is a spine, what was turned down is none. Where nothing is marked, there is no spine only if the person has
said that none is missing. What nobody has judged, or could tell, the network has to see as it did before, above all beside a mark: otherwise it forgets there
what it knew, and paints whatever is near a spine. So it is with all dendrites. Of a spine only the middle is sure (`lesson`).

The answers also say which marks of a network are spines. From that a second look at each mark is learned (engine/twophoton/secondlook.py), for the new
network and for the one in use. It needs far fewer answers than a network, so mostly it is the one in use that gets better first.

One of five places in the brain is never learned from. There the network in use is compared with these two, by the same code with which pyRIS finds spines.
"""

import argparse
import copy
import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools" / "deepd3")]

from scipy import ndimage

from pyris.engine.quests import files, networks
from pyris.engine.twophoton import secondlook, spines

NO, YES, UNKNOWN, TWICE = 0, 1, 2, 3  # TWICE: a second mark on one spine
BATCH, STEPS, EPOCHS, RATE = 32, 50, 30, 1e-4  # images in a step, steps in an epoch
CORE_UM, BESIDE_UM = 0.35, 1.0  # so far from its middle a spine is sure to be one, and so far around a mark nothing may change
USUAL = 60  # pixels of a mark in one depth. A judged place counts as much as so many pixels beside it
FAR = 0.2  # so much counts a pixel elsewhere, against one beside a mark
SURE = 0.9  # so sure a network has to be of what was judged. People say the same only 8 or 9 times out of 10, if they are asked again
LARGER, ASIDE, NOISE = 1.2, 12, 0.1  # an image comes back a little larger or smaller, so many pixels aside, and with some noise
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
    whose: np.ndarray | None = None  # the same voxels: number of the spot (from 1) to whose mark each belongs. 0: to none
    drawn: tuple = ()  # numbers of the spots whose outline was drawn by a person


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
        spots, whose, drawn = [], np.zeros(image.shape, np.int16), []
        for k, said in enumerate(a.said):
            if said == files.NO:
                kind[q.marks == k + 1] = NO
                spots.append((tuple(map(float, q.places[k])), NO))
                whose[q.marks == k + 1] = len(spots)
        kind[a.left_out] = UNKNOWN
        kind[a.marks > 0] = YES
        for number in np.unique(a.marks[a.marks > 0]).tolist():  # confirmed, drawn or clicked
            mine, how = a.marks == number, int(a.how[number - 1]) if number <= len(a.how) else 0
            spots.append((_middle(mine, image, _said_to_be_at(q, a, number - 1, how)), YES))
            whose[mine] = len(spots)
            if how & files.DRAWN:
                drawn.append(len(spots))
        step = float(np.abs(np.diff(q.z_um)).mean())
        out.append(Example(q.name, q.place or q.recording, image, kind, spots, (step, *q.um), np.asarray(q.z_um, float), whose, tuple(drawn)))
    return out


def _said_to_be_at(q: files.Question, a: files.Answer, k: int, how: int):
    """Where the person has clicked for mark k, or was asked about. None: it was put elsewhere, and only its voxels say where."""
    if k >= len(q.places):
        return a.places[k - len(q.places)] if k - len(q.places) < len(a.places) else None
    return a.clicks[k] if how & files.CLICKED else None if how else q.places[k]


def _middle(mine: np.ndarray, image: np.ndarray, said) -> tuple:
    """Of a spine with these voxels. A mark that has grown from a click reaches onto the dendrite, so its own middle lies too near to that: it is taken only
    if nothing was said that lies in it."""
    if said is not None and np.isfinite(said).all() and mine[tuple(np.clip(np.rint(said).astype(int), 0, np.array(mine.shape) - 1))]:
        return tuple(map(float, said))
    here = np.argwhere(mine)
    top = here[image[tuple(here.T)].argmax()]
    return float(top[0]), *here[here[:, 0] == top[0]].mean(0)[1:].tolist()


def lesson(e: Example, d: int, far: float = FAR) -> tuple[np.ndarray, np.ndarray]:
    """What a training is told of each pixel of depth d (YES, NO; UNKNOWN: it is as the network saw it before), and how much this counts. 1: a pixel beside a
    mark.

    Each judged place counts the same, however large its mark is. Nobody has said where a spine ends and the dendrite begins, and a mark that has grown from a
    click reaches onto the dendrite. So only its middle is told to be a spine, unless a person has drawn the outline. The rest of the mark counts nothing."""
    kind, whose, size = e.kind[d], e.whose[d], e.size_um[1:]
    told = np.where(kind == NO, NO, UNKNOWN).astype(np.int8)  # where none is missing, all that has no mark is none
    counts = np.where(kind == NO, 1, far).astype(np.float32)
    if (whose > 0).any():
        counts[ndimage.distance_transform_edt(whose == 0, sampling=size) <= BESIDE_UM] = 1
    line, pixel = np.ogrid[tuple(slice(0, n) for n in kind.shape)]
    for number in np.unique(whose[whose > 0]).tolist():
        mine, (at, what) = whose == number, e.spots[number - 1]
        told[mine], counts[mine] = UNKNOWN, 0
        sure = mine if what == NO or number in e.drawn else mine & (np.hypot((line - at[1]) * size[0], (pixel - at[2]) * size[1]) <= CORE_UM)
        if sure.any():
            told[sure], counts[sure] = what, USUAL / sure.sum()
    return told, counts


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
    def __init__(self, examples: list[Example], depths: int = 1, um_per_z: float = 0.0, far: float = FAR, seed: int = 0):
        """Every image as often as others, but half of a batch are depths with something that was judged. depths: so many the network gets at once, as far
        apart as in its first training (um_per_z), as pyRIS gives them to it."""
        self.rng, self.examples, self.far = np.random.default_rng(seed), examples, far
        self.beside = [max(1, round(um_per_z / e.size_um[0])) * np.arange(-(depths // 2), depths // 2 + 1) for e in examples]
        self.all = [(k, d) for k, e in enumerate(examples) for d in range(1, len(e.image) - 1)]
        self.judged = [(k, d) for k, d in self.all if (examples[k].whose[d] > 0).any()]

    def next(self, n: int):
        """(images [n, depths, y, x] from 0 to 1, and of the depth in the middle [n, y, x] what is where, and how much that counts)"""
        out = []
        for i in range(n):
            pool = self.judged if i % 2 and self.judged else self.all
            k, d = pool[self.rng.integers(len(pool))]
            e = self.examples[k]
            images, (told, counts) = e.image[np.clip(d + self.beside[k], 0, len(e.image) - 1)], lesson(e, d, self.far)
            to = self._way(told.shape)
            images = np.stack([_moved(image, *to, order=1, mode="reflect") for image in images])
            images = images * np.exp(self.rng.uniform(np.log(0.3), np.log(1.3)))  # beside something brighter, or too bright
            images = images + self.rng.normal(0, 1, images.shape) * np.sqrt(images.clip(0)) * self.rng.uniform(0, NOISE)
            out.append((images.clip(0, 1).astype(np.float32), _moved(told, *to, order=0, cval=UNKNOWN), _moved(counts, *to, order=0, cval=self.far)))
        images, told, counts = (np.stack(some) for some in zip(*out))
        return images, told.astype(np.int64), counts

    def _way(self, shape) -> tuple:
        """Turned, mirrored, a little larger or smaller, and not in the middle: (matrix, offset) for `_moved`."""
        angle, larger = self.rng.uniform(0, 2 * np.pi), np.exp(self.rng.uniform(-1, 1) * np.log(LARGER))
        matrix = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]]) / larger * (1, self.rng.choice((-1, 1)))
        middle = (np.array(shape) - 1) / 2
        return matrix, middle - matrix @ (middle + self.rng.uniform(-ASIDE, ASIDE, 2))


def _moved(image, matrix, offset, **how) -> np.ndarray:
    return ndimage.affine_transform(image, matrix, offset, **how)


def error(got, before, told, counts, far: float = FAR):
    """How far the network is from what it is told, for each image and judged place. got, before: [n, (dendrite, spine), y, x] now and at the start; told,
    counts: [n, y, x] of `lesson`. 0: it is SURE of what was judged, and sees all the rest as before."""
    small, was = 1e-5, before[:, 1]
    want, got = before.clone(), got.clamp(small, 1 - small)
    want[:, 1] = was.where(told != YES, was.clamp(min=SURE)).where(told != NO, was.clamp(max=1 - SURE))  # what is known already stays as sure as it is
    off = want * (want.clamp(min=small) / got).log() + (1 - want) * ((1 - want).clamp(min=small) / (1 - got)).log()
    return ((off[:, 1] * counts).sum() + far * off[:, 0].sum()) / (USUAL * len(got))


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


def weights_of(network: Path) -> Path:
    """The file from which a network can be trained further."""
    found = next((f for end in (".pt", ".h5") if (f := network.with_suffix(end)).is_file()), None)
    if found is None:
        raise ValueError(f"{network.with_suffix('.pt').name} is missing beside {network.name}: without it the network cannot be trained further.")
    return found


def taught(net, only_spines: bool = False) -> list:
    """The weights that a training changes. Of two networks that are joined, those of the one for the spines. only_spines: only of the half that paints them."""
    mine = getattr(net, "spines", net)
    for w in net.parameters():
        w.requires_grad_(False)
    some = [w for name, w in mine.named_parameters() if not only_spines or name.startswith("parts.spines")]
    for w in some:
        w.requires_grad_(True)
    return some


def learn(net, examples: list[Example], um_per_z: float, say=lambda epoch, epochs, words: None, epochs: int = EPOCHS, far: float = FAR, only_spines: bool = False):
    """Trains it, and gives the error at the end. None: say(), which is called before each epoch, gave False."""
    import torch
    from torch import nn
    device = next(net.parameters()).device
    first, batches = copy.deepcopy(net).eval(), Batches(examples, net.depths, um_per_z, far)
    adam, off = torch.optim.Adam(taught(net, only_spines), lr=RATE), float("nan")
    for epoch in range(epochs):
        if say(epoch, epochs, f"{len(examples)} images, error {off:.3f}" if epoch else f"{len(examples)} images") is False:
            return None
        for group in adam.param_groups:
            group["lr"] = RATE * min(1.0, (epoch + 1) / 5) * (0.5 + 0.5 * np.cos(np.pi * epoch / epochs))
        net.train()
        for part in net.modules():
            if isinstance(part, nn.BatchNorm2d):
                part.eval()  # few images: the usual brightness of the layers stays as it was learned
        values = []
        for _ in range(STEPS):
            x, told, counts = (torch.from_numpy(v).to(device) for v in batches.next(BATCH))
            x = x * 2 - 1
            adam.zero_grad(set_to_none=True)
            with torch.no_grad():
                before = first(x)
            value = error(net(x), before, told, counts, far)
            value.backward()
            adam.step()
            values.append(float(value.detach()))
        off = float(np.mean(values))
    net.eval()
    return off


def train(labels, old, new, say=lambda epoch, epochs, words: None, epochs: int = EPOCHS) -> dict | None:
    """say() is called before each epoch; if it gives False, the training ends there and nothing is written (None)."""
    import torch
    from network import PX, load, save
    old, new = Path(old), Path(new)
    weights = weights_of(old)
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
    um_per_z, first = spines.Network(old).um_per_z, copy.deepcopy(net).eval()
    off = learn(net, some, um_per_z, say, epochs)
    if off is None:
        return None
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
