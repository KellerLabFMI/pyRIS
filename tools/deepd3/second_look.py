"""A second look at what a network marks as spines: learns from the answers of a person which of the proposed places are spines.

    python second_look.py --judged folder answers.json [--judged folder answers.json ...] --networks one.onnx [other.onnx]
                          [--same 287937 288069 288255] [--same ...] [--try folder answers.json] [--out look.json]

folder: of candidates.py, with candidates.json and the images (name.npy). A few numbers are read from the images at each judged place: how much brighter it
is than what is beside it, how round and how wide, if it stands apart from the dendrite, if the depths above and below show it too; and what the networks
say there, as a mean over the image and its mirror images. A logistic regression learns what these numbers are worth together. That is little enough for
a few hundred answers. Where the person could not tell, nothing is learned and nothing counted.

It is tested only where it has learned nothing: all recordings of one place of the tissue are left out together (--same: parts of their names; any other
recording is a place of its own), each place in turn. --try: judged places that are kept for the test, too.
Printed for each way to sort the marks of the networks, from surely a spine to surely none:
  pairs: of 100 pairs of a spine and a mark that is none, so many in which the spine comes first (50: by chance)
  right: if one goes on until three of four spines are among the marks, so many of 100 marks are spines
each with the range in which nine of ten repetitions with other places would lie, and with the difference to the first way in the same repetitions. As in
candidates.py, a place counts for all places of its kind that were not shown.

--out: what was learned from all places, for use with others. Needs no graphics card, and some minutes. Run it in the environment of pyRIS:
uv run --extra spines python tools/deepd3/second_look.py ...
"""

import argparse
import json
from pathlib import Path

import candidates
import numpy as np
from scipy import ndimage, optimize, special

from pyris.engine.twophoton import spines

PX, SIDE = 0.135, spines.TILE  # µm and pixels of what a network gets
SPOT, SEEN = 0.4, 2.5  # µm: what counts as the place itself, and what is looked at around it
HOLD = (1.0, 3.0, 10.0, 30.0, 100.0)  # how strongly the weights are held near 0; the best one is found among the places that are learned from
KEPT = 0.75  # of the spines, for `right`
OF_IMAGE = ("brighter than beside it", "bright for the dendrite", "stands apart", "round", "wide", "too wide or too narrow", "in one more depth", "in both other depths")
OF_NETWORK = ("spine", "spine in another depth", "dendrite here", "dendrite nearby", "far from the dendrite")


# ---------------------------------------------------------------------- places
def judged(sets, same=(), every=False):
    """The places of which the person could tell, or every one that was judged. Each with `yes`, `told`, `weight` (so many places it stands for; 0 if the person
    could not tell), `tissue`, and `says` (network: probability)."""
    out = []
    for folder, answers in sets:
        about = json.loads((folder / "candidates.json").read_text(encoding="utf-8"))
        said = {k: v["answer"] if isinstance(v, dict) else v for k, v in json.loads(answers.read_text(encoding="utf-8")).items()}
        cells = {}
        for p in about["places"]:
            if p["id"] in said:
                cells.setdefault((p["recording"], p["kind"]), []).append(p)
        for (name, _), some in cells.items():
            told = np.array([said[p["id"]] in ("yes", "no") for p in some])
            tissue = next((group[0] for group in same if any(part in name for part in group)), name)
            out += [{**p, "yes": said[p["id"]] == "yes", "told": bool(t), "weight": float(w), "tissue": tissue, "folder": folder, "says": dict(zip(about["networks"], p["p"]))}
                    for p, t, w in zip(some, told, candidates.counts_for(some, told)) if t or every]
    return out


def ring(far, low, high):
    return (far >= low) & (far < high)


