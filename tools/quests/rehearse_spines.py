"""Would a training with these answers help? Trains a network for spines with all of them but those of some places in the brain, and says how it does there.

    python rehearse_spines.py LABELS OLD.onnx --apart 1001 1004 [--epochs 30] [--every 10] [--far 0.2] [--only-spines] [--save NEW.pt]
    python rehearse_spines.py LABELS OLD.onnx --apart 1001 1004 --trained NEW.pt [OTHER.pt ...]      only looks at networks that are there already

LABELS, OLD: as in train_spines.py. --apart: parts of the names of the places or recordings that are not trained with.

Of each network it says:

  painted    how much of the images it takes for spines, in %, and how many marks pyRIS makes of that, with their median size
  pairs      of 100 pairs of a judged spine and a judged place without one: in how many it is surer of the spine; as it is, and asked in mirror images too
  f1         as pyRIS finds spines, for each limit: 2 x right / (2 x right + missed + wrong), and behind the best one these three numbers

and this for the network by itself, and in two ways together with the old one:

  judges     the marks are those of the old network (from --low on), and the new one says at each of them if it is a spine
  both       in each pixel the mean of both, on the scale of the odds. The new one counts as sure as it is within 0.4 µm: so the edges are the old ones
"""

import argparse
import sys
from pathlib import Path

import numpy as np
from scipy import ndimage, special

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train_spines as t

from pyris.engine.twophoton import secondlook, spines

LIMITS = (0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)
NEW = (0.25, 0.5, 0.75)  # weights of the new network, for "both"


def pairs(values, yes) -> float:
    """In how many of 100 pairs the spine has the higher value."""
    values, yes = np.asarray(values, float), np.asarray(yes, bool)
    if yes.all() or not yes.any():
        return float("nan")
    more = values[yes][:, None] - values[~yes][None]
    return float(100 * ((more > 0).mean() + 0.5 * (more == 0).mean()))


def found(planes, e, limit, again=None) -> spines.Found:
    dendrite, spine = planes
    return spines.find(dendrite, spine, e.image, e.size_um, e.z_um, spines.Settings(min_dendrite_um3=1.0, spine_peak=limit, spine_likely=limit), again=again)


def places(got: spines.Found, e) -> list:
    """[(depth, y, x)] in voxels, as train_spines.marks gives them."""
    order = np.argsort(e.z_um)
    return [(float(np.interp(s.z_um, e.z_um[order], order)), s.y_um / e.size_um[1] - 0.5, s.x_um / e.size_um[2] - 0.5) for s in got.spines]


def of_all(planes, test, again=lambda k: None) -> tuple[str, list]:
    """f1 for each limit in words, and the marks of all images at 0.4."""
    out, best, at_04 = [], (-1, ""), []
    for limit in LIMITS:
        total = dict.fromkeys(("right", "missed", "wrong"), 0)
        for k, e in enumerate(test):
            got = found(planes[k], e, limit, again(k))
            if limit == 0.4:
                at_04 += got.spines
            for key, n in t.compared(places(got, e), e).items():
                total[key] += n
        f1 = 2 * total["right"] / max(1, 2 * total["right"] + total["missed"] + total["wrong"])
        out.append(f".{round(1000 * f1):03d}")
        best = max(best, (f1, f"{limit}: {total['right']} right, {total['missed']} missed, {total['wrong']} wrong"))
    return " ".join(out) + f"  {best[1]}", at_04


def spot(e, at) -> np.ndarray:
    """[y, x] What belongs to the place itself."""
    line, pixel = np.ogrid[tuple(slice(0, n) for n in e.image.shape[1:])]
    return np.hypot((line - at[1]) * e.size_um[1], (pixel - at[2]) * e.size_um[2]) <= secondlook.SPOT


def both(old, new, weight: float) -> list:
    """[(dendrite, spine)] of two networks as one: the shape of the first, and how sure both are."""
    out, near = [], np.hypot(*np.ogrid[-3:4, -3:4])[None] <= secondlook.SPOT / 0.135
    for (dendrite, a), (_, b) in zip(old, new):
        a, b = (special.logit(np.clip(p / 255, 0.002, 0.998)) for p in (a, ndimage.maximum_filter(b, footprint=near)))
        out.append((dendrite, np.round(255 * special.expit((1 - weight) * a + weight * b)).astype(np.uint8)))
    return out


