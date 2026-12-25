"""Is a z series in order? Playback asks this whenever one is opened, and the 3D reconstruction before it reads the images. Only some frames of every
depth are looked at, so that it takes seconds; the files are only read.

  movement   the image goes to one side with z if the axis of the stage is not exactly that of the light, and jumps if the animal or the stage moves
  start      the first frames of a depth can still show the one before, until the stage stands still
  depths     without light, or with the same image as the one before: the stage did not move

The movement is taken out wherever the series is shown. The first frames, and depths without light, are left out of its 3D images. The rest can only be
said (words()).

An even movement is taken out only if all parts of the field show it: a tilted axis moves everything alike, dendrites that run obliquely do not.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from types import SimpleNamespace

import numpy as np
from scipy import ndimage

from .zstack import Aligner, Layout

FRAMES = 24  # so many at the start of each depth, and so many spread over the rest of it
MOST_UM, MOST_PX = 5.0, 20  # from one depth to the next; pixels if their size is not known
PARTS, PART = (3, 5), (2, 3)  # so many of them along lines and pixels, each a half and a third of the field: they overlap
LIKELY = 3.0, 10.0  # µm, pixels: a movement by so much from one depth to the next needs twice the evidence of a small one
AGREE = 0.03  # µm per µm of z: so close the parts have to be, or to a third of the movement
SMALL, SMALL_PX = (0.5, 0.3), (2.0, 1.0)  # µm, or pixels: through the whole stack and from one depth to the next. Less is left as it is: it cannot be measured better
ARRIVED = 0.9  # a frame shows its own depth, if so much of the way from the image before is done


@dataclass(frozen=True)
class Found:
    """Of one stack. Depths have their numbers in the recording, from 0. Distances are (lines, pixels)."""

    shifts: tuple  # for each depth: by which it has to be moved, 0 in the middle of the stack
    even: tuple = (0.0, 0.0)  # from each depth to the next, as measured
    even_out: bool = False  # it is part of the shifts
    jump: float = 0.0  # largest one from a depth to the next, µm, or pixels if their size is not known
    unclear: tuple = ()  # depths that cannot be compared with the one before
    within: float | None = None  # movement during a depth, as jump: 9 of 10 parts of a second stay below it
    first: int = 0  # frames at the start of every depth that still show the one before
    late: bool = False  # and even after half of its frames a depth is not at rest
    dark: tuple = ()
    same: tuple = ()  # with the image of the one before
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
    at, steps, against, unclear = {}, {}, [], []  # place of each depth; steps between neighbours; what the parts moved more than the whole
    last, seen, within, lost = [], {}, {}, 0
    for k, (d, frames) in enumerate(there):
        step(k, len(there))
        good = [i for i in frames if not movie.blank[i]]
        lost += len(frames) - len(good)
        if not good:
            continue
        n = min(FRAMES, len(good) // 2) if len(good) >= 8 else 0
        rest = good[n:]
        rest = [rest[i] for i in np.linspace(0, len(rest) - 1, min(len(rest), FRAMES)).round().astype(int)]
        images = list(movie.rows([*good[:n], *rest], 0, movie.height))
        if len(images) - n >= 8:
            images, within[d] = _steady(images, n, most, um, small[1])
        start, images = images[:n], images[n:]
        halves = [np.mean(images[i::2] or images, axis=0, dtype=np.float32) for i in (0, 1)]  # with a noise of their own
        mean = (halves[0] + halves[1]) / 2
        # its square root: the noise is the same everywhere, and bright dendrites do not outweigh the dim ones
        this = SimpleNamespace(number=d, halves=halves, waves=parts.waves(np.sqrt(np.clip(mean - np.percentile(mean, 1), 0, None))))
        noise = float(np.mean((halves[0] - halves[1]) ** 2))  # of the difference of two halves, for each pixel
        structure = ndimage.gaussian_filter(halves[0] - halves[0].mean(), 1.0)
        seen[d] = about = SimpleNamespace(noise=noise, structure=_product(structure, halves[1] - halves[1].mean(), noise / 2), change=None, start=[])
        for other in last[::-1]:  # the nearest before it with which it can be compared
            got = parts.step(this.waves, other.waves)
            if got is not None:
                at[d] = other.number, got[0]
                break
        if last and last[-1].number == d - 1:
            before = last[-1]
            if at.get(d, (None,))[0] == d - 1:
                steps[d] = at[d][1]
                against.append(got[1] - got[0])
            else:
                unclear.append(d)
            if len(images) > 1:  # what is new in this depth, and how much of it each of the first frames shows: 0 to 1, without the noise of the means
                new = ndimage.gaussian_filter(halves[0] - before.halves[0], 1.0)
                new -= new.mean()
                about.change = _product(new, halves[1] - before.halves[1], (noise + seen[d - 1].noise) / 2)
                about.start = [float(np.vdot(new, a - before.halves[1])) for a in start]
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
    first, late = _start([s for d, s in seen.items() if d not in dark and d - 1 not in dark])
    moved = np.concatenate([w for w in within.values() if w is not None] or [[]])
    return Found(shifts=tuple(tuple(round(float(v), 3) for v in by) for by in place), even=tuple(round(float(v), 4) for v in even), even_out=bool(even_out),
                 jump=round(float(jumps.max(initial=0)), 3), unclear=tuple(d for d in unclear if d not in dark and d - 1 not in dark),
                 within=round(float(np.percentile(moved, 90)), 3) if sum(w is not None for w in within.values()) > len(there) / 2 else None,
                 first=first, late=late, dark=dark, same=_same(seen), lost=lost)


def _steady(images: list, n: int, most: int, um: np.ndarray, small: float) -> tuple[list, np.ndarray | None]:
    """(the frames of a depth, in line if the animal moves; how far some of them are from their middle, or None if they show too little). The first n are not
    in the mean onto which they are moved."""
    target = Aligner(np.mean(images[n:], axis=0, dtype=np.float32), most)

    def place(image):
        return target.find(target.waves(image.astype(np.float32)))
    some = np.array([by for by in map(place, images[n::max(1, (len(images) - n) // 6)]) if by is not None])
    if len(some) < 4:
        return images, None
    off = np.hypot(*((some - np.median(some, axis=0)) * um).T)
    if np.percentile(off, 75) > small:
        images = [np.roll(a, place(a) or (0, 0), (0, 1)) for a in images]
    return images, off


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


def _start(depths) -> tuple[int, bool]:
    """(frames at the start of each depth that still show the one before, whether it is not over by then)."""
    depths = [d for d in depths if d.start]
    if not depths:
        return 0, False
    n = min(len(d.start) for d in depths)
    new, error = sum(d.change[0] for d in depths), np.sqrt(sum(d.change[1] ** 2 for d in depths))
    if new < 5 * error:  # the depths hardly differ
        return 0, False
    come = np.sum([d.start[:n] for d in depths], axis=0) / new
    noise = float(np.median(np.abs(np.diff(come)))) / 0.95 if n >= 6 else 0.0  # of one frame; the step from one depth to the next does not count
    if noise > 0.1:
        return 0, False
    behind = np.flatnonzero(ndimage.uniform_filter1d(come, 3, mode="nearest") < ARRIVED - noise)
    if not len(behind):
        return 0, False
    return int(behind[-1]) + 1, bool(behind[-1] >= n - 2)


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
        what = [f"moved by {how}"] if found.even_out and slope * (layout.step_um if known else 1.0) * count > (SMALL if known else SMALL_PX)[0] else []
        if found.jump > (SMALL if known else SMALL_PX)[1] or not what:
            what.append(f"jumped by up to {found.jump:.1f} {unit} between two depths")
        done.append(f"the image {' and '.join(what)}")
    if found.first:
        done.append(f"the first {found.first} of {layout.frames} frames of each depth still show the one before and are left out in 3D")
    if len(found.unclear) > count / 4:
        wrong.append(f"how the image moves with z cannot be measured at {len(found.unclear)} of {count} depths, so they may be out of line")
    if not found.even_out and slope * (layout.step_um if known else 1.0) * count > (1.0 if known else 3.0):
        wrong.append(f"the image moves by {how}, but not alike in all parts of the field. It may be dendrites that run obliquely, so this was left")
    if found.late:
        wrong.append("the image of a depth still changes after many frames: check the frames per depth, or whether the stage drifts")
    if found.dark:
        wrong.append(f"hardly any light at {_depths(found.dark)}")
    if found.same:
        wrong.append(f"{_depths(found.same)} show{'s' * (len(found.same) == 1)} the same image as the one before: the stage may not have moved")
    if found.within is not None and found.within > (1.0 if known else 3.0):
        wrong.append(f"the image moves by up to {found.within:.1f} {unit} during a depth")
    if found.lost:
        wrong.append(f"{found.lost} frames were lost")
    text = f"z series checked, {count} depths. " + (f"{'Corrected' if corrected else 'Not corrected'}: {'; '.join(done)}." if done else "The depths lie in line." if not wrong else "")
    if wrong:
        text += f"{' ' * bool(done)}Look at it: {'; '.join(wrong)}."
    return "warning" if wrong else "ok", text


# ---------------------------------------------------------------------- for Playback
def moved(layout: Layout, n: int, found: dict) -> np.ndarray:
    """[frame, (lines, pixels)]: by how much each of the n frames of a file is moved. found: of the stacks that were looked at; of the others only what goes
    on evenly is known, for that is the microscope."""
    stacks, depths = layout.places(np.arange(n))
    out = np.zeros((n, 2))
    even = next((np.array(f.even) for f in found.values() if f.even_out), None)
    if even is not None:
        out = (depths - (len(layout.z_um) - 1) / 2)[:, None] * even
    for stack, f in found.items():
        out[stacks == stack] = np.array(f.shifts)[depths[stacks == stack]]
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