def of_image(tile, k, at):
    """OF_IMAGE for the place in line and pixel `at` of the depth k. tile: [depth, y, x]."""
    fine = ndimage.gaussian_filter(np.stack([tile[min(max(k + d, 0), len(tile) - 1)] for d in (-1, 0, 1)]).astype(np.float32), (0, 1.5, 1.5))
    y, x = np.ogrid[:tile.shape[1], :tile.shape[2]]
    top = np.unravel_index(np.where(np.hypot(y - at[0], x - at[1]) * PX <= SPOT, fine[1], -np.inf).argmax(), fine[1].shape)
    far = np.hypot(y - top[0], x - top[1]) * PX
    beside = np.array([np.percentile(v[ring(far, 0.8, 1.8)], 25) for v in fine])
    here = fine[1]
    high = max(float(here[top] - beside[1]), 1e-6)
    rest = (here - ndimage.gaussian_filter(here, 5))[far < 5]
    noise = max(1.4826 * float(np.median(np.abs(rest - np.median(rest)))), 1e-6)
    brightest = float(here[ring(far, 0.7, SEEN)].max() - beside[1])
    # how deep the valley is on the way to something brighter
    seen, apart = far < SEEN, 1.0
    for level in np.linspace(0.95, 0.05, 19):
        parts, _ = ndimage.label(seen & (here >= beside[1] + level * high))
        if here[parts == parts[top]].max() > beside[1] + 1.05 * high:
            apart = 1 - level
            break
    parts, _ = ndimage.label(seen & (here >= beside[1] + 0.5 * high))
    wide = np.log(max(2 * np.sqrt((parts == parts[top]).sum() / np.pi) * PX, PX) / 0.8)  # 0: as wide as a usual spine looks
    bend = [ndimage.gaussian_filter(tile[k].astype(np.float32), 2.6, order=o)[top] for o in ((2, 0), (1, 1), (0, 2))]
    much, little = (bend[0] + bend[2]) / 2 + np.array([-1, 1]) * np.hypot((bend[0] - bend[2]) / 2, bend[1])
    others = sorted(float(np.clip((v[far <= 0.5].max() - b) / high, -0.5, 1.5)) for v, b in zip(fine[[0, 2]], beside[[0, 2]]))
    return [np.log1p(high / noise), np.log(np.clip(high / max(brightest, 1e-6), 0.1, 10)), apart, float(np.clip(little / min(much, -1e-9), -1, 1)), wide, wide ** 2,
            others[1], others[0]]


def of_network(network, tile, k, at):
    """OF_NETWORK for the same place."""
    n, half = len(tile), network.depths // 2
    images = (tile - tile.min()) / max(float(np.ptp(tile)), 1e-6) * 2 - 1  # as pyRIS does it: the darkest and the brightest of all depths
    images = np.stack([np.stack([images[min(max(k + d + e, 0), n - 1)] for e in range(-half, half + 1)], -1) for d in (0, -1, 1)]).astype(np.float32)
    total = 0
    for axes in ((), (1,), (2,), (1, 2)):
        got = network.session.run(network.outputs, {network.input: np.ascontiguousarray(np.flip(images, axes))})
        total = total + np.flip(np.stack(got)[..., 0], [a + 1 for a in axes])
    dendrite, spine = total / 4
    y, x = np.ogrid[:SIDE, :SIDE]
    far = np.hypot(y - at[0], x - at[1]) * PX
    odds = [float(special.logit(np.clip(v, 1e-3, 1 - 1e-3))) for v in (spine[0][far <= SPOT].max(), spine[1:][:, far <= SPOT].max())]
    near = far[(dendrite.max(0) > 0.5)]
    return [*odds, float(dendrite[0][far <= SPOT].mean()), float(dendrite.max(0)[far <= SEEN].max()), min(float(near.min(initial=SEEN)), SEEN)]


