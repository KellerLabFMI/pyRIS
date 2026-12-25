"""First labels of cells, before anybody has marked any: those on which several searches agree.

    python firstlabels.py search FOLDER RECORDING.bin ... --networks cyto3.onnx other.onnx=32 --diameter 25    all searches in each recording (slow)
    python firstlabels.py write FOLDER LABELS --setup rig4-2p                                                   the labels, in the files that training.py reads

The searches: each network in the mean, in the brightest moment and in the activity, and the one over time, which needs no network (cellactivity.py). They
fail in different ways: a dark hole may look like a cell in the mean, but nobody finds it over time. So what two of them find is a cell (on public
recordings, whose cells were marked by people, 9 of 10 were; of those found by a single one, 3 of 10). The others may be cells: they are left out, so that
a network learns nothing from them, neither that they are cells nor that they are none. People are asked about them on the page Quests.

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

from compare import pairs, stage_of

from pyris.engine.compression import _set_low_priority
from pyris.engine.playback import open_movie
from pyris.engine.twophoton import cellactivity, cellimages, cells

KINDS = ("max", "mean", "activity")  # of the images, as the page Quests has them
WEAK = 0.25, 0.7  # how clear and how strong a cell has to be over time: less than it would show by itself, for another search has to find it too
AGREE = 2  # searches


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
                for kind in cells.pictures_of("all", images.activity, images.highest):
                    if (name := f"by_{net.path.stem}_{kind}") not in found:
                        found[name] = cells.find(images.mean, images.activity, um, net, cells.Settings(across, likely, picture=kind), highest=images.highest).labels
            real = _across(next(iter(found.values())), um) or diameter  # as large as the first network finds them
            found["by_time"] = cellactivity.find(images.pieces, um, real, *WEAK).labels
            all_ = cells.agreed([cells.Found(v, np.ones(int(v.max()))) for v in found.values()])
            steady = cellactivity.steady(images.pieces, all_.labels, um, real)
            np.savez_compressed(out, mean=images.mean, max=images.highest, **({} if images.activity is None else {"activity": images.activity}), **found, shifts=images.shifts,
                                aspect=movie.aspect, layer=layer, stage=json.dumps(stage_of(movie)), across=real, labels=all_.labels, searches=np.array(list(found)), by=all_.by,
                                steady=steady)
            many = np.bincount(all_.by.sum(1).astype(int), minlength=len(found) + 1)[1:]
            print(f"{out.stem}: cells {real:.1f} pixels across; {all_.count} cells, found by 1, 2, ... of {len(found)} searches: {many.tolist()}, {time.time() - start:.0f} s", flush=True)


def _across(labels: np.ndarray, um) -> float:
    sizes = np.bincount(labels.ravel())[1:]
    return float(np.median(2 * np.sqrt(sizes * um[0] * um[1] / np.pi))) if len(sizes) >= 10 else 0.0


def _before(path: Path) -> dict:
    """What earlier searches found: a network is not asked again."""
    if not path.is_file():
        return {}
    with np.load(path) as f:
        return {k: f[k] for k in f.files}


def write(folder: Path, labels: Path, setup: str) -> None:
    """A question with an answer for each layer, as the page Quests writes them. Recordings of one place get the same place, so that a network is never compared
    with cells from which it has learned."""
    data = {}
    for p in sorted(folder.glob("*_layer*.npz")):
        with np.load(p) as f:
            data[p.stem] = {k: f[k] for k in f.files}
            data[p.stem].update(stage=json.loads(str(f["stage"])), layer=int(f["layer"]), recording=p.stem.rpartition("_layer")[0])
    place = {d["recording"]: d["recording"] for d in data.values()}
    for a, b, _, _ in pairs(data):
        one, two = sorted((place[data[a]["recording"]], place[data[b]["recording"]]))
        place = {k: one if v == two else v for k, v in place.items()}
    out, sure, unsure = labels / setup, 0, 0
    out.mkdir(parents=True, exist_ok=True)
    for d in data.values():
        many = d["by"].sum(1)
        agreed = many >= AGREE
        order = np.concatenate([np.flatnonzero(agreed), np.flatnonzero(~agreed)])  # the numbers of cells first
        new = np.zeros(len(many) + 1, np.int32)
        new[order + 1] = np.arange(1, len(many) + 1)
        marks, n = new[d["labels"]], int(agreed.sum())
        kinds = [k for k in KINDS if k in d]
        middles = np.array([np.argwhere(marks == k).mean(0) for k in range(1, len(many) + 1)]).reshape(-1, 2)
        name = f"{d['recording']}__{100 * d['layer']:03d}"
        np.savez_compressed(out / f"{name}.npz", game="cells", setup=setup, recording=d["recording"], image=np.stack([d[k] for k in kinds]).astype(np.float32),
                            kinds=np.array(kinds), um=np.zeros(2), aspect=float(d["aspect"]), marks=marks.astype(np.uint16),
                            places=np.column_stack([np.zeros(len(many)), middles]).astype(np.float32), sure=(many / len(d["searches"]))[order].astype(np.float32),
                            made=" ".join(d["searches"]), place=place[d["recording"]], stage_um=np.array([d["stage"][k] for k in "xy" if k in d["stage"]]))
        np.savez_compressed(out / f"{name}.program.npz", said=np.where(np.arange(len(many)) < n, 1, -2), marks=np.where(marks <= n, marks, 0).astype(np.int32),
                            left_out=marks > n, whole=True, by="program", at=time.strftime("%Y-%m-%d %H:%M:%S"))
        sure, unsure = sure + n, unsure + len(many) - n
    print(f"{len(data)} layers of {len(place)} recordings at {len(set(place.values()))} places: {sure} cells, {unsure} left out")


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
    a = p.parse_args()
    _set_low_priority()
    if a.what == "search":
        search(a.folder, a.recordings, [(Path(f), float(d or a.diameter)) for f, _, d in (n.partition("=") for n in a.networks)], a.diameter, a.likely)
    else:
        write(a.folder, a.labels, a.setup)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
