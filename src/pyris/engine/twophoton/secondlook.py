"""A second look at the marks of a DeepD3 network: would a person call this a spine?

A network looks at every plane once, and is as sure of the edge of a dendrite as of many a spine. Here it is asked again at each of its marks: in the
mirror images of the plane, and in the depths above and below. What it says there, and how far away the next dendrite is, make five numbers. What these are
worth together is learned from the answers of people (`learned`, a logistic regression: little enough for a few hundred answers) and lies in the file of
the network. So it is there wherever this network is, and belongs to no other. The training of the page Quests makes one (tools/quests/train_spines.py).

One person judged 547 places in z series of the lab. Learned from 347 of them and tried on the other 200, from other recordings, it put the spine before the
mark that is none in 86 of 100 pairs. What the network alone says of its marks did so in 72.
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
from scipy import special

from ..savefile import write_bytes

KEY = "second_look"  # in the metadata of the file
LOW = 0.3  # from here on, what the network takes for a spine is looked at again
SPOT, SEEN = 0.4, 2.5  # µm: what counts as the place itself, and what is looked at around it
SIDE = 64  # pixels of the piece of the image around a mark that the network is asked about: a multiple of 16. With 128 it tells spines no better, and takes 3 times as long
MIRRORS = ((), (1,), (2,), (1, 2))  # lines, pixels, both
NUMBERS = ("spine", "spine in another depth", "dendrite here", "dendrite nearby", "far from the dendrite")
HOLD = (1.0, 3.0, 10.0, 30.0, 100.0, 300.0, 1000.0)  # how strongly the weights are held near 0; the best one is found among the answers


# ---------------------------------------------------------------------- what the network says
def numbers(network, images: np.ndarray, size_um, places) -> np.ndarray:
    """[place, NUMBERS]. network: spines.Network; images: [depth, line, pixel] as it gets them; places: [(depth, line, pixel)] in voxels."""
    from .spines import TILE
    size, n = np.asarray(size_um, float), len(images)
    small = [(0, max(0, TILE - k)) for k in images.shape[1:]]
    if any(after for _, after in small):
        images = np.pad(images, ((0, 0), *small), mode="edge")
    beside = network.apart(size[0]) * np.arange(-(network.depths // 2), network.depths // 2 + 1)
    out = np.empty((len(places), len(NUMBERS)))
    for row, (z, *at) in zip(out, places):
        corner = np.clip(np.round(np.array(at) - TILE / 2).astype(int), 0, np.array(images.shape[1:]) - TILE)
        tile = images[:, corner[0]:corner[0] + TILE, corner[1]:corner[1] + TILE]
        low, high = float(tile.min()), float(tile.max())  # of all depths and of a whole tile, as Network.planes does it
        corner = np.clip(np.round(np.array(at) - SIDE / 2).astype(int), corner, corner + TILE - SIDE)
        tile = images[:, corner[0]:corner[0] + SIDE, corner[1]:corner[1] + SIDE]
        three = int(np.clip(round(z), 0, n - 1)) + np.array([0, -1, 1])
        planes = np.stack([tile[np.clip(k + beside, 0, n - 1)] for k in three]).transpose(0, 2, 3, 1).astype(np.float32)
        planes = (planes - low) / max(high - low, 1e-6) * 2 - 1
        got = network.session.run(network.outputs, {network.input: np.concatenate([np.flip(planes, way) for way in MIRRORS])})
        dendrite, spine = (np.mean([np.flip(p[3 * k:3 * k + 3, ..., 0], way) for k, way in enumerate(MIRRORS)], axis=0) for p in got)
        y, x = np.ogrid[:SIDE, :SIDE]
        far = np.hypot((y + corner[0] - at[0]) * size[1], (x + corner[1] - at[1]) * size[2])
        spot = far <= max(SPOT, size[1:].max())
        most = dendrite.max(0)
        row[:] = (*(special.logit(np.clip(p[:, spot].max(), 1e-3, 1 - 1e-3)) for p in (spine[:1], spine[1:])), dendrite[0][spot].mean(), most[far <= SEEN].max(),
                  min(far[most > 0.5].min(initial=SEEN), SEEN))
    return out


@dataclass(frozen=True)
class Look:
    """What the NUMBERS are worth."""

    mean: tuple
    spread: tuple
    weights: tuple
    constant: float
    answers: int = 0  # so many it was learned from

    def likely(self, x) -> np.ndarray:
        """[place]: how likely a person would call it a spine."""
        return special.expit((np.asarray(x, float) - self.mean) / self.spread @ np.array(self.weights) + self.constant)


class Again:
    """For spines.find: how likely the voxel of a mark belongs to a spine. The network is asked once for each. save() keeps the answers in a file: with other
    limits most marks are the same."""

    def __init__(self, network, look: Look, images: np.ndarray, size_um, file=None):
        self.network, self.look, self.images, self.size_um, self.file = network, look, images, size_um, file and Path(file)
        self.known: dict[tuple, float] = {}
        if self.file and self.file.exists():
            try:
                with np.load(self.file) as f:
                    self.known = dict(zip(map(tuple, f["places"].tolist()), f["likely"].tolist()))
            except (OSError, ValueError, KeyError, zipfile.BadZipFile):  # broken: the network is asked again
                pass

    def __call__(self, place: tuple) -> float:
        if place not in self.known:
            self.known[place] = float(self.look.likely(numbers(self.network, self.images, self.size_um, [place]))[0])
        return self.known[place]

    def save(self) -> None:
        data = io.BytesIO()
        np.savez(data, places=np.array(list(self.known), int).reshape(-1, 3), likely=np.array(list(self.known.values()), float))
        write_bytes(self.file, data.getvalue())


# ---------------------------------------------------------------------- in the file of the network
def of(network) -> Look | None:
    """The one that lies in the file of a network, if there is one."""
    text = network.about.get(KEY)
    if not text:
        return None
    try:
        known = json.loads(text)
        look = Look(*(tuple(map(float, known[k])) for k in ("mean", "spread", "weights")), float(known["constant"]), int(known.get("answers", 0)))
        fits = (known["numbers"], known["side"]) == (list(NUMBERS), SIDE) and {len(look.mean), len(look.spread), len(look.weights)} == {len(NUMBERS)} and min(look.spread) > 0
    except (ValueError, KeyError, TypeError):
        fits = False
    if not fits:
        raise ValueError(f"The second look in {network.path.name} is of another version of pyRIS.")
    return look


def put(file, look: Look) -> None:
    """Into the .onnx file of the network. It goes to its end: the parts of such a file may come in any order, and of two with one name the last one counts."""
    def field(number: int, data: bytes) -> bytes:  # as protocol buffers write a text or a part with parts of its own
        length, n = b"", len(data)
        while n > 127:
            length, n = length + bytes([n & 127 | 128]), n >> 7
        return bytes([number << 3 | 2]) + length + bytes([n]) + data
    text = json.dumps({"numbers": NUMBERS, "side": SIDE, **asdict(look)})
    with open(Path(file), "ab") as f:
        f.write(field(14, field(1, KEY.encode()) + field(2, text.encode())))  # 14: metadata_props, a name and a value


# ---------------------------------------------------------------------- learning
def _fit(x, yes, hold: float) -> Look:
    from scipy import optimize
    mean, spread = x.mean(0), x.std(0) + 1e-9
    a, sign = np.c_[(x - mean) / spread, np.ones(len(x))], np.where(yes, 1.0, -1.0)

    def loss(w):
        m = sign * (a @ w)
        return np.logaddexp(0, -m).sum() + hold / 2 * (w[:-1] ** 2).sum(), -a.T @ (sign * special.expit(-m)) + hold * np.r_[w[:-1], 0]
    w = optimize.minimize(loss, np.zeros(a.shape[1]), jac=True, method="L-BFGS-B").x
    return Look(tuple(mean.tolist()), tuple(spread.tolist()), tuple(w[:-1].tolist()), float(w[-1]), len(x))


def learned(x, yes, tissue) -> Look:
    """x: [place, NUMBERS]; yes: what the person said; tissue: from which place in the brain each comes. How strongly the weights are held is what is best
    for tissue that was left out: places of one recording are more like each other than like those of the next."""
    x, yes, tissue = np.asarray(x, float), np.asarray(yes, bool), np.asarray(tissue)
    if len(np.unique(tissue)) < 3:
        return _fit(x, yes, 10.0)

    def off(hold):
        total = 0.0
        for one in np.unique(tissue):
            mine = tissue == one
            p = np.clip(_fit(x[~mine], yes[~mine], hold).likely(x[mine]), 1e-9, 1 - 1e-9)
            total -= np.log(np.where(yes[mine], p, 1 - p)).sum()
        return total
    return _fit(x, yes, min(HOLD, key=off))
