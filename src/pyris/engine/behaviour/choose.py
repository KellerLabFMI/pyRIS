"""Which images of a recording to click body parts in: few, and as different as possible, so that a network sees every pose once.

As DeepLabCut does it: images are put into groups of similar ones (k-means), and of each group the one in its middle is taken. What never moves
is the same in all of them and does not count.
"""

from __future__ import annotations

import numpy as np

from .small import small

SEEN = 400  # images of a recording that are compared, at equal distances
SIDE = 48  # pixels of the larger side while they are compared


def different(images, n: int, without=(), halt=None) -> list[int]:
    """Numbers of n images (fewer if there are not so many), in their order. images: like an array, see video.read_images. without: numbers
    that are not wanted again. halt: an Event that ends it early, with an empty list."""
    skip = set(without)
    numbers = [k for k in dict.fromkeys(np.linspace(0, len(images) - 1, min(SEEN, len(images))).round().astype(int).tolist()) if k not in skip] if len(images) else []
    if len(numbers) <= n:
        return numbers
    seen = []
    for k in numbers:
        if halt is not None and halt.is_set():
            return []
        image = np.asarray(images[k])
        seen.append(small(image, None, max(1, max(image.shape) // SIDE)).ravel().astype(np.float32))
    v = np.array(seen)
    v -= v.mean(0)
    chance = np.random.default_rng(0)  # the same images give the same choice
    middles = v[[int(np.square(v).sum(1).argmin())]]  # begins with the most common one
    far = np.square(v - middles[0]).sum(1)
    while len(middles) < n:
        k = int(chance.choice(len(v), p=far / far.sum())) if far.sum() > 0 else int(chance.integers(len(v)))
        middles = np.vstack([middles, v[k]])
        far = np.minimum(far, np.square(v - v[k]).sum(1))
    for _ in range(10):
        away = (np.square(v).sum(1)[:, None] - 2 * v @ middles.T + np.square(middles).sum(1))
        group = away.argmin(1)
        middles = np.array([v[group == g].mean(0) if (group == g).any() else middles[g] for g in range(n)])
    away = (np.square(v).sum(1)[:, None] - 2 * v @ middles.T + np.square(middles).sum(1))
    group = away.argmin(1)
    chosen = {int(np.flatnonzero(group == g)[away[group == g, g].argmin()]) for g in range(n) if (group == g).any()}
    rest = [k for k in chance.permutation(len(v)).tolist() if k not in chosen]  # instead of groups that were left empty
    return sorted(numbers[k] for k in [*chosen, *rest[:n - len(chosen)]])
