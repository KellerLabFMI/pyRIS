"""The same place on several days: is a mark of a network there again? What is there on both days is real, noise is not. Nobody has to label anything.

    python again.py stacks_folder marks_folder first other [third ...] --networks one.onnx [other.onnx] [--labels]

stacks_folder: where `candidates.py read` has put the z series (name.stack). first, other, ...: names of recordings of one place. marks_folder: what the
networks give for the whole field, name_network.npz with dendrite and spine, [depth, y, x] as 0 to 255 at 0.135 µm; what is missing is made first.

The days are laid onto each other with the images alone: first as a whole, then in parts of 48 and of 24 µm, whose shifts have to go evenly through
the field, then around each mark. For each limit it says how many marks there are, and the share of them that has a mark (from LOW on) on the other
day within 0.8 µm and one and a half depths. `by chance`: the same for places 3 µm beside the marks, where there is as much dendrite around.
real = (again - chance) / (1 - chance): at least this share of the marks is something in the tissue. More can be: a spine may be missed on the other
day. And not all of it has to be a spine: boutons and crossings come back too. The range: nine of ten repetitions with other parts of the field.

--labels: writes name_days.npy for the training (implant.py), from the marks of the first network: one row for each place (depth, y, x in pixels of
0.135 µm, state, probability here, highest on another day). State 1: marked on two days or more, and at least on one of them from 0.5 on; if this day
is not one of them, its image has to show a dot there. 0: marked here, and nothing on any other day. 2: nobody can tell.
"""

import argparse
import pickle
from itertools import permutations
from pathlib import Path

import numpy as np
from scipy import fft, ndimage

from pyris.engine.twophoton import spines

PX, LOW = 0.135, 0.3
FINE = 0.54  # µm: pixels for laying the days onto each other
NEAR_UM, NEAR_Z = 0.8, 1.5


def structures(images, size):
    """What is 1 to 6 µm wide, from the square root of the light, in pixels of FINE."""
    small, _ = spines.resampled(images, size, (FINE, FINE))
    small = np.sqrt(np.clip(small - np.percentile(small, 1, (1, 2), keepdims=True), 0, None))
    small = ndimage.gaussian_filter(small, (0, 0.8, 0.8)) - ndimage.gaussian_filter(small, (0, 5, 5))
    return small / small.std((1, 2), keepdims=True)


def likeness(part, window, field):
    """Correlation of a part with every place of a field that is larger, at the places where it fits in: [y, x] of its corner."""
    size = [fft.next_fast_len(n, real=True) for n in field.shape]
    ways = [n - m + 1 for n, m in zip(field.shape, part.shape)]

    def slid(a, b):
        return fft.irfft2(fft.rfft2(b, size) * fft.rfft2(a, size).conj(), size)[:ways[0], :ways[1]]
    total = window.sum()
    part = part - (part * window).sum() / total
    mean = slid(window, field) / total
    power = np.clip(slid(window, field ** 2) / total - mean ** 2, 1e-6, None)
    return slid(part * window, field) / total / np.sqrt((part ** 2 * window).sum() / total * power)


def turned(places, angle, middle):
    """[line, pixel] turned around the middle of the field."""
    c, s = np.cos(np.radians(angle)), np.sin(np.radians(angle))
    return (places - middle) @ np.array([[c, s], [-s, c]]) + middle


