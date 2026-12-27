"""One place of a z series from three sides: from above, from the side along the dendrite, and across it.

The images are turned so that the dendrite at this place runs from left to right. All three views are maximum projections with the same scale:

  above   of all depths
  along   of a strip that follows the dendrite, some times as wide as it is: depth against the way along it
  across  of a short piece of the dendrite: the way to its side against the depth

The focus of a two-photon microscope is some ten times as long as it is wide. So z is drawn much shorter than it is (`Z_DRAWN`): then a dendrite looks as
round as it is.

`background` is what lies between the bright structures, blurred wide. They are left out before, so that a dendrite does not take away its own light.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from .render import Z_DRAWN, Scene, make_scene
from .spines import _linear

GRID = 0.15  # µm: a pixel of the views
HALF = 70, 40  # pixels of them to each side of the place, along the dendrite and beside it
BAND, SLAB = 3.0, 1.0  # µm to each side: of the strip that follows the dendrite, and of the piece that is seen across
WIDE, FINE = 5.0, 0.4  # sigma in µm: of the background, and to find the bright structures
BRIGHT = 2.5  # so many times the spread of what lies between them, a structure is brighter than that
EDGE = 0.6  # µm around a structure that are left out with it
ROUNDS = 4  # to find them
ROUND, CUBE = (12.0, 9.0), (0.1, 0.15)  # in 3D: µm from the place that are seen, in z and to the sides; and of a cube, with z drawn short, and as it is
COARSE = 0.6  # µm: a pixel in which the background is found
NEAR_Z = 4.0  # µm above and below the place in which the dendrite is looked for
REACH, STEEP = 2.5, 0.5  # µm to the side, in which it is; and how far to the side it may go for each µm along


def background(images: np.ndarray, size_um) -> np.ndarray:
    """images [depth, line, pixel], each depth by itself; size_um: of a pixel, y and x."""
    by = [max(1, int(COARSE / d)) for d in size_um]
    h, w = images.shape[1:]
    small = [max(1, n // b) for n, b in zip((h, w), by)]
    um = [d * n / s for d, n, s in zip(size_um, (h, w), small)]
    at = [(np.arange(n) + 0.5) * s / n - 0.5 for n, s in zip((h, w), small)]
    out = np.empty(images.shape, np.float32)
    for k, image in enumerate(images):
        image = image[:small[0] * by[0], :small[1] * by[1]].reshape(small[0], by[0], small[1], by[1]).mean((1, 3), dtype=np.float32)
        out[k] = _linear(_linear(_between(image, um), at[0], 0), at[1], 1)
    return out


def _between(image: np.ndarray, um) -> np.ndarray:
    def blurred(a, sigma):
        return ndimage.gaussian_filter(np.asarray(a, np.float32), [sigma / d for d in um])
    fine, dark = blurred(image, FINE), np.ones(image.shape, bool)
    for _ in range(ROUNDS):
        light, share = blurred(np.where(dark, image, 0), WIDE), blurred(dark, WIDE)
        over = fine - light / np.maximum(share, 1e-3)
        middle = np.median(over[dark])
        spread = 1.4826 * np.median(np.abs(over[dark] - middle))
        now = blurred(over > middle + BRIGHT * max(spread, 1e-6), EDGE / 2) <= 0.1
        if now.sum() < 0.05 * now.size:  # nearly all is bright: there is nothing to tell the background from
            break
        dark = now
    light, share = blurred(np.where(dark, image, 0), WIDE), blurred(dark, WIDE)
    return np.where(share > 0.02, light / np.maximum(share, 1e-3), np.median(image)).astype(np.float32)


@dataclass
class Turn:
    """How the views lie in the images: the way along the dendrite and to its side, in pixels of GRID, against µm from the corner of the images."""

    at_um: tuple  # z, y, x of the place
    half: tuple  # pixels before the place, along and to the side
    angle: float = 0.0  # of the dendrite, from the pixels towards the lines
    line: np.ndarray | None = None  # its middle: µm to the side, for each pixel along

    def there(self, y_um: float, x_um: float) -> tuple[float, float]:
        """Pixel along and pixel to the side of a place."""
        y, x, c, s = y_um - self.at_um[1], x_um - self.at_um[2], np.cos(self.angle), np.sin(self.angle)
        return (c * x + s * y) / GRID + self.half[0], (c * y - s * x) / GRID + self.half[1]

    def back(self, along: float, side: float) -> tuple[float, float]:
        """y and x in µm of a place in the view from above."""
        u, v, c, s = (along - self.half[0]) * GRID, (side - self.half[1]) * GRID, np.cos(self.angle), np.sin(self.angle)
        return float(self.at_um[1] + s * u + c * v), float(self.at_um[2] + c * u - s * v)


def deep(z_um: float) -> float:
    """Pixel in the side views of a depth in µm from the top of the first image."""
    return z_um * Z_DRAWN / GRID - 0.5


@dataclass
class Three:
    """The views in brightness, GRID µm for each pixel; NaN: nothing was recorded there."""

    above: np.ndarray  # [to the side, along]
    along: np.ndarray  # [z, along]
    across: np.ndarray  # [to the side, z]


class Sides:
    """The surroundings of some places. images: {name: [depth, line, pixel]}, for example as averaged and deconvolved; size_um: of a voxel, z, y, x."""

    def __init__(self, images: dict, size_um):
        self.images = {name: np.asarray(a, np.float32) for name, a in images.items()}
        self.size_um = tuple(float(v) for v in size_um)
        self.low = {name: background(a, self.size_um[1:]) for name, a in self.images.items()}
        self._turns: dict = {}

    @property
    def deep_um(self) -> float:
        """From the first depth to the last one."""
        return len(next(iter(self.images.values()))) * self.size_um[0]

    def light(self, name: str, flat: bool) -> np.ndarray:
        """flat: without the background."""
        return self.images[name] - self.low[name] if flat else self.images[name]

    def depths(self, name: str, flat: bool, shape, size_um, first_um) -> np.ndarray:
        """The part of the images that begins at first_um (z, y, x), with voxels of size_um: so the depths of a question are seen deconvolved, or without the background."""
        out = self.light(name, flat)
        for axis, (n, size, first, own) in enumerate(zip(shape, size_um, first_um, self.size_um)):
            out = _linear(out, np.clip(((np.arange(n) + 0.5) * size + first) / own - 0.5, 0, out.shape[axis] - 1), axis)
        return out

    def _best(self) -> np.ndarray:
        """In which the dendrite is looked for, whatever is shown: the views do not turn when somebody switches between the images."""
        return self.light(list(self.images)[-1], True)

    def turn(self, at_um, half: tuple = HALF) -> Turn:
        """at_um: z, y, x of a place, from the corner of the images. half: pixels of the views to each side of it, along the dendrite and beside it."""
        key = (*(round(float(v), 2) for v in at_um), *half)
        if key not in self._turns:
            self._turns[key] = self._turned(tuple(float(v) for v in at_um), half)
        return self._turns[key]

    def _turned(self, at_um, half) -> Turn:
        dz, dy, dx = self.size_um
        a = self._best()
        k = int(np.clip(at_um[0] // dz, 0, len(a) - 1))
        near = int(np.ceil(NEAR_Z / dz))
        seen = np.maximum(a[max(0, k - near):k + near + 1].max(0), 0)
        turn = Turn(at_um, half, _direction(np.sqrt(seen), at_um[1:], (dy, dx)))
        turn.line = _line(np.nan_to_num(_cut(seen[None], self.size_um, turn)[0]), half)
        return turn

    def three(self, turn: Turn, name: str, flat: bool = True) -> Three:
        a = _cut(self.light(name, flat), self.size_um, turn)
        side = (np.arange(a.shape[1]) - turn.half[1]) * GRID
        strip = np.where(np.abs(side[:, None] - turn.line) <= BAND, a, np.nan)
        middle, slab = turn.half[0], round(SLAB / GRID)
        return Three(_most(a, 0), self._in_z(_most(strip, 1)), self._in_z(_most(a[:, :, middle - slab:middle + slab + 1], 2)).T)

    def scene(self, at_um, name: str, flat: bool, short: bool, limits: tuple) -> tuple[Scene, np.ndarray]:
        """What is around a place in 3D, and z, y, x in µm of the corner of that from the corner of the images. limits: brightness that is black, and the highest."""
        box, corner = self.box(at_um, name, flat, limits[0])
        return make_scene(box, self.size_um, Z_DRAWN if short else 1.0, CUBE[0 if short else 1], limits), corner

    def box(self, at_um, name: str, flat: bool, black: float) -> tuple[np.ndarray, np.ndarray]:
        """The images around a place, as `scene` shows them, and z, y, x in µm of its corner."""
        light, size, (low, high) = self.light(name, flat), np.array(self.size_um), self.reach(at_um)
        box = light[tuple(slice(a, b) for a, b in zip(low, high))]
        y, x = ((np.arange(a, b) + 0.5) * d - v for a, b, d, v in zip(low[1:], high[1:], size[1:], at_um[1:]))
        return black + np.clip((ROUND[1] - np.hypot(y[:, None], x)) / 1.0, 0, 1) * (box - black), low * size  # round, and darker towards its edge

    def reach(self, at_um) -> tuple[np.ndarray, np.ndarray]:
        """First and last voxel of what is around a place in 3D."""
        size, reach = np.array(self.size_um), np.array((ROUND[0], ROUND[1], ROUND[1]))
        shape = np.array(next(iter(self.images.values())).shape)
        low = np.clip(((at_um - reach) / size).astype(int), 0, shape - 2)
        return low, np.clip(np.ceil((at_um + reach) / size).astype(int), low + 2, shape)

    def _in_z(self, a: np.ndarray) -> np.ndarray:
        """Rows are depths: as many as are drawn."""
        n = max(2, round(len(a) * self.size_um[0] * Z_DRAWN / GRID))
        return _linear(a, (np.arange(n) + 0.5) * GRID / Z_DRAWN / self.size_um[0] - 0.5, 0)


def _most(a: np.ndarray, axis: int) -> np.ndarray:
    """The maximum; NaN where there is nothing at all."""
    none = np.isnan(a)
    return np.where(none.all(axis), np.nan, np.where(none, -np.inf, a).max(axis)).astype(np.float32)


def _direction(image: np.ndarray, at_um, size_um, within: float = 3.0) -> float:
    """Of what is long and bright around a place: along it the brightness changes least."""
    y, x = ((np.arange(n) + 0.5) * d - v for n, d, v in zip(image.shape, size_um, at_um))
    weight = np.exp(-(y[:, None] ** 2 + x ** 2) / (2 * within ** 2))
    fine = ndimage.gaussian_filter(image, [FINE / d for d in size_um])
    gy, gx = np.gradient(fine, *size_um)
    across = 0.5 * np.arctan2(2 * (weight * gx * gy).sum(), (weight * (gx * gx - gy * gy)).sum())
    angle = across + np.pi / 2
    return float((angle + np.pi / 2) % np.pi - np.pi / 2)  # from left to right, not the other way


def _cut(images: np.ndarray, size_um, turn: Turn) -> np.ndarray:
    """[depth, to the side, along] around a place, turned. NaN beyond the images."""
    u, v = ((np.arange(2 * n + 1) - n) * GRID for n in turn.half)
    c, s = np.cos(turn.angle), np.sin(turn.angle)
    y, x = (turn.at_um[1] + s * u + c * v[:, None]) / size_um[1] - 0.5, (turn.at_um[2] + c * u - s * v[:, None]) / size_um[2] - 0.5
    inside = (y > -0.5) & (y < images.shape[1] - 0.5) & (x > -0.5) & (x < images.shape[2] - 0.5)
    return np.stack([np.where(inside, ndimage.map_coordinates(a, [y, x], order=1, mode="nearest"), np.nan) for a in images]).astype(np.float32)


def _line(image: np.ndarray, half) -> np.ndarray:
    """The middle of the dendrite in the view from above: the brightest way from left to right that passes near the place and does not turn sharply."""
    fine = ndimage.gaussian_filter(image, (FINE / GRID, 2 * FINE / GRID))
    side = (np.arange(len(image)) - half[1]) * GRID
    worth = np.sqrt(np.maximum(fine, 0))
    worth = worth / max(worth.max(), 1e-9)
    worth[np.abs(side) > REACH, half[0]] = -1e3  # here it is near
    every = max(1, round(1 / GRID / 2))  # half a µm along
    columns = np.arange(half[0] % every, image.shape[1], every)
    most = max(1, round(STEEP * every))
    total, came = worth[:, columns[0]].copy(), []
    for i in columns[1:]:
        by = np.arange(-most, most + 1)
        ways = np.stack([np.roll(total, b) - 0.02 * abs(b) for b in by])
        for b, way in zip(by, ways):
            way[slice(None, b) if b > 0 else slice(b, None) if b < 0 else slice(0)] = -np.inf  # these came in from the other end
        best = ways.argmax(0)
        came.append(np.arange(len(total)) - by[best])
        total = ways.max(0) + worth[:, i]
    way = [int(total.argmax())]
    for back in reversed(came):
        way.append(int(back[way[-1]]))
    line = np.interp(np.arange(image.shape[1]), columns, side[way[::-1]])
    return ndimage.gaussian_filter1d(line, 1 / GRID, mode="nearest").astype(np.float32)
