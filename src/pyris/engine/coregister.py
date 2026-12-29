"""Where is what one camera sees, on the image of another camera? For recordings in which each channel has a light path and a camera of its own.

The cameras look at the same brain at the same time, but one may be turned, shifted, a little closer, or see it in a mirror. Their images can look very different: other
wavelengths and filters show other cells, and blood vessels are sharp in one and hazy in the other. What they have in common is where the vessels are. So only these are
compared (`lines`), dark or bright: in some channels they are darker than the brain, in others brighter.

`find` is only a proposal. It says itself whether it is sure (`Found.good`): only if the vessels agree, and clearly better than in any other position. Otherwise, and always
to check it, the user puts one image over the other (gui/align_window.py).

A move is as that of a template (quests/template.py): five numbers [a.re, a.im, b.re, b.im, mirrored], z -> a * z + b with z = x + iy, and z -> -conj(z) before it if it
is mirrored. Here it goes from the first channel to another one, both in pixels of the sensor, from the corner of the first pixel. So it holds for every recording with these cameras, whatever
part of the sensor was recorded and with which binning. The recorded images stay as they are. What was found is beside them, in <base>_channels.json.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from . import brainalign
from .brainalign import Shot, Stopped
from .config import REPO_ROOT
from .savefile import read_bytes, write_text
from .twophoton.register import _at, _blur, _inside

ENDING = "_channels.json"
LAST = REPO_ROOT / "data" / "aligned_channels.json"  # on this computer: {setup: as in the file beside a recording}
SIDE = 512  # px, the longer side of what is compared
EDGE = 6  # px at the edge of the image, where a curve cannot be measured
BRAIN = 0.15  # from the darkest to the bright places of an image: what is darker is beside the brain
SLOW, WIDTHS = 16.0, (2.0, 4.0)  # px of these: wider than a vessel; about half as wide as a sharp one, and a hazy one
CLEAR, SURE = 0.2, 0.35  # correlation of the vessels: at least; and so good that nothing else has to be tried
LEAST = 0.25  # of the smaller one has to be on the other
AHEAD = 0.1  # better than the next best way to look at the brain
NEAR = 0.15  # `improve`: at most so far, in halves of the image
FINE = 1400  # px, the longer side of the images for the last step, `finer`
PARTS, REACH = 8, 8  # so many parts across the image, in each of which the vessels are laid on each other once more; at most so many px from where they are
AGREE, ENOUGH = 0.4, 8  # correlation of the vessels in a part that counts, and how many parts have to
STEP, PLACES = 6.0, 3  # px between the places that it tries first; so many of them are looked at closely
SAME = np.array([1.0, 0.0, 0.0, 0.0, 0.0])


@dataclass(frozen=True)
class Found:
    placed: np.ndarray
    likeness: float  # correlation of the vessels where both images have some, 1: the same
    ahead: float  # so much more than in any other position that was tried
    clear: bool  # one place better than all others, at this position

    @property
    def good(self) -> bool:
        return self.clear and self.likeness >= CLEAR and self.ahead >= AHEAD


# ------------------------------------------------------------------ moves
def moved(z, placed):
    """Where these places of the first channel are on the other one."""
    a, b, z = complex(placed[0], placed[1]), complex(placed[2], placed[3]), np.asarray(z)
    return a * (-z.conj() if placed[4] else z) + b


def back(placed) -> np.ndarray:
    """The other way round: from the other channel to the first."""
    a, b = complex(placed[0], placed[1]), complex(placed[2], placed[3])
    if placed[4]:  # w = -a conj(z) + b, so z = -conj((w - b) / a)
        a2, b2 = 1 / a.conjugate(), (b / a).conjugate()
    else:
        a2, b2 = 1 / a, -b / a
    return np.array([a2.real, a2.imag, b2.real, b2.imag, float(bool(placed[4]))])


def after(first, then) -> np.ndarray:
    """Both, one after the other."""
    a, b, c, d = complex(first[0], first[1]), complex(first[2], first[3]), complex(then[0], then[1]), complex(then[2], then[3])
    if then[4]:
        a, b = -a.conjugate(), -b.conjugate()
        if first[4]:  # -conj(a * -conj(z) + b) = conj(a) z - conj(b)
            a = -a
        else:  # -conj(a z + b) = conj(a) * -conj(z) - conj(b)
            a = -a
    a, b = c * a, c * b + d
    return np.array([a.real, a.imag, b.real, b.imag, float(bool(first[4]) != bool(then[4]))])


def of_pixels(roi, width: int) -> np.ndarray:
    """From the pixels of an image to those of the sensor. roi: x0, y0, width, height of what it shows; None: not known, the image is the sensor."""
    if roi is None:
        return SAME.copy()
    return np.array([roi[2] / width, 0.0, roi[0], roi[1], 0.0])


def on_images(placed, first, other) -> np.ndarray:
    """The same move from the pixels of one image to those of another one. first, other: (roi, width) of each."""
    return after(after(of_pixels(*first), placed), back(of_pixels(*other)))


# ------------------------------------------------------------------ images
def lines(image: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """[line, pixel]: (how much a place looks like a dark line, the same for a bright one, where the brain is). A line is curved across and not along it, at the width of a vessel.
    So neither how bright a place is counts, nor cells and patches of expression, nor the edge of the brain, which looks the same in many positions."""
    a = np.nan_to_num(np.asarray(image, np.float32))
    near = _blur(a, SLOW / 4)
    dark, bright = np.percentile(near, (1, 95))
    brain = (near > dark + BRAIN * (bright - dark)).astype(np.float32)
    if brain.mean() < 0.98:
        brain = (_blur(brain, SLOW / 2) > 0.97).astype(np.float32)  # without its rim, which gets darker
    inside = brain > 0
    inside[:EDGE], inside[-EDGE:], inside[:, :EDGE], inside[:, -EDGE:] = False, False, False, False
    found = np.zeros((2, *a.shape), np.float32)
    if inside.mean() < 0.02:
        return found[0], found[1], inside
    a = a - (dark - 0.1 * (bright - dark))
    for smooth in _blur(np.log(np.maximum(a, 0.02 * (bright - dark) + 1e-6)), *WIDTHS):  # by how much darker, whatever the light
        down, across = np.gradient(smooth)
        yy, yx = np.gradient(down)
        xx = np.gradient(across, axis=1)
        middle, half = (xx + yy) / 2, np.hypot((xx - yy) / 2, yx)
        for k, (one, two) in enumerate(((middle + half, middle - half), (half - middle, -middle - half))):
            line = np.maximum(one - np.abs(two), 0) * inside
            total, share = _blur(np.stack([line ** 2, inside.astype(np.float32)]), 2 * SLOW)
            total = total / np.maximum(share, 1e-3)
            line = line / np.sqrt(total + 0.1 * total[inside].mean() + 1e-20)  # faint ones as clear as strong ones
            found[k] = np.maximum(found[k], np.minimum(line, 4))
    return found[0], found[1], inside


def _small(image: np.ndarray) -> tuple[np.ndarray, int]:
    n = max(1, int(np.ceil(max(image.shape) / SIDE)))
    h, w = (v // n for v in image.shape)
    return np.asarray(image[:h * n, :w * n], np.float32).reshape(h, n, w, n).mean((1, 3)), n


def _seen(image: np.ndarray, mirrored: bool, quarters: int) -> tuple[np.ndarray, np.ndarray]:
    """(the image as it is seen that way, the move from it back to the image)."""
    h, w = image.shape
    if mirrored:
        image = image[:, ::-1]
    image = np.rot90(image, quarters)
    # a place (x, y) of the turned image, from the corner of its first pixel, was here before the turn
    turn = {0: (1, 0), 1: (1j, w - 0j), 2: (-1, complex(w, h)), 3: (-1j, complex(0, h))}[quarters % 4]
    turn = np.array([complex(turn[0]).real, complex(turn[0]).imag, complex(turn[1]).real, complex(turn[1]).imag, 0.0])
    return image, after(turn, np.array([1.0, 0, w, 0, 1])) if mirrored else turn


def likeness(first, other, placed, most: int = 60_000) -> float:
    """first, other: (lines, where the brain is) of each; placed: from pixel to pixel. Correlation of what both show of the brain, at `most` places."""
    (f, there), (g, too) = first, other
    y, x = np.nonzero(there)
    every = len(y) // most + 1
    y, x = y[::every], x[::every]
    z = moved(x + 0.5 + 1j * (y + 0.5), placed) - (0.5 + 0.5j)
    ok = _inside(g, z.real, z.imag)
    x, y, z = x[ok], y[ok], z[ok]
    ok = too[z.imag.round().astype(int), z.real.round().astype(int)] if len(z) else np.zeros(0, bool)
    if every * ok.sum() < LEAST * min(there.sum(), too.sum()) or ok.sum() < 500:
        return 0.0
    a, b = f[y[ok], x[ok]], _at(g, z.real[ok], z.imag[ok])
    return float(np.corrcoef(a, b)[0, 1]) if a.std() > 0 and b.std() > 0 else 0.0


def find(first: np.ndarray, other: np.ndarray, stop=lambda: False, step=lambda share: None) -> Found:
    """[line, pixel] images of the two cameras, whose pixels are equally large. Gives the move from pixel to pixel. ValueError: there is nothing to compare. Stopped: stop() said so."""
    (a, n), (b, m) = _small(first), _small(other)
    if n != m:  # the same size in both, or the zoom is far from 1
        n = max(n, m)
        a, b = (np.asarray(v[:v.shape[0] // n * n, :v.shape[1] // n * n], np.float32).reshape(v.shape[0] // n, n, v.shape[1] // n, n).mean((1, 3)) for v in (first, other))
    (dark, _, there), (*both, too) = lines(a), lines(b)
    if not (dark.any() and both[0].any()):
        raise ValueError("An image shows no brain, only noise or nothing")
    ways = [(mirrored, quarters, bright) for quarters, bright in ((0, 0), (2, 0), (0, 1), (2, 1), (1, 0), (3, 0), (1, 1), (3, 1)) for mirrored in (False, True)]
    shot, tried = Shot(dark, (0, 0, *dark.shape[::-1])), []
    for k, (mirrored, quarters, bright) in enumerate(ways):
        step(k / len(ways))
        seen, to = _seen(both[bright], mirrored, quarters)
        fit = brainalign.align(shot, Shot(seen, (0, 0, *seen.shape[::-1])), stop)
        placed = after(np.array([fit.a.real, fit.a.imag, fit.b.real, fit.b.imag, 0.0]), to)
        tried.append((likeness((dark, there), (both[bright], too), placed), fit.good, placed))
        if len(tried) % 4 == 0 and _best(tried, n).good and max(t[0] for t in tried) >= SURE:
            break
    found = _best(tried, n)
    return replace(found, placed=finer(first, other, found.placed, stop)) if found.good else found


def finer(first: np.ndarray, other: np.ndarray, placed, stop=lambda: False) -> np.ndarray:
    """The last step, in larger images than `find` compares: how far off the vessels still are in each part of the image, and the one move that fits all of these. A part with few vessels does not
    count, nor one that disagrees with the others. As it was, if too few parts are left or the vessels do not agree better than before."""
    n = max(1, int(np.ceil(max(*first.shape, *other.shape) / FINE)))
    a, b = (np.asarray(v[:v.shape[0] // n * n, :v.shape[1] // n * n], np.float32).reshape(v.shape[0] // n, n, v.shape[1] // n, n).mean((1, 3)) for v in (first, other))
    (dark, _, there), (*both, too) = lines(a), lines(b)
    now = np.asarray(placed, float) / (1, 1, n, n, 1)
    if stop():
        raise Stopped("a recording has started")
    began, theirs = max(((likeness((dark, there), (v, too), now), k) for k, v in enumerate(both)))
    dark, theirs = _blur(dark, 1.5), _blur(both[theirs], 1.5)
    like, best = likeness((dark, there), (theirs, too), now), now
    for _ in range(2):  # the second time from nearer, so also parts that were too far off
        if stop():
            raise Stopped("a recording has started")
        at, shift = _left(dark, there, theirs, too, best)
        for _ in range(4):
            if len(at) < ENOUGH:
                return best * (1, 1, n, n, 1)
            turn, to = np.linalg.lstsq(np.stack([at, np.ones_like(at)], 1), at + shift, rcond=None)[0]
            away = np.abs(turn * at + to - at - shift)
            keep = away <= max(3 * np.median(away), 0.5)
            if keep.all():
                break
            at, shift = at[keep], shift[keep]
        after_it = after(np.array([turn.real, turn.imag, to.real, to.imag, 0.0]), best)
        if (better := likeness((dark, there), (theirs, too), after_it)) <= like:
            break
        like, best = better, after_it
    return best * (1, 1, n, n, 1)


def _left(dark, there, theirs, too, placed) -> tuple[np.ndarray, np.ndarray]:
    """(middles of the parts of the first image, how far from there, in its pixels, the vessels are on the other one laid over it)."""
    from scipy.signal import fftconvolve
    h, w = dark.shape
    y, x = np.mgrid[:h, :w]
    z = moved(x + 0.5 + 1j * (y + 0.5), placed) - (0.5 + 0.5j)
    ok = _inside(theirs, z.real, z.imag)
    over = np.zeros_like(dark)
    over[ok] = _at(theirs, z.real[ok], z.imag[ok])
    ok[ok] = too[z.imag[ok].round().astype(int), z.real[ok].round().astype(int)]
    size, at, shift = max(h, w) // PARTS, [], []
    for top in range(REACH, h - size - REACH, size // 2):
        for left in range(REACH, w - size - REACH, size // 2):
            here, wide = np.s_[top:top + size, left:left + size], np.s_[top - REACH:top + size + REACH, left - REACH:left + size + REACH]
            if min(there[here].mean(), ok[here].mean()) < 0.9:
                continue
            one, two = dark[here] - dark[here].mean(), over[wide].astype(float)
            total, squares = (fftconvolve(v, np.ones(one.shape), "valid") for v in (two, two ** 2))
            spread = np.sqrt(np.maximum(squares - total ** 2 / one.size, 0) * (one ** 2).sum())
            fit = fftconvolve(two, one[::-1, ::-1], "valid") / (spread + 1e-9)
            j, i = np.unravel_index(fit.argmax(), fit.shape)
            if fit[j, i] < AGREE or not (0 < j < 2 * REACH and 0 < i < 2 * REACH):
                continue
            # between the pixels: the top of a parabola
            (up, down), (before, behind), top_ = (fit[j - 1, i], fit[j + 1, i]), (fit[j, i - 1], fit[j, i + 1]), fit[j, i]
            across, along = (before - behind) / 2 / (before + behind - 2 * top_ - 1e-12), (up - down) / 2 / (up + down - 2 * top_ - 1e-12)
            at.append(left + size / 2 + 1j * (top + size / 2))
            shift.append(i - REACH + across + 1j * (j - REACH + along))
    return np.array(at, complex), np.array(shift, complex)


def _best(tried: list, n: int) -> Found:
    order = sorted(tried, key=lambda t: -t[0])
    (like, clear, placed), rest = order[0], [t[0] for t in order[1:]]
    return Found(placed * (1, 1, n, n, 1), like, like - max([0.0, *rest]), clear)


def improve(first: np.ndarray, other: np.ndarray, placed, stop=lambda: False) -> Found:
    """From where somebody has put it: to the best place near there. It helps where `find` is not sure, because vessels are hazy or only few are in the image.
    clear: the vessels agree there as well as where it began, or better, and clearly better than at any other place near it."""
    from scipy.optimize import minimize
    (a, n), (b, m) = _small(first), _small(other)
    (dark, light, there), (dark2, light2, too) = lines(a), lines(b)
    placed = np.asarray(placed, float)
    began = after(after(of_pixels((0, 0, n, n), 1), placed), back(of_pixels((0, 0, m, m), 1)))
    middle = complex(a.shape[1] / 2, a.shape[0] / 2)
    reach = max(a.shape) / 2
    onto = complex(moved(middle, began))

    def at(p, start):
        """Moved by p[0], p[1] pixels, larger and turned around the middle by p[2], p[3] pixels at the edge."""
        turn = np.exp((p[2] + 1j * p[3]) / reach)
        shift = onto - turn * onto + complex(p[0], p[1])
        return after(start, np.array([turn.real, turn.imag, shift.real, shift.imag, 0.0]))

    def likely(p, pair, most=60_000):
        if stop():
            raise Stopped("a recording has started")
        return likeness((pair[0], there), (pair[1], too), at(p, began), most)
    # first roughly everywhere near it: from the start alone the way often ends at a place where only a few vessels happen to agree
    around, ends = np.arange(-NEAR * reach, NEAR * reach + 1, STEP), []
    ways = [(x, y, 0.0, turn) for turn in np.array((-0.03, 0.0, 0.03)) * reach for y in around for x in around if np.hypot(x, y) <= NEAR * reach]
    for lines_ in ((dark, dark2), (dark, light2), (light, dark2)):
        rough, fine = ([_blur(v, sigma) for v in lines_] for sigma in (STEP / 2, 2.0))
        far = [np.zeros(4)]  # places to go on from, none beside another
        for k in np.argsort([-likely(p, rough, 10_000) for p in ways]):
            if all(np.abs(np.subtract(ways[k], p)).max() > STEP for p in far[1:]):
                far.append(np.array(ways[k]))
            if len(far) > PLACES:
                break
        for p in far:
            for pair, size in ((rough, STEP / 2), (fine, 2.0), (lines_, 1.0)):
                def worse(p, pair=pair):
                    return max(0.0, float(np.abs(p).max()) / (NEAR * reach) - 1) - likely(p, pair, 20_000)  # it stays near
                p = minimize(worse, p, method="Nelder-Mead", options={"initial_simplex": np.array([p, *(p + d for d in np.eye(4) * size)]), "xatol": 0.05, "fatol": 1e-4, "maxiter": 120}).x
            ends.append((likely(p, lines_), p, lines_))
    like, p, best = max(ends, key=lambda e: e[0])
    rest = [e[0] for e in ends if np.abs(e[1] - p).max() > STEP]
    now = after(after(back(of_pixels((0, 0, n, n), 1)), at(p, began)), of_pixels((0, 0, m, m), 1))
    ahead = like - max([0.0, *rest])
    return Found(now, like, ahead, like >= CLEAR / 2 and ahead >= AHEAD / 2 and like > likely(np.zeros(4), best) - 0.02)


# ------------------------------------------------------------------ files
def file_of(records, base: str) -> Path:
    return Path(records) / f"{base}{ENDING}"


def _channels(got) -> tuple[str, dict[str, np.ndarray]]:
    out = {str(name): np.array([float(v) for v in one["placed"]]) for name, one in got["channels"].items()}
    from .quests.template import is_place  # not above: every window that has the data viewer would load it
    if not all(is_place(p) for p in out.values()):
        raise ValueError("it is damaged")
    return str(got["first"]), out


def read(file) -> tuple[str, dict[str, np.ndarray]]:
    """(the first channel, {channel: where a place of the first one is on it}). ("", {}): there is no such file. ValueError: it cannot be read."""
    try:
        return _channels(json.loads(read_bytes(file)))
    except FileNotFoundError:
        return "", {}
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"{Path(file).name} cannot be read: {error}") from None


def seen_from(name: str, first: str, channels: dict) -> dict[str, np.ndarray]:
    """The same with another channel as the first one. Empty: it was not aligned."""
    if name == first or not channels:
        return dict(channels)
    if name not in channels:
        return {}
    to_first = back(channels[name])
    return {first: to_first, **{other: after(to_first, placed) for other, placed in channels.items() if other != name}}


def _as_data(first: str, channels: dict, by: str) -> dict:
    return {"what": "Where a place of the first channel is on the others, in pixels of the sensor from the corner of the first one: a * z + b with z = x + iy, and -conj(z) in "
                    "place of z if mirrored. placed: a.re, a.im, b.re, b.im, mirrored", "first": first, "by": by, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "channels": {name: {"placed": [round(float(v), 6) for v in placed]} for name, placed in channels.items()}}


def write(file, first: str, channels: dict, by: str = "") -> None:
    """channels: {channel: placed}; none: the file goes. by: who or what has placed them."""
    if channels:
        write_text(file, json.dumps(_as_data(first, channels, by), indent=1))
    else:
        Path(file).unlink(missing_ok=True)


def last_of(setup: str) -> tuple[str, dict[str, np.ndarray]]:
    """How the cameras of this setup were aligned last on this computer, as read(). They stay where they are, so it is a good place to begin."""
    try:
        return _channels(json.loads(read_bytes(LAST))[setup])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return "", {}


def remember(setup: str, first: str, channels: dict) -> None:
    try:
        known = json.loads(read_bytes(LAST))
    except (OSError, ValueError):
        known = {}
    LAST.parent.mkdir(parents=True, exist_ok=True)
    write_text(LAST, json.dumps({**(known if isinstance(known, dict) else {}), setup: _as_data(first, channels, "")}, indent=1))


__all__ = ["ENDING", "SAME", "Found", "Stopped", "after", "back", "file_of", "find", "finer", "improve", "last_of", "likeness", "lines", "moved", "of_pixels", "on_images", "read", "remember", "seen_from",
           "write"]
