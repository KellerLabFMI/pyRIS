"""Networks that say where a template of ROIs lies on an image: what a quest of the kind "Place a template" has taught (template.py, tools/quests/train_place.py).

The network does not look for each ROI. It finds 25 points that every template has (template.POINTS), and the template is laid so that it fits them best: only
moved, turned, made larger or smaller, and mirrored. So a grid stays a grid, and a few points that are wrong do not matter. How far the points are from such a place says
whether they are to be believed.

One file has several networks that have learned from the same answers, but not in the same way. Each one lays the template, and the mean is taken. Now and then a network turns
a template back to front on a mouse that it has never seen. Two do not do that on the same image, so they have to agree, or nothing is said.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import choice, template

SIZE, AROUND = 192, 32  # pixels of the longer side of an image as the network gets it, and of the black around it: the template may reach beyond the image
WHOLE = SIZE + 2 * AROUND
MOST_OFF = 0.12  # units of the template: 6 % of its longer side. If the points fit it no better, or the networks are further apart, nothing is said
LARGER = 1.5  # than the largest, or smaller than the smallest place that people have given: then neither


POINTS = " ".join(f"{z.real:g},{z.imag:g}" for z in template.POINTS)  # as it stands in the file of a network: it can only be read with the points that it has learned


@dataclass(frozen=True)
class Found:
    placed: np.ndarray  # see template.py
    off: float  # units of the template: how far the points are from it, or the networks from each other, whichever is more
    good: bool


def prepared(image: np.ndarray) -> np.ndarray:
    """[WHOLE, WHOLE], in the training as well."""
    return choice.prepared(image, SIZE, AROUND)


def _way(shape) -> tuple[np.ndarray, np.ndarray]:
    """(factor, shift) for x and y: a place in the image times factor plus shift is that in what the network gets."""
    lines, pixels = choice.shape_in(shape, SIZE)
    factor = np.array([pixels / shape[1], lines / shape[0]])
    return factor, np.array([(WHOLE - pixels) // 2, (WHOLE - lines) // 2]) + 0.5 * factor - 0.5


def to_network(points, shape) -> np.ndarray:
    """[point, (x, y)], -1 to 1 over what the network gets, of complex numbers in pixels of an image with this shape."""
    p = np.asarray(points)
    factor, shift = _way(shape)
    return ((np.stack([p.real, p.imag], -1) * factor + shift + 0.5) * 2 / WHOLE - 1).astype(np.float32)


def from_network(points, shape) -> np.ndarray:
    factor, shift = _way(shape)
    p = ((np.asarray(points, float) + 1) * WHOLE / 2 - 0.5 - shift) / factor
    return p[..., 0] + 1j * p[..., 1]


def laid(points: np.ndarray, shape) -> tuple[np.ndarray, float]:
    """(placed, off) as in Found, from what the networks say."""
    each = [template.fitted(from_network(p[:, :2], shape), sure=p[:, 2]) for p in np.asarray(points, float)]
    placed, most = template.together([p for p, _ in each])
    return placed, max(most, *(off for _, off in each))


class Network:
    def __init__(self, path, threads: int = 1):
        try:
            import onnxruntime
        except ImportError as error:
            raise RuntimeError(f"The library for networks is not installed. In the folder of pyRIS: uv sync --extra find-cells-spines ({error})") from None
        o = onnxruntime.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads, o.log_severity_level = threads, 1, 3
        try:
            self._session = onnxruntime.InferenceSession(str(path), o, providers=["CPUExecutionProvider"])
            about = self._session.get_modelmeta().custom_metadata_map
            self.sizes = tuple(float(v) for v in about["template_sizes"].split())  # |a| for an image whose longer side is 1: the smallest and the largest that people gave
            if len(self.sizes) != 2:
                raise ValueError("template_sizes")
            if about.get("template_points") != POINTS:
                raise ValueError("it does not find the points that this version of pyRIS asks for. Train it again")
        except Exception as error:
            raise RuntimeError(f"{Path(path).name} is no network that places a template: {error}") from None

    def points(self, ready: np.ndarray) -> np.ndarray:
        """[network, point, (x, y, how sure)], the places as to_network() gives them, of an image that prepared() has given."""
        return self._session.run(None, {"image": ready[None, None]})[0][0]

    def of_prepared(self, ready: np.ndarray, shape) -> Found:
        """shape: of the image itself."""
        placed, off = laid(self.points(ready), shape)
        size = float(np.hypot(*placed[:2])) / max(shape)
        return Found(placed, off, bool(np.isfinite(placed).all() and off <= MOST_OFF and self.sizes[0] / LARGER <= size <= self.sizes[1] * LARGER))

    def __call__(self, image: np.ndarray) -> Found:
        return self.of_prepared(prepared(image), np.shape(image))
