"""Places in z series of which a person has said if they show a spine: how good a network is with real recordings.

    python candidates.py read stacks_folder recording.bin [more.bin ...] [--um 0.27 0.54] [--processes 4]
    python candidates.py count folder answers.json [--networks more.onnx ... --stacks stacks_folder --marks marks_folder]

read: reads each z series as the 3D view of pyRIS does (checked and corrected; the recordings are only read) and keeps it as name.stack, for the other tools
here. --um: size of a pixel (x, y) for files that do not say it.

count: folder has candidates.json (the places) and the images they are in (name.npy); answers.json: {place: "yes", "no" or "unsure"}. The places were drawn by
lot from several kinds: all networks are sure of a spine, only one of them is, none is sure, and bright dots beside a dendrite that no network marks. How many
there were of each kind was kept, so that the answers count for all places and not only for those shown. "-again" behind the name of a place: it was shown a
second time, which tells how sure the person is. Printed for each network and several limits: the share of its marks that are right and the share of the spines
that it finds, with the range in which nine of ten repetitions with other places would lie. Places of which the person could not tell are left out, and counted.
--networks: others than those that the places were chosen with; what they give for the whole field is kept in marks_folder, as for again.py. Their marks at
places that were no candidates (beside a dendrite that the first networks do not see) are not judged.
New answers come from "Spine by me" on the page Quests.

Run it in the environment of pyRIS: uv run --extra spines python tools/deepd3/candidates.py ...
"""

import argparse
import json
import pickle
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

import again
import numpy as np
from scipy import ndimage

from pyris.engine.playback import open_movie
from pyris.engine.twophoton import spines, stackcheck, stacklook, zlayout, zstack

PX = 0.135  # µm, of the images that the networks get
LOW = 0.3  # less certain marks of a network are not looked at
NEAR_UM = 0.7  # marks of two networks that are not farther from each other are one place


# ---------------------------------------------------------------------- recordings
def read(path, um, folder=None):
    """The z series, corrected by what the check finds. folder: it is kept there, and taken from there the next time."""
    kept = folder and Path(folder) / f"{Path(path).stem}.stack"
    if kept and kept.exists():
        return pickle.loads(kept.read_bytes())
    movie = open_movie(path)
    layout = zlayout.layout_of(movie, um)
    if layout is None:
        raise SystemExit(f"{Path(path).name} is not a z series")
    found = stacklook.look([movie], layout)
    print(f"{Path(path).name}: {stackcheck.words(found, layout)[1]}", flush=True)
    stack = zstack.read_stack(movie, layout, shifts=found.shifts if found.moves else None, elsewhere=found.elsewhere, without=found.dark)
    if kept:
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.with_suffix(".part").write_bytes(pickle.dumps(stack))
        kept.with_suffix(".part").replace(kept)
    return stack


def read_all(a):
    with ProcessPoolExecutor(a.processes) as pool:
        for path, stack in zip(a.recordings, pool.map(partial(read, um=tuple(a.um), folder=a.out), a.recordings)):
            print(f"{Path(path).name}: {len(stack.images)} depths in {a.out}", flush=True)


def dots(images, dendrite, size):
    """Bright dots beside a dendrite: rows (depth, y, x), numbers of the voxels."""
    fine = ndimage.gaussian_filter(images, (0, 1.5, 1.5)) - ndimage.gaussian_filter(images, (0, 5, 5))
    noise = 1.4826 * np.median(np.abs(fine - np.median(fine, (1, 2), keepdims=True)), (1, 2), keepdims=True)
    top = (fine == ndimage.maximum_filter(fine, (3, 7, 7))) & (fine > 5 * noise)
    near = ndimage.maximum_filter(dendrite, (3, 1, 1))
    away = np.stack([ndimage.distance_transform_edt(~a, sampling=size[1:]) if a.any() else np.full(a.shape, np.inf) for a in near])
    return np.argwhere(top & (away > 0.2) & (away < 2.5))


# ---------------------------------------------------------------------- answers
def counts_for(some, told):
    """[weight of each] of places of one kind: so many each stands for, and what those stand for of which the person could not tell is shared among the others.
    told: whether the person could tell, for each."""
    each = np.array([p["stands_for"] for p in some], float) * told
    return each * (sum(p["stands_for"] for p in some) / max(each.sum(), 1e-9))


