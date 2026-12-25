"""Made-up spines in real z series: images and masks for training and for testing, where only the spines are not real.

    python implant.py out_folder stacks_folder marks_folder name [name ...] --dendrites three --spines DeepD3_32F [--scenes 8000] [--days]

A network that has learned from simulate.py alone takes the uneven shafts of real dendrites for rows of spines. Here everything is as the microscope
shows it, and spines are added beside the shafts: their light, with its own noise, in the pixels of the recording. So the network sees the texture of
real shafts, and it is known where there is a spine. Where a real one may be (all that the network --spines gives at least 0.1, and bright dots beside a
dendrite), nobody can tell, and it counts neither way.

stacks_folder: where `candidates.py read` has put the z series (name.stack). marks_folder: name_network.npz with dendrite and spine, [depth, y, x] as 0 to
255 at 0.135 µm, of the network that finds the dendrites (--dendrites) and of the one for the spines (--spines).
--days: recordings of which again.py has written name_days.npy also teach their real spines: what is there on several days is a spine, what is marked on
this day alone is none. Half of the scenes of such a recording are around them.
--focus: length and width of the focus in the images, µm. --photons: of a pixel for each count in the averaged image (frames / counts of a photon).
Written: the files of simulate.py, and plain.npy: the same images without the added spines, where every further mark is a wrong one.
"""

import argparse
import pickle
from functools import partial
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from candidates import dots
from scipy import ndimage
from simulate import AROUND, DEPTHS, FWHM, PX, SEEN, SIDE, YES, clear, mark_spines, peak

from pyris.engine.twophoton import spines

LARGE_UM3 = 5.0  # of a dendrite
DRAWS = 10


class Recording:
    """What is needed of a z series. shaft, doubt: [depth, y, x] in fine pixels."""

    def __init__(self, stacks: Path, marks: Path, name: str, dendrites: str, spine: str, days: bool = False):
        stack = pickle.loads((stacks / f"{name}.stack").read_bytes())
        self.raw, self.step = stack.images, np.array(stack.size_um, float)
        fine, self.fine = spines.resampled(stack.images, stack.size_um, (PX, PX))
        with np.load(marks / f"{name}_{dendrites}.npz") as f:
            self.dendrite = f["dendrite"]
        with np.load(marks / f"{name}_{spine}.npz") as f:
            real = f["spine"]
        labels, n = ndimage.label(self.dendrite > 127, np.ones((3, 3, 3), bool))
        large = np.bincount(labels.ravel(), minlength=n + 1) * np.prod(self.fine) >= LARGE_UM3
        large[0] = False
        self.shaft = large[labels]
        self.edges = np.argwhere(self.shaft & ~ndimage.binary_erosion(self.shaft, np.ones((1, 3, 3), bool), border_value=1))
        doubt = real > 25
        for z, y, x in dots(fine, self.shaft, self.fine):
            doubt[z, max(0, y - 3):y + 4, max(0, x - 3):x + 4] = True
        self.doubt = ndimage.binary_dilation(doubt, np.ones((3, 5, 5), bool))
        file, self.real = marks / f"{name}_days.npy", np.empty((0, 3))
        if days and file.exists():
            told = np.load(file)
            self.real = told[told[:, 3] == 1, :3]
            for z, y, x in np.round(told[told[:, 3] == 0, :3]).astype(int):
                self.doubt[max(0, z - 1):z + 2, max(0, y - 4):y + 5, max(0, x - 4):x + 5] = False
        # the light without the noise, and what is behind everything
        self.calm = ndimage.gaussian_filter(self.raw, (0, 0.25 / self.step[1], 0.25 / self.step[2]))
        wide = [1, *(2 * int(2.5 / d) + 1 for d in self.step[1:])]
        self.behind = ndimage.uniform_filter(ndimage.minimum_filter(self.calm, wide), wide)
        self.dark = float(np.percentile(self.calm, 0.1))
        self.margin = np.ceil((1 + (np.abs(stack.shifts).max(0) if stack.shifts is not None else 0) * self.step[1:]) / PX).astype(int)  # there not every depth has an image

    def light(self, image, y, x):
        """At places in µm."""
        return ndimage.map_coordinates(image, [np.atleast_1d(y) / self.step[1] - 0.5, np.atleast_1d(x) / self.step[2] - 0.5], order=1, mode="nearest")


