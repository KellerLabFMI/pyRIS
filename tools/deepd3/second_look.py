"""A second look at what a network marks as spines: learns from the answers of a person which of the proposed places are spines.

    python second_look.py --judged folder answers.json [--judged folder answers.json ...] --networks one.onnx [other.onnx]
                          [--same 1001 1004 1009] [--same ...] [--try folder answers.json] [--at-most 5] [--into new.onnx] [--numbers numbers.npz]
                          [--processes 4]

folder: of candidates.py, with candidates.json and the images (name.npy). For each judged place there are a few numbers: what a network says there, in the mirror
images and in the depths above and below too (pyRIS uses the same: engine/twophoton/secondlook.py), and some that are read from the images: how much
brighter it is than what is beside it, how round and how wide, if it stands apart from the dendrite, if the depths above and below show it too. A logistic
regression learns what these numbers are worth together. That is little enough for a few hundred answers. Where the person could not tell, nothing is learned
and nothing counted. --numbers: they are kept there, and not read again the next time.

It is tested only where it has learned nothing: all recordings of one place of the tissue are left out together (--same: parts of their names; any other
recording is a place of its own), each place in turn. --try: judged places that are kept for the test, too.
Printed for each way to sort the marks of the networks, from surely a spine to surely none:
  pairs: of 100 pairs of a spine and a mark that is none, so many in which the spine comes first (50: by chance)
  right: if one goes on until three of four spines are among the marks, so many of 100 marks are spines
each with the range in which nine of ten repetitions with other places would lie, and with the difference to the first way in the same repetitions. As in
candidates.py, a place counts for all places of its kind that were not shown; with --at-most 5, for at most five times as many as the one in the middle, so
that a few do not decide alone. For the first network then what the 3D view marks from several limits on, with the second look and without.

--into: a copy of the first network, with what was learned from its own numbers at all places: the 3D view of pyRIS then takes a second look at each mark.

Needs no graphics card: about 5 s for each place and network on one core. Run it in the environment of pyRIS:
uv run --extra spines python tools/deepd3/second_look.py ...
"""

import argparse
import json
import os
import shutil
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import candidates
import numpy as np
from scipy import ndimage, special

from pyris.engine.twophoton import secondlook, spines

PX, SIDE = 0.135, spines.TILE  # µm and pixels of what a network gets
SPOT, SEEN = secondlook.SPOT, secondlook.SEEN
KEPT = 0.75  # of the spines, for `right`
OF_IMAGE = ("brighter than beside it", "bright for the dendrite", "stands apart", "round", "wide", "too wide or too narrow", "in one more depth", "in both other depths")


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


def capped(places, at_most):
    """None counts for more than so many times as many places as the one in the middle does. 0: as many as it stands for."""
    high = at_most * float(np.median([p["weight"] for p in places])) if places and at_most else np.inf
    return [{**p, "weight": min(p["weight"], high)} for p in places]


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


def read(places, networks, threads):
    """[place, number]: OF_IMAGE, then the NUMBERS of the engine for each network."""
    out, images, networks = [], {}, [spines.Network(path, threads) for path in networks]
    for p in places:
        key = p["folder"], p["recording"]
        if key not in images:
            images[key] = np.load(p["folder"] / f"{p['recording']}.npy", mmap_mode="r")
        a, (z, *at) = images[key], p["voxel"]
        corner = np.clip(np.round(np.array(at) - SIDE / 2).astype(int), 0, np.array(a.shape[1:]) - SIDE)
        tile = np.asarray(a[:, corner[0]:corner[0] + SIDE, corner[1]:corner[1] + SIDE], np.float32)
        out.append([*of_image(tile, int(np.clip(round(z), 0, len(a) - 1)), np.array(at) - corner),
                    *(v for network in networks for v in secondlook.numbers(network, a, (0, PX, PX), [p["voxel"]])[0])])  # 0: planes side by side
    return np.array(out, float)


