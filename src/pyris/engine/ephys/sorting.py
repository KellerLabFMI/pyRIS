"""Spike sorting while the spikes come in.

The first learn_spikes waveforms are collected. From them come the main ways in which the waveforms differ (principal components) and the groups
that they form (a mixture of normal distributions; the number of groups is the one with the best Bayesian information criterion). The spikes of
one cell are rarely normally distributed, so groups without a gap between them are one unit. After that each spike gets the unit that it
fits best, or 0 if it fits none. learn() starts again, for example when the cells have changed.

Open Ephys has the user draw boxes and outlines instead (plugin Spike Sorter). Here the user only says how many units there may be at most.
The raw data are always saved, so every recording can be sorted again later with other programs.
"""

from __future__ import annotations

import threading

import numpy as np

COMPONENTS = 3
OUTSIDE = 16.27  # squared distance that 0.1 % of the spikes of a unit have (chi squared, 3 degrees of freedom)
KEPT = 2000  # newest spikes, for the display
BEFORE = 1 << 40  # taken off the samples of the spikes that came before the last Listen, since when the samples are counted anew


def aligned(wave: np.ndarray, peak: int, channel: int) -> np.ndarray:
    """The waveform moved by a part of a sample, so that the lowest point of a parabola through the five samples around the peak is at `peak`.
    Without it, noise that moves the peak by one sample would make two units of one cell."""
    n = len(wave)
    if not 2 <= peak < n - 2:
        return wave
    y = wave[peak - 2:peak + 3, channel]
    x = np.arange(-2, 3)
    bend = float(((x * x - 2) * y).sum()) / 14
    shift = -float((x * y).sum()) / 10 / (2 * bend) if bend > 0 else 0.0
    if not 0 < abs(shift) <= 1.5:
        return wave
    at = np.arange(n) + shift
    k = np.floor(at).astype(int)
    f = (at - k)[:, None]
    a, b, c, d = (wave[np.clip(k + i, 0, n - 1)] for i in (-1, 0, 1, 2))
    return b + 0.5 * f * (c - a + f * (2 * a - 5 * b + 4 * c - d + f * (3 * (b - c) + d - a)))  # Catmull-Rom


class Sorter:
    def __init__(self, learn: int = 500, most: int = 6, seed: int = 0):
        self.need, self.most, self.seed = max(30, learn), max(1, most), seed
        self.begun = 0
        self._lock = threading.Lock()
        self.learn()

    def learn(self) -> None:
        """Forget the units and learn new ones from the next spikes."""
        with self._lock:
            self.waves: list[np.ndarray] = []
            self.times: list[int] = []  # and the samples at which they came
            self.model = None  # (mean, components, [(unit, weight, centre, inverse covariance, log determinant)])
            self.units = 0
            self.counts = {}
            self.since = None  # the sample from which on spikes get a unit
            self.means: dict = {}
            self._variance, self._seen = {}, {}  # of the waveforms of each unit around their mean; how many there were
            self._spots, self._shown, self._n = np.zeros((KEPT, 4)), None, 0  # the newest ones: component 1, component 2, unit, sample; and their waveforms
            self._fitting = False

    def begin(self) -> None:
        """The samples are counted from 0 again. The units stay."""
        with self._lock:
            self.begun += 1
            self._spots[:, 3] -= BEFORE
            self.times = [at - BEFORE for at in self.times]
            if self.model is not None:
                self.since = -1

    @property
    def state(self) -> str:
        return f"{self.units} {'unit' if self.units == 1 else 'units'}" if self.model else \
            f"learning, {min(len(self.waves), self.need)} of {self.need} spikes"

    def add(self, wave: np.ndarray, at: int = 0) -> int:
        """The unit of this spike, 0 while the units are not known, or if it fits none. at: its sample"""
        v = np.asarray(wave, dtype=float).ravel()
        with self._lock:
            if self.model is None:
                if len(self.waves) < self.need:
                    self.waves.append(v)
                    self.times.append(at)
                if len(self.waves) < self.need or self._fitting:
                    return 0
                self._fitting = True
            else:
                return self._assign(v, at)
        threading.Thread(target=self._fit, args=(np.array(self.waves), self.waves), name="spike sorting", daemon=True).start()
        return 0

    def _assign(self, v, at: int) -> int:
        mean, components, groups = self.model
        p = (v - mean) @ components
        best, unit = -np.inf, 0
        for k, weight, centre, inverse, logdet in groups:
            d = float((p - centre) @ inverse @ (p - centre))
            score = np.log(weight) - 0.5 * (d + logdet)
            if d < OUTSIDE and score > best:
                best, unit = score, k
        self.counts[unit] = self.counts.get(unit, 0) + 1
        self._seen[unit] = n = self._seen.get(unit, 0) + 1
        old = self.means.get(unit, v)  # mean and variance follow slow changes: they are of about the last 200 spikes
        self.means[unit] = new = old + (v - old) / min(n, 200)
        variance = self._variance.get(unit, 0.0)
        self._variance[unit] = variance + ((v - old) * (v - new) - variance) / min(n, 200)
        if self._shown is None:
            self._shown = np.zeros((KEPT, len(v)), np.float32)
        k, self._n = self._n % KEPT, self._n + 1
        self._spots[k], self._shown[k] = (p[0], p[1] if len(p) > 1 else 0.0, unit, at), v
        return unit

    def _fit(self, waves, collected) -> None:
        try:
            model = fit(waves, self.most, self.seed)
        except (ValueError, TypeError, np.linalg.LinAlgError):  # no groups in these, for example if all are the same: tried again with the next ones
            with self._lock:
                if collected is self.waves:
                    self.waves, self.times, self._fitting = [], [], False
            return
        with self._lock:
            if collected is not self.waves:  # learn() was called meanwhile
                return
            self.model, self.units, self.since = model, max(g[0] for g in model[2]), max(-1, self.times[-1])
            for v, at in zip(waves, self.times):
                self._assign(v, at)
            self.counts = {}  # from here on

    def view(self) -> dict:
        """For the display. points: of the newest spikes, component 1, component 2, unit and sample. That is below 0 if it came before the last Listen.
        spreads: the standard deviation of the waveforms of each unit."""
        with self._lock:
            return {"state": self.state, "units": self.units, "counts": dict(self.counts), "points": self._spots[:self._n].copy(),
                    "means": {u: m.copy() for u, m in self.means.items()},
                    "spreads": {u: np.sqrt(m) for u, m in self._variance.items()}, "since": self.since, "begun": self.begun}

    def wave(self, at: int) -> np.ndarray | None:
        """The waveform of the spike at this sample, if it is one of the newest."""
        with self._lock:
            found = np.flatnonzero(self._spots[:self._n, 3] == at)
            return self._shown[found[0]].copy() if len(found) else None


