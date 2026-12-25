"""First labels, looked through by eye: above all those about which the program is not sure. For as long as no person has answered on the page Quests.

    python review.py sheets LABELS SHEETS --many 120        so many of each setup, by chance, of all places in turn. --what cells: labels, to check them
    python review.py take LABELS SHEETS --by NAME           with SHEETS/answers.txt: a line for each number, "12 y" (a cell), "13 n" (none) or "14 ?"

On the sheets, from left to right: the mean image around it, the brightest moment, the activity, and the mean again with the outline. The answers go into the
file of the program (<question>.program.npz of firstlabels.py): what is a cell is learned as one, what is none as background, the rest stays left out. The
answer of a person counts more in any case. SHEETS holds images of the recordings: keep it out of the repository.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from blind import pages
from training import PROGRAM, read

CELL, NONE, DOUBTFUL = 1, 0, -2  # as the page Quests writes them, and firstlabels.py
WHAT = {"doubtful": DOUBTFUL, "cells": CELL, "none": NONE}
ANSWERS = {"y": CELL, "n": NONE, "?": DOUBTFUL}


def _files(labels: Path, name: str) -> tuple[Path, Path]:
    return labels / f"{name}.npz", labels / f"{name}.{PROGRAM}.npz"


def sheets(labels: Path, out: Path, many: int, what: str) -> dict:
    """Gives how many there are of each setup, and how many are shown."""
    rng, some, total, marks = np.random.default_rng(0), [], {}, {}
    examples = [e for e in read(labels)[0] if _files(labels, e.name)[1].is_file()]
    for setup in sorted({e.setup for e in examples}):
        places = {}
        for e in (e for e in examples if e.setup == setup):
            with np.load(_files(labels, e.name)[0]) as q, np.load(_files(labels, e.name)[1]) as a:
                marks[e.name] = q["marks"].astype(np.int32)
                places.setdefault(e.recording, []).extend((e, int(k)) for k in np.flatnonzero(a["said"] == WHAT[what]) + 1)
        places = [[one[k] for k in rng.permutation(len(one))] for one in places.values() if one]
        here = [one[k] for k in range(max(map(len, places), default=0)) for one in places if k < len(one)][:many]
        total[setup] = {"all": sum(map(len, places)), "shown": len(here)}
        some += here
    some = [some[k] for k in rng.permutation(len(some))]
    pages(out, [(e, marks[e.name], k) for e, k in some], [{"question": e.name, "mark": k} for e, k in some])
    return total


def take(labels: Path, folder: Path, by: str) -> dict:
    """Gives how many were cells, none, or stay doubtful."""
    key, given, n = json.loads((folder / "key.json").read_text(encoding="utf-8")), {}, dict.fromkeys(ANSWERS, 0)
    for line in (folder / "answers.txt").read_text(encoding="utf-8").splitlines():
        if line.strip():
            number, answer = line.split()
            one = key[number]
            given.setdefault(one["question"], {})[one["mark"]] = ANSWERS[answer.lower()]
            n[answer.lower()] += 1
    for name, some in given.items():
        question, answer = _files(labels, name)
        with np.load(question) as q, np.load(answer) as a:
            marks, before = q["marks"], {k: a[k] for k in a.files}
        said = before["said"].copy()
        said[[k - 1 for k in some]] = list(some.values())
        numbers = np.r_[NONE, said][marks]
        part = answer.with_suffix(".part")
        with open(part, "wb") as f:
            np.savez_compressed(f, **{**before, "said": said, "marks": np.where((marks > 0) & (numbers == CELL), marks, 0).astype(np.int32),
                                      "left_out": (marks > 0) & (numbers == DOUBTFUL), "by": f"{PROGRAM}, {by}"})
        part.replace(answer)
    return n


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="do", required=True)
    a = sub.add_parser("sheets")
    a.add_argument("labels", type=Path)
    a.add_argument("sheets", type=Path)
    a.add_argument("--many", type=int, default=120, help="of each setup")
    a.add_argument("--what", choices=tuple(WHAT), default="doubtful")
    a = sub.add_parser("take")
    a.add_argument("labels", type=Path)
    a.add_argument("sheets", type=Path)
    a.add_argument("--by", required=True, help="who has looked")
    a = p.parse_args()
    print(json.dumps(sheets(a.labels, a.sheets, a.many, a.what) if a.do == "sheets" else take(a.labels, a.sheets, a.by), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
