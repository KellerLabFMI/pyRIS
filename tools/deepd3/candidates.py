"""Spines that a person judges one by one: how good a network is with real recordings, and places for its further training.

    python candidates.py read stacks_folder recording.bin [more.bin ...] [--um 0.27 0.54] [--processes 4]
    python candidates.py choose out_folder recording.bin [more.bin ...] --networks one.onnx [other.onnx] [--um 0.27 0.54] [--count 150]
                                [--test name [name ...]] [--squares 3] [--stacks stacks_folder] [--dendrites other.onnx]
    python candidates.py count out_folder answers.json [--networks more.onnx ... --stacks stacks_folder --marks marks_folder]

choose: reads each z series as the 3D view of pyRIS does (checked and corrected; the recordings are only read), asks the networks, and draws places by
lot. In every recording they come from several kinds: all networks are sure of a spine, only one of them is, none is sure, and bright dots beside a
dendrite that no network marks. How many there are of each kind is kept, so that the answers count for all places and not only for those shown.
--um: size of a pixel (x, y) for files that do not say it. --test: recordings that are never used for training get a third of the places.
--squares: the networks look only at so many squares of 60 µm of each recording, chosen by lot: a whole field takes them many minutes.
--stacks: where read has put the z series, or where they are put now.
--dendrites: a network whose dendrites count too, beside those of the networks: a spine is looked for only near a dendrite.
Written: page.html with the images, but without a word on where they are from and what the networks say; candidates.json, which knows it.

page.html works as a file in a browser, which saves answers.json, and as a private page of claude.ai with a database (collection "answers").
One place in ten comes a second time, as in a mirror: that tells how sure a person is.

count: for each network and several limits, the share of its marks that are right and the share of the spines that it finds, with the range in which nine
of ten repetitions with other places would lie. Places of which the person cannot tell are left out, and counted. --networks: others than those that
the places were chosen with; what they give for the whole field is kept in marks_folder, as for again.py. Their marks at places that were no
candidates (beside a dendrite that the first networks do not see) are not judged.

Run it in the environment of pyRIS: uv run --extra spines python tools/deepd3/candidates.py ...
"""

import argparse
import base64
import json
import pickle
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

import again
import numpy as np
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QImage
from scipy import ndimage

from pyris.engine.playback import open_movie
from pyris.engine.twophoton import spines, stackcheck, stacklook, zlayout, zstack

PX = 0.135  # µm, of the images that the networks get
LOW = 0.3  # less certain marks of a network are not looked at
NEAR_UM = 0.7  # marks of two networks that are not farther from each other are one place
SQUARE_UM = 60.0
CROP_UM, WIDE_UM, SEEN = 10.0, 30.0, 240  # what is shown, and with how many pixels
KINDS = {"sure": 0.55, "unsure": 0.25, "dot": 0.20}  # shares of the places


# ---------------------------------------------------------------------- places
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