def shafts(rng, r, corner):
    """Places at the edges of the dendrites in this block: (depth, middle of the shaft and way out of it as y, x, half of its width as it is marked), µm."""
    at = np.array(corner[1:])
    here = r.edges[((r.edges >= corner) & (r.edges < np.array(corner) + (DEPTHS, SIDE, SIDE))).all(1)]
    length = len(here) * PX / 4  # µm of dendrite: two edges, and each is seen in about two depths
    maps = {}
    for k, y, x in here[rng.permutation(len(here))[:min(16, rng.poisson(length * rng.uniform(0.1, 1.5)))]]:
        if k not in maps:
            shaft = r.shaft[k, at[0]:at[0] + SIDE, at[1]:at[1] + SIDE]
            inside, outside = ndimage.distance_transform_edt(shaft), ndimage.distance_transform_edt(~shaft)
            maps[k] = inside, np.gradient(ndimage.gaussian_filter(outside - inside, 1.5))
        inside, slope = maps[k]
        way = np.array([g[y - at[0], x - at[1]] for g in slope])
        if (size := np.hypot(*way)) > 0.3:
            way /= size
            inner = np.clip(np.round([np.array((y, x)) - at - way * d for d in range(14)]).astype(int), 0, SIDE - 1)
            deep = inside[tuple(inner.T)]
            yield k, (inner[deep.argmax()] + 0.5 + at) * PX, way, deep.max() * PX


def spine(rng, r, wide, k, centre, way, thick):
    """One that could be at this place: (z, y, x in µm of the field, radius, length, light, beside)."""
    shaft = thick if thick > 0.3 else rng.uniform(0.15, 0.35)  # the marks of a dendrite are never thinner
    length = float(np.clip(rng.lognormal(np.log(0.8), 0.4), 0.3, 2.2))
    radius = float(np.clip(rng.lognormal(np.log(0.26), 0.35), 0.1, 0.5))
    turn = rng.uniform(0, 2 * np.pi)
    beside = (thick + length) * abs(np.cos(turn)) - thick
    z = (k + 0.5) * r.step[0] + rng.uniform(-1, 1) + (thick + length) * np.sin(turn)
    dye = (r.light(r.calm[k], *centre) - r.light(r.behind[k], *centre))[0] / (1 - np.exp(-shaft ** 2 / (2 * wide[0] * wide[1])))  # a thin shaft does not fill the focus
    return z, *(centre + way * (thick + beside)), radius, length, dye * np.exp(rng.normal(0, 0.35)) * peak(radius, wide), beside


def scene(rng, r, focus, photons):
    """Images with and without the added spines, masks, and the rows of the spines."""
    some = r.real if len(r.real) and rng.random() < 0.5 else r.edges
    k, y, x = np.round(some[rng.integers(len(some))]).astype(int)
    low, high = np.array([0, *r.margin]), np.array(r.shaft.shape) - [DEPTHS, SIDE + r.margin[0], SIDE + r.margin[1]]
    corner = np.clip([k - rng.integers(DEPTHS), *((y, x) - rng.integers(16, SIDE - 16, 2))], low, np.maximum(low, high))
    k0, y0, x0 = corner
    block = slice(k0, k0 + DEPTHS), slice(y0, y0 + SIDE), slice(x0, x0 + SIDE)
    wide = np.array(focus) * rng.uniform(0.85, 1.15, 2) / FWHM
    wide = wide[[0, 1, 1]]
    z = (np.arange(k0, k0 + DEPTHS) + 0.5) * r.step[0]
    lines, pixels = ((np.arange(SIDE) + c + 0.5) * f / d - 0.5 for c, f, d in zip((y0, x0), r.fine[1:], r.step[1:]))  # of the fine pixels, in those of the recording
    a, b = int(lines[0]) - 1, int(pixels[0]) - 1
    raw = r.raw[block[0], max(0, a):int(lines[-1]) + 3, max(0, b):int(pixels[-1]) + 3]
    y, x = (np.arange(raw.shape[1]) + max(0, a) + 0.5) * r.step[1], (np.arange(raw.shape[2]) + max(0, b) + 0.5) * r.step[2]
    more, marked = np.zeros(raw.shape), []
    real = [((d + 0.5) * r.step[0], (v + 0.5) * PX, (u + 0.5) * PX) for d, v, u in r.real[((r.real > corner - 1) & (r.real < corner + (DEPTHS, SIDE, SIDE))).all(1)]]
    for shaft in shafts(rng, r, corner):
        for tried in range(DRAWS):  # most spines cannot be seen: up to so many are drawn, until one is clear
            q = spine(rng, r, wide, *shaft)
            at = np.array(q[:3])
            plane = int(np.abs(z - at[0]).argmin())
            voxel = tuple(np.round([plane + k0, *(at[1:] / PX - 0.5)]).astype(int))
            if abs(z[plane] - at[0]) > SEEN or (at[1:] < corner[1:] * PX + 0.3).any() or (at[1:] > (corner[1:] + SIDE) * PX - 0.3).any():
                continue
            if r.shaft[voxel] or r.doubt[voxel] or any(np.hypot(*(at[1:] - o[1:3])) < 1.0 and abs(at[0] - o[0]) < 4 for o in [*marked, *real]):
                continue
            own = q[5] * np.exp(-0.5 * ((z[plane] - at[0]) / wide[0]) ** 2)
            there = [r.light(image[voxel[0]], *(at[1:] + AROUND).T) for image in (r.calm, r.behind)]
            seen = clear(own, there[0] - there[1], there[0][0] - r.dark + own, photons, wide, r.step, q[6])
            if seen == 1 or seen and rng.random() < 0.1:
                marked.append((*q, 0, 0, seen))
                shape = [np.exp(-0.5 * ((v - c) / w) ** 2) for v, c, w in zip((z, y, x), at, wide)]
                more += q[5] * shape[0][:, None, None] * shape[1][:, None] * shape[2]
                break
    seen = np.stack([raw, raw + rng.poisson(more * photons) / photons]).astype(np.float32)
    seen = spines._linear(spines._linear(seen, lines - max(0, a), 2), pixels - max(0, b), 3)
    seen -= seen.min((1, 2, 3), keepdims=True)
    seen /= np.maximum(seen.max((1, 2, 3), keepdims=True), 1e-6)
    marked = [(q[0] - k0 * r.step[0], q[1] - y0 * PX, q[2] - x0 * PX, *q[3:]) for q in marked]
    masks = np.zeros((DEPTHS, 2, SIDE, SIDE), np.uint8)
    masks[:, 0] = np.select([r.dendrite[block] > 127, r.dendrite[block] > 50], [1, 2], 0)
    masks[:, 1] = 2 * r.doubt[block]
    corner_um = np.array([k0 * r.step[0], y0 * PX, x0 * PX])
    mark_spines(masks[:, 1], z - corner_um[0], [(*(np.array(q) - corner_um), 0.3, 1) for q in real] + [(*q[:4], q[9]) for q in marked])
    masks[:, 0][masks[:, 1] == YES] = 0
    return seen[1].astype(np.float16), seen[0].astype(np.float16), masks, marked


