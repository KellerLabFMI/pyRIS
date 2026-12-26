"""The check of a z series itself: how the image moves with z and during each depth, and which depths have no light or show another one. What is
found, and how it is said: stackcheck.py, which needs no scipy, for that takes a third of a second to load."""

from __future__ import annotations

import time as clock
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from types import SimpleNamespace

import numpy as np
from scipy import fft, ndimage

from ..helpers import Pool, cores, recording, stopped
from .stackcheck import SMALL, SMALL_PX, Found
from .zlayout import Layout
from .zstack import PIECES, Aligner, Fineness, follow

EACH = 3  # frames that are looked at, from the middle of each piece of a depth
MOST_UM, MOST_PX = 5.0, 20  # from one depth to the next; pixels if their size is not known
PARTS, PART = (3, 5), (2, 3)  # so many of them along lines and pixels, each a half and a third of the field: they overlap
LIKELY = 3.0, 10.0  # µm, pixels: a movement by so much from one depth to the next needs twice the evidence of a small one
BESIDE = 1.0, 3.0  # µm, pixels: parts that tell the same place, one by one, are not so far from each other. In images that have nothing in common they are
CLEARLY = 3.0  # times its error: by so much a step from one depth to the next is hardly ever wrong (one in ten thousand)
AGREE = 0.03  # µm per µm of z: so close the parts have to be, or to a third of the movement
FAR = 3  # depths: a frame is not looked for further away from its own
SURE = 25.0  # that frames show another depth: e to the power of this times as likely as that they show their own. Active cells alone give up to 20


