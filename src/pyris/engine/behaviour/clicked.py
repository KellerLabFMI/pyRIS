"""Body parts that somebody clicked in a still image are found again by their look, without any training.

A look is the small part of the image around the click. In each new image the place is searched that is most like one of the looks of a body
part (normalized correlation, so that brighter or darker light does not matter). Several looks of one body part, clicked in different
images, make it safer. The search is around the last place; besides, one body part is searched for in the whole image each time, in turns and
those more often that are lost.

Good for what has a look of its own, like snout, ear, eye or the root of the tail. Along an even edge, like that of the back, a point slides, and a
paw that is blurred or hidden looks like other things: for these a network has to be trained, which the same clicks are good for (training.py).
"""

from __future__ import annotations

import numpy as np

from .small import in_the_image, small

LONG_SIDE = 350  # pixels of the small image, about
HALF = 12  # a look has 2 x HALF + 1 pixels in each direction
REACH = 19  # pixels from the last place, in one image
MOST_LOOKS = 10  # of one body part, the newest
LOST, SAME = 0.5, 0.9  # a likeness of LOST or less is a likelihood of 0, one of SAME or more is 1
SEEN = 0.6  # with less it is not there: the last place is kept
STAY = 0.05  # a place at the end of REACH has to be so much more like the look than the last one
AWAY = 0.1  # the same for one that is half an image away from where it was clicked
BETTER = 0.08  # likeness, to jump to another place in the image
NOISE = 1.0  # grey levels: a look or a place with less contrast says nothing
PROPOSED = 0.25  # likelihood, for a place in a still image that is proposed to the user


def binning_for(width: int, height: int) -> int:
    return max(1, round(max(width, height) / LONG_SIDE))


def _peak(c: np.ndarray, j: int, i: int) -> tuple[float, float]:
    """(column, row) of the maximum between the pixels."""
    out = []
    for a, b, d, k in ((c[j, i - 1] if i > 0 else None, c[j, i], c[j, i + 1] if i + 1 < c.shape[1] else None, i),
                       (c[j - 1, i] if j > 0 else None, c[j, i], c[j + 1, i] if j + 1 < c.shape[0] else None, j)):
        bend = 0 if a is None or d is None else a - 2 * b + d
        out.append(k + (float(np.clip(0.5 * (a - d) / bend, -0.5, 0.5)) if bend < 0 else 0.0))
    return out[0], out[1]


class _Part:
    def __init__(self, looks, search):
        """looks: [(small image with an edge of HALF pixels around it, x, y in the small image)]"""
        self.at = np.array([(x, y) for _, x, y in looks], float)
        whole = np.rint(self.at).astype(int)
        self.off = self.at - whole  # the click is between two pixels
        patches = np.stack([image[y:y + 2 * HALF + 1, x:x + 2 * HALF + 1] for (image, _, _), (x, y) in zip(looks, whole)]).astype(np.float64)
        patches -= patches.mean((1, 2), keepdims=True)
        size = np.sqrt((patches ** 2).sum((1, 2), keepdims=True))
        self.patches = (patches / (size + NOISE * (2 * HALF + 1))).astype(np.float32)
        self.near = np.conj(np.fft.rfft2(self.patches, (search, search)))
        self.far = None  # made when it is needed
        self.place = None  # the last one
        self.likeness = 0.0