def some(job, a):
    """The scenes of one recording."""
    number, name, first, last = job
    r, rows = Recording(a.stacks, a.marks, name, a.dendrites, a.spines, a.days), []
    if not len(r.edges) or len(r.raw) < DEPTHS:
        raise SystemExit(f"{name}: no dendrite, or fewer than {DEPTHS} depths")
    images, plain, masks = (np.load(a.out / f"{n}.npy", mmap_mode="r+") for n in ("images", "plain", "masks"))
    rng = np.random.default_rng([a.seed, number])
    for k in range(first, last):
        images[k], plain[k], masks[k], marked = scene(rng, r, a.focus, a.photons)
        rows += [(*q[:8], k, q[9]) for q in marked]
    return name, rows


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", type=Path)
    p.add_argument("stacks", type=Path)
    p.add_argument("marks", type=Path)
    p.add_argument("recordings", nargs="+")
    p.add_argument("--dendrites", required=True, help="name of a network, as in the names of the files")
    p.add_argument("--spines", required=True)
    p.add_argument("--scenes", type=int, default=8000)
    p.add_argument("--days", action="store_true")
    p.add_argument("--focus", type=float, nargs=2, default=(3.7, 0.95))
    p.add_argument("--photons", type=float, default=200 / 52)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--processes", type=int, default=4, help="so many recordings at the same time")
    a = p.parse_args()
    a.out.mkdir(parents=True)
    for n, kind, shape in (("images", np.float16, ()), ("plain", np.float16, ()), ("masks", np.uint8, (2,))):
        np.lib.format.open_memmap(a.out / f"{n}.npy", "w+", kind, (a.scenes, DEPTHS, *shape, SIDE, SIDE)).flush()
    ends = np.linspace(0, a.scenes, len(a.recordings) + 1).astype(int)
    rows = []
    with Pool(min(a.processes, len(a.recordings))) as pool:
        for name, found in pool.imap(partial(some, a=a), [(i, name, *ends[i:i + 2]) for i, name in enumerate(a.recordings)]):
            rows += found
            print(f"{name}: {sum(q[9] == 1 for q in found)} spines that can be seen, {sum(q[9] == 0.5 for q in found)} on the edge of it", flush=True)
    np.save(a.out / "spines.npy", np.array(rows))


if __name__ == "__main__":
    main()
