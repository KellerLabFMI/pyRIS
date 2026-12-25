"""Is a z series in order? The data viewer asks this whenever one is opened, and the 3D reconstruction before it reads the images. Only some frames of every
depth are looked at, so that it takes seconds; the files are only read.

  movement   the image goes to one side with z if the axis of the stage is not exactly that of the light, and jumps if the animal or the stage moves;
             the animal also moves while a depth is recorded
  in z       some frames of a depth show the one before or after it: the stage has not arrived yet, or the brain moves up and down
  depths     without light, or with nearly the same image as the one before

The movement is taken out wherever the series is shown. For the 3D images, frames are used at the depth that they show, and depths without light are left
out. The rest can only be said (words()).

An even movement is taken out only if all parts of the field show it: a tilted axis moves everything alike, dendrites that run obliquely do not.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from types import SimpleNamespace

import numpy as np
from scipy import fft, ndimage

from .zstack import PIECES, Aligner, Layout, follow

EACH = 3  # frames that are looked at, from the middle of each piece of a depth
MOST_UM, MOST_PX = 5.0, 20  # from one depth to the next; pixels if their size is not known
PARTS, PART = (3, 5), (2, 3)  # so many of them along lines and pixels, each a half and a third of the field: they overlap
LIKELY = 3.0, 10.0  # µm, pixels: a movement by so much from one depth to the next needs twice the evidence of a small one
AGREE = 0.03  # µm per µm of z: so close the parts have to be, or to a third of the movement
SMALL, SMALL_PX = (0.5, 0.3), (2.0, 1.0)  # µm, or pixels: through the whole stack and from one depth to the next. Less is left as it is: it cannot be measured better
FAR = 3  # depths: a frame is not looked for further away from its own


@dataclass(frozen=True)
class Found:
    """Of one stack. Depths have their numbers in the recording, from 0. Distances are (lines, pixels)."""

    shifts: tuple  # for each depth: by which it has to be moved, 0 in the middle of the stack
    even: tuple = (0.0, 0.0)  # from each depth to the next, as measured
    even_out: bool = False  # it is part of the shifts
    jump: float = 0.0  # largest one from a depth to the next, µm, or pixels if their size is not known
    unclear: tuple = ()  # depths that cannot be compared with the one before
    within: float | None = None  # movement during a depth, as jump: 9 of 10 parts of a second stay below it
    during: tuple = ()  # for each depth ((frame of it, lines, pixels), ...): by which the frames then have to be moved beside that; () if they lie still
    elsewhere: tuple = ()  # (depth, first frame of it, the one after the last, depth that these frames show)
    dark: tuple = ()
    same: tuple = ()  # with nearly the image of the one before
    lost: int = 0  # frames

    @property
    def moves(self) -> bool:
        return bool(np.any(self.shifts))

    def without_even(self) -> np.ndarray:
        """The shifts, if what goes on evenly has to stay."""
        out = np.array(self.shifts, float)
        if self.even_out:
            out -= np.arange(len(out))[:, None] * np.array(self.even)
        return out - np.median(out, axis=0)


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


# ---------------------------------------------------------------------- what is said
def _list(numbers) -> str:
    """'3, 5 to 9 and 12', counted from 1."""
    runs = []
    for d in sorted(numbers):
        if runs and runs[-1][1] == d - 1:
            runs[-1][1] = d
        else:
            runs.append([d, d])
    parts = [f"{a + 1}" if a == b else f"{a + 1} to {b + 1}" if b > a + 1 else f"{a + 1} and {b + 1}" for a, b in runs]
    return " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)


def _depths(numbers) -> str:
    return f"depth{'s' * (len(numbers) > 1)} {_list(numbers)}"


def words(found: Found, layout: Layout, corrected: bool = True) -> tuple[str, str]:
    """(kind of the status, what was found and done). corrected: the images are shown so."""
    um = np.array(layout.um_per_px[::-1], float)
    known, count = um.min() > 0 and layout.step_um > 0, len(layout.z_um)
    unit = "µm" if known else "pixels"
    slope = float(np.hypot(*(np.array(found.even) * um))) / layout.step_um if known else float(np.hypot(*found.even))
    how = f"{slope:.2f} µm to one side with every µm in z ({np.degrees(np.arctan(slope)):.0f}°)" if known else f"{slope:.2f} pixels to one side with every depth"
    done, wrong = [], []
    if found.moves:
        if found.even_out and slope * (layout.step_um if known else 1.0) * count > (SMALL if known else SMALL_PX)[0]:
            done.append(f"moved by {how}")
        if found.jump > (SMALL if known else SMALL_PX)[1] or not done:
            done.append(f"jumped by up to {found.jump:.1f} {unit} between two depths")
    if moving := [d for d, way in enumerate(found.during) if way]:
        done.append(f"moved during the depths, mostly by less than {found.within:.1f} {unit}" if len(moving) > count / 2 else f"moved during {_depths(moving)}")
    if len(found.unclear) > count / 4:
        wrong.append(f"how the image moves with z cannot be measured at {len(found.unclear)} of {count} depths, so they may be out of line")
    if not found.even_out and slope * (layout.step_um if known else 1.0) * count > (1.0 if known else 3.0):
        wrong.append(f"the image moves by {how}, but not alike in all parts of the field. It may be dendrites that run obliquely, so this was left")
    if found.dark:
        wrong.append(f"hardly any light at {_depths(found.dark)}")
    if found.same:
        wrong.append(f"{_depths(found.same)} show{'s' * (len(found.same) == 1)} nearly the same image as the one before")
    if found.lost:
        wrong.append(f"{found.lost} frames were lost")
    text = [f"z series checked, {count} depths."]
    if done:
        text.append(f"{'Corrected' if corrected else 'Not corrected'}: the image {' and '.join([', '.join(done[:-1]), done[-1]] if len(done) > 1 else done)}.")
    elif not wrong:
        text.append("The depths lie in line.")
    part = sum(b - a for _, a, b, _ in found.elsewhere) / (layout.frames * count)
    if part:
        text.append(f"In 3D, {max(1, round(100 * part))} % of the frames, from {_depths({d for d, *_ in found.elsewhere})}, are used at the depth beside it, which they show: the brain "
                    "or the stage moved in z.")
    if wrong:
        text.append(f"Look at it: {'; '.join(wrong)}.")
    return "warning" if wrong or part > 0.1 else "ok", " ".join(text)


# ---------------------------------------------------------------------- for the data viewer
def moved(layout: Layout, n: int, found: dict) -> np.ndarray:
    """[frame, (lines, pixels)]: by how much each of the n frames of a file is moved. found: of the stacks that were looked at; of the others only what goes
    on evenly is known, for that is the microscope."""
    stacks, depths = layout.places(np.arange(n))
    out = np.zeros((n, 2))
    even = next((np.array(f.even) for f in found.values() if f.even_out), None)
    if even is not None:
        out = (depths - (len(layout.z_um) - 1) / 2)[:, None] * even
    for stack, f in found.items():
        here = np.flatnonzero(stacks == stack)
        out[here] = np.array(f.shifts)[depths[here]]
        for d, way in enumerate(f.during):
            if way:
                time, *by = np.transpose(way)
                frames = here[depths[here] == d]
                out[frames] += np.transpose([np.interp((frames + layout.first) % layout.frames, time, v) for v in by])
    return out


class _Dropped(Exception):
    """Something else is looked at now."""


@dataclass
class Job:
    rec: object  # playback.Recording; None when it is done, so that nothing holds its files
    layout: Layout
    stack: int
    part: float = 0.0  # share that is done
    waits: bool = False  # something is recorded
    found: Found | None = None
    error: str = ""


class StackCheck:
    """Looks at z series in a thread, while waits() is False: raw data come first. What was found is kept as long as the program runs."""

    def __init__(self, waits=lambda: False):
        self.waits = waits
        self._known: dict[tuple, Found] = {}
        self._job: Job | None = None
        self._closing = False
        self._thread: threading.Thread | None = None
        self._wake = threading.Event()

    def look(self, rec, layout: Layout, stack: int = 0) -> Job:
        """Returns at once; the job says when something was found. It takes the place of the one before, which is given up."""
        job = self._job = Job(rec, layout, stack)
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="z series check", daemon=True)
            self._thread.start()
        self._wake.set()
        return job

    def leave(self) -> None:
        """Another recording is opened."""
        self._job = None
        self._wake.set()

    def _run(self) -> None:
        while not self._closing:
            job = self._job
            if job is None or job.rec is None:
                self._wake.wait()
                self._wake.clear()
                continue
            try:
                job.found = self._found(job)
            except _Dropped:
                continue
            except (Exception, MemoryError) as error:  # said in the window, never more
                job.error = str(error) or repr(error)
            job.rec = None

    def _found(self, job: Job) -> Found:
        def step(k, of):
            while (wait := bool(self.waits())) or self._closing or self._job is not job:
                if self._closing or self._job is not job:
                    raise _Dropped
                job.waits = wait
                self._wake.wait(0.2)
                self._wake.clear()
            job.waits, job.part = False, k / of
        step(0, 1)
        movies = [m for m in job.rec.movies if m.n == job.rec.movies[0].n]
        key = *((str(m.path), m.path.stat().st_mtime_ns) for m in movies), job.rec.layer, job.layout, job.stack
        if key not in self._known:
            self._known[key] = look(movies, job.layout, job.stack, step)
        return self._known[key]

    def shutdown(self) -> None:
        self._closing = True
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
