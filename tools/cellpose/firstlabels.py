"""First labels of cells, before anybody has marked any: those on which several searches agree.

    python firstlabels.py search FOLDER RECORDING.bin ... --networks cyto3.onnx other.onnx=32 --diameter 25    all searches in each recording (slow)
    python firstlabels.py write FOLDER LABELS --setup rig4-2p                                                   the labels, in the files that training.py reads

The searches: each network in the mean, in the brightest moment and in the activity, and the one over time, which needs no network (cellactivity.py). They
fail in different ways: a dark hole may look like a cell in the mean, but nobody finds it over time. So what several of them find is a cell, see judged() (on
public recordings, whose cells were marked by people, 9 of 10 were; of those found by a single one, 3 of 10). The brightest moment and the activity show the same
things, so what one network finds in both counts once. What another search finds there in another recording of the same place counts too.

Something small that is only seen in these two is a bouton or a piece of a dendrite: a network learns that this is no cell. All others may be cells: they
are left out, so that a network learns nothing from them, neither that they are cells nor that they are none. People are asked about them on the page Quests.

The recordings are only read. FOLDER and LABELS hold images of them: keep them out of the repository.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "src")]

from compare import moved, pairs, stage_of

from pyris.engine.compression import _set_low_priority
from pyris.engine.playback import open_movie
from pyris.engine.twophoton import cellactivity, cellimages, cells

KINDS = ("max", "mean", "activity")  # of the images, as the page Quests has them
WEAK = 0.25, 0.7  # how clear and how strong a cell has to be over time: less than it would show by itself, for another search has to find it too
SMALL, FEWEST = 0.5, 5  # of the usual area of a cell, which is that of the sure ones, if there are so many


def search(folder: Path, recordings: list[Path], networks: list[tuple[Path, float]], diameter: float, likely: float) -> None:
    """One file for each layer: images, and what each search found. networks: (file, diameter that is best for it)."""
    folder.mkdir(parents=True, exist_ok=True)
    nets = [(cells.Network(p), across) for p, across in networks]
    for path in recordings:
        for layer in range(open_movie(path, 0).layers):
            out, movie = folder / f"{path.stem}_layer{layer}.npz", open_movie(path, layer)
            before, start = _before(out), time.time()
            um = (1 / movie.aspect, 1.0)
            images = cellimages.read(movie, keep=True)
            found = {k: v for k, v in before.items() if k.startswith("by_")}
            for net, across in nets:
                for kind in (net.picture,) if net.picture == cells.AT_ONCE else cells.pictures_of("all", images.activity, images.highest):
                    if (name := f"by_{net.path.stem}_{kind}") not in found:
                        found[name] = cells.find(images.mean, images.activity, um, net, cells.Settings(across, likely, picture=kind), highest=images.highest).labels
            real = cells.across(next(iter(found.values())), um) or diameter  # as large as the first network finds them
            found["by_time"] = cellactivity.find(images.pieces, um, real, *WEAK).labels
            all_ = cells.agreed([cells.Found(v, np.ones(int(v.max()))) for v in found.values()])
            steady = cellactivity.steady(images.pieces, all_.labels, um, real)
            np.savez_compressed(out, mean=images.mean, max=images.highest, **({} if images.activity is None else {"activity": images.activity}), **found, shifts=images.shifts,
                                aspect=movie.aspect, layer=layer, stage=json.dumps(stage_of(movie)), across=real, labels=all_.labels, searches=np.array(list(found)), by=all_.by,
                                steady=steady)
            many = np.bincount(all_.by.sum(1).astype(int), minlength=len(found) + 1)[1:]
            print(f"{out.stem}: cells {real:.1f} pixels across; {all_.count} cells, found by 1, 2, ... of {len(found)} searches: {many.tolist()}, {time.time() - start:.0f} s", flush=True)


def _before(path: Path) -> dict:
    """What earlier searches found: a network is not asked again."""
    if not path.is_file():
        return {}
    with np.load(path) as f:
        return {k: f[k] for k in f.files}


def kinds(searches) -> list[tuple[str, str]]:
    """(network, "mean" | "active" | "at once" | "time") of each search: the activity and the brightest moment show the same."""
    return [(net, "active" if image in ("activity", "max") else image) for net, _, image in (str(k).removeprefix("by_").rpartition("_") for k in searches)]


def votes(by: np.ndarray, searches) -> np.ndarray:
    """[cell, vote]: for each network the mean, and the activity or the brightest moment; and the search over time. In the order of dict.fromkeys(kinds())."""
    each = kinds(searches)
    return np.stack([by[:, [k == one for k in each]].any(1) for one in dict.fromkeys(each)], axis=1)


def elsewhere(data: dict) -> dict:
    """The votes for the cells of each layer, with those for the same cells in other recordings of the same place."""
    out = {name: votes(d["by"], d["searches"]) for name, d in data.items()}
    alone = {name: v.copy() for name, v in out.items()}
    for a, b, by, _ in data and pairs(data):
        if list(data[a]["searches"]) != list(data[b]["searches"]):
            continue
        for one, two in same_cells(data[a]["labels"], data[b]["labels"], by):
            out[a][one - 1] |= alone[b][two - 1]
            out[b][two - 1] |= alone[a][one - 1]
    return out


def same_cells(one: np.ndarray, two: np.ndarray, by) -> list[tuple[int, int]]:
    """Numbers of the cells that are the same in two images, of which the second has to be moved by this much."""
    two = moved(two, by)
    n, m = one.max() + 1, two.max() + 1
    both = np.bincount(one.ravel() * m + two.ravel(), minlength=n * m).reshape(n, m).astype(float)
    share = both / np.maximum(both.sum(1, keepdims=True) + both.sum(0, keepdims=True) - both, 1)
    share[0] = share[:, 0] = 0
    return [(int(a), int(b)) for a, b in np.argwhere(share >= cells.ALIKE) if share[a, b] == share[a].max() == share[:, b].max()]


def judged(d: dict, got: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(which are cells, which are none) of one layer, from the votes for each; about the others nothing is said. With one network two votes make a cell, with
    two networks three, or both of them in the mean. Looked at by eye on two setups, without knowing the votes: of 30 found by both in the mean only, 22 were cells and
    3 were none; of 84 with two other votes, 40 were cells and 21 none."""
    area, each = np.bincount(d["labels"].ravel(), minlength=len(d["by"]) + 1)[1:], list(dict.fromkeys(kinds(d["searches"])))
    mean = got[:, [kind == "mean" for _, kind in each]]
    sure = got.sum(1) > mean.shape[1]
    usual = np.median(area[sure]) if sure.sum() >= FEWEST else np.median(area) if len(area) else 0
    small = area < SMALL * usual
    others = np.array([not str(k).endswith(("_activity", "_max")) for k in d["searches"]])
    return (sure | mean.all(1) & (mean.shape[1] > 1)) & ~small, small & ~d["by"][:, others].any(1)


