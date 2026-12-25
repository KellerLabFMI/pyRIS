"""The cells of a two-photon time series that are active: pixels beside each other that become bright together. No network is needed.

The mean of a recording hides cells that are dim at rest, and two cells that touch look like one. Over time they can be told apart.

  1. Every pixel: less what changes slowly, in units of its noise, less the tissue around it (two cells wide), which goes up and down as a whole.
  2. The brightest spot of the size of a cell, of those pieces of the recording in which it is far above the noise, is where a cell is looked for.
  3. In these pieces its outline is grown from there. If two groups of pixels are active at different times, only one is taken.
  4. What this cell explains is taken away from the recording, and the next one is looked for, until nothing is far enough above the noise.
  5. Patches of tissue are active together too. They are smaller or larger than a cell and have no edge: `_clear` says how much this is like a cell.

    found = find(pieces, (um_y, um_x), diameter)        pieces: [piece, line, pixel] in line with each other (cellimages.py)

This is the search `sparsery` of Suite2p, written anew without numba, and changed (2026): the size of a cell is given and not estimated, pixels are first put
together so that a cell is ACROSS pixels wide, what is not round like the body of a cell (a dendrite) is left out, and a pixel belongs to one cell only.
Suite2p 1.2, https://github.com/MouseLand/suite2p, suite2p/detection/sparsedetect.py and stats.py
Copyright © 2023 Howard Hughes Medical Institute, authored by Carsen Stringer and Marius Pachitariu. Licence: GPL-3.0, as pyRIS.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage, sparse

from .cellimages import FEWEST, SLOW
from .cells import Found, tidied

ACROSS = 12  # pixels of a cell, after pixels have been put together
ROOM = 1.5  # times as many pixels are kept, for a search with smaller cells
AROUND = 2  # cells: what is brighter over so wide a field is the tissue
SCALES = 3  # squares of 3, 6 and 12 pixels, in which something is looked for
EVEN = 2 ** (SCALES - 1)
STRONG = 10.0  # times the noise: from here on a square is active in a piece
EDGE = 0.2  # of the brightest pixel of a cell: darker ones do not count for its trace
SPLIT = 1.25  # two groups of pixels are two cells if they explain so many times more than one
MOST = 2000  # cells
LAST, FEW = 100, 10  # the search ends when of the last so many things that were found only so few were cells
SMOOTH, RIM, THIN = 1.0, 0.35, 2  # the outline: smoothed by so many pixels, as bright as this share of the middle, and wider than twice this
LARGEST, SMALLEST = 3.0, 0.3  # of the area of a round cell of the given diameter
COMPACT = 1.3  # the most by which the pixels may be farther from the middle than those of a disc: more is a dendrite
# How likely it is that people would have marked it too, from its area (of a round cell) and how bright it is beside it: fitted to five public recordings
# (Neurofinder 01.00, 01.01, 02.00, 02.01, 04.01). Above LIKELY, 7 of 10 were marked; below, 2 of 10
CLEAR, LIKELY = (0.24, 2.09, -6.87), 0.5
RING = 0.65, 1.4  # cells: what is so far from the middle of a cell is the tissue around it
PLACES, TRIES, FREE = 300, 40, 0.05  # places without a cell, with which cells are compared: less than this share of them lies on a cell


def _of_one_size(pieces: np.ndarray, um_per_px, diameter: float, across: float = ACROSS, most: float = np.inf) -> tuple[np.ndarray, list]:
    """(the pieces with cells `across` pixels wide, for each line and pixel of the recording: where it is there). most: they are not made larger than this."""
    n, h, w = pieces.shape
    by = [min(most, d * across / diameter) for d in um_per_px]
    size = [max(EVEN, int(np.ceil(k * b / EVEN)) * EVEN) for k, b in zip((h, w), by)]
    back = [np.minimum(((np.arange(k) + 0.5) * b).astype(int), m - 1) for k, b, m in zip((h, w), by, size)]
    lines, cols = (_shares(k, b, m) for k, b, m in zip((h, w), by, size))
    out = np.empty((n, *size), np.float32)
    for k, p in enumerate(pieces):
        out[k] = lines @ (cols @ p.T.astype(np.float32)).T
    return out, back


def _shares(n: int, by: float, m: int):
    """[new pixel, pixel]: each new pixel is the mean of what lies on it. Made larger: between the two nearest."""
    if by >= 1:
        at = np.clip((np.arange(m) + 0.5) / by - 0.5, 0, n - 1)
        low = np.minimum(at.astype(int), max(0, n - 2))
        part = at - low
        rows = np.arange(m)
        out = sparse.csr_matrix((np.concatenate([1 - part, part]), (np.concatenate([rows, rows]), np.concatenate([low, np.minimum(low + 1, n - 1)]))), (m, n))
    else:
        edges = np.arange(n + 1) * by
        first, last = edges[:-1].astype(int), np.minimum(np.ceil(edges[1:]).astype(int) - 1, m - 1)
        cut = np.where(first == last, 0, edges[1:] - last)
        pixels = np.arange(n)
        out = sparse.csr_matrix((np.concatenate([by - cut, cut]), (np.concatenate([first, last]), np.concatenate([pixels, pixels]))), (m, n))
        total = np.asarray(out.sum(1)).ravel()
        out = sparse.diags(1 / np.maximum(total, 1e-6)) @ out
    return out.tocsr().astype(np.float32)


def _above_noise(m: np.ndarray, wide: int) -> np.ndarray:
    """[piece, line, pixel] in units of the noise, without slow changes and without the tissue around. Changes m."""
    slow = min(SLOW, len(m) // 2 * 2 - 1)
    noise = np.empty(m.shape[1:], np.float32)
    for lines in range(0, m.shape[1], 64):
        part = m[:, lines:lines + 64]
        part -= ndimage.uniform_filter1d(part, slow, axis=0, mode="nearest")
        noise[lines:lines + 64] = np.sqrt((np.diff(part, axis=0) ** 2).mean(0))
    m /= np.maximum(noise, 1e-6 + 0.1 * np.median(noise))
    whole = ndimage.uniform_filter(np.ones(m.shape[1:], np.float32), wide, mode="constant")
    for p in m:
        p -= ndimage.uniform_filter(p, wide, mode="constant") / whole
    return m


def _scales(image: np.ndarray) -> list[np.ndarray]:
    """The image in squares of 3, 6 and 12 pixels; white noise stays as strong as it is. Lines and pixels are multiples of EVEN."""
    out = []
    for k in range(SCALES):
        if k:
            h, w = image.shape
            image = image.reshape(h // 2, 2, w // 2, 2).sum((1, 3)) / 2
        out.append(3 * ndimage.uniform_filter(image, 3, mode="constant"))
    return out


def _grown(bright: np.ndarray, start: np.ndarray) -> np.ndarray:
    """Pixels in one piece with the start that are not much darker than the brightest of them."""
    limit = EDGE * bright[start].max()
    for _ in range(3):
        parts, _many = ndimage.label(bright > max(limit, 1e-6))
        own = np.bincount(parts[start], minlength=2)
        own[0] = 0
        inside = parts == own.argmax() if own.any() else np.zeros(start.shape, bool)
        if not inside.any() or EDGE * bright[inside].max() <= limit:
            break
        limit = EDGE * bright[inside].max()  # something brighter was reached
    return inside


def _one_of_two(m: np.ndarray, weights: np.ndarray, strong: float):
    """(how much more two groups of pixels explain than one, weights of the better one). m: [pixel, piece]."""
    trace = weights @ m
    on = trace > strong
    left = m.copy()
    left[:, on] -= np.outer(weights, trace[on])
    whole = (m ** 2).sum()
    one = whole - (left ** 2).sum()
    k = int(np.where(left > 0, left, 0).sum(0).argmax())
    groups = [weights * (left[:, k] < 0), weights * (left[:, k] > 0)]
    left, traces, when = m.copy(), [], [on, on]
    for g in groups:
        g /= np.linalg.norm(g) + 1e-6
        traces.append((g @ left)[on])
        left[:, on] -= np.outer(g, traces[-1])
    much, gone = [0.0, 0.0], [False, False]
    for _ in range(3):
        for j in range(2):
            if gone[j]:
                continue
            left[:, when[j]] += np.outer(groups[j], traces[j])
            trace = groups[j] @ left
            when[j], much[j] = trace > strong, float((trace ** 2).sum())
            if not when[j].any():
                gone[j], much[j] = True, -1.0
                continue
            traces[j] = trace[when[j]]
            g = np.maximum(left[:, when[j]] @ traces[j], 0)
            groups[j] = g / (np.linalg.norm(g) + 1e-6)
            left[:, when[j]] -= np.outer(groups[j], traces[j])
    return (whole - (left ** 2).sum()) / max(one, 1e-6), groups[int(np.argmax(much))]


def _search(m: np.ndarray, strong: float, enough: float, likely: float, step) -> list[tuple]:
    """[(numbers of the pixels of the body, why it is no cell, how clear it is)], the strongest first. m: [piece, line, pixel], changed."""
    n, h, w = m.shape
    movies = [np.empty((n, h // 2 ** k, w // 2 ** k), np.float32) for k in range(SCALES)]
    for i, p in enumerate(m):
        for movie, image in zip(movies, _scales(p)):
            movie[i] = image
    movies = [np.ascontiguousarray(movie.reshape(n, -1).T) for movie in movies]  # [pixel, piece]
    m = np.ascontiguousarray(m.reshape(n, -1).T)
    energy = [np.sqrt((np.where(movie > strong, movie, 0) ** 2).sum(1)) for movie in movies]
    out, half = [], 3 * ACROSS // 2
    for number in range(MOST):
        if number % 20 == 0:
            step(number)
        scale = int(np.argmax([e.max() for e in energy]))
        at = int(energy[scale].argmax())
        if energy[scale][at] < enough:
            break
        y, x = (int((v + 0.5) * 2 ** scale) for v in divmod(at, w // 2 ** scale))
        near = tuple(slice(max(0, (v - half) // EVEN * EVEN), min(top, -(-(v + half) // EVEN) * EVEN)) for v, top in ((y, h), (x, w)))
        rows, cols = np.mgrid[near]
        side = 3 * 2 ** scale / 2
        inside = (np.abs(rows - y + 0.25) <= side) & (np.abs(cols - x + 0.25) <= side)
        numbers = rows * w + cols
        here = m[numbers.ravel()]  # [pixel, piece]
        weights = (inside.ravel() / np.sqrt(inside.sum())).astype(np.float32)
        for _ in range(3):
            on = weights @ here > strong
            if not on.any():
                break
            bright = (here @ on.astype(np.float32) / on.sum()).reshape(rows.shape)
            inside = _grown(bright, inside)
            weights = np.where(inside, bright, 0).ravel()
            weights = weights / max(np.linalg.norm(weights), 1e-6)
        trace = weights @ here
        on = trace > strong
        if not on.any() or not inside.any():
            energy[scale][at] = 0  # nothing can be grown from here
            continue
        own = np.flatnonzero(weights)
        better, one = _one_of_two(here[own], weights[own], strong)
        if better > SPLIT and one.any():
            kept = one > EDGE * one.max()
            own, one = own[kept], one[kept]
            weights = np.zeros_like(weights)
            weights[own] = one / np.linalg.norm(one)
            trace = weights @ here
            on = trace > strong
            if not on.any():
                energy[scale][at] = 0
                continue
        out.append(_body(here @ np.where(on, trace, 0).astype(np.float32), weights, numbers, likely))
        if len(out) >= LAST and sum(not why for _, why, _ in out[-LAST:]) < FEW:
            break
        m[np.ix_(numbers.ravel()[own], np.flatnonzero(on))] -= np.outer(weights[own], trace[on])
        for k, mask in enumerate(_scales(weights.reshape(rows.shape).astype(np.float32))):
            some = np.flatnonzero(mask)
            all_ = (rows[::2 ** k, ::2 ** k] // 2 ** k * (w // 2 ** k) + cols[::2 ** k, ::2 ** k] // 2 ** k).ravel()[some]
            part = movies[k][all_]
            part[:, on] -= np.outer(mask.ravel()[some], trace[on])
            movies[k][all_] = part
            energy[k][all_] = np.sqrt((np.where(part > strong, part, 0) ** 2).sum(1))
    return out


def _body(bright: np.ndarray, weights: np.ndarray, numbers: np.ndarray, likely: float) -> tuple[np.ndarray, str, float]:
    """(numbers of its pixels, why it is no cell, how clear it is): what is left of the bright pixels without what is thin, which are dendrites."""
    bright = bright.reshape(numbers.shape)
    smooth = ndimage.gaussian_filter(bright, SMOOTH)
    inside = weights.reshape(numbers.shape) > 0
    wide = smooth > RIM * np.percentile(smooth[inside], 80)
    wide = ndimage.binary_opening(np.pad(wide, THIN), _disc(THIN))[THIN:-THIN, THIN:-THIN]
    parts, _many = ndimage.label(wide)
    own = np.bincount(parts.ravel(), weights * (weights > 0), minlength=2)
    own[0] = 0
    if not own.any():
        return np.zeros(0, int), "too small", 0.0
    body = ndimage.binary_fill_holes(parts == own.argmax())
    y, x = np.nonzero(body)
    share, clear = len(y) / (np.pi / 4 * ACROSS ** 2), _clear(bright, body)
    why = "too small" if share < SMALLEST else "too large" if share > LARGEST else "not round" if _compact(y, x) > COMPACT else "without an edge" if clear < likely else ""
    return numbers[body], why, clear


def _clear(bright: np.ndarray, body: np.ndarray) -> float:
    """0 to 1: how much this is like a cell, by its area and by how much darker it is beside it."""
    beside = ndimage.binary_dilation(body, iterations=3) & ~ndimage.binary_dilation(body)
    dark = bright[beside].mean() / max(bright[body].mean(), 1e-9) if beside.any() else 0.0
    a, b, c = CLEAR
    return float(1 / (1 + np.exp(-(a + b * np.log(body.sum() / (np.pi / 4 * ACROSS ** 2)) + c * dark))))


def _disc(r: int) -> np.ndarray:
    return np.hypot(*np.mgrid[-r:r + 1, -r:r + 1]) <= r + 0.3


def _compact(y: np.ndarray, x: np.ndarray) -> float:
    """1: a disc; larger: longer than wide, or with arms."""
    return float(np.hypot(y - y.mean(), x - x.mean()).mean() / (2 / 3 * np.sqrt(len(y) / np.pi)))


def find(pieces: np.ndarray, um_per_px, diameter: float, likely: float = LIKELY, strong: float = 1.0, step=lambda k: None) -> Found:
    """likely: 0 to 1, how clear a cell has to be; strong: lower than 1 to find weaker ones too. certain: how clear each is."""
    if len(pieces) < FEWEST:
        return Found(np.zeros(pieces.shape[1:], np.int32), left_out={"the recording is too short": 1})
    m, back = _of_one_size(pieces, um_per_px, diameter)
    n, h, w = m.shape
    limit = STRONG * strong
    labels, certain, left = np.zeros((h, w), np.int32), [], {}
    for pixels, why, clear in _search(_above_noise(m, 2 * (AROUND * ACROSS // 2) + 1), limit, limit * max(1.0, n / 1200), likely, step):
        free = labels.ravel()[pixels] == 0
        if not why and free.sum() < len(pixels) / 2:
            why = "on another one"
        if why:
            left[why] = left.get(why, 0) + 1
            continue
        certain.append(clear)
        labels.ravel()[pixels[free]] = len(certain)
    big = labels[np.ix_(*back)]
    out, small = tidied(big, SMALLEST / 2 * np.pi / 4 * diameter ** 2 / (um_per_px[0] * um_per_px[1]))
    if small:
        left["too small"] = left.get("too small", 0) + small
    numbers = np.array([np.bincount(big[out == k]).argmax() for k in range(1, out.max() + 1)], int)
    return Found(out, np.array(certain)[numbers - 1] if len(numbers) else np.zeros(0), left)


def packed(pieces: np.ndarray, um_per_px, diameter: float) -> tuple[np.ndarray, tuple]:
    """(the pieces with fewer pixels, the size of these): enough for find() with cells of up to a third less, and much less to keep."""
    small, _back = _of_one_size(pieces, um_per_px, diameter, ROOM * ACROSS, 1.0)
    return small, tuple(d * n / m for d, n, m in zip(um_per_px, pieces.shape[1:], small.shape[1:]))


def unpacked(found: Found, shape) -> Found:
    """The cells in the pixels of the recording."""
    at = np.ix_(*(((np.arange(n) + 0.5) * m / n).astype(int) for n, m in zip(shape, found.labels.shape)))
    return Found(found.labels[at], found.certain, found.left_out)


# ---------------------------------------------------------------------- is it a cell?
def steady(pieces: np.ndarray, labels: np.ndarray, um_per_px, diameter: float) -> np.ndarray:
    """For each cell: how many of 1 places without a cell do worse in this: the brightness of its odd lines goes up and down with that of its even lines,
    without what the tissue around does. Each line has a noise of its own, so noise that looks like a cell is not better than such places. NaN: there is no room
    for them. A cell that is silent does not do well either: only what is high says something."""
    h, w = labels.shape
    if not labels.any():
        return np.zeros(0)
    cells_ = _pixels(labels)
    taken, chance, others = labels.ravel() > 0, np.random.default_rng(0), []
    for _ in range(TRIES * PLACES):
        y, x = np.divmod(cells_[chance.integers(len(cells_))], w)
        at = (y - y.min() + chance.integers(h - np.ptp(y))) * w + x - x.min() + chance.integers(w - np.ptp(x))
        if taken[at].mean() < FREE:
            others.append(at)
            if len(others) == PLACES:
                break
    places = cells_ + others
    near = [int(np.ceil(RING[1] * diameter / d)) for d in um_per_px]
    ys, xs = np.mgrid[-near[0]:near[0] + 1, -near[1]:near[1] + 1]
    far = np.hypot(ys * um_per_px[0], xs * um_per_px[1]) / diameter
    ys, xs = ys[(far > RING[0]) & (far <= RING[1])], xs[(far > RING[0]) & (far <= RING[1])]
    inner, ring = [], []
    for at in places:
        y, x = np.divmod(at, w)
        ry, rx = ys + round(y.mean()), xs + round(x.mean())
        ok = (ry >= 0) & (ry < h) & (rx >= 0) & (rx < w)
        beside = ry[ok] * w + rx[ok]
        beside = beside[~taken[beside]]
        for odd in (0, 1):
            inner.append(at[y % 2 == odd])
            ring.append(beside[beside // w % 2 == odd])
    inner, ring = (_means(k, h * w) for k in (inner, ring))
    own, around = (np.stack([a @ p.ravel() for p in pieces], axis=1) for a in (inner, ring))
    slow = min(SLOW, len(pieces) // 2 * 2 - 1)
    own, around = (a - ndimage.uniform_filter1d(a, slow, axis=1, mode="nearest") for a in (own, around))
    much = (own * around).sum(1) / np.maximum((around ** 2).sum(1), 1e-9)
    own -= np.clip(much, 0, 1.5)[:, None] * around
    a, b = own[::2], own[1::2]
    same = (a * b).sum(1) / np.maximum(np.sqrt((a ** 2).sum(1) * (b ** 2).sum(1)), 1e-9)
    n = len(cells_)
    if len(others) < PLACES // 10:
        return np.full(n, np.nan)
    return np.searchsorted(np.sort(same[n:]), same[:n]) / len(others)


def _pixels(labels: np.ndarray) -> list[np.ndarray]:
    """The pixels of each cell."""
    at = np.flatnonzero(labels)
    at = at[np.argsort(labels.ravel()[at], kind="stable")]
    return np.split(at, np.cumsum(np.bincount(labels.ravel()[at])[1:])[:-1])


def _means(those: list[np.ndarray], n: int):
    """[place, pixel]: gives the mean of the pixels of each place."""
    many = np.array([len(k) for k in those])
    return sparse.csr_matrix((np.repeat(1 / np.maximum(many, 1), many).astype(np.float32), np.concatenate(those), np.concatenate([[0], np.cumsum(many)])), (len(those), n))