def numbers(places, networks):
    """[place, number]: OF_IMAGE, then OF_NETWORK for each network."""
    out, images = [], {}
    for n, p in enumerate(places):
        key = p["folder"], p["recording"]
        if key not in images:
            images[key] = np.load(p["folder"] / f"{p['recording']}.npy", mmap_mode="r")
        a, (z, *at) = images[key], p["voxel"]
        corner = np.clip(np.round(np.array(at) - SIDE / 2).astype(int), 0, np.array(a.shape[1:]) - SIDE)
        tile = np.asarray(a[:, corner[0]:corner[0] + SIDE, corner[1]:corner[1] + SIDE], np.float32)
        k, at = int(np.clip(round(z), 0, len(a) - 1)), np.array(at) - corner
        out.append([*of_image(tile, k, at), *(v for network in networks for v in of_network(network, tile, k, at))])
        if n % 50 == 49:
            print(f"{n + 1} of {len(places)} places read", flush=True)
    return np.array(out, float)


# ---------------------------------------------------------------------- learning
def fit(x, yes, hold):
    """(mean, spread, weights with the constant last) of a logistic regression."""
    mean, spread = x.mean(0), x.std(0) + 1e-9
    a, sign = np.c_[(x - mean) / spread, np.ones(len(x))], np.where(yes, 1.0, -1.0)

    def loss(w):
        m = sign * (a @ w)
        return np.logaddexp(0, -m).sum() + hold / 2 * (w[:-1] ** 2).sum(), -a.T @ (sign * special.expit(-m)) + hold * np.r_[w[:-1], 0]
    return mean, spread, optimize.minimize(loss, np.zeros(a.shape[1]), jac=True, method="L-BFGS-B").x


def odds(model, x):
    mean, spread, w = model
    return (x - mean) / spread @ w[:-1] + w[-1]


def in_turn(x, yes, tissue, hold):
    """The odds of each place, by what was learned from the other places of the tissue."""
    out = np.zeros(len(x))
    for one in np.unique(tissue):
        mine = tissue == one
        out[mine] = odds(fit(x[~mine], yes[~mine], hold), x[mine])
    return out


def learned(x, yes, tissue):
    """Learns from all of them, held as strongly as is best for places that it has not seen."""
    if len(np.unique(tissue)) < 3:
        return fit(x, yes, 10.0)
    off = [np.logaddexp(0, -np.where(yes, 1, -1) * in_turn(x, yes, tissue, h)).mean() for h in HOLD]
    return fit(x, yes, HOLD[int(np.argmin(off))])


def tested(x, yes, tissue):
    """As in_turn(), and how strongly it is held is found without the place that is tested, too."""
    out = np.zeros(len(x))
    for one in np.unique(tissue):
        mine = tissue == one
        out[mine] = odds(learned(x[~mine], yes[~mine], tissue[~mine]), x[mine])
    return out


# ---------------------------------------------------------------------- how good it is
def worth(high, yes, weight):
    """(pairs, right) in %, for each row of weights [repetition, place]."""
    first = (high[yes][:, None] > high[~yes]) + 0.5 * (high[yes][:, None] == high[~yes])
    a, b = weight[:, yes], weight[:, ~yes]
    pairs = ((a @ first) * b).sum(1) / a.sum(1) / b.sum(1)
    levels, at = np.unique(-high, return_inverse=True)  # what is equally high comes together
    all_of, those = np.zeros((2, len(weight), len(levels)))
    for n, k in enumerate(at):
        all_of[:, k] += weight[:, n]
        those[:, k] += weight[:, n] * yes[n]
    all_of, those = all_of.cumsum(1), those.cumsum(1)
    enough = (those >= KEPT * those[:, -1:]).argmax(1)
    row = np.arange(len(weight))
    return 100 * pairs, 100 * those[row, enough] / all_of[row, enough]


