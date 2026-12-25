"""Dendrites with known spines, as a two-photon microscope would record them: images and masks for training, without labelling by hand.

    python simulate.py out_folder --scenes 8000 [--z 2 --y 0.54 --x 0.27] [--photons 300 2000] [--smooth] [--seed 1]

--z, --y, --x: from one depth, line and pixel to the next, in µm, as the z series are recorded.
--focus: length and width of the focus in µm (full width at half maximum), lowest and highest of each: 2.8 4.5 0.6 1.05
--photons: of a pixel in the averaged image if the whole focus is filled with the brightest dye, lowest and highest.
--smooth: between the lines and pixels that are recorded the image goes on as a smooth curve (a cubic spline), not straight as pyRIS does it now.

A scene is 17 x 17 µm and 7 depths. Its images have square pixels of 0.135 µm, as pyRIS gives them to the network. Everything that is not
known of the real recordings is drawn anew for each scene: focus, light, background, a rest of movement between the depths.
Written: images.npy [scene, depth, y, x] 0 to 1, masks.npy [scene, depth, (dendrite, spine), y, x], spines.npy (one row for each spine, see `ROW`).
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
SEEN = 1.25  # µm: a spine is marked in the depths that are not farther from its middle
ROW = "z_um y_um x_um radius_um length_um dye beside_um dendrite scene".split()  # beside: from the edge of the dendrite, seen from above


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


def neuropil(rng, deep):
    """Points with their volume (µm³ x dye), dendrites [(path, radius, dye)] and spines [ROW without the scene]."""
    where, much, dendrites, spines = [], [], [], []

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
        r = np.clip(r * (1 + 0.9 * rng.uniform(0, 1.3) * ndimage.gaussian_filter1d(rng.normal(0, 1, len(p)), 10)), 0.12, 2)
        along, a, b = across(p)
        n = 60 if trunk else 24
        out, turn = np.sqrt((np.arange(n) + 0.5) / n), (np.arange(n) + 0.5) * 2.39996
        disc = out[None, :, None] * (np.cos(turn)[None, :, None] * a[:, None] + np.sin(turn)[None, :, None] * b[:, None])
        add((p[:, None] + r[:, None, None] * disc).reshape(-1, 3), np.repeat(np.pi * r ** 2 * 0.08 / n * dye, n))
        dendrites.append((p, r, dye))
        for k in np.flatnonzero(rng.random(len(p)) < 0.08 * (rng.uniform(0, 0.4) if trunk else rng.uniform(0.2, 1.8))):
            turn = rng.uniform(0, 2 * np.pi)
            d = np.cos(turn) * a[k] + np.sin(turn) * b[k] + rng.normal(0, 0.3) * along[k]
            d /= np.linalg.norm(d)
            length = float(np.clip(rng.lognormal(np.log(0.8), 0.4), 0.3, 2.2))
            radius = float(np.clip(rng.lognormal(np.log(0.23), 0.3), 0.1, 0.5))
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
            add(p[k], 4 / 3 * np.pi * rng.uniform(0.15, 0.45) ** 3 * dye)
    if rng.random() < 0.06:  # part of a cell body
        middle, r = rng.uniform([-3, -4, -4], [deep + 3, FIELD + 4, FIELD + 4]), rng.uniform(4, 7)
        q = rng.normal(size=(60000, 3))
        q *= r * rng.random((len(q), 1)) ** (1 / 3) / np.linalg.norm(q, axis=1)[:, None]
        add(middle + q, 4 / 3 * np.pi * r ** 3 / len(q) * 10 ** rng.uniform(-1.5, -0.3))
    n = int(rng.integers(300, 2500))  # what is too fine to be told apart
    add(rng.uniform(0, [deep, FIELD, FIELD], (n, 3)), rng.exponential(0.004, n))
    return np.concatenate(where), np.concatenate(much), dendrites, spines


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


def scene(seed, step, focus, photons, smooth=False):
    rng = np.random.default_rng(seed)
    dz, dy, dx = step
    deep = dz * DEPTHS
    shape = (int(round(deep / CELL[0])) + 1, 256, 256)
    points, volume, dendrites, spines = neuropil(rng, deep)
    filled = drawn(points, volume, shape)
    wide = np.array([rng.uniform(*focus[:2]), rng.uniform(*focus[2:]), 0])
    wide[2] = wide[1] * rng.uniform(0.9, 1.1)
    halo = rng.uniform(0, 0.15)
    light = (1 - halo) * ndimage.gaussian_filter(filled, wide / FWHM / CELL, truncate=3)
    light += halo * ndimage.gaussian_filter(filled, 2.5 * wide / FWHM / CELL, truncate=2)
    haze = ndimage.zoom(rng.normal(0, 0.3, (3, 6, 6)), (shape[0] / 3, 256 / 6, 256 / 6), order=1)
    light += 10 ** rng.uniform(-2.2, -1.5) * np.exp(haze)
    if rng.random() < 0.15:  # the shadow of a vessel
        way, y, x = rng.uniform(0, np.pi), *np.mgrid[:256, :256] * CELL[1]
        far = np.abs((y - rng.uniform(0, FIELD)) * np.cos(way) + (x - rng.uniform(0, FIELD)) * np.sin(way))
        light *= (1 - rng.uniform(0.3, 0.9) * np.exp(-(far / rng.uniform(2, 6)) ** 4)).astype(np.float32)
    z = (np.arange(DEPTHS) + 0.5) * dz
    much = np.exp(rng.uniform(*np.log(photons)))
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
    return images.astype(np.float16), masks(z, dendrites, spines), [(*s, seed) for s in spines]


def masks(z, dendrites, spines):
    y, x = np.mgrid[:SIDE, :SIDE] * PX + PX / 2
    out = np.zeros((len(z), 2, SIDE, SIDE), bool)
    for k, depth in enumerate(z):
        for p, r, _ in dendrites:
            there = np.abs(p[:, 0] - depth) < SEEN + r
            at = np.floor(p[there, 1:] / PX).astype(int)
            at = at[((at >= 0) & (at < SIDE)).all(1)]
            if len(at):
                line = np.ones((SIDE, SIDE), bool)
                line[tuple(at.T)] = False
                out[k, 0] |= ndimage.distance_transform_edt(line) * PX <= max(0.25, float(r[there].mean()))
        for s in spines:
            if abs(s[0] - depth) <= SEEN:
                out[k, 1] |= (y - s[1]) ** 2 + (x - s[2]) ** 2 <= max(0.25, s[3]) ** 2
    out[:, 0] &= ~out[:, 1]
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
    marks = np.lib.format.open_memmap(a.out / "masks.npy", "w+", bool, (a.scenes, DEPTHS, 2, SIDE, SIDE))
    rows, first = [], a.seed * 10_000_000
    with Pool(a.processes) as pool:
        made = pool.imap(partial(scene, step=(a.z, a.y, a.x), focus=a.focus, photons=a.photons, smooth=a.smooth), range(first, first + a.scenes), chunksize=8)
        for k, (im, m, s) in enumerate(made):
            images[k], marks[k] = im, m
            rows += [(*r[:-1], k) for r in s]
            if k % 1000 == 999:
                print(k + 1, "scenes", flush=True)
    np.save(a.out / "spines.npy", np.array(rows))


if __name__ == "__main__":
    main()