def squares(shape, count, rng):
    """Slices of (y, x): the whole field, or some squares of it that do not overlap."""
    side = int(SQUARE_UM / PX)
    rows, cols = (max(1, n // side) for n in shape)
    if not count or count >= rows * cols:
        return [(slice(0, shape[0]), slice(0, shape[1]))]
    y0, x0 = (int(rng.integers(0, max(1, n - m * side + 1))) for n, m in zip(shape, (rows, cols)))
    return [(slice(y0 + k // cols * side, y0 + (k // cols + 1) * side), slice(x0 + k % cols * side, x0 + (k % cols + 1) * side)) for k in rng.permutation(rows * cols)[:count]]


def dots(images, dendrite, size):
    """Bright dots beside a dendrite: rows (depth, y, x), numbers of the voxels."""
    fine = ndimage.gaussian_filter(images, (0, 1.5, 1.5)) - ndimage.gaussian_filter(images, (0, 5, 5))
    noise = 1.4826 * np.median(np.abs(fine - np.median(fine, (1, 2), keepdims=True)), (1, 2), keepdims=True)
    top = (fine == ndimage.maximum_filter(fine, (3, 7, 7))) & (fine > 5 * noise)
    near = ndimage.maximum_filter(dendrite, (3, 1, 1))
    away = np.stack([ndimage.distance_transform_edt(~a, sampling=size[1:]) if a.any() else np.full(a.shape, np.inf) for a in near])
    return np.argwhere(top & (away > 0.2) & (away < 2.5))


def places_in(images, size, networks, more=None, say=print):
    """[(depth, y, x) as numbers of voxels, probability of each network (0: not a spine for it)] of all places, and of dots that no network marks.
    more: a network whose dendrites count too."""
    places, dendrite = [], np.zeros(images.shape, bool)
    also = np.stack([planes[0] for planes in more.planes(images, size[0])]) if more else np.zeros(1, np.uint8)
    near = NEAR_UM / PX
    for i, network in enumerate(networks):
        got = [np.empty(images.shape, np.uint8) for _ in range(2)]
        for k, planes in enumerate(network.planes(images, size[0])):
            for a, p in zip(got, planes):
                a[k] = p
        found = spines.find(np.maximum(got[0], also), got[1], images, size, np.arange(len(images)), spines.Settings(spine_peak=LOW))
        dendrite |= found.dendrite_labels > 0
        say(f"  {network.path.name}: {len(found.spines)} places with at least {LOW}")
        mine = []
        for s in sorted(found.spines, key=lambda s: -s.probability):
            at = np.array([s.z_um, s.y_um / size[1] - 0.5, s.x_um / size[2] - 0.5])  # z: counted in depths here
            same = [p for p in places if p["p"][i] == 0 and abs(p["at"][0] - at[0]) <= 1.5 and np.hypot(*(p["at"][1:] - at[1:])) < near]
            if same:
                min(same, key=lambda p: np.hypot(*(p["at"][1:] - at[1:])))["p"][i] = s.probability
            else:
                mine.append({"at": at, "p": [0.0] * i + [s.probability] + [0.0] * (len(networks) - i - 1)})
        places += mine
    taken = np.array([p["at"] for p in places]).reshape(-1, 3)
    others = [d for d in dots(images, dendrite, size).astype(float)
              if not ((np.abs(taken[:, 0] - d[0]) <= 1.5) & (np.hypot(taken[:, 1] - d[1], taken[:, 2] - d[2]) < near)).any()]
    return places + [{"at": d, "p": [0.0] * len(networks)} for d in others]


def kind(place, sure):
    """dot, unsure, or which of the networks are sure: sure 1, sure 2, sure 1 2"""
    if not any(place["p"]):
        return "dot"
    who = [str(i + 1) for i, (p, limit) in enumerate(zip(place["p"], sure)) if p >= limit]
    return " ".join(["sure", *who]) if who else "unsure"


def drawn(places, count, rng):
    """count places by lot, of each kind its share; what a kind lacks goes to the others. Each gets `stands_for`: so many places of its kind."""
    groups = {}
    for p in places:
        groups.setdefault(p["kind"], []).append(p)
    many = sum(k.startswith("sure") for k in groups)
    share = {k: KINDS[k.split()[0]] / (many if k.startswith("sure") else 1) for k in groups}
    take = dict.fromkeys(groups, 0)
    for _ in range(min(count, len(places))):  # one by one to the kind that is most behind
        k = min((k for k in groups if take[k] < len(groups[k])), key=lambda k: (take[k] + 0.5) / share[k])
        take[k] += 1
    out = []
    for k, some in groups.items():
        for i in rng.permutation(len(some))[:take[k]]:
            out.append({**some[i], "stands_for": len(some) / take[k]})
    return out


# ---------------------------------------------------------------------- page
def cut(plane, y, x, um):
    """A square around a place, with SEEN x SEEN pixels."""
    at = (np.arange(SEEN) + 0.5) / SEEN * um / PX - um / PX / 2
    return ndimage.map_coordinates(plane, np.meshgrid(y + at, x + at, indexing="ij"), order=1 if um > CROP_UM else 3, mode="constant", cval=float(np.median(plane)))


def picture(images, at, more=lambda low, high: ()):
    """This depth, the one above, the one below, and this one in a wider view, side by side, as a JPEG in text. The same brightness in all.
    more: gets what is black and what is white in them, and gives further squares with 0 as black and 1 as white."""
    k, (y, x) = int(round(at[0])), at[1:]
    parts = [cut(images[int(np.clip(n, 0, len(images) - 1))], y, x, um) for n, um in ((k, CROP_UM), (k - 1, CROP_UM), (k + 1, CROP_UM), (k, WIDE_UM))]
    low, high = np.percentile(parts[3], 2), max(np.percentile(p, 99.8) for p in parts[:3])
    grey = np.clip(np.concatenate([(np.concatenate(parts, 1) - low) / max(high - low, 1e-6), *more(low, high)], 1), 0, 1) ** 0.8
    grey = np.ascontiguousarray((255 * grey).astype(np.uint8))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not QImage(grey.data, grey.shape[1], grey.shape[0], grey.shape[1], QImage.Format.Format_Grayscale8).save(buffer, "JPG", 88):
        raise RuntimeError("The picture could not be made")
    return "data:image/jpeg;base64," + base64.b64encode(bytes(data)).decode()


def choose(a):
    a.out.mkdir(parents=True, exist_ok=True)
    if (a.out / "candidates.json").exists():
        raise SystemExit(f"{a.out} already has candidates.json: take another folder, the answers belong to it")
    networks, more = [spines.Network(p) for p in a.networks], a.dendrites and spines.Network(a.dendrites)
    sure = a.sure + [a.sure[-1]] * (len(networks) - len(a.sure))
    rng = np.random.default_rng(a.seed)
    names = [Path(p).stem for p in a.recordings]
    test = [any(part in n for part in a.test) for n in names]
    share = [a.count / 3 / sum(test) if t else a.count * (2 / 3 if any(test) else 1) / max(1, len(test) - sum(test)) for t in test]
    chosen, all_kinds = [], {}
    for path, name, is_test, n in zip(a.recordings, names, test, share):
        print(name, flush=True)
        stack = read(path, tuple(a.um), a.stacks)
        images, size = spines.resampled(stack.images, stack.size_um, (PX, PX))
        places = [{**p, "at": p["at"] + (0, y.start, x.start)} for y, x in squares(images.shape[1:], a.squares, rng) for p in places_in(images[:, y, x], size, networks, more)]
        edge = np.array([1.0, 1.0]) if stack.shifts is None else 1 + np.abs(stack.shifts).max(0) * stack.size_um[1:]  # µm: there not every depth has an image
        inside = [p for p in places if all(e / d < v < m - e / d for v, e, d, m in zip(p["at"][1:], edge, size[1:], images.shape[1:]))]
        for p in inside:
            p["kind"] = kind(p, sure)
        kinds = {k: sum(p["kind"] == k for p in inside) for k in sorted({p["kind"] for p in inside})}
        all_kinds[name] = kinds
        print("  places of each kind:", kinds, flush=True)
        for p in drawn(inside, int(round(n)), rng):
            chosen.append({"recording": name, "test": is_test, "kind": p["kind"], "stands_for": p["stands_for"], "p": [round(float(v), 3) for v in p["p"]],
                           "voxel": [round(float(v), 2) for v in p["at"]], "z_um": float(stack.z_um[int(round(p["at"][0]))]), "y_um": round((p["at"][1] + 0.5) * size[1], 2),
                           "x_um": round((p["at"][2] + 0.5) * size[2], 2), "picture": picture(images, p["at"])})
        np.save(a.out / f"{name}.npy", images.astype(np.float16) if np.abs(images).max() < 6e4 else images)  # for training at these places
    written(a.out, chosen, {"networks": [Path(p).name for p in a.networks], "sure": sure, "um_per_px": PX, "kinds": all_kinds}, len(chosen) // 10, rng)


def written(out, chosen, about, twice, rng, letter="p"):
    """The page and candidates.json. chosen: places, each with its `picture`. twice: so many come a second time. letter: of their numbers on the page.
    If a place has a `turn`, the direction of its dendrite in degrees, four views from the side follow in its picture (upright.py)."""
    order = rng.permutation(len(chosen))
    pictures = {}
    for number, i in enumerate(order, 1):
        chosen[i]["id"] = f"{letter}{number:03d}"
        pictures[chosen[i]["id"]] = chosen[i].pop("picture")
    shown = sorted(pictures)
    again = [str(v) for v in rng.permutation(shown[:len(shown) * 2 // 3])[:twice]]
    for one in again:  # far from the first time
        first = shown.index(one)
        shown.insert(int(rng.integers(min(first + 30, len(shown)), len(shown) + 1)), one + "-again")
    page = (Path(__file__).parent / "judge.html").read_text(encoding="utf-8")
    page = page.replace("{}/*PICTURES*/", json.dumps(pictures)).replace("[]/*ORDER*/", json.dumps(shown))
    page = page.replace("{}/*TURNS*/", json.dumps({c["id"]: round(c["turn"]) for c in chosen if "turn" in c}))
    (out / "page.html").write_text(page, encoding="utf-8")
    (out / "candidates.json").write_text(json.dumps({**about, "places": sorted(chosen, key=lambda c: c["id"])}, indent=1), encoding="utf-8")
    print(f"{len(chosen)} places, {len(again)} of them twice: {out / 'page.html'}")


def counts_for(some, told):
    """[weight of each] of places of one kind: so many each stands for, and what those stand for of which the person could not tell is shared among the others.
    told: whether the person could tell, for each."""
    each = np.array([p["stands_for"] for p in some], float) * told
    return each * (sum(p["stands_for"] for p in some) / max(each.sum(), 1e-9))


# ---------------------------------------------------------------------- answers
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
    c = parts.add_parser("choose")
    c.add_argument("out", type=Path)
    c.add_argument("recordings", nargs="+", help=".bin of one channel each")
    c.add_argument("--networks", nargs="+", type=Path, required=True)
    c.add_argument("--dendrites", type=Path, help="a network whose dendrites count too")
    c.add_argument("--sure", nargs="+", type=float, default=[0.6], help="from this probability on a network is sure, for each of them")
    c.add_argument("--um", nargs=2, type=float, default=(0.0, 0.0))
    c.add_argument("--count", type=int, default=150)
    c.add_argument("--squares", type=int, default=0, help="0: the whole field")
    c.add_argument("--stacks", type=Path)
    c.add_argument("--test", nargs="*", default=[], help="parts of the names of recordings that are not used for training")
    c.add_argument("--seed", type=int, default=1)
    c.set_defaults(do=choose)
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
