"""Picks out of many places those that teach most if a person judges them, for one more page.

    python pick.py out_folder many_folder --judged folder answers.json [--judged folder answers.json ...] --networks one.onnx [other.onnx]
                   [--count 380] [--twice 20] [--letter r] [--same 287937 288069 288255] [--same ...] [--numbers numbers.npz] [--processes 4]

many_folder: of candidates.py choose --count 1600: many more places than a person would look at, by lot. No recording is read again.

Two things are learned from the answers there are (--judged, as in second_look.py): which places are spines, and at which a person can tell at all. A place is
picked the more often the more open the first is and the surer the second. Every place can come, the least useful one a tenth as often as the most useful one
could, and `stands_for` says for how many places each one stands: so the answers still count for all of them, and what is learned later does not rest only
on doubtful places. In recordings that are kept for the test, places are picked by lot alone, whatever was learned.

Written: what candidates.py choose writes, for candidates.py count, second_look.py and train.py. --numbers: what was read from the images is kept there.

Run it in the environment of pyRIS: uv run --extra spines python tools/deepd3/pick.py ...
"""

import argparse
import json
import os
import shutil
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import candidates
import numpy as np
import second_look
from scipy import special

from pyris.engine.twophoton import spines

LEAST = 0.1  # of how often the most useful place could be picked: so often the least useful one is


def read(places, networks):
    return second_look.numbers(places, [spines.Network(path) for path in networks])


def numbers(places, networks, file, processes):
    """[place, number] as in second_look.py. What the file has is not read again."""
    kept = dict(np.load(file)) if file and file.exists() else {}
    names = [f"{p['folder'].name}/{p['recording']}/{p['id']}/{' '.join(n.name for n in networks)}" for p in places]
    new = [k for k, name in enumerate(names) if name not in kept]
    if new:
        parts = [part for part in np.array_split(new, 4 * processes) if len(part)]
        with ProcessPoolExecutor(processes) as pool:
            for part, got in zip(parts, pool.map(read, [[places[k] for k in part] for part in parts], [networks] * len(parts))):
                kept |= {names[k]: row for k, row in zip(part, got)}
        if file:
            np.savez(file, **kept)
    return np.array([kept[name] for name in names])


def useful(x, seen, some):
    """[place] from 0 to 1: how much an answer there would teach. x: numbers of the places; seen: those of the judged places `some`."""
    yes, told, tissue = (np.array([p[k] for p in some]) for k in ("yes", "told", "tissue"))
    spine = special.expit(second_look.odds(second_look.learned(seen[told], yes[told], tissue[told]), x))
    can_tell = special.expit(second_look.odds(second_look.learned(seen, told, tissue), x)) if not told.all() else 1.0
    return 4 * spine * (1 - spine) * can_tell


def by_lot(chance, count, rng):
    """(numbers of the picked ones, how likely each of all was to come): so many, each as likely as its part of `chance`, but none more than surely."""
    chance, count = np.asarray(chance, float), min(count, len(chance))
    likely, sure = np.ones(len(chance)), np.full(len(chance), count == len(chance))
    while not sure.all():
        likely = np.where(sure, 1.0, chance * (count - sure.sum()) / chance[~sure].sum())
        if likely.max() <= 1:
            break
        sure |= likely >= 1  # the others share what is left
    order = rng.permutation(len(chance))
    steps = np.cumsum(likely[order])
    steps[-1:] = count  # not a little less by rounding
    return np.sort(order[np.diff(np.floor(steps + rng.random()), prepend=0) > 0]), likely


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", type=Path)
    p.add_argument("many", type=Path)
    p.add_argument("--judged", type=Path, nargs=2, action="append", required=True, metavar=("folder", "answers"))
    p.add_argument("--networks", type=Path, nargs="+", required=True)
    p.add_argument("--count", type=int, default=380)
    p.add_argument("--twice", type=int, default=20, help="so many come a second time")
    p.add_argument("--letter", default="r", help="of the numbers of the places on the page: another one than on the pages before")
    p.add_argument("--same", nargs="+", action="append", default=[], help="parts of the names of recordings of one place")
    p.add_argument("--numbers", type=Path, help="name.npz")
    p.add_argument("--processes", type=int, default=4)
    p.add_argument("--seed", type=int, default=1)
    a = p.parse_args()
    if (a.out / "candidates.json").exists():
        raise SystemExit(f"{a.out} already has candidates.json: take another folder, the answers belong to it")
    about = json.loads((a.many / "candidates.json").read_text(encoding="utf-8"))
    places, some = [{**q, "folder": a.many} for q in about.pop("places")], second_look.judged(a.judged, a.same, every=True)
    x, rng = numbers(some + places, a.networks, a.numbers, a.processes), np.random.default_rng(a.seed)
    worth = np.where([q["test"] for q in places], 1.0, LEAST + (1 - LEAST) * useful(x[len(some):], x[:len(some)], some))
    names = np.array([q["recording"] for q in places])
    a.out.mkdir(parents=True, exist_ok=True)
    chosen, due = [], 0.0
    for name in dict.fromkeys(names):
        mine = np.flatnonzero(names == name)
        due += a.count * len(mine) / len(places)  # as many of each recording as it has places among the many
        picked, likely = by_lot(worth[mine], int(round(due)) - len(chosen), rng)
        images = np.load(a.many / f"{name}.npy").astype(np.float32)
        for k in picked:
            q = {key: v for key, v in places[mine[k]].items() if key != "folder"}
            chosen.append({**q, "stands_for": q["stands_for"] / likely[k], "picture": candidates.picture(images, np.array(q["voxel"]))})
        print(f"{name}: {len(picked)} of {len(mine)} places" + (", by lot" if places[mine[0]]["test"] else f", worth {worth[mine][picked].mean():.2f}, all {worth[mine].mean():.2f}"), flush=True)
        try:
            os.link(a.many / f"{name}.npy", a.out / f"{name}.npy")
        except OSError:  # another disk
            shutil.copy2(a.many / f"{name}.npy", a.out / f"{name}.npy")
    candidates.written(a.out, chosen, about, a.twice, rng, a.letter)


if __name__ == "__main__":
    main()