class Clicked:
    """A tracker as in trackers.py."""

    def __init__(self, looks: dict[str, list[tuple[np.ndarray, float, float]]], width: int, height: int):
        """looks: of each body part [(camera image, x, y)], the newest first."""
        self.others = ()
        self.binning = n = binning_for(width, height)
        self._search = 2 * (HALF + REACH) + 2
        made, self._parts, self.parts = {}, [], []
        for name in looks:
            ready = []
            for image, x, y in looks[name][:MOST_LOOKS]:
                if image.shape != (height, width):
                    continue  # of another camera
                if id(image) not in made:
                    made[id(image)] = np.pad(small(image, None, n), HALF, mode="edge")
                h, w = made[id(image)].shape
                ready.append((made[id(image)], float(np.clip((x - (n - 1) / 2) / n, 0, w - 2 * HALF - 1)), float(np.clip((y - (n - 1) / 2) / n, 0, h - 2 * HALF - 1))))
            if ready:
                self.parts.append(name)
                self._parts.append(_Part(ready, self._search))
        self._turn = 0

    def find(self, image: np.ndarray):
        h, w = image.shape
        a = np.pad(small(image, None, self.binning), HALF, mode="edge").astype(np.float32)
        self._contrast = self._spread(a)
        for p in self._parts:
            (self._look_everywhere if p.place is None else self._look_near)(p, a)
        lost = [p for p in self._parts if p.likeness < 0.5 * (LOST + SAME)]
        self._turn += 1
        turn = lost if lost and self._turn % 2 else self._parts
        if turn:
            self._look_everywhere(turn[self._turn // 2 % len(turn)], a)
        found = [(*p.place, np.clip((p.likeness - LOST) / (SAME - LOST), 0, 1)) for p in self._parts]
        return in_the_image(np.array(found, float).reshape(-1, 3), None, w, h, self.binning), ()

    @staticmethod
    def _spread(a: np.ndarray) -> np.ndarray:
        """Of every place in the image: the size of what is there, as that of the looks."""
        k = 2 * HALF + 1
        one, two = (np.pad(v, ((1, 0), (1, 0))).cumsum(0).cumsum(1) for v in (a.astype(np.float64), a.astype(np.float64) ** 2))
        total, squares = (s[k:, k:] - s[:-k, k:] - s[k:, :-k] + s[:-k, :-k] for s in (one, two))
        return (np.sqrt(np.maximum(squares - total ** 2 / k ** 2, 0)) + NOISE * k).astype(np.float32)

    def _look_near(self, p: _Part, a: np.ndarray) -> None:
        x, y = (int(round(v)) for v in p.place)
        h, w = self._contrast.shape
        x0, y0, x1, y1 = max(0, x - REACH), max(0, y - REACH), min(w, x + REACH + 1), min(h, y + REACH + 1)
        n = self._search
        c = np.fft.irfft2(np.fft.rfft2(a[y0:y1 + 2 * HALF, x0:x1 + 2 * HALF], (n, n)) * p.near, (n, n))[:, :y1 - y0, :x1 - x0] / self._contrast[y0:y1, x0:x1]
        far = (np.arange(x0, x1) - p.place[0]) ** 2 + (np.arange(y0, y1) - p.place[1])[:, None] ** 2
        self._take(p, c, c - STAY * far / REACH ** 2, x0, y0)

    def _look_everywhere(self, p: _Part, a: np.ndarray) -> None:
        h, w = self._contrast.shape
        size = tuple(-(-s // 16) * 16 for s in a.shape)
        if p.far is None:
            p.far = np.conj(np.fft.rfft2(p.patches, size))
            j, i = np.ogrid[:h, :w]
            p.away = AWAY * np.min([(i - x) ** 2 + (j - y) ** 2 for x, y in p.at], axis=0) / (0.5 * max(h, w)) ** 2
        c = np.fft.irfft2(np.fft.rfft2(a, size) * p.far, size)[:, :h, :w] / self._contrast
        k = int((c - p.away).argmax())
        _, j, i = np.unravel_index(k, c.shape)
        if p.place is None or c.flat[k] > p.likeness + BETTER:
            self._take(p, c, c - p.away, 0, 0)

    @staticmethod
    def _take(p: _Part, c: np.ndarray, wanted: np.ndarray, x0: int, y0: int) -> None:
        which, j, i = np.unravel_index(int(wanted.argmax()), c.shape)
        p.likeness = float(c[which, j, i])
        if p.likeness >= SEEN or p.place is None:
            u, v = _peak(c[which], j, i)
            p.place = x0 + u + p.off[which][0], y0 + v + p.off[which][1]


def propose(labels, file: str, image: np.ndarray) -> dict[str, tuple[float, float]]:
    """Where the body parts may be in a still image, by how they look in the other images of the folder (labels.py)."""
    looks = labels.looks(labels.parts(), MOST_LOOKS, without=file)
    t = Clicked(looks, image.shape[1], image.shape[0])
    return {p: (x, y) for p, (x, y, sure) in zip(t.parts, t.find(image)[0].tolist()) if sure >= PROPOSED}