def numbers(places, networks, file=None, processes=4):
    """As read(), by several processes. What the file has is not read again; it grows with every part."""
    kept = dict(np.load(file)) if file and file.exists() else {}
    names = [f"{p['folder'].name}/{p['recording']}/{p['id']}/{' '.join(n.name for n in networks)}" for p in places]
    new = [k for k, name in enumerate(names) if name not in kept]
    if new:
        parts, threads = np.array_split(new, -(-len(new) // 20)), max(1, (os.cpu_count() or 2) // 2 // processes)
        with ProcessPoolExecutor(processes) as pool:
            for part, got in zip(parts, pool.map(read, [[places[k] for k in part] for part in parts], [networks] * len(parts), [threads] * len(parts))):
                kept |= {names[k]: row for k, row in zip(part, got)}
                if file:
                    np.savez(file.with_suffix(".part.npz"), **kept)
                    file.with_suffix(".part.npz").replace(file)
                print(f"{sum(name in kept for name in names)} of {len(places)} places read", flush=True)
    return np.array([kept[name] for name in names])


def tested(x, yes, tissue):
    """How likely each place is a spine, by what was learned from the other places of the tissue."""
    out = np.zeros(len(x))
    for one in np.unique(tissue):
        mine = tissue == one
        out[mine] = secondlook.learned(x[~mine], yes[~mine], tissue[~mine]).likely(x[mine])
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
    p.add_argument("--at-most", type=float, default=0, metavar="TIMES", help="a place counts for at most so many times as many as the one in the middle")
    p.add_argument("--into", type=Path, help="new.onnx")
    p.add_argument("--numbers", type=Path, help="name.npz")
    p.add_argument("--processes", type=int, default=4)
    a = p.parse_args()
    if a.into and (a.into.suffix != ".onnx" or a.into.exists()):
        p.error(f"{a.into} has to be a new file that ends in .onnx")
    names = [*OF_IMAGE, *(f"{what} ({path.stem})" for path in a.networks for what in secondlook.NUMBERS)]
    places, more = (capped(judged(some, a.same), a.at_most) for some in (a.judged, a.tried))
    x = numbers(places + more, a.networks, a.numbers, a.processes)
    own = len(OF_IMAGE) + np.arange(len(secondlook.NUMBERS))  # of the first network
    every = {"image and networks": np.arange(len(names)), "networks": np.arange(len(OF_IMAGE), len(names)), f"{a.networks[0].name} alone": own}

    def columns(some):
        return tuple(np.array([q[k] for q in some]) for k in ("yes", "tissue", "weight"))
    yes, tissue, weight = columns(places)

    def told_of(title, some, x, by):
        """by: {name: how likely each place is a spine}, learned without them."""
        ways = {f"{name}, as it marks now": [q["says"][name] for q in some] for name in some[0]["says"] if all(name in q["says"] for q in some)}
        ways |= {f"{path.name}, with mirror images": x[:, own[0] + k * len(own)] for k, path in enumerate(a.networks)}
        ways |= {f"learned from {name}": v for name, v in by.items()}
        yes, _, weight = columns(some)
        marked = np.array([max(q["p"]) > 0 for q in some])
        for what, part in ((f"{title}, marks of the networks", marked), (f"{title}, also dots that none of them marks", np.ones(len(some), bool))):
            told(what, {name: np.asarray(v)[part] for name, v in ways.items()}, yes[part], weight[part])
        print(f"\n{title}, what the 3D view marks")
        sure = special.expit(x[:, own[0]])
        candidates.by_limit(a.networks[0].name, sure, yes, weight)
        candidates.by_limit("  with the second look", np.where(sure >= secondlook.LOW, list(by.values())[-1], 0), yes, weight)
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
        told_of("kept for the test", more, new, {name: secondlook.learned(first[apart][:, c], yes[apart], tissue[apart]).likely(new[:, c]) for name, c in every.items()})
    print("\nwhat the numbers are worth (positive: rather a spine)")
    model = secondlook.learned(first, yes, tissue)
    for k in np.argsort(-np.abs(model.weights)):
        print(f"  {model.weights[k]:+.2f}  {names[k]}")
    if a.into:
        shutil.copyfile(a.networks[0], a.into)
        secondlook.put(a.into, secondlook.learned(first[:, own], yes, tissue))
        print(f"\n{a.into}: {a.networks[0].name} with a second look that was learned from {len(places)} answers")


if __name__ == "__main__":
    main()
