"""Lifetimes from the times of photons after their laser pulse.

Phasor: the times on a circle that one laser period turns once. Its angle gives a lifetime without a fit, also from few photons, and a constant
background does not change the angle. One exponential decay lies on a half circle, a mixture of two on the straight line between them.

Fit: one or two exponential decays, spread by the response of the instrument (a Gaussian), with the light that is left from the pulses before and a
constant background. The likelihood is that of counted photons (Poisson), so decays with few photons are not pulled to short lifetimes, as least squares does.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .records import CHANNELS

GRID = 1024  # places of one laser period on which a decay is calculated


class Clock:
    """Where the channels of the unit lie in one laser period, and the bins in which decays are kept."""

    def __init__(self, resolution_ps: float, period_ns: float, divider: int = 1, bins: int = 128, window: tuple | None = None):
        """window: (first channel, the one after the last) in which photons were timed, of a unit that does not see the whole period. None: all."""
        self.period, self.resolution, self.divider = float(period_ns), resolution_ps * 1e-3, int(divider)
        self.used = min(CHANNELS, max(8, int(np.ceil(divider * self.period / self.resolution))))  # channels that a photon can have
        self.window = None if window is None else (max(0, int(window[0])), min(self.used, int(window[1])))
        self.bins = int(min(bins, max(8, self.period / self.resolution + 0.01)))
        t = (np.arange(CHANNELS) + 0.5) * self.resolution
        self.times = t % self.period  # with a divider the unit sees only every second or fourth pulse
        self.bin_of = np.minimum((self.times / self.period * self.bins).astype(np.int32), self.bins - 1)
        turn = 2 * np.pi * self.times / self.period
        self.cos, self.sin = np.cos(turn), np.sin(turn)
        self.seen = slice(*(self.window or (0, self.used)))
        self.width = np.bincount(self.bin_of[self.seen], minlength=self.bins).astype(float)  # channels in each bin: they are not all alike
        self.centers = (np.arange(self.bins) + 0.5) * self.period / self.bins

    def __reduce__(self):  # to another process without its tables
        return Clock, (self.resolution * 1e3, self.period, self.divider, self.bins, self.window)

    @property
    def whole(self) -> bool:
        """The whole laser period was seen, but for the last channel or two."""
        return self.window is None or (self.window[1] - self.window[0] + 2) * self.resolution >= self.divider * self.period

    @property
    def omega(self) -> float:
        return 2 * np.pi / self.period

    def to_dict(self) -> dict:
        return {"resolution_ps": self.resolution * 1e3, "period_ns": self.period, "divider": self.divider, "bins": self.bins}


@dataclass
class Response:
    """Of the instrument: when the light of a pulse arrives, and how much it is spread."""
    t0_ns: float
    sigma_ns: float
    source: str = ""  # how it was found

    @classmethod
    def of(cls, c: dict | None) -> Response | None:
        """From the settings or a file."""
        return cls(float(c["t0_ns"]), float(c["sigma_ns"]), str(c.get("source", ""))) if c else None

    def phasor(self, omega: float) -> complex:
        return np.exp(1j * omega * self.t0_ns - (omega * self.sigma_ns) ** 2 / 2)


def response_from(phasor: complex, tau_ns: float, omega: float) -> Response:
    """From a dye with one known lifetime."""
    if not abs(phasor) > 0 or tau_ns < 0:
        raise ValueError("There are too few photons for a calibration.")
    r = phasor * (1 - 1j * omega * tau_ns)  # what would have been measured with a lifetime of 0
    spread = np.sqrt(max(0.0, -2 * np.log(min(1.0, abs(r))))) / omega
    return Response(float(np.angle(r) % (2 * np.pi) / omega), float(spread), f"dye of {tau_ns:g} ns")


def corrected(g, s, response: Response, omega: float):
    """Phasor (g, s) as it would be with a perfect instrument."""
    z = (np.asarray(g) + 1j * np.asarray(s)) / response.phasor(omega)
    return z.real, z.imag


def tau_of(g, s, omega: float):
    """Lifetime in ns from the angle of a corrected phasor; NaN where no lifetime has this angle."""
    g, s = np.asarray(g, float), np.asarray(s, float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where((g > 0) & (s > -0.05 * g), np.maximum(s, 0) / g / omega, np.nan)


class Scale:
    """Lifetimes from phasors, for one response. If only a part of the laser period was seen, a single decay is no longer on the half circle, and light that is
    evenly spread in time no longer at 0. Then all phasors are taken as seen from the place of such light, and lifetimes come from the calculated phasors of
    decays in this part. For the whole period this would be the same as `corrected` and `tau_of`, which are used there."""

    def __init__(self, clock: Clock, response: Response):
        self.clock, self.response = clock, response
        if clock.whole:
            return
        wave = (clock.cos + 1j * clock.sin)[clock.seen]
        self.even = wave.mean()
        self.taus = np.geomspace(0.005, 8 * clock.period, 240)
        z = np.array([(f * wave).sum() / f.sum() for f in (_in_channels(clock, [tau], [1.0], response.t0_ns, max(response.sigma_ns, 0.02)) for tau in self.taus)])
        self.first = z[0] - self.even
        self.line = (z - self.even) / self.first
        angles = np.unwrap(np.angle(self.line))
        n = len(angles) if (np.diff(angles) > 0).all() else int(np.argmax(np.diff(angles) <= 0)) + 1  # as far as each angle has one lifetime
        self.angles, self.taus, self.line = angles[:n], self.taus[:n], self.line[:n]

    def corrected(self, g, s):
        """(g, s) as they would be with a perfect instrument."""
        if self.clock.whole:
            return corrected(g, s, self.response, self.clock.omega)
        z = (np.asarray(g) + 1j * np.asarray(s) - self.even) / self.first
        return z.real, z.imag

    def tau(self, g, s):
        """Lifetime in ns of phasors as they were measured; NaN where no lifetime has this angle."""
        g, s = self.corrected(g, s)
        if self.clock.whole:
            return tau_of(g, s, self.clock.omega)
        angle = np.angle(np.asarray(g) + 1j * np.asarray(s))
        return np.where(angle > -0.05, np.interp(angle, self.angles, self.taus, right=np.nan), np.nan)


def mean_time(counts, clock: Clock, response: Response) -> float:
    """Mean time of the photons after t0, in ns: the quick measure of lifetime programs. Shorter than the lifetime if light is left when the next pulse comes."""
    counts = np.asarray(counts, float)
    if counts.sum() <= 0:
        return np.nan
    wait = (clock.centers - response.t0_ns + 3 * response.sigma_ns) % clock.period - 3 * response.sigma_ns
    return float((counts * wait).sum() / counts.sum())


def curve(clock: Clock, taus, amounts, t0: float, sigma: float, background: float = 0.0) -> np.ndarray:
    """Share of the photons in each bin. amounts: of the molecules with each lifetime, at the pulse. background: share of all photons that have nothing to do with it."""
    f = np.maximum(np.bincount(clock.bin_of[clock.seen], _in_channels(clock, taus, amounts, t0, sigma), clock.bins), 1e-12)
    return (1 - background) * f / f.sum() + background * clock.width / clock.width.sum()


def _in_channels(clock: Clock, taus, amounts, t0: float, sigma: float) -> np.ndarray:
    """How strong the light is in each channel that was seen."""
    w = clock.omega * np.arange(GRID // 2 + 1)
    spectrum = sum(a * tau / (1 + 1j * w * tau) for a, tau in zip(amounts, taus)) / sum(a * tau for a, tau in zip(amounts, taus))
    f = np.fft.irfft(spectrum * np.exp(-(w * sigma) ** 2 / 2 - 1j * w * t0), GRID)
    at = clock.times[clock.seen] / clock.period * GRID
    k = at.astype(int)
    return f[k % GRID] * (1 - (at - k)) + f[(k + 1) % GRID] * (at - k)


@dataclass
class Fit:
    taus: list  # ns
    amounts: list  # share of the molecules with each lifetime: for FRET the second one is the bound share
    t0: float
    sigma: float
    background: float
    errors: dict  # standard errors, of what was not fixed
    counts: float
    expected: np.ndarray  # photons in each bin
    chi2: float  # deviance / degrees of freedom: about 1 if the model fits

    @property
    def tau_mean(self) -> float:
        """Mean over the molecules."""
        return float(np.dot(self.taus, self.amounts))

    @property
    def tau_photons(self) -> float:
        """Mean over the photons: molecules with a long lifetime give more of them."""
        a = np.array(self.taus) * self.amounts
        return float((a * self.taus).sum() / a.sum())


LEAST = 200  # photons for a fit


def fit(counts, clock: Clock, parts: int = 1, fixed: dict | None = None, start: Response | None = None) -> Fit:
    """parts: 1 or 2 lifetimes. fixed: values that are known, of tau1, tau2, share2, t0, sigma, background. ValueError if there are too few photons."""
    from scipy.optimize import least_squares
    counts, fixed = np.asarray(counts, float), dict(fixed or {})
    total = counts.sum()
    if total < LEAST:
        raise ValueError(f"{total:.0f} photons are too few for a fit: at least {LEAST} are needed.")
    names = ["tau1", *(["tau2", "share2"] if parts == 2 else []), "t0", "sigma", "background"]
    first = start or _guess(counts, clock)
    z = (counts * np.exp(1j * clock.omega * clock.centers)).sum() / total
    tau = float(np.nan_to_num(tau_of(*corrected(z.real, z.imag, first, clock.omega), clock.omega), nan=2.0))
    tau = min(max(tau, 0.1), clock.period)
    begin = {"tau1": 1.3 * tau if parts == 2 else tau, "tau2": 0.4 * tau, "share2": 0.4, "t0": first.t0_ns, "sigma": max(first.sigma_ns, 0.05), "background": 0.01}
    low = {"tau1": 0.02, "tau2": 0.02, "share2": 0.0, "t0": first.t0_ns - clock.period / 4, "sigma": 0.02, "background": 0.0}
    high = {"tau1": 4 * clock.period, "tau2": 4 * clock.period, "share2": 1.0, "t0": first.t0_ns + clock.period / 4, "sigma": clock.period / 10, "background": 0.95}
    free = [n for n in names if fixed.get(n) is None]
    known = {n: float(fixed[n]) for n in names if n not in free}

    def values(p) -> dict:
        return {**known, **dict(zip(free, p))}

    def expected(p) -> np.ndarray:
        v = values(p)
        b = v.get("share2", 0.0)
        return total * curve(clock, [v["tau1"], v.get("tau2", 1.0)], [1 - b, b], v["t0"], v["sigma"], v["background"])

    def misfit(p) -> np.ndarray:
        m = expected(p)
        with np.errstate(divide="ignore", invalid="ignore"):
            d = m - counts + np.where(counts > 0, counts * np.log(counts / m), 0)
        return np.sign(counts - m) * np.sqrt(np.maximum(2 * d, 0))
    v, errors = known, {}
    if free:
        lo, hi = np.array([low[n] for n in free]), np.array([high[n] for n in free])
        found = least_squares(misfit, np.clip([begin[n] for n in free], lo + 1e-6 * (hi - lo), hi - 1e-6 * (hi - lo)), bounds=(lo, hi), x_scale=(hi - lo) / 10)
        v = values(found.x)
        errors = dict(zip(free, np.sqrt(np.maximum(np.diag(np.linalg.pinv(found.jac.T @ found.jac)), 0)).tolist()))
    p = [v[n] for n in free]
    b = v.get("share2", 0.0)
    taus, amounts = ([v["tau1"]], [1.0]) if parts == 1 else ([v["tau1"], v["tau2"]], [1 - b, b])
    if parts == 2 and taus[0] < taus[1] and not {"tau1", "tau2", "share2"} & set(known):  # the longer one first
        taus, amounts = taus[::-1], amounts[::-1]
        errors["tau1"], errors["tau2"] = errors["tau2"], errors["tau1"]
    return Fit([float(x) for x in taus], [float(x) for x in amounts], float(v["t0"] % clock.period), float(v["sigma"]), float(v["background"]), errors, float(total), expected(p),
               float((misfit(p) ** 2).sum() / max(1, int((clock.width > 0).sum()) - len(free))))


def _guess(counts, clock: Clock) -> Response:
    """t0 where the decay rises most."""
    seen = clock.width > 0
    c = np.interp(np.arange(clock.bins), np.flatnonzero(seen), counts[seen] / clock.width[seen], period=clock.bins)
    c = (np.roll(c, 1) + c + np.roll(c, -1)) / 3
    k = int(np.argmax(np.roll(c, -1) - np.roll(c, 1)))
    return Response(float(clock.centers[k]), 0.1)


def responses(kept, n: int) -> list:
    """Of each of n detectors, None where it is not calibrated. Each has its own cable and its own delay."""
    return [Response.of(c) for c in (list(kept or []) + [None] * n)[:n]]


def arrivals(responses: list, inputs: list) -> dict:
    """{input of the unit: when the light of a pulse arrives, in ns}, for Placer."""
    return {i: r.t0_ns for r, i in zip(responses, inputs) if r is not None and i is not None}


def pile_up(photons: float, pulses: float) -> float:
    """Photons per laser pulse. A unit that times only one photon for each pulse prefers the early ones: above about 0.05 the lifetimes get too short."""
    return photons / pulses if pulses > 0 else 0.0