def fit(waves: np.ndarray, most: int, seed: int = 0) -> tuple:
    """(mean waveform, principal components, groups), the groups ordered by the depth of their waveform, deepest first."""
    mean = waves.mean(axis=0)
    _, _, vt = np.linalg.svd(waves - mean, full_matrices=False)
    components = vt[:COMPONENTS].T
    p = (waves - mean) @ components
    rng = np.random.default_rng(seed)
    best, found = np.inf, None
    for k in range(1, most + 1):
        for _ in range(4 if k > 1 else 1):
            groups, likelihood = _mixture(p, k, rng)
            if groups is None:
                continue
            d = p.shape[1]
            free = k * (1 + d + d * (d + 1) / 2) - 1
            bic = free * np.log(len(p)) - 2 * likelihood
            if bic < best:
                best, found = bic, groups
    found = [(w, c, np.linalg.inv(s), float(np.linalg.slogdet(s)[1])) for w, c, s in found]
    parts = _parts(found)
    depth = [min(float((mean + components @ found[i][1]).min()) for i in part) for part in parts]
    return mean, components, [(unit, *found[i]) for unit, k in enumerate(np.argsort(depth), 1) for i in parts[k]]


GAP = 0.5  # between two units the density falls below this part of the lower one's peak


def _parts(groups) -> list[list[int]]:
    """Which groups belong together: those with no gap on the straight line between their centres."""
    part = list(range(len(groups)))
    for i in range(len(groups)):
        for j in range(i):
            line = np.linspace(groups[i][1], groups[j][1], 41)
            density = np.zeros(41)
            for w, c, inverse, logdet in (groups[i], groups[j]):
                x = line - c
                density += w * np.exp(-0.5 * (np.einsum("ij,jk,ik->i", x, inverse, x) + logdet))
            if density.min() > GAP * min(density[0], density[-1]):
                part = [part[j] if p == part[i] else p for p in part]
    return [[i for i, p in enumerate(part) if p == q] for q in dict.fromkeys(part)]


def _mixture(p: np.ndarray, k: int, rng, rounds: int = 100):
    """Expectation maximisation from a random start: ([(weight, centre, covariance)], log likelihood), or (None, 0) if a group died out."""
    n, d = p.shape
    whole = np.cov(p.T).reshape(d, d)
    floor = 1e-3 * np.trace(whole) / d * np.eye(d) + 1e-12 * np.eye(d)
    centres = p[rng.integers(n)][None]  # each next centre far from the ones before
    while len(centres) < k:
        far = ((p[:, None] - centres[None]) ** 2).sum(axis=2).min(axis=1)
        centres = np.vstack([centres, p[rng.choice(n, p=far / far.sum()) if far.sum() > 0 else rng.integers(n)]])
    weights, covs, last = np.full(k, 1 / k), np.array([whole / k + floor] * k), -np.inf
    for _ in range(rounds):
        logs = np.empty((n, k))
        for j in range(k):
            x = p - centres[j]
            logs[:, j] = np.log(weights[j]) - 0.5 * (np.einsum("ij,jk,ik->i", x, np.linalg.inv(covs[j]), x)
                                                     + np.linalg.slogdet(covs[j])[1] + d * np.log(2 * np.pi))
        top = logs.max(axis=1, keepdims=True)
        total = top[:, 0] + np.log(np.exp(logs - top).sum(axis=1))
        likelihood = float(total.sum())
        share = np.exp(logs - total[:, None])
        size = share.sum(axis=0)
        if size.min() < max(3 * d, 0.02 * n):  # too few spikes to be a unit
            return None, 0.0
        weights = size / n
        centres = (share.T @ p) / size[:, None]
        covs = np.array([((share[:, j, None] * (p - centres[j])).T @ (p - centres[j])) / size[j] + floor for j in range(k)])
        if likelihood - last < 1e-4 * abs(likelihood):
            break
        last = likelihood
    return [(weights[j], centres[j], covs[j]) for j in range(k)], likelihood