def told(title, ways, yes, weight):
    """ways: {name: how sure of each place}"""
    print(f"\n{title}: {yes.sum()} spines, {(~yes).sum()} none")
    if min(yes.sum(), (~yes).sum()) < 5:
        return
    rng = np.random.default_rng(0)
    weight, first, out = np.vstack([np.ones(len(yes)), rng.exponential(size=(2000, len(yes)))]) * weight, None, {}
    for name, high in ways.items():
        got = worth(np.asarray(high, float), yes, weight)
        first = first or got
        words = []
        for what, v, w in zip(("pairs", "right"), got, first):
            words.append("{} {:3.0f} ({:.0f} to {:.0f})".format(what, v[0], *np.percentile(v[1:], (5, 95))))
            if v is not w:
                words[-1] += ", {:+.0f} ({:+.0f} to {:+.0f})".format(v[0] - w[0], *np.percentile(v[1:] - w[1:], (5, 95)))
        out[name] = got[0][0], got[1][0]
        print(f"  {name}: " + "; ".join(words))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--judged", type=Path, nargs=2, action="append", required=True, metavar=("folder", "answers"))
    p.add_argument("--try", type=Path, nargs=2, action="append", default=[], dest="tried", metavar=("folder", "answers"), help="nothing is learned from these")
    p.add_argument("--networks", type=Path, nargs="+", required=True)
    p.add_argument("--same", nargs="+", action="append", default=[], help="parts of the names of recordings of one place")
    p.add_argument("--out", type=Path, help="name.json")
    a = p.parse_args()
    if a.out and (a.out.suffix != ".json" or a.out.exists()):
        p.error(f"{a.out} has to be a new file that ends in .json")
    networks = [spines.Network(path) for path in a.networks]
    names = [*OF_IMAGE, *(f"{what} ({path.stem})" for path in a.networks for what in OF_NETWORK)]
    places, more = judged(a.judged, a.same), judged(a.tried, a.same)
    x = numbers(places + more, networks)
    every = {"image and networks": np.arange(len(names)), "networks": np.arange(len(OF_IMAGE), len(names)), "image": np.arange(len(OF_IMAGE))}

    def columns(some):
        return tuple(np.array([q[k] for q in some]) for k in ("yes", "tissue", "weight"))
    yes, tissue, weight = columns(places)

    def told_of(title, some, x, by):
        """by: {name: odds}, learned without them."""
        ways = {f"{name}, as it marks now": [q["says"][name] for q in some] for name in some[0]["says"] if all(name in q["says"] for q in some)}
        ways |= {f"{path.name}, with mirror images": x[:, len(OF_IMAGE) + k * len(OF_NETWORK)] for k, path in enumerate(a.networks)}
        ways |= {f"learned from {name}": v for name, v in by.items()}
        yes, _, weight = columns(some)
        marked = np.array([max(q["p"]) > 0 for q in some])
        for what, part in ((f"{title}, marks of the networks", marked), (f"{title}, also dots that none of them marks", np.ones(len(some), bool))):
            told(what, {name: np.asarray(v)[part] for name, v in ways.items()}, yes[part], weight[part])
    first = x[:len(places)]
    by = {name: tested(first[:, c], yes, tissue) for name, c in every.items()}
    print(f"\nleft out in turn: {', '.join(sorted(set(tissue)))}")
    told_of("all", places, first, by)
    for folder, _ in a.judged:
        mine = np.array([q["folder"] == folder for q in places])
        if len(a.judged) > 1:
            told_of(folder.name, [q for q, m in zip(places, mine) if m], first[mine], {name: v[mine] for name, v in by.items()})
    if more:
        apart, new = ~np.isin(tissue, [q["tissue"] for q in more]), x[len(places):]
        told_of("kept for the test", more, new, {name: odds(learned(first[apart][:, c], yes[apart], tissue[apart]), new[:, c]) for name, c in every.items()})
    model = learned(first, yes, tissue)
    print("\nwhat the numbers are worth (positive: rather a spine)")
    for k in np.argsort(-np.abs(model[2][:-1])):
        print(f"  {model[2][k]:+.2f}  {names[k]}")
    if a.out:
        mean, spread, w = model
        a.out.write_text(json.dumps({"made_by": "pyRIS tools/deepd3/second_look.py", "networks": [n.name for n in a.networks], "judged": len(places), "numbers": names,
                                     "mean": mean.tolist(), "spread": spread.tolist(), "weights": w[:-1].tolist(), "constant": float(w[-1])}, indent=1), encoding="utf-8")
        print(a.out)


if __name__ == "__main__":
    main()
