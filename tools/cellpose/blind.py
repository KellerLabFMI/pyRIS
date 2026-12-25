"""Which of two networks is right where they differ? Sheets with cells that only one of them finds, mixed, so that nobody knows which one it was.

    python blind.py LABELS NEW_FOLDER SHEETS        after python training.py LABELS OLD.onnx NEW_FOLDER

They are cells at the places with which the new network was not trained. For each one, from left to right: the mean image around it, the brightest moment, the
activity, and the mean again with the outline that was found. Write down for each number whether it is a cell, and only then look into key.json: it says
which network found it. Labels that a program has made cannot answer this, for they come from the searches that are compared here.
SHEETS holds images of the recordings: keep it out of the repository.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from compare import COLOURS, write_png
from training import FOUND, read

ALONE = 0.2  # the other network has nothing that covers more of the cell than this, of all that is in either
WIDE, PANEL, GAP = 3.0, 150, 10  # what is shown around a cell, in diameters; its size on the sheet, in pixels
ACROSS, DOWN = 2, 6  # cells on a sheet
DIGITS = (31599, 11415, 29671, 29647, 23497, 31183, 31215, 29257, 31727, 31695)  # 3 x 5 pixels each


def alone(one: np.ndarray, two: np.ndarray) -> list[int]:
    """Numbers of the cells in the first image that are not in the second."""
    n, m = int(one.max()) + 1, int(two.max()) + 1
    both = np.bincount(one.ravel().astype(int) * m + two.ravel(), minlength=n * m).reshape(n, m).astype(float)
    share = both / np.maximum(both.sum(1, keepdims=True) + both.sum(0, keepdims=True) - both, 1)
    share[:, 0] = 0
    return [k for k in range(1, n) if both[k].any() and share[k].max() < ALONE]


def around(image: np.ndarray, middle, um, across: float, light: bool = True) -> np.ndarray:
    """PANEL x PANEL pixels, square ones, with the cell in the middle. light: from the dark to the bright of what is shown."""
    at = (np.arange(PANEL) + 0.5) / PANEL - 0.5
    rows, cols = (np.clip(np.floor(c + at * WIDE * across / d).astype(int), 0, n - 1) for c, d, n in zip(middle, um, image.shape))
    out = image[np.ix_(rows, cols)]
    if light:
        low, high = np.percentile(out, (1, 99.7))
        out = np.clip((out - low) / max(high - low, 1e-9), 0, 1)
    return out


def number(k: int) -> np.ndarray:
    return np.kron(np.hstack([np.pad([[DIGITS[int(d)] >> (14 - 3 * y - x) & 1 for x in range(3)] for y in range(5)], 1) for d in str(k)]), np.ones((3, 3), int)) > 0


def shown(e, labels: np.ndarray, which: int) -> np.ndarray:
    cell = labels == which
    middle = np.argwhere(cell).mean(0) + 0.5
    grey = [around(np.zeros_like(e.mean) if a is None else a, middle, e.um, e.diameter) for a in (e.mean, e.highest, e.activity, e.mean)]
    out = np.repeat((255 * np.hstack(grey)).astype(np.uint8)[..., None], 3, 2)
    inside = around(cell, middle, e.um, e.diameter, light=False)
    edge = np.zeros_like(inside)
    edge[1:] |= inside[1:] != inside[:-1]
    edge[:, 1:] |= inside[:, 1:] != inside[:, :-1]
    out[:, 3 * PANEL:][edge] = COLOURS[0]
    return out


def pages(out: Path, some: list[tuple], key: list[dict]) -> None:
    """some: (example, labels, number of the cell) for each place on the sheets, in this order. key: what is known about each, for key.json."""
    out.mkdir(parents=True, exist_ok=True)
    each = ACROSS * DOWN
    for sheet in range(0, len(some), each):
        page = np.zeros((DOWN * (PANEL + GAP), ACROSS * (4 * PANEL + GAP), 3), np.uint8)
        for k, one in enumerate(some[sheet:sheet + each]):
            y, x = k // ACROSS * (PANEL + GAP), k % ACROSS * (4 * PANEL + GAP)
            page[y:y + PANEL, x:x + 4 * PANEL] = shown(*one)
            digits = number(sheet + k + 1)
            page[y:y + digits.shape[0], x:x + digits.shape[1]] = np.where(digits[..., None], 255, 0)
        write_png(out / f"sheet{sheet // each + 1}.png", page)
    (out / "key.json").write_text(json.dumps(dict(enumerate(key, 1)), indent=1), encoding="utf-8")


def sheets(labels: Path, new: Path, out: Path, many: int) -> dict:
    """So many cells of each network and setup, by chance. Gives how many there are."""
    examples, rng = {e.name: e for e in read(labels)[0]}, np.random.default_rng(0)
    with np.load(new / FOUND) as f:
        found = {which: {k.partition(" ")[2]: f[k] for k in f.files if k.startswith(which)} for which in ("old", "new")}
    some, total = [], {}
    for which, other in (("old", "new"), ("new", "old")):
        for setup in sorted({examples[name].setup for name in found[which]}):
            here = [(name, k) for name in sorted(found[which]) if examples[name].setup == setup for k in alone(found[which][name], found[other][name])]
            total[f"{which} {setup}".strip()] = {"alone": len(here), "all": sum(len(np.unique(v)) - 1 for name, v in found[which].items() if examples[name].setup == setup)}
            some += [(which, *here[k]) for k in rng.permutation(len(here))[:many]]
    some = [some[k] for k in rng.permutation(len(some))]
    pages(out, [(examples[name], found[which][name], cell) for which, name, cell in some],
          [{"network": which, "setup": examples[name].setup, "image": name, "number": int(cell)} for which, name, cell in some])
    return total


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("labels", type=Path)
    p.add_argument("new", type=Path)
    p.add_argument("sheets", type=Path)
    p.add_argument("--many", type=int, default=24, help="cells of each network and setup")
    a = p.parse_args()
    print(json.dumps(sheets(a.labels, a.new, a.sheets, a.many), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
