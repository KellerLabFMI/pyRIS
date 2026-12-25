"""The check of a z series itself: how the image moves with z and during each depth, and which depths have no light or show another one. What is
found, and how it is said: stackcheck.py, which needs no scipy, for that takes a third of a second to load."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
from scipy import fft, ndimage

from .stackcheck import SMALL, SMALL_PX, Found
from .zlayout import Layout
from .zstack import PIECES, Aligner, follow

EACH = 3  # frames that are looked at, from the middle of each piece of a depth
MOST_UM, MOST_PX = 5.0, 20  # from one depth to the next; pixels if their size is not known
PARTS, PART = (3, 5), (2, 3)  # so many of them along lines and pixels, each a half and a third of the field: they overlap
LIKELY = 3.0, 10.0  # µm, pixels: a movement by so much from one depth to the next needs twice the evidence of a small one
AGREE = 0.03  # µm per µm of z: so close the parts have to be, or to a third of the movement
FAR = 3  # depths: a frame is not looked for further away from its own


class _Parts:
    """Compares two images in overlapping parts that count alike, so that one bright dendrite, which can run obliquely, does not decide for all."""

    def __init__(self, shape, most: int, um: np.ndarray, likely: float):
        size = tuple(n // k for n, k in zip(shape, PART))
        many = PARTS
        if min(size) < 48:
            size, many = tuple(shape), (1, 1)
        self.cuts = [(slice(y, y + size[0]), slice(x, x + size[1])) for y in np.linspace(0, shape[0] - size[0], many[0]).astype(int)
                     for x in np.linspace(0, shape[1] - size[1], many[1]).astype(int)]
        self.one = Aligner(np.zeros(size, np.float32), most)
        self.favour = 1 / (1 + ((self.one.ys[:, None] * um[0]) ** 2 + (self.one.xs * um[1]) ** 2) / likely ** 2)

    def waves(self, image: np.ndarray) -> np.ndarray:
        return np.stack([self.one.waves(image[c]) for c in self.cuts])

    def step(self, waves: np.ndarray, before: np.ndarray) -> tuple | None:
        """(by how much the image has to be moved to lie on the one before, the same for each part or NaN), or None if it is not clear."""
        c = self.one.likeness(waves, before)
        c /= c.std((1, 2), keepdims=True) + 1e-12
        by = self.one.top(c.mean(0), True, self.favour)
        return None if by is None else (np.array(by), np.array([self.one.top(p, True, self.favour) or (np.nan, np.nan) for p in c]))


def _clearest(movies, layout: Layout, stack: int):
    """The channel with most to see: what two halves of a few frames have in common, against their noise."""
    best, most = movies[0], -np.inf
    for m in movies:
        there = layout.numbers(m.n, stack)
        score = 0.0
        for d in {len(there) // 4, len(there) // 2, 3 * len(there) // 4}:
            good = [i for i in there[d][1] if not m.blank[i]][:16]
            if len(good) > 1:
                seen = [ndimage.gaussian_filter(np.mean(half, axis=0, dtype=np.float32), 1) for half in (list(m.rows(good[k::2], 0, m.height)) for k in (0, 1))]
                score += float(np.corrcoef(seen[0].ravel(), seen[1].ravel())[0, 1])
        if score > most:
            best, most = m, score
    return best


def look(movies, layout: Layout, stack: int = 0, step=lambda done, of: None) -> Found:
    """movies: the channels of a recording. The one with most to see is taken, for they all move alike. step() is called before every depth, and may wait."""
    movie = movies[0] if len(movies) == 1 else _clearest(movies, layout, stack)
    there, depths = layout.numbers(movie.n, stack), len(layout.z_um)
    if len(there) < 2:
        raise ValueError("This file has fewer than two depths of the stack.")
    um = np.array(layout.um_per_px[::-1], float)
    known = um.min() > 0 and layout.step_um > 0
    um = um if known else np.ones(2)
    small, step_um = np.array(SMALL if known else SMALL_PX), layout.step_um if known else 1.0
    most = max(2, int(round(MOST_UM / um.min()))) if known else MOST_PX
    parts = _Parts((movie.height, movie.width), most, um, LIKELY[0 if known else 1])
    pieces = min(PIECES, layout.frames // EACH) if layout.frames >= 4 * EACH else 1
    shown = _Shown(depths, pieces)
    at, steps, against, unclear = {}, {}, [], []  # place of each depth; steps between neighbours; what the parts moved more than the whole
    last, seen, within, during, lost, so_far = [], {}, {}, {}, 0, np.zeros(2)
    for k, (d, frames) in enumerate(there):
        step(k, len(there))
        good = [i for i in frames if not movie.blank[i]]
        lost += len(frames) - len(good)
        if not good:
            continue
        time = (np.array(good) + layout.first) % layout.frames
        piece = time * pieces // layout.frames
        chosen = np.concatenate([_middle(np.flatnonzero(piece == p), PIECES * EACH // pieces) for p in range(pieces)])
        images = list(movie.rows([good[i] for i in chosen], 0, movie.height))
        numbers, piece = np.unique(piece[chosen] if pieces >= 4 else chosen, return_inverse=True)
        means = [np.mean([images[i] for i in np.flatnonzero(piece == p)], axis=0, dtype=np.float32) for p in range(len(numbers))]
        ways = follow(means, most, um if known else None)
        if ways is None:  # they show too little
            ways = np.zeros((len(numbers), 2))
        else:
            within[d] = np.hypot(*((ways - np.median(ways, axis=0)) * um).T)
            if np.percentile(within[d], 90) > small[1]:
                during[d] = tuple((float(time[chosen[piece == p]].mean()), *(round(float(v), 3) for v in way)) for p, way in enumerate(ways))
            images = [np.roll(a, np.round(ways[p]).astype(int), (0, 1)) for a, p in zip(images, piece)]
        halves = [np.mean(images[i::2] or images, axis=0, dtype=np.float32) for i in (0, 1)]  # with a noise of their own
        mean = (halves[0] + halves[1]) / 2
        # its square root: the noise is the same everywhere, and bright dendrites do not outweigh the dim ones
        this = SimpleNamespace(number=d, halves=halves, waves=parts.waves(np.sqrt(np.clip(mean - np.percentile(mean, 1), 0, None))))
        noise = float(np.mean((halves[0] - halves[1]) ** 2))  # of the difference of two halves, for each pixel
        structure = ndimage.gaussian_filter(halves[0] - halves[0].mean(), 1.0)
        seen[d] = about = SimpleNamespace(noise=noise, structure=_product(structure, halves[1] - halves[1].mean(), noise / 2), change=None)
        for other in last[::-1]:  # the nearest before it with which it can be compared
            got = parts.step(this.waves, other.waves)
            if got is not None:
                at[d], so_far = (other.number, got[0]), other.so_far + got[0]
                break
        this.so_far = so_far
        shown.add(d, dict(zip(numbers, zip(means, ways + so_far))))
        if last and last[-1].number == d - 1:
            before = last[-1]
            if at.get(d, (None,))[0] == d - 1:
                steps[d] = at[d][1]
                against.append(got[1] - got[0])
            else:
                unclear.append(d)
            if len(images) > 1:  # what is new in this depth, without the noise of the means
                new = ndimage.gaussian_filter(halves[0] - before.halves[0], 1.0)
                about.change = _product(new - new.mean(), halves[1] - before.halves[1], (noise + seen[d - 1].noise) / 2)
        last = [*last[-2:], this]
    dark = _dark(seen, depths)
    for d in dark:
        steps.pop(d, None), steps.pop(d + 1, None)
    measured = len(steps) >= max(3, len(there) // 2)
    even = np.median(list(steps.values()), axis=0) if measured else np.zeros(2)
    place = np.zeros((depths, 2))
    for d in range(1, depths):
        other, by = at[d] if d in at and d not in dark else (d - 1, even)
        place[d] = place[other] + by
    jumps = np.array([np.hypot(*((by - even) * um)) for by in steps.values()])
    even_out = measured and _agree(against, even * um / step_um, um / step_um, known)
    if not even_out:
        place -= np.arange(depths)[:, None] * even
    place -= np.median(place, axis=0)
    if not steps or np.hypot(*(place * um).T).max() < small[0] and jumps.max(initial=0) < small[1]:
        place, even_out = np.zeros((depths, 2)), False
    elsewhere = shown.elsewhere(layout)
    moved = np.concatenate([*within.values()] or [[]])
    return Found(shifts=tuple(tuple(round(float(v), 3) for v in by) for by in place), even=tuple(round(float(v), 4) for v in even), even_out=bool(even_out),
                 jump=round(float(jumps.max(initial=0)), 3), unclear=tuple(d for d in unclear if d not in dark and d - 1 not in dark),
                 within=round(float(np.percentile(moved, 90)), 3) if len(within) > len(there) / 2 else None,
                 during=tuple(during.get(d, ()) for d in range(depths)) if during else (),
                 elsewhere=elsewhere, dark=dark, same=tuple(d for d in _same(seen) if d not in {e[0] for e in elsewhere}), lost=lost)


def _middle(numbers: np.ndarray, n: int) -> np.ndarray:
    """So many of them, evenly spread."""
    return numbers[((np.arange(min(n, len(numbers))) + 0.5) * len(numbers) / max(1, min(n, len(numbers)))).astype(int)]


class _Shown:
    """Which depth do the pieces of the frames show? Each is compared with the images of the depths near it. These are the means of the pieces that show them,
    so they are made again when a piece has found its place, until nothing changes."""

    SIZE = 200  # lines and pixels are put together until there are no more than this

    def __init__(self, depths: int, pieces: int):
        self.depths, self.pieces = depths, pieces
        self.like = np.zeros((depths, pieces, depths, pieces), np.float32)  # products of the images of all pieces that are near each other
        self._last: dict[int, np.ndarray] = {}

    def add(self, d: int, means: dict) -> None:
        """means: {number of a piece: (the mean of its frames, (lines, pixels) by which it has to be moved to lie on the first depth)}"""
        if self.pieces < 4:
            return
        self._last = {e: a for e, a in self._last.items() if d - e <= FAR}
        some = {p: self._structures(*what) for p, what in means.items()}
        self._last[d] = seen = np.zeros((self.pieces, next(iter(some.values())).size), np.float32)
        for p, a in some.items():
            seen[p] = a
        for e, other in self._last.items():
            self.like[d, :, e] = seen @ other.T
            self.like[e, :, d] = self.like[d, :, e].T

    def _structures(self, image: np.ndarray, way: np.ndarray) -> np.ndarray:
        """What sticks out of its surroundings, from the square root of the light: as in the comparison of the depths. Moved exactly: half a pixel aside, thin
        structures look less like themselves than like those of the next depth."""
        whole = np.round(way).astype(int)
        image, rest = np.roll(image, whole, (0, 1)), way - whole
        by = [-(-n // self.SIZE) for n in image.shape]
        h, w = (n // b for n, b in zip(image.shape, by))
        y, x = fft.fftfreq(h)[:, None], fft.rfftfreq(w)  # a Gaussian of 0.7, and the rest of the way
        turn = np.exp(-2 * (np.pi * 0.7) ** 2 * (y ** 2 + x ** 2) - 2j * np.pi * (y * rest[0] / by[0] + x * rest[1] / by[1])).astype(np.complex64)
        image = fft.irfft2(fft.rfft2(image[:h * by[0], :w * by[1]].reshape(h, by[0], w, by[1]).mean((1, 3))) * turn, (h, w))
        image = np.sqrt(np.clip(image - np.percentile(image, 1), 0, None))
        return (image - ndimage.uniform_filter(image, 9)).ravel()

    def places(self) -> np.ndarray:
        """[depth, piece]: the depth that it shows, in parts of a depth. Where that cannot be told, its own."""
        n = self.depths * self.pieces
        own = np.repeat(np.arange(self.depths), self.pieces)
        like = self.like.reshape(n, n).astype(float)
        there = like.diagonal() > 0
        np.fill_diagonal(like, 0)  # of a piece with itself: its noise too
        near = np.abs(own[:, None] - np.arange(self.depths)) <= FAR
        shows, z = own, own.astype(float)
        for _ in range(12):
            of = ((shows[:, None] == np.arange(self.depths)) & there[:, None]).astype(float)  # which pieces make the image of a depth
            many = of.sum(0)
            product = like @ of / np.maximum(many - of, 1)  # of each piece with the image of each depth, itself left out
            power = (of * product).sum(0) / np.maximum(many, 1)
            spread = np.sqrt((of * (product - power) ** 2).sum(0) / np.maximum(many, 1))
            between = of.T @ product / np.maximum(many, 1)[:, None]
            clear = np.flatnonzero((many > 1) & (power > 2 * spread))
            at_own = np.where(np.isin(own, clear), product[np.arange(n), own] / np.sqrt(np.maximum(power, 1e-12))[own], -np.inf)
            best, z = np.full(n, -np.inf), own.astype(float)
            part = np.linspace(0, 1, 11)[:, None]
            for a, b in zip(clear[:-1], clear[1:]):  # and with what is between the two
                both = (1 - part) * product[:, a] + part * product[:, b]
                both /= np.sqrt((1 - part) ** 2 * power[a] + 2 * part * (1 - part) * max(0, between[a, b]) + part ** 2 * power[b])
                k = both.argmax(0)
                value = np.where(near[:, a] & near[:, b] & there, both[k, np.arange(n)], -np.inf)
                z, best = np.where(value > best, a + (b - a) * part[k, 0], z), np.maximum(best, value)
            better = np.where(np.isfinite(best) & (at_own > 0), best / np.maximum(at_own, 1e-9) - 1, 0).reshape(self.depths, -1)
            noise = np.median(np.abs(np.diff(better, axis=1))) / 0.95
            # it stays, unless another depth is clearly nearer, and looks like that depth
            z = np.where((better < 0.02 + 3 * noise).ravel() & (at_own > 0) | (best < 0.5 * np.sqrt(np.maximum(power, 0))[np.round(z).astype(int)]), own, z)
            z = ndimage.median_filter(z.reshape(self.depths, -1), (1, 3), mode="nearest").ravel()
            before, shows = shows, np.where(np.isin(np.round(z), clear), np.round(z), own).astype(int)
            if (shows == before).all():
                break
        return z.reshape(self.depths, -1)

    def elsewhere(self, layout: Layout) -> tuple:
        """As in Found."""
        if self.pieces < 4:
            return ()
        z = self.places()
        if np.median(np.abs(np.diff(z, axis=1))) / 0.95 > 0.25:  # nothing but noise
            return ()
        out, edges = [], [-(-p * layout.frames // self.pieces) for p in range(self.pieces + 1)]
        for d, row in enumerate(np.round(z).astype(int)):
            for p in np.flatnonzero(row != d):
                if out and out[-1][0] == d and out[-1][2] == edges[p] and out[-1][3] == row[p]:
                    out[-1][2] = edges[p + 1]
                else:
                    out.append([d, edges[p], edges[p + 1], int(row[p])])
        return tuple(map(tuple, out))


def _product(smooth: np.ndarray, other: np.ndarray, noise: float) -> tuple[float, float]:
    """(sum of the product of two images, its error if only the other has noise, so much in each pixel)."""
    return float(np.vdot(smooth, other)), float(np.sqrt(np.vdot(smooth, smooth) * noise))


def _agree(against: list, even: np.ndarray, to_um: np.ndarray, known: bool) -> bool:
    """Whether the parts of the field move evenly as the whole does. against: [step][part] what it moved more than the whole, to_um: per µm of z."""
    against = np.array(against, float)
    if against.ndim < 3 or against.shape[1] < 4:
        return False
    enough = np.isfinite(against[..., 0]).sum(0) >= max(3, len(against) // 3)
    if enough.sum() < 4:
        return False
    more = np.hypot(*(np.nanmedian(against[:, enough], axis=0) * to_um).T)
    return bool(np.median(more) < max(AGREE if known else 0.05, np.hypot(*even) / 3))


def _dark(seen: dict, depths: int) -> tuple:
    """Depths with hardly any light beside brighter ones on both sides, and all after (or before) the light went off at once. The light is measured by its
    noise: the level alone does not say where zero is."""
    light = np.array([seen[d].noise if d in seen else np.nan for d in range(depths)])
    out = []
    for d in np.flatnonzero(np.isfinite(light)):
        left, right = light[max(0, d - 2):d], light[d + 1:d + 3]
        if np.isfinite(left).any() and np.isfinite(right).any() and light[d] < 0.2 * min(np.nanmax(left), np.nanmax(right)):
            out.append(int(d))
    for number, way in ((lambda k: k, light), (lambda k: depths - 1 - k, light[::-1])):
        off = [k for k in range(1, depths) if way[k] < 0.1 * way[k - 1] and np.nanmax(way[k:]) < 0.1 * way[k - 1]]
        if off:
            out += [number(k) for k in range(off[0], depths)]
    return tuple(sorted({d for d in out if d in seen}))


def _same(seen: dict) -> tuple:
    """Depths that show what the one before shows, while the others differ."""
    change = {}
    for d, s in seen.items():
        if s.change is not None and all(value > 5 * error for value, error in (s.structure, seen[d - 1].structure)):
            own = (s.structure[0] + seen[d - 1].structure[0]) / 2
            change[d] = s.change[0] / own, s.change[1] / own
    usual = np.median([c for c, _ in change.values()]) if len(change) > 4 else 0.0
    return tuple(d for d, (c, error) in change.items() if c + 2 * error < usual / 4)
