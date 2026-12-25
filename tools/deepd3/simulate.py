"""Dendrites with known spines, as a two-photon microscope would record them: images and masks for training, without labelling by hand.

    python simulate.py out_folder --scenes 8000 [--z 2 --y 0.54 --x 0.27] [--photons 300 2000] [--smooth] [--seed 1]

--z, --y, --x: from one depth, line and pixel to the next, in µm, as the z series are recorded.
--focus: length and width of the focus in µm (full width at half maximum), lowest and highest of each: 2.8 4.5 0.6 1.05
--photons: of a pixel in the averaged image if the whole focus is filled with the brightest dye, lowest and highest.
--smooth: between the lines and pixels that are recorded the image goes on as a smooth curve (a cubic spline), not straight as pyRIS does it now.

A scene is 17 x 17 µm and 7 depths. Its images have square pixels of 0.135 µm, as pyRIS gives them to the network. Everything that is not
known of the real recordings is drawn anew for each scene: focus, light, background, a rest of movement between the depths.
Written: images.npy [scene, depth, y, x] 0 to 1, masks.npy [scene, depth, (dendrite, spine), y, x] with 0 no, 1 yes, 2 nobody can tell, spines.npy
(one row for each spine, see `ROW`).

Most spines of a real dendrite cannot be seen: they lie above or below it, or are too dim. A network that has to mark them too learns that spines
are everywhere along a dendrite. So only what stands out counts as a spine (`clear`); what is on the edge of it counts neither way.
"""

import argparse
from functools import partial
from multiprocessing import Pool, cpu_count
from pathlib import Path

import numpy as np
from scipy import ndimage

PX, SIDE, DEPTHS = 0.135, 128, 7
FIELD = PX * SIDE
CELL = np.array([0.5, 0.0675, 0.0675])  # of the grid on which everything is drawn, µm
FWHM = 2 * np.sqrt(2 * np.log(2))
SEEN, HARDLY = 1.25, 2.2  # µm: a spine is marked in the depths that are not farther from its middle; up to the second, nobody can tell
ROW = "z_um y_um x_um radius_um length_um dye beside_um dendrite scene seen".split()  # beside: from the edge of the dendrite, seen from above
YES, OPEN = 1, 2


