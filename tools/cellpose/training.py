"""Trains a network, which finds cells, further with what people have labelled in pyRIS.

    train(labels, old, new, say)        called by the program that trains all networks

labels: a folder with questions, <question>.npz, and answers, <question>.<person>.npz, also in folders within it
    question    image [picture, line, pixel], kinds (names of the pictures: mean, activity, max), um (line, pixel; 0: not known), aspect (then: width / height of a
                pixel), recording, place (optional: recordings of the same cells have the same name here, and are never on both sides of the comparison)
    answer      marks (numbers of the cells, 0: none), whole (no cell is missing), left_out (places where the person could not tell)
<question>.program.npz is an answer of firstlabels.py: it counts as long as no person has answered
old: the .onnx file of the network that is in use, with its .pth beside it (export_model.py); new: folder for the new one, network.onnx and network.pth

One of five places of each setup is never trained with. On these the old and the new network are compared, by the same code with which pyRIS finds cells.
It needs Cellpose 3, onnx, onnxruntime and onnxscript; a graphics card is used if there is one. By hand:

    python training.py LABELS OLD.onnx NEW_FOLDER [--turns 4] [--at-once]

With --turns, each place is once kept apart, in so many trainings, and the network that stays then learns from all of them (--all: only this last one).
Afterwards blind.py shows where the old and the new network differ. With --at-once the new network sees the mean, the activity and the maximum together, and not one after the other; what is trained
further from such a network stays like this.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import ndimage

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "src")]

from export_model import export, network_of

from pyris.engine.twophoton import cells

UNKNOWN = 2  # beside 0, no cell, and 1, a cell
FEWEST = 5  # cells in an image, from which its own size of a cell is taken
BATCH, EPOCH, CUT = 8, 200, 224  # images, and their size in pixels; at most so many are cut out in an epoch
PROGRAM = "program"  # instead of the name of a person
FOUND = "found.npz"  # beside the new network: what both networks find where they are compared (blind.py)
SEEN = {"mean": 0.0, "activity": 0.8, "max": 0.6}  # by so many standard deviations of what is around it a cell is brighter that can be seen in this image
FIRST = (0.5, 0.25, 0.25)  # a network that sees mean, activity and maximum at once begins with so much of each of them
MISSING = 0.1  # so often it sees no activity, or no maximum, because there is none in some recordings
THREADS = 4  # for one image
SAME = 0.5  # two outlines are one cell if they have so much in common, of all that is in either


@dataclass
class Example:
    name: str
    recording: str  # or place
    mean: np.ndarray
    activity: np.ndarray | None
    highest: np.ndarray | None
    um: tuple
    marks: np.ndarray
    whole: bool
    left_out: np.ndarray
    setup: str = ""
    diameter: float = 0.0


def read(folder) -> tuple[list[Example], list[float]]:
    """(all questions with an answer, how well two people agree where there are two answers). The newest answer of a person counts."""
    out, agree = [], []
    for path in sorted(Path(folder).rglob("*.npz")):
        answers = sorted((p for p in path.parent.glob(f"{path.stem}.*.npz") if p != path), key=lambda p: p.stat().st_mtime)
        answers = [p for p in answers if p.suffixes[-2] != f".{PROGRAM}"] or answers
        if not answers:
            continue
        with np.load(path, allow_pickle=False) as q:
            if "image" not in q:
                continue
            pictures = dict(zip(map(str, q["kinds"]), q["image"]))
            um, recording = tuple(float(v) for v in q["um"]), next((str(q[k]) for k in ("place", "recording") if k in q and str(q[k])), path.stem)
            um = um if min(um) > 0 else (1 / float(q["aspect"]) if "aspect" in q else 1.0, 1.0)
            setup = str(q["setup"]) if "setup" in q else ""
            recording = f"{setup}/{recording}" if setup else recording  # two setups may have the same names
        if "mean" not in pictures:
            continue
        given = []
        for p in answers:
            with np.load(p, allow_pickle=False) as a:
                marks = a["marks"].astype(np.int32)
                given.append((marks, bool(a["whole"]) if "whole" in a else False, a["left_out"].astype(bool) if "left_out" in a else np.zeros(marks.shape, bool)))
        if len(given) > 1:
            agree.append(compared(given[-2][0], given[-1][0], given[-2][2] | given[-1][2])["f1"])
        marks, whole, left_out = given[-1]
        if marks.shape != pictures["mean"].shape or not (whole or marks.any()):
            continue
        out.append(Example(path.relative_to(folder).with_suffix("").as_posix(), recording, pictures["mean"], pictures.get("activity"), pictures.get("max"), um, marks, whole, left_out, setup))
    sizes = {id(e): 2 * np.sqrt(np.bincount(e.marks.ravel())[1:] * e.um[0] * e.um[1] / np.pi) for e in out}
    for e in out:
        own = sizes[id(e)][sizes[id(e)] > 0]
        like = np.concatenate([own] if len(own) >= FEWEST else [s[s > 0] for o in out if o.um == e.um for s in [sizes[id(o)]]])
        e.diameter = float(np.median(like)) if len(like) else 0.0
    return [e for e in out if e.diameter > 0], agree


def compared(found: np.ndarray, marks: np.ndarray, left_out: np.ndarray) -> dict:
    """Cells found, missed and found where there is none; f1: 1 if all is right. A cell that is mostly at a place that is left out does not count."""
    def counting(labels):
        n = np.bincount(labels.ravel(), minlength=labels.max() + 1)
        outside = np.bincount(labels[~left_out], minlength=len(n))
        ok = outside > n / 2
        ok[0] = False
        return n, ok
    (n, ok), (m, good) = counting(found), counting(marks)
    both = np.zeros((len(n), len(m)))
    np.add.at(both, (found.ravel(), marks.ravel()), 1)
    share = both / np.maximum(n[:, None] + m[None] - both, 1)
    pairs = np.argwhere(share[1:, 1:] > SAME) + 1  # above a half there is at most one for each
    right = sum(bool(good[b]) for _, b in pairs)
    taken = {a for a, _ in pairs}
    wrong = sum(bool(ok[a]) for a in range(1, len(n)) if a not in taken)
    missed = int(good.sum()) - right
    return {"right": int(right), "missed": missed, "wrong": int(wrong), "f1": 2 * right / (2 * right + missed + wrong) if right + missed + wrong else 1.0}


def measured(network: Path, examples: list[Example], found: dict | None = None) -> dict:
    """What pyRIS would find with this network, in all images and in those of each setup. found: gets the outlines, {name: labels}."""
    own = threading.local()  # several images at the same time, with half of the processor: more threads for one image hardly make it faster

    def look(e):
        if not hasattr(own, "net"):
            own.net = cells.Network(network, THREADS)
        return cells.find(e.mean, e.activity, e.um, own.net, cells.Settings(diameter=e.diameter, picture=own.net.picture), highest=e.highest).labels
    with ThreadPoolExecutor(min(8, max(1, (os.cpu_count() or 2) // 2 // THREADS))) as pool:
        labels = list(pool.map(look, examples))
    if found is not None:
        found.update({e.name: one for e, one in zip(examples, labels)})
    return _summed([(e.setup, compared(one, e.marks, e.left_out)) for e, one in zip(examples, labels)])


def _summed(some: list[tuple[str, dict]]) -> dict:
    """some: (setup, result of compared()) of each image."""
    def together(those):
        n = {k: sum(one[k] for one in those) for k in ("right", "missed", "wrong")}
        many = 2 * n["right"] + n["missed"] + n["wrong"]
        return {**n, "f1": round(2 * n["right"] / many, 4) if many else 1.0}
    return {**together([one for _, one in some]), "setups": {setup: together([one for s, one in some if s == setup]) for setup in sorted({s for s, _ in some})}}


def _number(name: str) -> int:
    """By chance, but always the same."""
    return int(hashlib.md5(name.encode()).hexdigest(), 16)


def kept_apart(names) -> set:
    """Recordings that are never trained with: always the same ones, also when others are added."""
    names = sorted(set(names), key=_number)
    if len(names) < 2:
        raise ValueError("Labels of at least two recordings are needed: one of them is kept apart for the comparison.")
    return {n for n in names if _number(n) % 5 == 0 and n != names[-1]} or {names[0]}


def _places(examples: list[Example]) -> list[set]:
    """Those of each setup."""
    return [{e.recording for e in examples if e.setup == setup} for setup in sorted({e.setup for e in examples})]


def apart_of(examples: list[Example]) -> set:
    """Of each setup, so that the comparison says something about all of them."""
    some = [kept_apart(names) for names in _places(examples) if len(names) > 1]
    return set().union(*some) if some else kept_apart({e.recording for e in examples})


def _picture(e: Example, picture: str) -> np.ndarray:
    return cells.picture(e.mean, e.activity, picture, e.highest, tuple(e.diameter / d for d in e.um))


def _hidden(e: Example, picture: str) -> np.ndarray:
    """Pixels of the cells that this image alone hardly shows: the network must not learn to find what cannot be seen. The brightest quarter counts, because the
    nucleus is dark in the mean. On public recordings one of 10 cells that cyto3 finds in an image is taken for hidden there, and most of those that it misses in
    the activity."""
    image, out = _picture(e, picture), np.zeros(e.marks.shape, bool)
    wide = [max(1, round(e.diameter / 2 / d)) for d in e.um]
    for k, box in enumerate(ndimage.find_objects(e.marks), 1):
        if box is None:
            continue
        near = tuple(slice(max(0, s.start - w), s.stop + w) for s, w in zip(box, wide))
        cell, around = e.marks[near] == k, e.marks[near] == 0
        if around.any() and np.subtract(*(np.percentile(image[near][which], 75) for which in (cell, around))) < SEEN.get(picture, 0.0) * image[near][around].std():
            out[near] |= cell
    return out


def _prepared(e: Example, diameter: float, picture: str) -> list:
    """(image [channel, line, pixel], [what is a cell, directions]) at the size at which the network knows cells, for each image that it will be asked about, or
    for all of them at once."""
    by = tuple(d * diameter / e.diameter for d in e.um)
    images, together = cells.seen(picture, e.mean, e.activity, e.highest, tuple(e.diameter / d for d in e.um), by).astype(np.float16), picture == cells.AT_ONCE
    some = cells.pictures_of("all" if together else picture, e.activity, e.highest)
    hidden = [_hidden(e, one) if len(some) > 1 else np.zeros(e.marks.shape, bool) for one in some]
    images, hidden = (images[None], [np.all(hidden, 0)]) if together else (images[:, None], hidden)
    at = np.ix_(*(np.minimum((np.arange(n) + 0.5) * m / n, m - 1).astype(int) for n, m in zip(images.shape[-2:], e.marks.shape)))
    marks = e.marks[at]
    ways, out = cells.directions(marks), []
    for image, not_seen in zip(images, hidden):
        kind = np.where(marks > 0, 1, 0 if e.whole else UNKNOWN)
        kind[(e.left_out | not_seen)[at]] = UNKNOWN
        out.append((image, np.concatenate([kind[None], ways]).astype(np.float16)))
    return out


def _widened(net, share: tuple = FIRST):
    """A network that sees all images at once, out of one that sees a single one. share: with how much of each of them it begins; if they are all alike, it gives
    the same as before."""
    import torch
    from cellpose.resnet_torch import CPnet
    channels, state = [cells.CHANNELS[k] for k in ("mean", "activity", "max")], net.state_dict()
    more = max(channels) + 1 - net.nchan
    for name, v in list(state.items()):
        if re.fullmatch(r"downsample\.down\.res_down_0\.(conv\.conv_0|proj)\.0\.(weight|bias|running_\w+)", name):  # how each image is made even
            state[name] = torch.cat([v, v[:1].expand(more)])
        elif re.fullmatch(r"downsample\.down\.res_down_0\.(conv\.conv_0\.2|proj\.1)\.weight", name):  # what is made of them
            state[name] = torch.cat([v, v[:, :1].expand(-1, more, -1, -1)], 1)
            for channel, part in zip(channels, share):
                state[name][:, channel] = v[:, 0] * part
    out = CPnet([net.nchan + more, *net.nbase[1:]], 3, 3)
    out.load_state_dict(state)
    return out.to(net.device).eval()


def _varied(images: np.ndarray, rng) -> np.ndarray:
    """[image, line, pixel] as it could look on another day: other light, contrast and sharpness, and more noise. Cells that were found in a good image are
    then also found in a worse one."""
    out = np.empty_like(images)
    ramp = np.linspace(-1, 1, images.shape[-1], dtype=np.float32)
    for k, a in enumerate(images):
        a = np.sign(a) * np.abs(a) ** np.exp(rng.uniform(-0.3, 0.3))
        a = a * rng.uniform(0.8, 1.25) * (1 + rng.uniform(-0.25, 0.25) * ramp + rng.uniform(-0.25, 0.25) * ramp[:, None])
        if rng.random() < 0.3:
            a = ndimage.gaussian_filter(a, rng.uniform(0.3, 1.2))
        out[k] = a + rng.normal(0, rng.uniform(0, 0.15), a.shape)
    return out


def _shares(whose: list[tuple[str, str]]) -> np.ndarray:
    """How often each cut-out is taken; whose: its (setup, place). A setup or a place with more images is taken more often, but only by the root of their number:
    otherwise the network would learn hardly anything but the one that was recorded most often."""
    setups, places = Counter(setup for setup, _ in whose), Counter(whose)
    roots = {setup: sum(n ** 0.5 for (one, _), n in places.items() if one == setup) for setup in setups}
    out = np.array([setups[setup] ** 0.5 / roots[setup] / places[setup, place] ** 0.5 for setup, place in whose])
    return out / out.sum()


def train(labels, old, new, say=lambda epoch, epochs, words: None, epochs: int = 100, rate: float = 1e-3, apart: set | None = None, at_once: bool = False) -> dict | None:
    """say() is called before each epoch; if it gives False, the training ends there and nothing is written (None). apart: other places than apart_of() says.
    None at all, set(): it learns from everything, and nobody can say how good it has become. at_once: the new network sees all images together."""
    import torch
    from cellpose.transforms import random_rotate_and_resize
    old, new = Path(old), Path(new)
    if not old.with_suffix(".pth").is_file():
        raise ValueError(f"{old.with_suffix('.pth').name} is missing beside {old.name}: without it the network cannot be trained further.")
    examples, agree = read(labels)
    apart = apart_of(examples) if apart is None else set(apart)
    if unknown := apart - {e.recording for e in examples}:
        raise ValueError(f"There are no labels of {', '.join(sorted(unknown))}. There are some of {', '.join(sorted({e.recording for e in examples}))}.")
    test = [e for e in examples if e.recording in apart and e.whole]  # otherwise nobody knows what is wrong
    if apart and not test:
        raise ValueError("None of the recordings that are kept apart has an image in which all cells are marked.")
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    net, picture = network_of(old.with_suffix(".pth"), device), cells.Network(old, 1).picture or cells.UNKNOWN_PICTURE
    if at_once and picture != cells.AT_ONCE:
        net, picture = _widened(net), cells.AT_ONCE
    data, whose = [], []
    for e in examples:
        if e.recording not in apart:
            data += _prepared(e, float(net.diam_mean), picture)
            whose += [(e.setup, e.recording)] * (len(data) - len(whose))
    rng = np.random.default_rng(0)
    np.random.seed(0)  # Cellpose turns and flips the images with this one
    # The network stays as it is in use (eval). With net.train(), its batch normalization would go by the eight cut-outs of a batch, and the finished network would
    # give something else for a whole image than what it has learned: on public recordings it became worse than before.
    weights = [p for name, p in net.named_parameters() if not name.startswith("diam_")]
    optimizer = torch.optim.AdamW(weights, lr=rate, weight_decay=1e-5)
    loss_of, loss = torch.nn.BCEWithLogitsLoss(reduction="none"), float("nan")
    cuts = np.repeat(np.arange(len(data)), [max(1, round(image[0].size / CUT ** 2)) for image, _ in data])  # large images have more to show
    shares = _shares([whose[k] for k in cuts])
    for epoch in range(epochs):
        if say(epoch, epochs, f"{len(data)} images, error {loss:.3f}" if epoch else f"{len(data)} images") is False:
            return None
        for group in optimizer.param_groups:
            group["lr"] = rate * min(1.0, (epoch + 1) / 10, max(0.02, (epochs - epoch) / (epochs * 0.4)))
        order = rng.choice(cuts, min(EPOCH, max(BATCH, len(cuts))), p=shares)
        losses = []
        for k in range(0, len(order) - len(order) % BATCH, BATCH):
            some = [[a.astype(np.float32) for a in data[i]] for i in order[k:k + BATCH]]
            x, y = random_rotate_and_resize([np.pad(a, ((0, net.nchan - len(a)), (0, 0), (0, 0))) for a, _ in some], Y=[b for _, b in some], scale_range=0.5)[:2]
            for c in range(len(some[0][0])):
                there = x[:, c].any((1, 2)) & (rng.random(len(x)) >= (MISSING if c else 0))
                x[:, c] = _varied(x[:, c], rng) * there[:, None, None]
            x, y = torch.from_numpy(x).to(device), torch.from_numpy(y).to(device)
            known, inside = (y[:, 0] != UNKNOWN).float(), (y[:, 0] == 1).float()
            got = net(x)[0]
            error = (((got[:, :2] - cells.FACTOR * y[:, 1:]) ** 2).mean(1) / 2 + loss_of(got[:, 2], inside)) * known
            error = error.sum() / known.sum().clamp(min=1)
            optimizer.zero_grad()
            error.backward()
            optimizer.step()
            losses.append(error.item())
        loss = float(np.mean(losses))
    if say(epochs, epochs, "Comparing with the network before") is False:
        return None
    new.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".part_", dir=new.parent, ignore_cleanup_errors=True) as part:  # whole files, or none
        return _finished(net, old, new, Path(part) / "network.onnx", picture, examples, data, test, apart, loss, agree)


def _finished(net, old, new, out, picture, examples, data, test, apart, loss, agree) -> dict:
    worst = export(net.eval(), out, trained_as=f"{old.stem}, trained further", picture=picture, licence=cells.Network(old, 1).licence)
    if worst > 1e-2:
        raise ValueError(f"The new .onnx file differs from the network by {worst:.1e}.")
    about = {"network": out.name, "images": len(data), "images_apart": len(test), "cells": int(sum(len(np.unique(e.marks)) - 1 for e in examples)),
             "recordings_apart": sorted(apart), "error": round(loss, 4), "people_agree": round(float(np.mean(agree)), 4) if agree else None}
    found = {"old": {}, "new": {}}
    if test:
        before, after = measured(old, test, found["old"]), measured(out, test, found["new"])
        about.update(old=before, new=after, better=after["f1"] > before["f1"])
    new.mkdir(exist_ok=True)
    np.savez_compressed(new / FOUND, **{f"{which} {name}": labels.astype(np.uint16) for which, some in found.items() for name, labels in some.items()})
    for file in (out.with_suffix(".pth"), out):
        os.replace(file, new / file.name)
    return about


def in_turn(labels, old, new, times: int, say=lambda epoch, epochs, words: None, **how) -> dict | None:
    """How good a network becomes that learns from these labels, and then this network, which has learned from all of them: before, so many are trained as well, each
    one without some of the places, which it is tested with. So each place is once new to the network."""
    examples, new = read(labels)[0], Path(new)
    groups = [set() for _ in range(times)]
    for names in _places(examples):
        for k, name in enumerate(sorted(names, key=_number)):
            groups[k % times].add(name)
    groups, results, found = [g for g in groups if g], [], {}
    if len(groups) < 2:
        raise ValueError("Labels of at least two places are needed.")
    new.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".turns_", dir=new.parent, ignore_cleanup_errors=True) as part:
        for k, some in enumerate(groups):
            result = train(labels, old, Path(part) / str(k), lambda a, b, words, k=k: say(a, b, f"turn {k + 1} of {len(groups)}, {words}"), apart=some, **how)
            if result is None:
                return None
            results.append(result)
            with np.load(Path(part) / str(k) / FOUND) as f:
                found |= {name: f[name] for name in f.files}
    about = train(labels, old, new, lambda a, b, words: say(a, b, f"with all places, {words}"), apart=set(), **how)
    if about is None:
        return None
    np.savez_compressed(new / FOUND, **found)
    for which in ("old", "new"):
        some = [e for e in examples if f"{which} {e.name}" in found]
        about[which] = _summed([(e.setup, compared(found[f"{which} {e.name}"], e.marks, e.left_out)) for e in some])
    return {**about, "better": about["new"]["f1"] > about["old"]["f1"], "images_apart": len(some), "turns": [{k: r[k] for k in ("recordings_apart", "old", "new", "error")} for r in results]}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("labels", type=Path)
    p.add_argument("old", type=Path)
    p.add_argument("new", type=Path)
    p.add_argument("--epochs", type=int, default=100)
    p.add_argument("--rate", type=float, default=1e-3, help="how fast it learns")
    p.add_argument("--turns", type=int, default=0, help="so many networks are trained, each without some of the places, to see how good they are there, and then one with all")
    p.add_argument("--at-once", action="store_true", help="the new network sees mean, activity and maximum together")
    p.add_argument("--apart", nargs="+", metavar="SETUP/PLACE", help="places that it is not trained with, instead of those that the program chooses")
    p.add_argument("--all", action="store_true", help="it learns from all places, and is not compared: for the final one, once it is known how good this way of training is")
    a = p.parse_args()
    if bool(a.apart) + bool(a.turns) + a.all > 1:
        p.error("only one of --turns, --apart and --all")
    how = {"say": lambda k, n, words: print(f"{k} of {n}: {words}", flush=True), "epochs": a.epochs, "rate": a.rate, "at_once": a.at_once}
    try:
        result = in_turn(a.labels, a.old, a.new, a.turns, **how) if a.turns else train(a.labels, a.old, a.new, apart=set() if a.all else a.apart, **how)
    except ValueError as error:
        p.error(str(error))
    (a.new / "result.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
