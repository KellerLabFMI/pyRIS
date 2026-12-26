"""How large are spines of each shape in the cortex? Gives the sizes that stand below the drawings in "Spine by me" (src/pyris/engine/quests/shapes.py).

    uv run python tools/quests/cortex_spines.py [--out spines.csv] [--first 200]

The spines are surfaces that people outlined in electron microscopy of the somatosensory cortex of a mouse (Kasthuri et al. 2015,
doi.org/10.1016/j.cell.2015.06.054; about 80 MB). Which outlines are spines is the list of Ofer et al. 2021 (doi.org/10.1002/dneu.22829). Nobody has said which shape each
has: usual rules decide (`shape_of`). Outlines that somebody marked as cut, unsure or incomplete are left out.

    length     along the middle of the spine, from the dendrite to the tip
    neck       from the dendrite to where the width is half way between the narrowest and the widest place
    head       µm, diameter of a ball with the volume of the spine without its neck
    volume, surface

Against the sizes that Ofer et al. give for 12 of the spines, the median of the ratios is: volume 1.02, surface 0.90, length 1.03, neck length 0.98, volume of the
head 1.00. The width of the neck comes out 1.9 times theirs, so it is not shown in pyRIS.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import struct
import urllib.request
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import scipy.sparse as sp
from scipy.sparse import csgraph

MESHES = "https://storage.googleapis.com/neuroglancer-public-data/kasthuri2011/ground_truth/mesh/"
NAMES = ("https://raw.githubusercontent.com/NTCColumbia/Ultrastructural-analysis-of-dendritic-spine-head-and-neck-/HEAD/"
         "Kasthuri-Unimodal_tests_rotate.txt")
NOT_WHOLE = re.compile("cut|out|lost|cont|unsure|shaft|glia|synapse|mito|neck|head|none|gray", re.I)
STEP = 0.04  # µm along the spine
NECK, HEAD, NO_HEAD, LONG = 0.25, 0.6, 1.5, 3.0  # µm shortest neck, µm smallest head of a mushroom, widest place / neck, length / widest place
SIZES = ("length", "neck", "head", "volume", "surface")


def shape_of(m: dict) -> str:
    if m["widest"] / m["neck_width"] < NO_HEAD and m["length"] / m["widest"] > LONG:
        return "filopodium"
    return "stubby" if m["neck"] < NECK else "mushroom" if m["head"] >= HEAD else "thin"


def get(url: str) -> bytes:
    for last in (False, False, True):
        try:
            with urllib.request.urlopen(url, timeout=30) as f:
                return f.read()
        except OSError:
            if last:
                raise
    return b""


def surface(number: int) -> tuple[np.ndarray, np.ndarray]:
    """Corners [n, xyz] in µm and triangles [n, 3] of one outlined piece."""
    corners, triangles, n = [], [], 0
    for part in json.loads(get(f"{MESHES}{number}:0"))["fragments"]:
        data = get(MESHES + part)
        count, = struct.unpack("<I", data[:4])
        corners.append(np.frombuffer(data, "<f4", 3 * count, 4).reshape(-1, 3) / 1000)
        triangles.append(np.frombuffer(data, "<u4", -1, 4 + 12 * count).reshape(-1, 3).astype(int) + n)
        n += count
    corners, same = np.unique(np.round(np.vstack(corners), 4), axis=0, return_inverse=True)
    t = same.reshape(-1)[np.vstack(triangles)]
    return corners, t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]


def measure(v: np.ndarray, t: np.ndarray, smooth: int = 2) -> dict | None:
    n, edges = len(v), np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    joined = sp.coo_matrix((np.ones(len(edges)), edges.T), (n, n)).tocsr()
    joined = ((joined + joined.T) > 0).astype(float)
    pieces, piece = csgraph.connected_components(joined, False)
    if pieces > 1:  # the largest, if it is nearly everything
        keep = piece == np.bincount(piece).argmax()
        return measure(v[keep], (np.cumsum(keep) - 1)[t[keep[t].all(1)]], smooth) if keep.mean() >= 0.85 else None
    v = v - v.mean(0)
    volume = abs(np.einsum("ij,ij", v[t[:, 0]], np.cross(v[t[:, 1]], v[t[:, 2]]))) / 6
    near = sp.diags(1 / np.asarray(joined.sum(1)).ravel()) @ joined
    for _ in range(smooth):  # the slices make steps
        v = 0.5 * v + 0.5 * (near @ v)
    areas = np.linalg.norm(np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]]), axis=1) / 2
    of = np.bincount(t.ravel(), np.repeat(areas / 3, 3), n)
    c = joined.tocoo()
    along = sp.csr_matrix((np.linalg.norm(v[c.row] - v[c.col], axis=1) + 1e-9, (c.row, c.col)), (n, n))

    def widths(far):
        """The middle of each slice at this distance from one end, and its width."""
        k = (far / STEP).astype(int)
        many = k.max() + 1
        w = np.bincount(k, of, many) + 1e-12
        middle = np.stack([np.bincount(k, of * v[:, i], many) / w for i in range(3)], 1)
        return middle, 2 * np.bincount(k, of * np.linalg.norm(v - middle[k], axis=1), many) / w
    one = csgraph.dijkstra(along, indices=int(np.argmax(csgraph.dijkstra(along, indices=0))))
    other = csgraph.dijkstra(along, indices=int(np.argmax(one)))
    middle, wide = widths(one)
    third = max(1, len(wide) // 3)
    if wide[:third].mean() > wide[-third:].mean():  # from the dendrite, where it is narrower
        middle, wide = widths(other)
    if len(middle) < 5:
        return None
    soft = np.array([1, 2, 1]) / 4
    line = np.vstack([middle[0], np.stack([np.convolve(middle[:, i], soft, "valid") for i in range(3)], 1), middle[-1]])
    at = np.r_[0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))]
    wide = np.convolve(np.pad(wide, 1, "edge"), soft, "valid")
    top = int(wide.argmax())
    first = min(2, top)
    low = first + int(wide[first:top + 1].argmin())
    ends = top
    while ends > low and wide[ends] > (wide[low] + wide[top]) / 2:
        ends -= 1
    neck, neck_width = at[ends] if top > first else 0.0, float(np.median(wide[first:ends + 1]))
    rest = max(volume - np.pi / 4 * neck_width ** 2 * neck, 1e-4)
    return {"length": at[-1], "neck": neck, "head": (6 * rest / np.pi) ** (1 / 3), "volume": volume, "surface": areas.sum(), "neck_width": neck_width, "widest": wide[top]}


def one(name: str) -> dict | None:
    try:
        m = measure(*surface(int(name.split("__")[1].split("_")[0])))
    except (OSError, ValueError, IndexError):  # a few have no surface
        return None
    return m and {"name": name, "shape": shape_of(m), **m}


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("--out", help="a .csv with every spine")
    a.add_argument("--first", type=int, help="only so many, for a trial")
    a = a.parse_args()
    names = [line.split()[0] for line in get(NAMES).decode().splitlines() if line.strip()]
    names = [n for n in names if not NOT_WHOLE.search(n.split("__", 1)[1])][:a.first]
    with ProcessPoolExecutor(16) as pool:  # mostly they wait for the network
        found = [m for m in pool.map(one, names, chunksize=8) if m and m["volume"] > 0.003]
    print(f"{len(found)} of {len(names)} spines measured. Median (and the range of the middle half), µm, µm², µm³")
    for shape in ("stubby", "thin", "mushroom", "filopodium"):
        these = [m for m in found if m["shape"] == shape]
        print(f"{shape} ({len(these)})")
        for size in SIZES if these else ():
            low, middle, high = np.percentile([m[size] for m in these], (25, 50, 75))
            print(f"    {size:8} {middle:.2f} ({low:.2f} to {high:.2f})")
    if a.out:
        with open(a.out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, found[0])
            w.writeheader()
            w.writerows({k: f"{v:.4f}" if isinstance(v, float) else v for k, v in m.items()} for m in found)


if __name__ == "__main__":
    main()
