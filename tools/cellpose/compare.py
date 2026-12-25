"""Compares networks and settings on recordings for which nobody has marked the cells yet.

    python compare.py images FOLDER RECORDING.bin ...                    the images of each piezo layer, once (slow). The recordings are only read
    python compare.py networks FOLDER A.onnx B.onnx --diameters 15 20    every network with every setting on all of them: table and pictures

Without marks nobody knows what is right. But a cell that is there is found again in another recording of the same place, noise is not: `again` is the share of
the cells that were found in both of two recordings, of all that were found in either, where both show tissue. It is given for all pairs of recordings
of one place: where the stage was says which they are, or images that are alike. `chance` is the same after one of the two was
moved by two cells: what is found again without being the same cell. A network that finds hardly anything can be good in this: look at the number of cells
and at the pictures too.
FOLDER holds images of the recordings: keep it out of the repository.
"""

from __future__ import annotations

import argparse
import itertools
import json
import re
import struct
import sys
import time
import zlib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from pyris.engine.compression import _set_low_priority
from pyris.engine.playback import open_movie
from pyris.engine.twophoton import cellimages, cells
from pyris.engine.twophoton.zstack import Aligner

ALIKE = 0.6  # correlation of two images of the same place, at least. Two animals reach 0.4 by chance
NEAR_UM = 10.0  # the stage stood at the same place: no axis differs by more
COLOURS = ((255, 200, 60), (90, 220, 255))


def stage_of(movie) -> dict[str, float]:
    """µm of each axis, as pyRIS or Iris wrote them. The coarse and the fine one of the depth are one axis. Empty: not known."""
    out = {}
    for key, value in movie.info.items():
        axis = re.fullmatch(r"pyris\.stage_(\w+)_um|stage\.(\w+)\.get", key)
        if axis:
            name = (axis[1] or axis[2]).lower()
            name = "z" if "z" in name else name
            try:
                out[name] = out.get(name, 0.0) + float(value)
            except ValueError:
                continue
    return out