class _Parts:
    """Compares two images in overlapping parts that count alike, so that one bright dendrite, which can run obliquely, does not decide for all."""

    def __init__(self, shape, most: int, um: np.ndarray, known: bool):
        size = tuple(n // k for n, k in zip(shape, PART))
        many = PARTS
        if min(size) < 48:
            size, many = tuple(shape), (1, 1)
        self.cuts = [(slice(y, y + size[0]), slice(x, x + size[1])) for y in np.linspace(0, shape[0] - size[0], many[0]).astype(int)
                     for x in np.linspace(0, shape[1] - size[1], many[1]).astype(int)]
        self.one = Aligner(np.zeros(size, np.float32), most)
        self.fine = Fineness(self.one.size, um)
        self.um, self.beside, likely = um, BESIDE[not known], LIKELY[not known]
        self.favour = 1 / (1 + ((self.one.ys[:, None] * um[0]) ** 2 + (self.one.xs * um[1]) ** 2) / likely ** 2)

    def waves(self, halves) -> SimpleNamespace:
        """Of a depth, from the images of two halves of its frames: what these have in common is structure, the rest is noise."""
        one, other = (np.stack([self.one.waves(a[c]) for c in self.cuts]) for a in halves)
        common, noise = self.fine.rings(np.real(one * other.conj()).mean(0)), self.fine.rings((np.abs(one - other) ** 2).mean(0)) / 4
        if not noise.any():  # there is only one frame: then its finest waves are taken for noise
            noise = np.full_like(common, np.median(common[-len(common) // 3:]))
            common = common - noise
        return SimpleNamespace(waves=(one + other) / 2, common=common, noise=noise)

    def step(self, this, before) -> tuple | None:
        """(by how much a depth has to be moved to lie on the one before, the same for each part or NaN), or None if it is not clear."""
        noise = (this.noise + before.noise) / 2
        c = fft.irfft2(self.fine.weights((this.common + before.common) / 2, noise, noise) * before.waves * this.waves.conj(), self.one.size)
        c /= c.std((1, 2), keepdims=True) + 1e-12
        c, own = [c.mean(0), *c], (np.nan, np.nan)
        by, *parts = np.array([self.one.top(p, True, self.favour, 0) or own for p in c])
        clear, *sure = (self.one.top(p, True, self.favour) is not None for p in c)
        # cell bodies are so large that few waves show them: then no peak can stand out much, but the parts agree
        beside = np.hypot(*((np.array(parts) - by) * self.um).T) < self.beside
        if not clear and (len(parts) < 2 or beside.mean() <= 0.5):
            return None
        return by, np.where((beside | sure)[:, None], parts, np.nan)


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


@dataclass(frozen=True)
class _How:
    """What is the same for all depths."""
    parts: _Parts
    um: np.ndarray
    known: bool  # the size of a pixel is
    small: float  # µm, or pixels: a movement within a depth that is told
    most: int  # pixels
    pieces: int  # of a depth
    frames: int  # of a depth


def _seen(movie, how: _How, d: int, good: list, time: np.ndarray, ends=lambda: False) -> SimpleNamespace | None:
    """What one depth shows, without the others. good: its frames, time: the number of each in its depth. None: ends() became True."""
    pieces = how.pieces
    piece = time * pieces // how.frames
    chosen = np.concatenate([_middle(np.flatnonzero(piece == p), PIECES * EACH // pieces) for p in range(pieces)])
    images = []
    for image in movie.rows([good[i] for i in chosen], 0, movie.height):
        if ends():
            return None
        images.append(image)
    numbers, piece = np.unique(piece[chosen] if pieces >= 4 else chosen, return_inverse=True)
    means = [np.mean([images[i] for i in np.flatnonzero(piece == p)], axis=0, dtype=np.float32) for p in range(len(numbers))]
    ways, within, during = follow(means, how.most, how.um if how.known else None), None, None
    if ends():
        return None
    if ways is None:  # they show too little
        ways = np.zeros((len(numbers), 2))
    else:
        within = np.hypot(*((ways - np.median(ways, axis=0)) * how.um).T)
        if np.percentile(within, 90) > how.small:
            during = tuple((float(time[chosen[piece == p]].mean()), *(round(float(v), 3) for v in way)) for p, way in enumerate(ways))
        images = [np.roll(a, np.round(ways[p]).astype(int), (0, 1)) for a, p in zip(images, piece)]
    halves = [np.mean(images[i::2] or images, axis=0, dtype=np.float32) for i in (0, 1)]  # with a noise of their own
    mean = (halves[0] + halves[1]) / 2
    # its square root: the noise is the same everywhere, and bright dendrites do not outweigh the dim ones
    zero = np.percentile(mean, 1)
    waves = how.parts.waves([np.sqrt(np.clip(a - zero, 0, None)) for a in halves])
    noise = float(np.mean((halves[0] - halves[1]) ** 2))  # of the difference of two halves, for each pixel
    structure = ndimage.gaussian_filter(halves[0] - halves[0].mean(), 1.0)
    return SimpleNamespace(number=d, halves=halves, waves=waves, many=len(images), pieces=dict(zip(numbers, zip(means, ways))), within=within, during=during,
                           noise=noise, structure=_product(structure, halves[1] - halves[1].mean(), noise / 2))


class Alone:
    """Looks at one depth after the other. depths: what _seen() needs of each."""

    def __init__(self, movie, how: _How, depths: list):
        self.movie, self.how, self.depths = movie, how, depths

    def get(self, k: int, again) -> SimpleNamespace:
        return _seen(self.movie, self.how, *self.depths[k])

    def close(self) -> None:
        pass


class Together(Alone):
    """Looks at several depths at once, in processes with a low priority: on half of the processor, and no more than MOST, for each holds the frames of a depth.
    They give up by themselves as soon as something is recorded."""

    MOST = 4

    def __init__(self, movie, how: _How, depths: list):
        super().__init__(movie, how, depths)
        self.pool = Pool(_keep, ((movie.source, getattr(movie, "layer", 0), movie.records), how), max(1, min(self.MOST, cores() // 2)))
        self.job, self.under_way = self.pool.job(), {}

    def get(self, k: int, again) -> SimpleNamespace:
        """again() is called while this one is not there yet. It may wait, or raise."""
        while True:
            try:
                for n in range(k, min(len(self.depths), k + self.pool.size + 1)):
                    if n not in self.under_way:
                        self.under_way[n] = self.job.submit(_seen_there, *self.depths[n])
                got = self.under_way[k].result(timeout=0.1)
            except TimeoutError:
                if self.under_way[k].done():  # it was a file server that did not answer
                    raise
                again()
                continue
            except BrokenProcessPool:  # one was ended, or found no memory
                return super().get(k, again)
            del self.under_way[k]
            if got is not None:
                return got
            clock.sleep(0.1)
            again()

    def close(self) -> None:
        self.job.cancel()
        self.pool.close()


# ------------------------------------------------------------------ in one of these processes
_movie = _how = None


def _keep(movie: tuple, how: _How) -> None:
    global _movie, _how
    from ..playback import open_movie
    _movie, _how = open_movie(*movie), how


def _seen_there(*depth) -> SimpleNamespace | None:
    def ends():
        return stopped() or recording()
    return None if ends() else _seen(_movie, _how, *depth, ends)


def look(movies, layout: Layout, stack: int = 0, step=lambda done, of: None, by=Alone) -> Found:
    """movies: the channels of a recording. The one with most to see is taken, for they all move alike. step() is called before every depth, and may wait.
    by: who looks at the depths, Alone or Together."""
    movie = movies[0] if len(movies) == 1 else _clearest(movies, layout, stack)
    there, depths = layout.numbers(movie.n, stack), len(layout.z_um)
    if len(there) < 2:
        raise ValueError("This file has fewer than two depths of the stack.")
    um = np.array(layout.um_per_px[::-1], float)
    known = um.min() > 0 and layout.step_um > 0
    um = um if known else np.ones(2)
    small, step_um = np.array(SMALL if known else SMALL_PX), layout.step_um if known else 1.0
    most = max(2, int(round(MOST_UM / um.min()))) if known else MOST_PX
    parts = _Parts((movie.height, movie.width), most, um, known)
    pieces = min(PIECES, layout.frames // EACH) if layout.frames >= 4 * EACH else 1
    shown = _Shown(depths, pieces)
    at, against, unclear = {}, [], []  # {depth: (the one before it that it was compared with, by how much it moved)}; what the parts moved more than the whole
    last, seen, within, during, lost, so_far = [], {}, {}, {}, 0, np.zeros(2)
    lit = []
    for d, frames in there:
        good = [i for i in frames if not movie.blank[i]]
        lost += len(frames) - len(good)
        if good:
            lit.append((d, good, (np.array(good) + layout.first) % layout.frames))
    looks = by(movie, _How(parts, um, known, small[1], most, pieces, layout.frames), lit)
    try:
        for k, (d, *_) in enumerate(lit):
            step(k, len(lit))
            this = looks.get(k, lambda: step(k, len(lit)))
            if this.within is not None:
                within[d] = this.within
            if this.during is not None:
                during[d] = this.during
            seen[d] = about = SimpleNamespace(noise=this.noise, structure=this.structure, change=None)
            for other in last[::-1]:  # the nearest before it with which it can be compared
                got = parts.step(this.waves, other.waves)
                if got is not None:
                    at[d], so_far = (other.number, got[0]), other.so_far + got[0]
                    break
            this.so_far = so_far
            shown.add(d, {p: (mean, way + so_far) for p, (mean, way) in this.pieces.items()})
            this.pieces = None  # large
            if last and last[-1].number == d - 1:
                before = last[-1]
                if at.get(d, (None,))[0] == d - 1:
                    against.append(got[1] - got[0])
                else:
                    unclear.append(d)
                if this.many > 1:  # what is new in this depth, without the noise of the means
                    new = ndimage.gaussian_filter(this.halves[0] - before.halves[0], 1.0)
                    about.change = _product(new - new.mean(), this.halves[1] - before.halves[1], (this.noise + before.noise) / 2)
            last = [*last[-2:], this]
    finally:
        looks.close()
    dark = _dark(seen, depths)
    at = {d: (other, by) for d, (other, by) in at.items() if d not in dark and other not in dark}
    beside = [by for d, (other, by) in at.items() if other == d - 1]
    measured, wrong = len(beside) >= max(3, len(there) // 2), _wrong(against, um)
    even = np.median(beside, axis=0) if measured else np.zeros(2)
    if np.hypot(*(even * um)) < CLEARLY * wrong / max(1, len(beside)) ** 0.5:
        even = np.zeros(2)
    own = {d: by - (d - other) * even for d, (other, by) in at.items()}  # what each moved beside that
    own = {d: by * k for (d, by), k in zip(own.items(), _kept(np.array([*own.values()]).reshape(-1, 2) * um, wrong))}
    place = np.zeros((depths, 2))
    for d in range(1, depths):
        other = at[d][0] if d in at else d - 1
        place[d] = place[other] + (d - other) * even + own.get(d, 0)
    jumps = np.array([np.hypot(*(by * um)) for by in own.values()])
    even_out = measured and even.any() and _agree(against, even * um / step_um, um / step_um, known)
    if not even_out:
        place -= np.arange(depths)[:, None] * even
    place -= np.median(place, axis=0)
    if not beside or np.hypot(*(place * um).T).max() < small[0] and jumps.max(initial=0) < small[1]:
        place, even_out = np.zeros((depths, 2)), False
    elsewhere = shown.elsewhere(layout)
    moved = np.concatenate([*within.values()] or [[]])
    return Found(shifts=tuple(tuple(round(float(v), 3) for v in by) for by in place), even=tuple(round(float(v), 4) for v in even), even_out=bool(even_out),
                 jump=round(float(jumps.max(initial=0)), 3), unseen=round(CLEARLY * wrong, 3), unclear=tuple(d for d in unclear if d not in dark and d - 1 not in dark),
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
        y, x = fft.fftfreq(h)[:, None], fft.rfftfreq(w)  # a Gaussian of 1.5, and the rest of the way
        turn = np.exp(-2 * (np.pi * 1.5) ** 2 * (y ** 2 + x ** 2) - 2j * np.pi * (y * rest[0] / by[0] + x * rest[1] / by[1])).astype(np.complex64)
        image = fft.irfft2(fft.rfft2(image[:h * by[0], :w * by[1]].reshape(h, by[0], w, by[1]).mean((1, 3))) * turn, (h, w))
        image = np.sqrt(np.clip(image - np.percentile(image, 1), 0, None))
        return (image - ndimage.uniform_filter(image, 15)).ravel()

    def places(self) -> np.ndarray:
        """[depth, piece]: the depth that it shows. Where that cannot be told, its own."""
        n = self.depths * self.pieces
        own = np.repeat(np.arange(self.depths), self.pieces)
        like = self.like.reshape(n, n).astype(float)
        there = like.diagonal() > 0
        np.fill_diagonal(like, 0)  # of a piece with itself: its noise too
        every = np.arange(self.depths)
        shows, size, means = own, np.ones(self.depths), np.full((self.depths, self.depths), np.nan)
        for _ in range(12):
            of = ((shows[:, None] == every) & there[:, None]).astype(float)  # which pieces make the image of a depth
            many = of.sum(0)
            product = like @ of / np.maximum(many - of, 1)  # of each piece with the image of each depth, itself left out
            power = (of * product).sum(0) / np.maximum(many, 1)
            spread = np.sqrt((of * (product - power) ** 2).sum(0) / np.maximum(many, 1))
            clear = (many > 1) & (power > 2 * spread)
            size[clear] = np.sqrt(power[clear])
            product /= size
            means[clear] = (of.T @ product / np.maximum(many, 1)[:, None])[clear]  # [depth, image]; of one that no piece shows any more, what it was
            more = self._evidence(product, of, clear, means).reshape(self.depths, self.pieces, -1)
            more[~(there[:, None] & (product > 0.5 * size)).reshape(more.shape)] = -np.inf
            more[every, :, every] = 0
            before, shows = shows, np.concatenate([_path(a, d) for d, a in enumerate(more)])
            if (shows == before).all():
                break
        return _really(np.where(shows == before, shows, own).reshape(self.depths, -1), product.reshape(self.depths, self.pieces, -1), np.isfinite(means[:, 0]))

    def _evidence(self, product: np.ndarray, of: np.ndarray, clear: np.ndarray, means: np.ndarray) -> np.ndarray:
        """[piece, depth]: the logarithm of by how much it is more likely that a piece shows this depth than that it shows its own. It is told by which of the two
        images it is more like, beside what pieces of the one and of the other are like, and how much these differ: by noise, and as cells are active."""
        pairs = [(a, b) for a in range(self.depths) for b in range(max(0, a - FAR), min(self.depths, a + FAR + 1)) if a != b and clear[b]]
        differ = {}
        for a, b in pairs:
            x = product[of[:, b] > 0]
            x = x[:, a] - x[:, b]
            differ[a, b] = np.median(np.abs(x - np.median(x))) / 0.67
        usual = {k: np.median([v for (a, b), v in differ.items() if abs(a - b) == k] or [0.0]) for k in range(1, FAR + 1)}
        out = np.full(product.shape, -np.inf)
        for a, b in pairs:
            mine = np.s_[a * self.pieces:(a + 1) * self.pieces]
            here, other = means[a, b] - means[a, a], means[b, b] - means[b, a]
            if other > here:
                out[mine, b] = (other - here) * (product[mine, b] - product[mine, a] - (here + other) / 2) / max(differ[a, b], usual[abs(a - b)], 1e-6) ** 2
        return out

    def elsewhere(self, layout: Layout) -> tuple:
        """As in Found."""
        if self.pieces < 4:
            return ()
        out, edges = [], [-(-p * layout.frames // self.pieces) for p in range(self.pieces + 1)]
        for d, row in enumerate(self.places()):
            for p in np.flatnonzero(row != d):
                if out and out[-1][0] == d and out[-1][2] == edges[p] and out[-1][3] == row[p]:
                    out[-1][2] = edges[p + 1]
                else:
                    out.append([d, edges[p], edges[p + 1], int(row[p])])
        return tuple(map(tuple, out))


def _path(more: np.ndarray, own: int) -> np.ndarray:
    """The depths that the pieces of a depth show, one after the other. more[piece, depth]: the logarithm of by how much that is more likely than its own depth.
    Pieces in a row that show another one have to speak for it together (the Viterbi algorithm): away and back costs SURE."""
    every = np.arange(more.shape[1])
    total, back = np.where(every == own, 0.0, -SURE / 2), []
    for row in more:
        best = int(total.argmax())
        stay = total >= total[best] - SURE / 2
        back.append(np.where(stay, every, best))
        total = np.where(stay, total, total[best] - SURE / 2) + row
    path = [int((total - (every != own) * SURE / 2).argmax())]
    for came in back[:0:-1]:
        path.append(int(came[path[-1]]))
    return np.array(path[::-1])


def _really(shows: np.ndarray, product: np.ndarray, known: np.ndarray) -> np.ndarray:
    """Pieces are put to another depth only if they look more like that one than like their own, and than like the one on the other side of their own. To be less
    like their own than the other pieces are is not enough: a movement within the image, or a cell that lights up, does that too. shows: [depth, piece] the depth
    that they seem to show. product: [depth, piece, image of a depth]. known: which depths have an image."""
    for d, row in enumerate(shows):
        for some in np.split(np.arange(len(row)), np.flatnonzero(np.diff(row)) + 1):  # pieces one after the other are judged together
            there = row[some[0]]
            around = [k for k in (d, 2 * d - there) if k != there and 0 <= k < len(known) and known[k]]
            if any(product[d, some, there].sum() <= product[d, some, k].sum() for k in around):
                row[some] = d
    return shows


def _product(smooth: np.ndarray, other: np.ndarray, noise: float) -> tuple[float, float]:
    """(sum of the product of two images, its error if only the other has noise, so much in each pixel)."""
    return float(np.vdot(smooth, other)), float(np.sqrt(np.vdot(smooth, smooth) * noise))


def _wrong(against: list, um: np.ndarray) -> float:
    """By how much a step from one depth to the next can be wrong, µm: half of what the parts of the field differ from the whole, and more if few of them are
    clear. So it is in made-up z series of cells and of dendrites. 0: not known, because the field has no parts. against: as in _agree."""
    apart = np.sum((np.array(against, float).reshape(len(against), -1, 2) * um) ** 2, axis=2) if against else np.zeros((0, 1))
    clear = np.isfinite(apart)
    return float(np.sqrt(np.median(apart[clear]) / np.log(2) / clear.mean()) / 2) if apart.shape[1] > 1 else 0.0


def _kept(steps: np.ndarray, wrong: float) -> np.ndarray:
    """How much of each step (lines, pixels; µm) is taken for a movement: all of a clear jump, and of the others as much as they are larger than they would be if
    nothing had moved. Otherwise noise would be corrected, that is, put into the images."""
    size = (steps ** 2).sum(1)
    small = size < (CLEARLY * wrong) ** 2
    more = max(0.0, float(size[small].mean()) - wrong ** 2) if small.any() else 0.0
    return np.where(small, more / (more + wrong ** 2 or 1.0), 1.0)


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
            change[d] = max(s.change[0], 2 * s.change[1], 1e-9) / (s.structure[0] + seen[d - 1].structure[0])
    if len(change) < 5:
        return ()
    less = np.log(np.median(list(change.values())) / np.array(list(change.values())))
    # to a quarter, and by more than the others vary: of cells that are active, two depths can be much more alike than others
    return tuple(d for d, by in zip(change, less) if by > max(np.log(4), 6 * np.median(np.abs(less))))
