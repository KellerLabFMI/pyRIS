"""FRET as the ratio of two channels: acceptor / donor. Only on setups with fret.offered. Raw files stay as they are; all of this is calculated from copies.

What a PMT gives is not the light of one molecule alone. Of every channel its zero is taken off (what it gives in the dark), then the light that belongs to the
other molecule:

    donor channel    = D + back * A        back: part of the acceptor's light that is seen in the donor channel, measured on a sample with acceptor only
    acceptor channel = A + leak * D        leak: part of the donor's light that is seen in the acceptor channel, measured on a sample with donor only

The ratio of an ROI is that of its two means and not the mean of the ratios of its pixels, in which the dark pixels would count most.

Light of acceptors that the laser excites directly cannot be told from FRET with one wavelength. In a sensor that has both in one molecule it adds the same to
every ratio, so changes stay changes; with two separate molecules the ratio depends on how much there is of each. With two lasers in turn (beam.py) it is taken off,
as the three filter sets of a camera do it: the second laser excites the acceptor and not the donor, so E, what the acceptor channel gives in its frames, says how
much acceptor there is:

    A = light of the acceptor - direct * E        direct: measured on a sample with acceptor only, for the powers of both lasers

One of the two follows the other by a frame, and a donor that the second laser excites as well makes E too large. Choose its wavelength so that it does not.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

FULL = 32767  # of a 16 bit pixel: brighter is not known
DARK = 0.1  # of its median: with less light the donor of an ROI is not lit (a closed shutter)
POWER_TOLERANCE = 0.05  # %
GAIN_TOLERANCE = 0.5  # %; the readings of a gain vary a little
BRIGHT_PIXELS = 500  # for the bleed-through


@dataclass(frozen=True)
class Numbers:
    zero: tuple = (0.0, 0.0)  # donor channel, acceptor channel
    leak: float = 0.0
    back: float = 0.0
    direct: float = 0.0

    def light(self, donor, acceptor, excited=None) -> tuple:
        """(D, A) of what the two channels gave. excited: the acceptor channel with the second laser."""
        d, a = np.asarray(donor, float) - self.zero[0], np.asarray(acceptor, float) - self.zero[1]
        both = 1 - self.leak * self.back
        d, a = (d - self.back * a) / both, (a - self.leak * d) / both
        return d, a if excited is None or not self.direct else a - self.direct * (np.asarray(excited, float) - self.zero[1])


def channels(d: dict, n: int) -> tuple[int, int]:
    """(donor, acceptor) as numbers of the channels."""
    donor, acceptor = int(d["donor"]), int(d["acceptor"])
    if n < 2:
        raise ValueError("FRET needs two channels.")
    if donor == acceptor or not (0 <= donor < n and 0 <= acceptor < n):
        raise ValueError("Donor and acceptor need a channel each.")
    return donor, acceptor


def as_measured(value, gains, nm) -> dict:
    """A value of the calibration with the settings that it holds for."""
    return {"value": value, "gains": [round(float(g), 2) for g in gains], "nm": round(float(nm), 1)}


def fits(measured: dict | None, gains, nm=None) -> str:
    """Why a value of the calibration does not hold now, or an empty text. nm None: it does not matter (the zero, without light)."""
    if not measured:
        return "not measured"
    then = measured["gains"]
    if len(then) != len(gains) or any(g is None or abs(a - g) > GAIN_TOLERANCE for a, g in zip(then, gains)):
        return f"measured with a gain of {', '.join(f'{g:g}' for g in then)} %"
    if nm is not None and abs(measured["nm"] - float(nm)) > 1:
        return f"measured at {measured['nm']:g} nm"
    return ""


def powers_fit(measured: dict | None, powers) -> str:
    """The share that is excited directly holds only for the powers of both lasers, in %."""
    then = (measured or {}).get("powers")
    if then and (powers is None or any(abs(a - b) > POWER_TOLERANCE for a, b in zip(then, powers))):
        return f"measured with {then[0]:g} and {then[1]:g} % laser power"
    return ""


def numbers(d: dict, gains, nm, powers=None) -> tuple[Numbers | None, list[str]]:
    """(what is taken off, what the user has to know). None: no ratio, because the zeros are not known for these gains. d: cfg["fret"].
    powers: % of the imaging laser and the second one, if they take turns."""
    donor, acceptor = channels(d, len(gains))
    wrong = fits(d.get("zero"), gains)
    if wrong:
        return None, [f"The zero of the PMTs was {wrong}. Without it the ratio is wrong wherever the image is dark"
                      if wrong != "not measured" else "The zero of the PMTs is not measured yet"]
    use, notes = {}, []
    for key, words in (("leak", "Light of the donor in the acceptor channel"), ("back", "Light of the acceptor in the donor channel"),
                       *([("direct", "Light of the acceptor that the imaging laser excites directly")] if powers else [])):
        m = d.get(key)
        wrong = fits(m, gains, nm) or powers_fit(m, powers)
        if m and (m.get("donor"), m.get("acceptor")) != (donor, acceptor):
            wrong = "measured for other channels"
        if wrong:
            notes.append(f"{words}: {wrong}, not taken off")
        else:
            use[key] = float(m["value"])
    zero = d["zero"]["value"]
    return Numbers((float(zero[donor]), float(zero[acceptor])), **use), notes


def ratio(donor, acceptor, n: Numbers, excited=None) -> np.ndarray:
    """Of means of ROIs, over time along the last axis. NaN where the donor has no light, or hardly any compared with the rest of the time."""
    d, a = np.atleast_1d(*n.light(donor, acceptor, excited))
    middle = [np.median(x[np.isfinite(x)]) if np.isfinite(x).any() else 0.0 for x in d.reshape(-1, d.shape[-1])]
    ok = (d > 0) & (d > DARK * np.reshape(middle, (*d.shape[:-1], 1)))
    return np.where(ok, a / np.where(ok, d, 1), np.nan)


def image(donor, acceptor, n: Numbers, smooth: int, least: float, excited=None) -> tuple[np.ndarray, np.ndarray]:
    """(ratio of every pixel, light of both). The channels are smoothed first and then divided. NaN: less than `least` counts of both together, or no donor."""
    from scipy.ndimage import uniform_filter
    d, a = (np.asarray(x, np.float32) for x in n.light(donor, acceptor, excited))
    light = d + a
    if smooth > 1:
        d, a = uniform_filter(d, smooth), uniform_filter(a, smooth)
    ok = (d + a >= least) & (d > 0)
    out = np.full(d.shape, np.nan, np.float32)
    np.divide(a, d, out=out, where=ok)
    return out, light


def change(values) -> np.ndarray:
    """ΔR/R: the ratio divided by its own median, baseline 1, as ΔF/F of the lab."""
    v = np.asarray(values, float)
    ok = np.isfinite(v)
    middle = float(np.median(v[ok])) if ok.any() else 0.0
    return v / middle if middle > 0 else np.full(v.shape, np.nan)


def bleed(own, other, zero_own: float, zero_other: float) -> tuple[float, float]:
    """(share of its light that a molecule gives to the other channel, its uncertainty), from the mean images of a sample that has only this molecule."""
    from scipy.ndimage import uniform_filter
    own, other = np.asarray(own, float), np.asarray(other, float)
    if max(own.max(), other.max()) >= FULL:
        raise ValueError("The image is too bright: some pixels are at their highest value. Use less gain or laser power, and measure the zero again after a "
                         "change of the gain.")
    x, y = own - zero_own, other - zero_other
    wide = uniform_filter(x, 5)  # which pixels count must not depend on their own noise
    noise = 1.4826 * np.median(np.abs(x - wide - np.median(x - wide)))
    bright = wide > max(np.percentile(wide, 90) / 3, noise, 1.0)
    if np.count_nonzero(bright) < BRIGHT_PIXELS:
        raise ValueError("Too little of the image is bright enough. Look for brighter cells or average more frames.")
    parts = []  # of the image, for the uncertainty
    for rows in np.array_split(np.arange(own.shape[0]), 4):
        for cols in np.array_split(np.arange(own.shape[1]), 4):
            at = np.ix_(rows, cols)
            if (b := bright[at]).sum() >= BRIGHT_PIXELS / 20:
                parts.append((x[at][b].sum(), y[at][b].sum()))
    p = np.array(parts)
    share = float(y[bright].sum() / x[bright].sum())
    if share >= 1:
        raise ValueError("The other channel is brighter than the one of this molecule. Is it the right sample, and are the channels chosen the right way round?")
    off = p[:, 1] - share * p[:, 0]
    k = len(p)
    error = float(np.sqrt(k / max(k - 1, 1) * (off ** 2).sum()) / p[:, 0].sum()) if k > 1 else float("nan")
    return max(share, 0.0), error


def share_excited(first, second, zero: float) -> tuple[float, float]:
    """(direct, its uncertainty) from the mean images of the acceptor channel of a sample with acceptor only: with the imaging laser, with the second laser."""
    try:
        return bleed(second, first, zero, zero)
    except ValueError as error:
        if "brighter" in str(error):
            raise ValueError("The imaging laser excites the acceptor more than the second laser does. Is it the right sample? Else use less power of the imaging "
                             "laser, more of the second one, or another wavelength.") from None
        raise


def for_file(d: dict, suffixes, gains, nm, powers=None) -> dict:
    """What a recording says of it, so that its ratio can be calculated later without this setup."""
    try:
        donor, acceptor = channels(d, len(suffixes))
        n, _ = numbers(d, gains, nm, powers)
    except ValueError:
        return {}
    out = {"fret_donor": suffixes[donor], "fret_acceptor": suffixes[acceptor]}
    if n is None:
        return {**out, "fret_zero": "not known for these gains"}
    return {**out, "fret_zero_donor": n.zero[0], "fret_zero_acceptor": n.zero[1], "fret_leak": n.leak, "fret_back": n.back, **({"fret_direct": n.direct} if powers else {})}


def of_file(meta: dict) -> tuple[str, str, Numbers | None] | None:
    """(donor, acceptor, numbers) from the details of a recording (_acq.json) or the lines of its .ini, or None."""
    m = meta or {}
    f = m.get("fret") or {k.removeprefix("pyris."): v for k, v in m.items() if k.startswith("pyris.fret_")}
    if "fret_donor" not in f:
        return None
    try:
        n = Numbers((float(f["fret_zero_donor"]), float(f["fret_zero_acceptor"])), float(f["fret_leak"]), float(f["fret_back"]), float(f.get("fret_direct", 0)))
    except (KeyError, TypeError, ValueError):
        n = None
    return str(f["fret_donor"]), str(f["fret_acceptor"]), n


def of_recording(rec):
    """(donor, acceptor, numbers) of a recording that has files of both channels, or None."""
    if rec is None or not rec.movies or rec.other is not None:
        return None
    got = of_file(rec.meta) or of_file(getattr(rec.movies[0], "info", {}))
    return got if got and {got[0], got[1]} <= {m.suffix for m in rec.movies} else None