def images(folder: Path, recordings: list[Path]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for path in recordings:
        for layer in range(open_movie(path, 0).layers):
            out = folder / f"{path.stem}_layer{layer}.npz"
            if out.exists():
                continue
            start, movie = time.time(), open_movie(path, layer)
            found = cellimages.read(movie)
            np.savez(out, mean=found.mean, highest=found.highest, shifts=found.shifts, aspect=movie.aspect, layer=layer, stage=json.dumps(stage_of(movie)),
                     **({} if found.activity is None else {"activity": found.activity}))
            print(f"{out.stem}: {movie.n} frames of {movie.height} x {movie.width}, a pixel is {1 / movie.aspect:.2f} as high as wide, moved up to {found.moved:.1f}, "
                  f"unclear {found.unclear:.2f}, {time.time() - start:.0f} s", flush=True)


def moved(a: np.ndarray, by, empty=0) -> np.ndarray:
    (y, x), (h, w), out = by, a.shape, np.full_like(a, empty)
    out[max(0, y):h + min(0, y), max(0, x):w + min(0, x)] = a[max(0, -y):h + min(0, -y), max(0, -x):w + min(0, -x)]
    return out


def pairs(data: dict) -> list[tuple]:
    """[(name, name, by how much the second has to be moved, how alike they are)] of the same layer in recordings of one place. The stage says it only as long as
    the animal stays where it is: when it was put back, the numbers are others, but the image is alike."""
    out, looks, waves = [], {}, {}
    for a, those in itertools.groupby(itertools.combinations(sorted(data), 2), key=lambda pair: pair[0]):
        aligner = None
        for _, b in those:
            if data[a]["layer"] != data[b]["layer"] or data[a]["mean"].shape != data[b]["mean"].shape:
                continue
            for k in (a, b):
                if k not in looks:
                    looks[k] = np.sqrt(np.clip(cells.normalised(data[k]["mean"]), 0, 2))
            one, two = looks[a], looks[b]
            aligner = aligner or Aligner(one, min(one.shape) // 4)
            if b not in waves:
                waves[b] = aligner.waves(two)
            by = aligner.find(waves[b])
            if by is None:
                continue
            by = tuple(round(float(v)) for v in by)
            inside = moved(np.ones(one.shape, bool), by)
            alike = float(np.corrcoef(one[inside], moved(two, by)[inside])[0, 1])
            here, there = data[a].get("stage"), data[b].get("stage")
            near = here and there and here.keys() == there.keys() and max(abs(here[k] - there[k]) for k in here) <= NEAR_UM
            if near or alike >= ALIKE:
                out.append((a, b, by, alike))
    return out


def again(one: np.ndarray, two: np.ndarray, by) -> float | None:
    both_seen = moved(np.ones(one.shape, bool), by)
    a, b = np.where(both_seen, one, 0), moved(two, by)
    n, m = a.max() + 1, b.max() + 1
    both = np.bincount(a.ravel() * m + b.ravel(), minlength=n * m).reshape(n, m).astype(float)
    share = both / np.maximum(both.sum(1, keepdims=True) + both.sum(0, keepdims=True) - both, 1)
    same, all_ = int((share[1:, 1:] > 0.5).sum()), len(np.unique(a[a > 0])) + len(np.unique(b[b > 0]))
    return same / (all_ - same) if all_ else None


def picture(path: Path, image: np.ndarray, labels: list[np.ndarray], high: float) -> None:
    """The image with the edges of the cells, three times as large, as a .png file."""
    big = 3
    rows, cols = ((np.arange(int(n * big * k)) / (big * k)).astype(int) for n, k in zip(image.shape, (high, 1.0)))
    grey = (255 * np.clip(cells.normalised(image)[np.ix_(rows, cols)], 0, 1)).astype(np.uint8)
    out = np.repeat(grey[..., None], 3, 2)
    for found, colour in zip(labels, COLOURS):
        l = found[np.ix_(rows, cols)]
        edge = np.zeros(l.shape, bool)
        edge[1:] |= l[1:] != l[:-1]
        edge[:, 1:] |= l[:, 1:] != l[:, :-1]
        out[edge] = colour
    write_png(path, out)


def write_png(path: Path, image: np.ndarray) -> None:
    """[line, pixel, colour] in 8 bit."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    h, w, _ = image.shape
    lines = np.concatenate([np.zeros((h, 1), np.uint8), image.reshape(h, -1)], 1).tobytes()
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(lines, 6)) + chunk(b"IEND", b""))


def networks(folder: Path, files: list[Path], diameters, pictures, shapes, likely: float, only: str) -> list[dict]:
    data = {}
    for p in sorted(folder.glob("*.npz")):
        if p.name.startswith("found_") or only not in p.stem:
            continue
        with np.load(p) as f:
            data[p.stem] = {"mean": f["mean"], "highest": f["highest"], "activity": f["activity"] if "activity" in f else None, "aspect": float(f["aspect"]), "layer": int(f["layer"]),
                            "stage": json.loads(str(f["stage"])) if "stage" in f else {}}
    same, table = pairs(data), []
    print(f"{len(data)} layers, {len(same)} pairs of the same place: " + ", ".join(f"{a} and {b} ({alike:.2f})" for a, b, _, alike in same), flush=True)
    for file in files:
        net = cells.Network(file)
        for which, shape, across in itertools.product((net.picture,) if net.picture == cells.AT_ONCE else pictures, shapes, diameters):
            labels, wrong, start = {}, 0, time.time()
            for name, d in data.items():
                um = (1 / d["aspect"], 1.0) if shape == "round" else (1.0, 1.0)
                found = cells.find(d["mean"], d["activity"], um, net, cells.Settings(diameter=across, picture=which, likely=likely), highest=d["highest"])
                labels[name], wrong = found.labels, wrong + sum(found.left_out.values())
            shares, chance = ([s for a, b, by, _ in same if (s := again(labels[a], labels[b], (by[0], by[1] + aside))) is not None] for aside in (0, round(2 * across)))
            row = {"network": file.stem, "image": which, "pixels": shape, "diameter": across, "cells_per_layer": round(np.mean([v.max() for v in labels.values()]), 1),
                   "again": round(float(np.mean(shares)), 3) if shares else None, "chance": round(float(np.mean(chance)), 3) if chance else None, "left_out_per_layer": round(wrong / len(data), 1),
                   "area": float(np.median(np.concatenate([np.bincount(v.ravel())[1:] for v in labels.values()] or [np.zeros(1)]))) if any(v.any() for v in labels.values()) else 0}
            table.append(row)
            print(json.dumps(row), f"{time.time() - start:.0f} s", flush=True)
            np.savez_compressed(folder / f"found_{file.stem}_{which}_{shape}_{across:g}.labels", **labels)
    (folder / "table.json").write_text(json.dumps(table, indent=1), encoding="utf-8")
    return table


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="what", required=True)
    a = sub.add_parser("images")
    a.add_argument("folder", type=Path)
    a.add_argument("recordings", type=Path, nargs="+")
    a = sub.add_parser("networks")
    a.add_argument("folder", type=Path)
    a.add_argument("files", type=Path, nargs="+")
    a.add_argument("--diameters", type=float, nargs="+", default=[20.0], help="pixels along a line")
    a.add_argument("--images", nargs="+", choices=list(cells.PICTURES), default=list(cells.PICTURES))
    a.add_argument("--pixels", nargs="+", choices=("round", "stored"), default=["round"], help="round: cells as they are; stored: a pixel is taken to be square")
    a.add_argument("--likely", type=float, default=0.5)
    a.add_argument("--only", default="", help="part of the names of the layers, e.g. layer0")
    a = sub.add_parser("picture", help="one or two results, drawn on an image")
    a.add_argument("folder", type=Path)
    a.add_argument("layer")
    a.add_argument("found", nargs="+", help="found_... of the folder, without its ending")
    a.add_argument("--on", choices=("mean", "highest", "activity"), default="mean")
    a = p.parse_args()
    _set_low_priority()
    if a.what == "images":
        images(a.folder, a.recordings)
    elif a.what == "networks":
        networks(a.folder, a.files, a.diameters, a.images, a.pixels, a.likely, a.only)
    else:
        with np.load(a.folder / f"{a.layer}.npz") as f:
            labels = [np.load(a.folder / f"{name}.labels.npz")[a.layer] for name in a.found]
            picture(a.folder / f"{a.layer}_{a.on}.png", f[a.on], labels, 1 / float(f["aspect"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