def by_limit(name, p, yes, weight):
    """Prints from several limits on how many of the marks are right, and how many of the spines are found. p: how sure of each place."""
    chance = np.vstack([np.ones(len(p)), np.random.default_rng(0).exponential(size=(2000, len(p)))]) * weight  # the first row: as they are
    for limit in np.arange(LOW, 0.95, 0.1):
        mine = p >= limit
        if mine.sum() < 5:
            break
        with np.errstate(divide="ignore", invalid="ignore"):
            right, finds = ((chance * (mine & yes)).sum(1) / (chance * m).sum(1) for m in (mine, yes))
        print(f"  {name} from {limit:.1f}: " + ", ".join(
            f"{word} {100 * v[0]:.0f} % ({100 * np.nanpercentile(v, 5):.0f} to {100 * np.nanpercentile(v, 95):.0f})" for word, v in (("right", right), ("finds", finds)))
            + f", {mine.sum()} places judged")


def ask_more(places, networks, stacks, marks):
    """Adds to each place what these networks say: their highest mark nearby."""
    for name in sorted({p["recording"] for p in places}):
        stack = pickle.loads((stacks / f"{name}.stack").read_bytes())
        images, size = spines.resampled(stack.images, stack.size_um, (PX, PX))
        for path in networks:
            found = again.marks(marks, name, path, images, size)
            for p in places:
                if p["recording"] == name:
                    off = np.hypot((found[:, 1] + 0.5) * again.FINE - p["y_um"], (found[:, 2] + 0.5) * again.FINE - p["x_um"])
                    p["p"].append(float(found[(np.abs(found[:, 0] - p["voxel"][0]) <= 1.5) & (off < NEAR_UM), 3].max(initial=0)))


def count(a):
    about = json.loads((a.out / "candidates.json").read_text(encoding="utf-8"))
    if a.networks:
        if not (a.stacks and a.marks):
            raise SystemExit("--networks needs --stacks and --marks")
        ask_more(about["places"], a.networks, a.stacks, a.marks)
        about["networks"] += [p.name for p in a.networks]
    answers = json.loads(a.answers.read_text(encoding="utf-8"))
    answers = {k: v["answer"] if isinstance(v, dict) else v for k, v in answers.items()}
    twice = [(answers[k[:-6]], v) for k, v in answers.items() if k.endswith("-again") and k[:-6] in answers]
    if twice:
        print(f"shown twice: {len(twice)}, the same answer {sum(x == y for x, y in twice)} times, spine and no spine {sum({x, y} == {'yes', 'no'} for x, y in twice)} times")
    places = [p for p in about["places"] if p["id"] in answers]
    print(f"{len(places)} places judged: " + ", ".join(f"{sum(answers[p['id']] == v for p in places)} {word}" for v, word in (("yes", "spines"), ("no", "none"), ("unsure", "cannot tell"))))
    for what in sorted({p["kind"] for p in places}):
        some = [answers[p["id"]] for p in places if p["kind"] == what]
        print(f"  {what}: {some.count('yes')} spines, {some.count('no')} none, {some.count('unsure')} cannot tell")
    for name in sorted({p["recording"] for p in places}):
        some = {what: [answers[p["id"]] for p in places if p["recording"] == name and p["kind"] == what] for what in about["kinds"][name]}
        print(f"  {name}: spines among " + ", ".join(f"{what} {v.count('yes')} of {len(v) - v.count('unsure')}" for what, v in some.items()))
    for title, part in (("all recordings", places), ("only the recordings for the test", [p for p in places if p["test"]])):
        cells = {}
        for p in part:
            cells.setdefault((p["recording"], p["kind"]), []).append(p)
        told = [(p, w) for some in cells.values() for p, w in zip(some, counts_for(some, np.array([answers[q["id"]] != "unsure" for q in some]))) if w]
        if len(told) < 10:
            continue
        yes, weight = np.array([answers[p["id"]] == "yes" for p, _ in told]), np.array([w for _, w in told])
        print(f"\n{title}, {len(told)} places")
        for i, name in enumerate(about["networks"]):
            by_limit(name, np.array([q["p"][i] for q, _ in told]), yes, weight)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parts = p.add_subparsers(required=True)
    c = parts.add_parser("read")
    c.add_argument("out", type=Path)
    c.add_argument("recordings", nargs="+")
    c.add_argument("--um", nargs=2, type=float, default=(0.0, 0.0))
    c.add_argument("--processes", type=int, default=4, help="so many recordings at the same time")
    c.set_defaults(do=read_all)
    c = parts.add_parser("count")
    c.add_argument("out", type=Path)
    c.add_argument("answers", type=Path)
    c.add_argument("--networks", nargs="+", type=Path, default=[])
    c.add_argument("--stacks", type=Path)
    c.add_argument("--marks", type=Path)
    c.set_defaults(do=count)
    a = p.parse_args()
    a.do(a)


if __name__ == "__main__":
    main()