class Rehearsal:
    def __init__(self, test, low: float):
        self.test, self.low, self.old = test, low, None
        self.spots = [(k, at, what == t.YES) for k, e in enumerate(test) for at, what in e.spots if t._inside(at, e.image.shape)]
        print(f"{len(test)} images of {len({e.place for e in test})} places in the brain that nothing has learned from: {sum(yes for *_, yes in self.spots)} spines, "
              f"{sum(not yes for *_, yes in self.spots)} places without one\n{'':26s}painted, marks, µm³   pairs, mirrored   f1 at "
              + " ".join(f"{x:.1f} " for x in LIMITS) + " the best", flush=True)

    def row(self, name, planes, sure=None, again=lambda k: None) -> None:
        f1, marks = of_all(planes, self.test, again)
        painted = 100 * np.mean([(spine > 255 * spines.Settings.spine_edge).mean() for _, spine in planes])
        words = f"{painted:5.2f} % {len(marks):4d} {np.median([s.volume_um3 for s in marks]) if marks else 0:5.1f}"
        told = "    ".join(f"{pairs(v, [yes for *_, yes in self.spots]):4.0f}" for v in sure) if sure else ""
        print(f"{name:26s}{words:22s}{told:18s}{f1}", flush=True)

    def look(self, name: str, net) -> None:
        planes = [tuple(np.stack(p) for p in zip(*net.planes(e.image, e.size_um[0]))) for e in self.test]
        plain = [int(planes[k][1][round(at[0])][spot(self.test[k], at)].max()) for k, at, _ in self.spots]
        mirrored = [secondlook.numbers(net, self.test[k].image, self.test[k].size_um, [at])[0, 0] for k, at, _ in self.spots]
        self.row(name, planes, (plain, mirrored))
        if self.old is None:
            self.old = planes
            return
        known: list[dict] = [{} for _ in self.test]

        def judge(k):
            def sure(voxel):
                if voxel not in known[k]:
                    known[k][voxel] = float(special.expit(secondlook.numbers(net, self.test[k].image, self.test[k].size_um, [voxel])[0, 0]))
                return known[k][voxel]
            return sure
        before, spines.LOW = spines.LOW, self.low
        self.row("  judges", self.old, again=judge)
        spines.LOW = before
        for weight in NEW:
            self.row(f"  both, new {weight}", both(self.old, planes, weight))

    def second_look(self, net, some) -> None:
        """The old network with a second look at its marks, learned from the same answers as the new one."""
        look = t.look_again(net, some)
        if look:
            ask = [secondlook.Again(net, look, e.image, e.size_um) for e in self.test]
            self.row(f"old, second look ({look.answers})", self.old, again=lambda k: ask[k])


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("labels", type=Path)
    p.add_argument("old", type=Path)
    p.add_argument("--apart", nargs="+", required=True)
    p.add_argument("--trained", type=Path, nargs="+", default=[])
    p.add_argument("--epochs", type=int, default=t.EPOCHS)
    p.add_argument("--every", type=int, default=10)
    p.add_argument("--far", type=float, default=t.FAR)
    p.add_argument("--only-spines", action="store_true")
    p.add_argument("--low", type=float, default=0.1)
    p.add_argument("--save", type=Path)
    a = p.parse_args()
    examples = t.read(a.labels)
    apart = {e.place for e in examples if any(part in e.place or part in e.name for part in a.apart)}
    some, test = [e for e in examples if e.place not in apart], [e for e in examples if e.place in apart]
    if not some or not any(e.spots for e in test):
        p.error("Nothing is left to learn from, or to compare with.")
    print(f"{len(some)} images to learn from: {sum(what == t.YES for e in some for _, what in e.spots)} spines, "
          f"{sum(what == t.NO for e in some for _, what in e.spots)} places without one")
    first = spines.Network(a.old)

    def on_card(file):
        """A network that is asked on the graphics card, if its weights are given."""
        if file.suffix == ".onnx":
            return spines.Network(file)
        import torch
        from network import load
        return t.OnCard(a.old, load(file).to(torch.device("cuda" if torch.cuda.is_available() else "cpu")).eval())
    rehearsal = Rehearsal(test, a.low)
    old = on_card(t.weights_of(a.old)) if not a.trained or any(f.suffix != ".onnx" for f in a.trained) else first
    rehearsal.look("old", old)
    rehearsal.second_look(old, some)
    for file in a.trained:
        rehearsal.look(file.stem[-24:], on_card(file))
    if a.trained:
        return 0
    import copy

    import torch
    torch.manual_seed(0)
    net = copy.deepcopy(old.net)

    def say(epoch, epochs, words):
        print(f"Epoch {epoch}/{epochs}: {words}", flush=True)
        if epoch and epoch % a.every == 0:
            rehearsal.look(f"new, after {epoch}", t.OnCard(a.old, net.eval()))
    off = t.learn(net, some, first.um_per_z, say, a.epochs, a.far, a.only_spines)
    print(f"Error at the end {off:.3f}")
    rehearsal.look(f"new, after {a.epochs}", t.OnCard(a.old, net))
    if a.save:
        from network import _kept
        torch.save(_kept(net), a.save)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
