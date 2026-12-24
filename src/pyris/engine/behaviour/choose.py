"""Which images of a recording to click body parts in: few, and as different as possible, so that a network sees every pose once.

As DeepLabCut does it: images are put into groups of similar ones (k-means), and of each group the one in its middle is taken. What never moves
is the same in all of them and does not count.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .small import small
from .video import read_images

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


def from_recording(path, n: int, known=(), halt=None) -> list[tuple[str, np.ndarray]]:
    """[(name for its file, image)] of n images that differ. known: names that are not wanted again. Of a recording of which only a part of
    the image was saved, that part is put back to its place, so that the body parts are where the camera sees them."""
    path = Path(path)
    images = read_images(path)[1]
    region, size = _saved_part(path, images.shape[1:])
    names = [f"{path.stem}_{k:06d}.png" for k in range(len(images))]
    out = []
    for k in different(images, n, without={k for k, name in enumerate(names) if name in known}, halt=halt):
        image = np.asarray(images[k])
        if region is not None:
            x, y, w, h = region
            whole = np.zeros(size, np.uint8)
            whole[y:y + h, x:x + w] = image
            image = whole
        out.append((names[k], np.array(image)))
    return out


def _saved_part(path: Path, shape) -> tuple:
    """(region, (rows, columns) of the camera image), as the .json beside the images says it. (None, None) if everything was saved."""
    file = path.with_suffix(".json") if path.suffix.lower() == ".avi" else path.with_name(f"{path.stem}_{path.suffix[1:]}.json")
    try:
        about = json.loads(file.read_text(encoding="utf-8"))
        x, y, w, h = map(int, about["saved"]["region"])
        columns, rows = map(int, about["camera"]["size"])
    except (OSError, ValueError, KeyError, TypeError):
        return None, None
    return ((x, y, w, h), (rows, columns)) if (h, w) == tuple(shape) and x + w <= columns and y + h <= rows else (None, None)