def path(rng, deep, bend, tilt):
    """The middle of a process, a point every 0.08 µm, through a random place of the field."""
    through = np.array([rng.uniform(1, deep - 1), *rng.uniform(1, FIELD - 1, 2)])
    way, up = rng.uniform(0, 2 * np.pi), np.clip(rng.normal(0, tilt), -1.5, 1.5)
    u = np.arange(-20, 20, 0.08)
    way = way + bend * u + rng.normal(0, 0.15) * np.sin(u / 3 + rng.uniform(0, 6))
    p = np.cumsum(np.stack([np.full_like(u, np.sin(up)), np.cos(up) * np.sin(way), np.cos(up) * np.cos(way)], 1) * 0.08, 0)
    p += through - p[len(u) // 2]
    return p[((p > -1.5) & (p < [deep + 1.5, FIELD + 1.5, FIELD + 1.5])).all(1)]


def across(p):
    """Two directions at right angles to a path, at each of its points."""
    along = np.gradient(p, axis=0)
    along /= np.linalg.norm(along, axis=1)[:, None]
    a = np.cross(along, [1.0, 0, 0])
    steep = np.linalg.norm(a, axis=1) < 0.2
    a[steep] = np.cross(along[steep], [0, 1.0, 0])
    a /= np.linalg.norm(a, axis=1)[:, None]
    return along, a, np.cross(along, a)


def waves(rng, n, long):
    """Noise that changes over `long` points, with a spread of 1."""
    return ndimage.gaussian_filter1d(rng.normal(0, 1, n), long) * np.sqrt(2 * np.sqrt(np.pi) * long)


def neuropil(rng, deep):
    """Points with their volume (µm³ x dye), dendrites [(path, radius, dye)], spines [ROW up to the dendrite] and swellings of axons [(z, y, x, radius)]."""
    where, much, dendrites, spines, swellings = [], [], [], [], []

    def add(points, volume):
        where.append(np.atleast_2d(points))
        much.append(np.broadcast_to(volume, len(where[-1])))
    for _ in range(rng.integers(0, 5)):
        trunk = rng.random() < 0.12  # thick, at any angle
        p = path(rng, deep, rng.normal(0, 0.02), 1.0 if trunk else 0.3)
        if len(p) < 30:
            continue
        dye = 10 ** rng.uniform(-1.0, 0)
        r = rng.uniform(0.8, 1.6) if trunk else rng.uniform(0.2, 0.6)
        r = np.clip(r * (1 + 0.9 * rng.uniform(0, 2) * ndimage.gaussian_filter1d(rng.normal(0, 1, len(p)), 10)), 0.12, 2)
        uneven = np.exp(sum(rng.uniform(0, most) * waves(rng, len(p), long) for most, long in ((0.3, 4), (0.4, 15))))  # what lies in a shaft takes the place of dye
        along, a, b = across(p)
        n = 60 if trunk else 24
        out, turn = np.sqrt((np.arange(n) + 0.5) / n), (np.arange(n) + 0.5) * 2.39996
        disc = out[None, :, None] * (np.cos(turn)[None, :, None] * a[:, None] + np.sin(turn)[None, :, None] * b[:, None])
        add((p[:, None] + r[:, None, None] * disc).reshape(-1, 3), np.repeat(np.pi * r ** 2 * 0.08 / n * dye * uneven, n))
        dendrites.append((p, r, dye))
        for k in np.flatnonzero(rng.random(len(p)) < 0.08 * (rng.uniform(0, 0.4) if trunk else rng.uniform(0.2, 1.8))):
            turn = rng.uniform(0, 2 * np.pi)
            d = np.cos(turn) * a[k] + np.sin(turn) * b[k] + rng.normal(0, 0.3) * along[k]
            d /= np.linalg.norm(d)
            length = float(np.clip(rng.lognormal(np.log(0.8), 0.4), 0.3, 2.2))
            radius = float(np.clip(rng.lognormal(np.log(0.26), 0.35), 0.1, 0.5))
            end = p[k] + d * (r[k] + length)
            neck = np.arange(r[k], r[k] + length - radius, 0.08)
            if len(neck):
                add(p[k] + d * neck[:, None], np.pi * rng.uniform(0.05, 0.1) ** 2 * 0.08 * dye)
            own = dye * np.exp(rng.normal(0, 0.35))  # calcium in a spine is not that of its dendrite
            add(end + 0.63 * radius * np.vstack([np.eye(3), -np.eye(3), np.zeros(3)]), 4 / 3 * np.pi * radius ** 3 * own / 7)
            beside = np.hypot(*(p[:, 1:] - end[1:]).T).min() - r[k]
            spines.append((*end, radius, length, own, beside, len(dendrites) - 1))
    for _ in range(rng.integers(1, 12)):  # axons with swellings: they look like spines and are none
        p = path(rng, deep, rng.normal(0, 0.05), 0.4)
        if len(p) < 20:
            continue
        dye = 10 ** rng.uniform(-1.3, 0)
        add(p, np.pi * rng.uniform(0.05, 0.12) ** 2 * 0.08 * dye)
        for k in np.flatnonzero(rng.random(len(p)) < 0.08 / rng.uniform(3, 7)):
            swellings.append((*p[k], rng.uniform(0.15, 0.45)))
            add(p[k], 4 / 3 * np.pi * swellings[-1][3] ** 3 * dye)
    if rng.random() < 0.06:  # part of a cell body
        middle, r = rng.uniform([-3, -4, -4], [deep + 3, FIELD + 4, FIELD + 4]), rng.uniform(4, 7)
        q = rng.normal(size=(60000, 3))
        q *= r * rng.random((len(q), 1)) ** (1 / 3) / np.linalg.norm(q, axis=1)[:, None]
        add(middle + q, 4 / 3 * np.pi * r ** 3 / len(q) * 10 ** rng.uniform(-1.5, -0.3))
    n = int(rng.integers(300, 2500))  # what is too fine to be told apart
    add(rng.uniform(0, [deep, FIELD, FIELD], (n, 3)), rng.exponential(0.004, n))
    return np.concatenate(where), np.concatenate(much), dendrites, spines, swellings


def drawn(points, volume, shape):
    """The share of each cell of the grid that is filled, times the dye."""
    at = points / CELL
    low = np.floor(at).astype(int)
    part = at - low
    out = np.zeros(int(np.prod(shape)))
    for corner in np.ndindex(2, 2, 2):
        cell = low + corner
        ok = ((cell >= 0) & (cell < shape)).all(1)
        share = np.prod(np.where(corner, part, 1 - part), 1) * volume
        out += np.bincount(np.ravel_multi_index(cell[ok].T, shape), share[ok], len(out))
    return (out / CELL.prod()).reshape(shape).astype(np.float32)


def between(a, at, axis):
    at = np.clip(at, 0, a.shape[axis] - 1.001)
    i = at.astype(int)
    f = (at - i).astype(np.float32).reshape([-1 if k == axis else 1 for k in range(a.ndim)])
    return a.take(i, axis) * (1 - f) + a.take(i + 1, axis) * f


def peak(radius, wide):
    """How bright the middle of a ball becomes in the image, if its dye is 1. wide: spread of the focus (sigma: z, y, x), µm."""
    return 4 / 3 * np.pi * radius ** 3 / np.prod(np.sqrt(2 * np.pi * (np.square(wide) + radius ** 2 / 5)))


def clear(own, rest, total, photons, wide, step, beside_um):
    """1: a person would see this spine, 0: nobody would, 0.5: nobody can tell. own: its light in the middle of its image; rest: the light there without it,
    less the haze, at five places: there, 0.15 µm above, below, left and right of it; total: all light there; photons: of a pixel for a light of 1.
    wide: spread of the focus (sigma), step: of the recording, both z, y, x in µm.

    It has to stand out from the noise, and from what is there. On the steep flank of a shaft even a bright spot only makes the shaft a little wider:
    `bulge` is how far the outline moves, in µm."""
    pixels = np.pi * wide[1] * wide[2] / (step[1] * step[2]) * (1 + 2 * np.exp(-(step[0] / wide[0]) ** 2))  # that show it
    above_noise = own * np.sqrt(photons * pixels / max(total, 1e-6))
    rest = np.maximum(rest, 0.02 * own)
    more = np.log(1 + own / rest[0])
    steep = np.hypot(*(np.log(rest[a] / rest[b]) / 0.3 for a, b in ((1, 2), (3, 4))))
    bulge = more / max(steep, 1e-3)
    if above_noise < 2.5 or more < 0.1 or bulge < 0.1 or own < 0.08 * total:
        return 0.0
    return 1.0 if above_noise > 7 and more > 0.4 and bulge > 0.3 and own > 0.25 * total and beside_um > 0.2 else 0.5


AROUND = 0.15 * np.array([(0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)])  # µm: the five places of `clear`


def scene(seed, step, focus, photons, smooth=False):
    rng = np.random.default_rng(seed)
    dz, dy, dx = step
    deep = dz * DEPTHS
    shape = (int(round(deep / CELL[0])) + 1, 256, 256)
    points, volume, dendrites, spines, swellings = neuropil(rng, deep)
    filled = drawn(points, volume, shape)
    wide = np.array([rng.uniform(*focus[:2]), rng.uniform(*focus[2:]), 0])
    wide[2] = wide[1] * rng.uniform(0.9, 1.1)
    halo = rng.uniform(0, 0.15)
    light = (1 - halo) * ndimage.gaussian_filter(filled, wide / FWHM / CELL, truncate=3)
    light += halo * ndimage.gaussian_filter(filled, 2.5 * wide / FWHM / CELL, truncate=2)
    core = light.copy()
    haze = ndimage.zoom(rng.normal(0, 0.3, (3, 6, 6)), (shape[0] / 3, 256 / 6, 256 / 6), order=1)
    light += 10 ** rng.uniform(-2.2, -1.5) * np.exp(haze)
    if rng.random() < 0.15:  # the shadow of a vessel
        way, y, x = rng.uniform(0, np.pi), *np.mgrid[:256, :256] * CELL[1]
        far = np.abs((y - rng.uniform(0, FIELD)) * np.cos(way) + (x - rng.uniform(0, FIELD)) * np.sin(way))
        light *= (1 - rng.uniform(0.3, 0.9) * np.exp(-(far / rng.uniform(2, 6)) ** 4)).astype(np.float32)
    z = (np.arange(DEPTHS) + 0.5) * dz
    much = np.exp(rng.uniform(*np.log(photons)))
    marked, sigma = [], wide / FWHM
    for q in spines:
        at = z[np.abs(z - q[0]).argmin()]
        there = [ndimage.map_coordinates(a[int(round(at / CELL[0]))], ((np.array(q[1:3]) + AROUND) / CELL[1]).T, order=1, mode="nearest") for a in (core, light)]
        own = (1 - halo) * q[5] * peak(q[3], sigma) * np.exp(-0.5 * ((at - q[0]) / sigma[0]) ** 2)
        beside = there[0] - own * np.exp(-0.5 * ((AROUND / sigma[1:]) ** 2).sum(1))
        marked.append((*q, seed, clear(own, beside, there[1][0], much, sigma, step, q[6])))
    lines, pixels, square = np.arange(rng.uniform(0, dy), FIELD, dy), np.arange(rng.uniform(0, dx), FIELD, dx), (np.arange(SIDE) + 0.5) * PX
    slant, jump = rng.normal(0, (0.02, 0.03)), rng.normal(0, 0.06, (DEPTHS, 2))
    back = rng.normal(0, 0.06)  # a line of the resonant scanner that runs back lies beside those that run forth
    images = np.empty((DEPTHS, SIDE, SIDE), np.float32)
    for k, plane in enumerate(between(light, z / CELL[0], 0)):
        by = slant * (z[k] - deep / 2) + jump[k]
        a = between(plane, (lines + by[0]) / CELL[1], 0)
        both = [between(a[i::2], (pixels + by[1] + sign * back) / CELL[2], 1) for i, sign in ((0, 1), (1, -1))]
        a = np.empty((len(lines), len(pixels)), np.float32)
        a[::2], a[1::2] = both
        a = rng.poisson(a * much).astype(np.float32)
        y, x = (square - lines[0]) / dy, (square - pixels[0]) / dx
        images[k] = ndimage.map_coordinates(a, np.meshgrid(y, x, indexing="ij"), order=3, mode="nearest") if smooth else between(between(a, y, 0), x, 1)
    images -= images.min()
    images /= max(images.max(), 1e-6)
    return images.astype(np.float16), masks(z, dendrites, marked, swellings), marked


def mark_spines(out, z, spines):
    """out [depth, y, x]: YES in the image of each spine that is seen, OPEN where nobody can tell. spines: rows (z, y, x, radius, seen), µm."""
    y, x = np.mgrid[:SIDE, :SIDE] * PX + PX / 2
    for value in (OPEN, YES):
        for at_z, at_y, at_x, radius, seen in spines:
            for k in np.flatnonzero(np.abs(z - at_z) <= (SEEN if value == YES else HARDLY)) if seen >= (1 if value == YES else 0.5) else ():
                out[k][(y - at_y) ** 2 + (x - at_x) ** 2 <= max(0.25, radius) ** 2] = value


def masks(z, dendrites, spines, swellings=()):
    out = np.zeros((len(z), 2, SIDE, SIDE), np.uint8)
    for k, depth in enumerate(z):
        for value, more in ((OPEN, 1.0), (YES, 0.0)):
            for p, r, _ in dendrites:
                there = np.abs(p[:, 0] - depth) < SEEN + r + more
                at = np.floor(p[there, 1:] / PX).astype(int)
                at = at[((at >= 0) & (at < SIDE)).all(1)]
                if len(at):
                    line = np.ones((SIDE, SIDE), bool)
                    line[tuple(at.T)] = False
                    out[k, 0][ndimage.distance_transform_edt(line) * PX <= max(0.25, float(r[there].mean()))] = value
    # the swelling of an axon that touches a dendrite looks like a spine to everybody
    close = [q for q in swellings if any((np.hypot(np.hypot(*(p[:, 1:] - q[1:3]).T) - r, p[:, 0] - q[0]) < 1.5).any() for p, r, _ in dendrites)]
    mark_spines(out[:, 1], z, [(*q, 0.5) for q in close] + [(*q[:4], q[9]) for q in spines])
    out[:, 0][out[:, 1] == YES] = 0
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", type=Path)
    p.add_argument("--scenes", type=int, default=8000)
    p.add_argument("--z", type=float, default=2.0)
    p.add_argument("--y", type=float, default=0.54)
    p.add_argument("--x", type=float, default=0.27)
    p.add_argument("--focus", type=float, nargs=4, default=(2.8, 4.5, 0.6, 1.05))
    p.add_argument("--photons", type=float, nargs=2, default=(300, 2000))
    p.add_argument("--smooth", action="store_true")
    p.add_argument("--seed", type=int, default=1, help="another number gives other scenes")
    p.add_argument("--processes", type=int, default=max(1, cpu_count() // 2))
    a = p.parse_args()
    a.out.mkdir(parents=True)
    images = np.lib.format.open_memmap(a.out / "images.npy", "w+", np.float16, (a.scenes, DEPTHS, SIDE, SIDE))
    marks = np.lib.format.open_memmap(a.out / "masks.npy", "w+", np.uint8, (a.scenes, DEPTHS, 2, SIDE, SIDE))
    rows, first = [], a.seed * 10_000_000
    with Pool(a.processes) as pool:
        made = pool.imap(partial(scene, step=(a.z, a.y, a.x), focus=a.focus, photons=a.photons, smooth=a.smooth), range(first, first + a.scenes), chunksize=8)
        for k, (im, m, s) in enumerate(made):
            images[k], marks[k] = im, m
            rows += [(*r[:8], k, r[9]) for r in s]
            if k % 1000 == 999:
                print(k + 1, "scenes", flush=True)
    np.save(a.out / "spines.npy", np.array(rows))


if __name__ == "__main__":
    main()