def whole(a, b):
    """How a field goes onto another as a whole: likeness, angle, (depths, lines, pixels) after it. At least a third of the fields has to overlap."""
    a, b = (v[:, :v.shape[1] // 2 * 2, :v.shape[2] // 2 * 2].reshape(len(v), v.shape[1] // 2, 2, v.shape[2] // 2, 2).mean((2, 4)) for v in (a, b))
    size = [fft.next_fast_len(m + n, real=True) for m, n in zip(a.shape[1:], b.shape[1:])]
    all_a, all_b = (fft.rfft2(np.ones(v.shape[1:], np.float32), size) for v in (a, b))

    def slid(p, q):
        """For each shift the sum of a at a place times b at the shifted place."""
        return fft.irfft2(p.conj() * q, size)
    overlap = slid(all_a, all_b) > a[0].size / 3
    waves_b, power_b = fft.rfft2(b, size), [np.maximum(slid(all_a, q), 1e-3) for q in fft.rfft2(b ** 2, size)]
    grid = np.stack(np.mgrid[:a.shape[1], :a.shape[2]], -1).astype(float)

    def at_angle(angle):
        back = np.moveaxis(turned(grid, -angle, np.array(a.shape[1:]) / 2 - 0.5), -1, 0)
        t = a if not angle else np.stack([ndimage.map_coordinates(v, back, order=1) for v in a])
        waves_a, power_a = fft.rfft2(t, size), [np.maximum(slid(q, all_b), 1e-3) for q in fft.rfft2(t ** 2, size)]
        best = (-1.0,)
        for d in range(-len(a) + 4, len(b) - 3):
            some = [i for i in range(0, len(a), 2) if 0 <= i + d < len(b)]
            if len(some) >= 3:
                c = np.mean([slid(waves_a[i], waves_b[i + d]) / np.sqrt(power_a[i] * power_b[i + d]) for i in some], 0) * overlap
                at = np.unravel_index(c.argmax(), c.shape)
                best = max(best, (float(c[at]), angle, d, *(2 * (v if v < n / 2 else v - n) for v, n in zip(at, size))))
        return best
    best = max(at_angle(v) for v in (0, -1.5, 1.5, -3, 3, -5, 5))
    best = max(best, *(at_angle(best[1] + v) for v in (-0.7, 0.7)))
    return best[0], best[1], np.array(best[2:], float)


def terms(at, shape):
    z, y, x = (2 * np.asarray(at, float) / (np.array(shape) - 1) - 1).T
    return np.stack([np.ones_like(z), z, y, x, y * y, x * x, x * y, z * y, z * x], 1)


def in_parts(a, b, there, side_um, more_um, deep):
    """For parts of side_um of each depth of a: their middles, how far each has to go to look like b, and how like it is then.
    there() says where to look: more_um to each side, `deep` depths up and down."""
    side, more = int(side_um / FINE), int(more_um / FINE)
    window = np.outer(np.hanning(side), np.hanning(side)).astype(np.float32)
    wide = np.pad(b, ((0, 0), (more, more), (more, more)))
    at = np.array([(i, y + side / 2, x + side / 2) for y in range(0, a.shape[1] - side + 1, side // 2) for x in range(0, a.shape[2] - side + 1, side // 2) for i in range(len(a))])
    out = []
    for (i, y, x), (j0, v, u) in zip((at - (0, side / 2, side / 2)).astype(int), np.round(there(at) - (0, side / 2, side / 2)).astype(int)):
        best = (-1.0, 0, 0, 0)
        if min(v, u) >= 0 and v + side <= b.shape[1] and u + side <= b.shape[2]:
            for j in range(max(0, j0 - deep), min(len(b), j0 + deep + 1)):
                c = likeness(a[i, y:y + side, x:x + side], window, wide[j, v:v + side + 2 * more, u:u + side + 2 * more])
                p = np.unravel_index(c.argmax(), c.shape)
                best = max(best, (float(c[p]), j - i, p[0] - more + v - y, p[1] - more + u - x))
        out.append(best)
    out = np.array(out)
    return at, out[:, 1:], out[:, 0]


def evenly(shape, at, by, value, side_um, say):
    """A function for the way of any place, from that of the parts: one even bend for the whole field, and what the parts nearby are off it."""
    t, good, fine = terms(at, shape), value > max(0.3, np.median(value[value > -1])), np.array([1.5, 3.0, 3.0])
    if good.sum() < 12:
        raise SystemExit("These recordings do not show the same place.")
    way = np.zeros((t.shape[1], 3))
    way[0] = np.median(by[good], 0)
    for n in range(12):
        near = good & (np.abs(by - t @ way) < (3 if n < 4 else 1) * fine).all(1)
        way = np.linalg.solve(t[near].T @ t[near] + 0.5 * np.diag([0] + [1] * (t.shape[1] - 1)), t[near].T @ by[near])
    left, middle = (by - t @ way)[near], at[near]
    say(f"  in parts of {side_um:.0f} µm: {near.sum()} of {good.sum()} clear ones go together, off by {left[:, 0].std():.2f} depths, {left[:, 1].std() * FINE:.2f} and {left[:, 2].std() * FINE:.2f} µm")
    reach = np.array([2.0, side_um / 3 / FINE, side_um / 3 / FINE])

    def there(places):
        far = np.exp(-0.5 * (((places[:, None] - middle[None]) / reach) ** 2).sum(-1))
        return places + terms(places, shape) @ way + far @ left / (far.sum(1, keepdims=True) + 1)
    return there


def onto(a, b, say=print):
    """A function that gives for places [depth, line, pixel] in a those in b, in pixels of FINE."""
    much, angle, first = whole(a, b)
    say(f"  as a whole: {first[0]:+.0f} depths, {first[1] * FINE:+.1f} and {first[2] * FINE:+.1f} µm, {angle:+.1f}°, likeness {much:.2f}")

    def way(places):
        return np.column_stack([places[:, 0], turned(places[:, 1:], angle, np.array(a.shape[1:]) / 2 - 0.5)]) + first
    for side_um, more_um, deep in ((48.0, 8.0, 3), (24.0, 2.7, 1)):
        way = evenly(a.shape, *in_parts(a, b, way, side_um, more_um, deep), side_um, say)
    half, room = int(6 / FINE), int(1.6 / FINE)
    small = np.outer(np.hanning(2 * half + 1), np.hanning(2 * half + 1)).astype(np.float32)
    pads, off = half + room + 2, np.arange(-room, room + 1)
    pull = 0.03 * (off[:, None] ** 2 + off ** 2)  # an even dendrite looks the same all along: then it is where the parts say
    a_wide, b_wide = (np.pad(v, ((0, 0), (pads, pads), (pads, pads))) for v in (a, b))

    def there(places):
        places = np.asarray(places, float).reshape(-1, 3)
        out = way(places)
        for n, (p, q) in enumerate(zip(places, out)):
            i, y, x = np.round(p).astype(int)
            v, u = np.round(q[1:]).astype(int)
            if not (0 <= i < len(a) and 0 <= v < b.shape[1] and 0 <= u < b.shape[2] and 0 <= y < a.shape[1] and 0 <= x < a.shape[2]):
                continue
            one = a_wide[i, y + pads - half:y + pads + half + 1, x + pads - half:x + pads + half + 1]
            best = (0.3,)
            for j in range(max(0, round(q[0]) - 1), min(len(b), round(q[0]) + 2)):
                c = likeness(one, small, b_wide[j, v + pads - half - room:v + pads + half + room + 1, u + pads - half - room:u + pads + half + room + 1])
                c = c - pull - 0.05 * (j - q[0]) ** 2
                k = np.unravel_index(c.argmax(), c.shape)
                best = max(best, (float(c[k]), j, v + k[0] - room + p[1] - y, u + k[1] - room + p[2] - x))
            if len(best) > 1:
                out[n] = best[1:]
        return out
    return there


def marks(folder, name, path, images, size):
    """[(depth, y, x) in pixels of FINE, probability]"""
    file = folder / f"{name}_{path.stem}.npz"
    if not file.exists():
        got = list(spines.Network(path).planes(images, size[0]))
        folder.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(file, dendrite=np.stack([p[0] for p in got]), spine=np.stack([p[1] for p in got]))
    with np.load(file) as f:
        found = spines.find(f["dendrite"], f["spine"], images, size, np.arange(len(images)), spines.Settings(spine_peak=LOW))
    return np.array([(s.z_um, s.y_um / FINE - 0.5, s.x_um / FINE - 0.5, s.probability) for s in found.spines]).reshape(-1, 4)


def share(at, others, near_um=NEAR_UM):
    """Of the places, those with one of the others nearby."""
    if not len(others) or not len(at):
        return np.zeros(len(at), bool)
    near = (np.abs(at[:, None, 0] - others[None, :, 0]) <= NEAR_Z) & (np.hypot(at[:, None, 1] - others[None, :, 1], at[:, None, 2] - others[None, :, 2]) * FINE <= near_um)
    return near.any(1)


def back(mine, to, others, shape, rng, near_um=NEAR_UM):
    """to: where the marks are on the other day. For each that lies inside of it: probability, is it there again, the share of places beside it that would
    be, part of the field."""
    inside = (to[:, 0] >= 0) & (to[:, 0] <= shape[0] - 1) & (to[:, 1:] > 4).all(1) & (to[:, 1:] < np.array(shape[1:]) - 5).all(1)
    angle = rng.uniform(0, 2 * np.pi, (8, len(to)))
    chance = np.mean([share(to + np.stack([np.zeros(len(to)), np.sin(v) * 3 / FINE, np.cos(v) * 3 / FINE], 1), others[:, :3], near_um) for v in angle], 0)
    part = (mine[:, 1] * FINE // 25) * 1000 + mine[:, 2] * FINE // 25
    return np.stack([mine[:, 3], share(to, others[:, :3], near_um), chance, part], 1)[inside]


class Day:
    """What the first network says about one day. marks: of marks(); spine: its probabilities; images: at PX."""

    def __init__(self, marks, spine, images):
        self.marks = marks
        self.near = ndimage.maximum_filter(spine, (3, 9, 9)) / 255  # within half a µm and one depth
        dots = ndimage.gaussian_filter(images, (0, 1.5, 1.5)) - ndimage.gaussian_filter(images, (0, 5, 5))
        self.dots = dots / (1.4826 * np.median(np.abs(dots), (1, 2), keepdims=True) + 1e-9)

    def voxels(self, places):
        """[depth, y, x] of places in pixels of FINE, and which of them lie inside."""
        at = np.round(np.column_stack([places[:, 0], (places[:, 1:3] + 0.5) * FINE / PX - 0.5])).astype(int).reshape(-1, 3)
        good = ((at >= 0) & (at < self.near.shape)).all(1)
        return np.clip(at, 0, np.array(self.near.shape) - 1), good

    def says(self, places):
        """The highest probability at each place; nan beside the field."""
        at, good = self.voxels(places)
        return np.where(good, self.near[tuple(at.T)], np.nan)


def labels(days, maps, me, high=0.5, none=0.1):
    """Rows (depth, y, x in pixels of PX, state, probability here, highest on another day) for the day `me`. days: {name: Day}; maps: {(one, other): there()}."""
    here, others, rows = days[me], [n for n in days if n != me], []
    mine = here.marks
    elsewhere = np.array([days[o].says(maps[me, o](mine[:, :3])) for o in others]).reshape(len(others), len(mine))
    for mark, p in zip(mine, elsewhere.T):
        best = np.nanmax(p) if np.isfinite(p).any() else np.nan
        state = 1 if best >= LOW and max(best, mark[3]) >= high else 0 if np.isfinite(p).all() and best < none else 2
        rows.append((*mark[:3], state, mark[3], np.nan_to_num(best)))
    taken = mine[:, :3]
    for o in others:  # what two other days show, and this one not
        theirs = days[o].marks
        to = maps[o, me](theirs[:, :3])
        third = np.array([days[c].says(maps[o, c](theirs[:, :3])) for c in others if c != o]).reshape(-1, len(theirs))
        for k in np.flatnonzero((np.nan_to_num(third).max(0, initial=0) >= LOW) & ~share(to, taken)):
            at, good = here.voxels(to[k:k + 1])
            if good[0] and max(theirs[k, 3], np.nanmax(third[:, k])) >= high and not share(to[k:k + 1], taken)[0]:
                z, y, x = at[0]
                y0, x0 = max(0, y - 3), max(0, x - 3)
                spot = here.dots[z, y0:y + 4, x0:x + 4]  # the days fit to about 0.3 µm
                top = np.unravel_index(spot.argmax(), spot.shape)
                place = np.array([z, (y0 + top[0] + 0.5) * PX / FINE - 0.5, (x0 + top[1] + 0.5) * PX / FINE - 0.5])
                rows.append((*place, 1 if spot.max() > 3 else 2, here.near[z, y, x], theirs[k, 3]))
                taken = np.vstack([taken, place])
    rows = np.array(rows, float).reshape(-1, 6)
    rows[:, 1:3] = (rows[:, 1:3] + 0.5) * FINE / PX - 0.5
    return rows


def said(rows, limit, rng):
    """Number of marks, again, by chance, real with its range (%). rows: one array of back() for each pair of days."""
    some = [r[r[:, 0] >= limit] for r in rows]
    r = np.concatenate(some)
    if len(r) < 20:
        return None
    _, part = np.unique(np.concatenate([v[:, 3] for v in some]), return_inverse=True)  # the same part of the field on all days is one
    weight = np.vstack([np.ones(part.max() + 1), rng.exponential(size=(1000, part.max() + 1))])[:, part]
    again, chance = weight @ r[:, 1] / weight.sum(1), weight @ r[:, 2] / weight.sum(1)
    real = 100 * (again - chance) / (1 - chance)
    return len(r) / len(rows), 100 * again[0], 100 * chance[0], real[0], np.percentile(real[1:], 5), np.percentile(real[1:], 95)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("stacks", type=Path)
    p.add_argument("marks", type=Path)
    p.add_argument("recordings", nargs="+")
    p.add_argument("--networks", nargs="+", type=Path, required=True)
    p.add_argument("--labels", action="store_true", help="write name_days.npy into the folder of the marks")
    a = p.parse_args()
    lines, found, days, maps = {}, {}, {}, {}
    for n in a.recordings:
        s = pickle.loads((a.stacks / f"{n}.stack").read_bytes())
        lines[n] = structures(s.images, s.size_um)
        images, size = spines.resampled(s.images, s.size_um, (PX, PX))
        for w in a.networks:
            found[n, w] = marks(a.marks, n, w, images, size)
            print(f"{n}, {w.stem}: {len(found[n, w])} marks from {LOW}", flush=True)
        if a.labels:
            with np.load(a.marks / f"{n}_{a.networks[0].stem}.npz") as f:
                days[n] = Day(found[n, a.networks[0]], f["spine"], images)
    rows, rng = {(w, near): [] for w in a.networks for near in (0.5, NEAR_UM, 1.2)}, np.random.default_rng(0)
    for one, other in permutations(a.recordings, 2):
        print(f"{one} on {other}", flush=True)
        there = maps[one, other] = onto(lines[one], lines[other])
        for w in a.networks:
            to = there(found[one, w][:, :3])
            for near in (0.5, NEAR_UM, 1.2):
                rows[w, near].append(back(found[one, w], to, found[other, w], lines[other].shape, rng, near))
    for w in a.networks:
        print(f"\n{w.stem}\nlimit  marks  again  by chance  real (range)")
        for limit in np.arange(LOW, 0.95, 0.1):
            if got := said(rows[w, NEAR_UM], limit, rng):
                print("{:.1f}  {:5.0f}  {:4.0f} %  {:4.0f} %  {:4.0f} % ({:.0f} to {:.0f})".format(limit, *got))
        print("real from 0.5 on, if they may be farther from each other:", ", ".join(f"{near} µm: {got[3]:.0f} %" for near in (0.5, NEAR_UM, 1.2) if (got := said(rows[w, near], 0.5, rng))))
    for n in days:
        some = labels(days, maps, n)
        np.save(a.marks / f"{n}_days.npy", some)
        new = int(((some[:, 3] == 1) & (some[:, 4] < LOW)).sum())
        print(f"{n}: {int((some[:, 3] == 1).sum())} places are there on several days ({new} of them not marked on this one), {int((some[:, 3] == 0).sum())} only here")


if __name__ == "__main__":
    main()