def write(folder: Path, labels: Path, setup: str, animals: dict | None = None) -> None:
    """A question with an answer for each layer, as the page Quests writes them. Recordings of one place get the same place, so that a network is never compared
    with cells from which it has learned. animals: {recording: animal}, then this is the place: images of two places in one animal can overlap."""
    data = {}
    for p in sorted(folder.glob("*_layer*.npz")):
        with np.load(p) as f:
            data[p.stem] = {k: f[k] for k in f.files}
            data[p.stem].update(stage=json.loads(str(f["stage"])), layer=int(f["layer"]), recording=p.stem.rpartition("_layer")[0])
    place = {d["recording"]: d["recording"] for d in data.values()}
    for a, b, _, _ in pairs(data):
        one, two = sorted((place[data[a]["recording"]], place[data[b]["recording"]]))
        place = {k: one if v == two else v for k, v in place.items()}
    place |= {k: v for k, v in (animals or {}).items() if k in place}
    out, sure, none, unsure, got = labels / setup, 0, 0, 0, elsewhere(data)
    out.mkdir(parents=True, exist_ok=True)
    for layer, d in data.items():
        cell, nothing = judged(d, got[layer])
        order = np.concatenate([np.flatnonzero(cell), np.flatnonzero(~cell & ~nothing), np.flatnonzero(nothing)])  # the numbers of cells first
        new = np.zeros(len(cell) + 1, np.int32)
        new[order + 1] = np.arange(1, len(cell) + 1)
        marks, n, asked = new[d["labels"]], int(cell.sum()), len(cell) - int(nothing.sum())
        kinds = [k for k in KINDS if k in d]
        middles = np.array([np.argwhere(marks == k).mean(0) for k in range(1, len(cell) + 1)]).reshape(-1, 2)
        name = f"{d['recording']}__{100 * d['layer']:03d}"
        np.savez_compressed(out / f"{name}.npz", game="cells", setup=setup, recording=d["recording"], image=np.stack([d[k] for k in kinds]).astype(np.float32),
                            kinds=np.array(kinds), um=np.zeros(2), aspect=float(d["aspect"]), marks=marks.astype(np.uint16),
                            places=np.column_stack([np.zeros(len(cell)), middles]).astype(np.float32), sure=d["by"].mean(1)[order].astype(np.float32),
                            made=" ".join(d["searches"]), place=place[d["recording"]], stage_um=np.array([d["stage"][k] for k in "xy" if k in d["stage"]]))
        numbers = np.arange(1, len(cell) + 1)
        np.savez_compressed(out / f"{name}.program.npz", said=np.where(numbers <= n, 1, np.where(numbers <= asked, -2, 0)), marks=np.where(marks <= n, marks, 0).astype(np.int32),
                            left_out=(marks > n) & (marks <= asked), whole=True, by="program", at=time.strftime("%Y-%m-%d %H:%M:%S"))
        sure, unsure, none = sure + n, unsure + asked - n, none + len(cell) - asked
    print(f"{len(data)} layers of {len(place)} recordings at {len(set(place.values()))} places: {sure} cells, {unsure} left out, {none} that are none")
    for one in sorted(set(place.values())):
        print(f"  {one}: " + ", ".join(sorted(k for k, v in place.items() if v == one)))


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="what", required=True)
    a = sub.add_parser("search")
    a.add_argument("folder", type=Path)
    a.add_argument("recordings", type=Path, nargs="+")
    a.add_argument("--networks", nargs="+", required=True, help="FILE.onnx, or FILE.onnx=DIAMETER if another one is best for it")
    a.add_argument("--diameter", type=float, required=True, help="of a cell, in pixels along a line")
    a.add_argument("--likely", type=float, default=0.3)
    a = sub.add_parser("write")
    a.add_argument("folder", type=Path)
    a.add_argument("labels", type=Path)
    a.add_argument("--setup", required=True)
    a.add_argument("--animals", type=Path, help='a .json file, {"recording": "animal"}, if images of two places in one animal could overlap: then a whole animal is one place')
    a = p.parse_args()
    _set_low_priority()
    if a.what == "search":
        search(a.folder, a.recordings, [(Path(f), float(d or a.diameter)) for f, _, d in (n.partition("=") for n in a.networks)], a.diameter, a.likely)
    else:
        write(a.folder, a.labels, a.setup, json.loads(a.animals.read_text(encoding="utf-8")) if a.animals else None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
