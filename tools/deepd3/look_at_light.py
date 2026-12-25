"""What the depth of the light depends on in real tissue: tables from the files of through_depth.py. No recording is read.

    python look_at_light.py light.txt [--halves halves.txt] [--without name ...] [--only name ...]
"""

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import upright
from scipy import optimize
from through_depth import ALONG, ASIDE, unpacked

FW = upright.FWHM
SPOT, ARM_A, ARM_B = [int(np.abs(ALONG).argmin())], np.flatnonzero((ALONG <= -1.4) & (ALONG >= -2.6)), np.flatnonzero((ALONG >= 1.4) & (ALONG <= 2.6))
MID, SIDES = len(ASIDE) // 2, (0, len(ASIDE) - 1)
CENTRES = np.arange(-3, 3.001, 0.05)
SOFT = np.sqrt((0.95 / FW) ** 2 + upright.SOFT_UM ** 2)  # sigma sideways of a spot in the smoothed light


def median(v):
    return float(np.median(v)) if len(v) else np.nan


def quarters(v, digits=2):
    return " ".join(f"{q:.{digits}f}" for q in np.percentile(v, (10, 25, 50, 75, 90))) if len(v) > 4 else "-"


# ------------------------------------------------------------------ the light through the depths at the spot and on both sides
def line(a, z, part, how):
    """[depth]: the light of a part of the dendrite, less what is beside it. a: [along, aside, depth]"""
    mid = a[part, MID]
    if how == "none":
        return mid.mean(0)
    one, other = (a[part, s] for s in SIDES)
    if how == "both":
        return (mid - (one + other) / 2).mean(0)
    weight = np.exp(-z ** 2 / (2 * (6.0 / FW) ** 2))
    return (mid - np.where(((one * weight).sum(1) <= (other * weight).sum(1))[:, None], one, other)).mean(0)


def three_lines(a, z, how):
    return [line(a, z, part, how) for part in (SPOT, ARM_A, ARM_B)]


# ------------------------------------------------------------------ the depth of the light
def by_gauss(z, v, long, reach=0.0):
    """As upright.fitted() with a known length, but by trying all depths: 50 times faster."""
    use = np.argsort(np.abs(z), kind="stable")[:max(5, int((np.abs(z) <= (reach or 1.1 * long)).sum()))]
    g = np.exp(-(z[use] - CENTRES[:, None]) ** 2 / (2 * (long / FW) ** 2))
    g -= g.mean(1, keepdims=True)
    along, own = g @ (v[use] - v[use].mean()), (g ** 2).sum(1)
    gain = np.where(along > 0, along ** 2 / own, 0)
    k = int(gain.argmax())
    at = CENTRES[k]
    if 0 < k < len(CENTRES) - 1:
        low, top, high = gain[k - 1:k + 2]
        at += 0.05 * np.clip((low - high) / (2 * (low - 2 * top + high) or -np.inf), -0.5, 0.5)
    return float(along[k] / own[k]), float(at)


def by_sources(z, v, long, near=2.5):
    """Many thin sheets of light, none negative, on an even background: the middle of those near the place."""
    at = np.arange(-12, 12.01, 0.5)
    a = np.exp(-(z[:, None] - at) ** 2 / (2 * (long / FW) ** 2))
    low = float(v.min())
    x, _ = optimize.nnls(np.c_[a, np.ones(len(z))], v - low + 0.05 * np.ptp(v))
    mine = x[:-1] * (np.abs(at) <= near)
    return (float(mine.max()), float((mine * at).sum() / mine.sum())) if mine.sum() > 0 else (0.0, 0.0)


def shift_against(z, spot, arms, reach):
    """How much deeper the spot is than the mean of both arms, from the difference to it: no PSF is needed."""
    use = np.abs(z) <= reach
    d = np.gradient(arms, z)
    x = np.linalg.lstsq(np.c_[arms, d, np.ones(len(z))][use], spot[use], rcond=None)[0]
    return -x[1] / max(x[0], 0.2)


def ways_to(long):
    """{name: function (z, [spot, arm, arm]) -> how much deeper the spot is}"""
    def fits(one, how, **k):
        def got(a, z):
            s, p, q = (one(z, v, long, **k)[1] for v in three_lines(a, z, how))
            return s - (p + q) / 2
        return got

    def against(how, reach):
        def got(a, z):
            s, p, q = three_lines(a, z, how)
            return shift_against(z, s, (p + q) / 2, reach)
        return got
    out = {f"gauss {how} {'as now' if not reach else reach}": fits(by_gauss, how, reach=reach) for how in ("darker", "both", "none") for reach in (0.0, 4.0, 6.0)}
    out |= {f"sources {how}": fits(by_sources, how) for how in ("both", "none")}
    out |= {f"against {how} {reach:g}": against(how, reach) for how in ("darker", "both") for reach in (4.0, 6.0)}
    return out


def tried(job):
    """For some plain places: {(length, name): [shift as it is, with a spot in the dendrite and above it, twice as bright in both]}"""
    some, signs, lengths = job
    out = {}
    for long in lengths:
        for name, one in ways_to(long).items():
            rows = []
            for q, sign in zip(some, signs):
                rows.append([one(*v) for v in [(q["seen"]["all"], np.array(q["z"]))] + [with_spot(q, more, sign * above, long) for more in (0.35, 0.7) for above in (0.0, 1.3)]])
            out[long, name] = np.abs(rows)
    return out


# ------------------------------------------------------------------ the PSF
def lengths(places, z_reach=9.0):
    """[place, arm]: height and width at half height, in z and sideways."""
    deep, wide = [], []
    for p in places:
        z = np.array(p["z"])
        deep.append([(h, s * FW) for h, _, s in (upright.fitted(z, line(p["seen"]["all"], z, part, "darker"), reach=z_reach) for part in (ARM_A, ARM_B))])
        wide.append([(h, s * FW) for h, _, s in (upright.fitted(upright.ACROSS, v, reach=upright.ACROSS[-1]) for v in p["seen"]["across"])])
    return np.array(deep), np.array(wide)


def short(v, share=0.25):
    """The width of the shortest: chosen by one arm and measured at the other, so that noise does not make it shorter. v: [place, arm, (height, width)]"""
    bright = v[:, :, 0].min(1) >= np.median(v[:, :, 0].min(1))
    some = v[bright, :, 1]
    n = max(3, int(share * len(some)))
    return [median(some[np.argsort(some[:, k])[:n], 1 - k]) for k in (0, 1)]


# ------------------------------------------------------------------ made-up light on real dendrites
def with_spot(p, more, above, long):
    """The light of a place with a spot on top: more times as bright as the dendrite, so far above (or below) it."""
    a, z = p["seen"]["all"], np.array(p["z"])
    _, one, other = three_lines(a, z, "darker")
    (h1, d1), (h2, d2) = (by_gauss(z, v, long) for v in (one, other))
    side = np.exp(-(ALONG[:, None] ** 2 + ASIDE ** 2) / (2 * SOFT ** 2))
    return a + more * (h1 + h2) / 2 * side[..., None] * np.exp(-(z - (d1 + d2) / 2 - above) ** 2 / (2 * (long / FW) ** 2)), z


def pairs(yes, no):
    yes, no = np.asarray(yes)[:, None], np.asarray(no)
    return 100 * float(((yes > no) + 0.5 * (yes == no)).mean())


# ------------------------------------------------------------------ tables
def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("light", type=Path)
    p.add_argument("--halves", type=Path)
    p.add_argument("--without", nargs="*", default=[])
    p.add_argument("--only", nargs="*", default=[])
    p.add_argument("--long", type=float, nargs="*", default=[5.0, 6.5, 8.0, 9.5], help="µm: lengths of the PSF to try")
    p.add_argument("--processes", type=int, default=4)
    a = p.parse_args()

    def mine(data):
        return {k: v for k, v in data.items() if not any(w in k for w in a.without) and (not a.only or any(w in k for w in a.only))}
    data = mine(unpacked(a.light))
    lot = {k: [q for q in v["places"] if q["answer"] == "plain"] for k, v in data.items()}
    print("1. Widths of thin bright dendrites (plain places, the brighter half), µm at half height\nrecording: in z: 10 25 50 75 90 of 100 | the shortest quarter, chosen by one arm and measured at the other, both ways "
          "|| sideways the same")
    long_of = {}
    for k, some in lot.items():
        if len(some) < 12:
            print(f"  {k}: only {len(some)} plain places")
            continue
        deep, wide = lengths(some)
        bright = [v[:, :, 0].min(1) >= np.median(v[:, :, 0].min(1)) for v in (deep, wide)]
        s, w = short(deep), short(wide)
        long_of[k] = float(np.mean(s))
        print(f"  {k} ({data[k]['step_um']:.2g} µm steps): {quarters(deep[bright[0], :, 1].ravel(), 1)} | {s[0]:.1f} {s[1]:.1f} || {quarters(wide[bright[1], :, 1].ravel())} | {w[0]:.2f} {w[1]:.2f}")
    print(f"  median of the shortest quarters: {median(list(long_of.values())):.1f}")
    every = [q for some in lot.values() for q in some]
    light = np.array([q["dendrite"] for q in every])
    thirds = [light <= np.percentile(light, 33), (light > np.percentile(light, 33)) & (light <= np.percentile(light, 67)), light > np.percentile(light, 67)]
    print("\n2. How far above or below the light of plain places seems to lie, µm: median of all, and of the darkest, middle and brightest third; then of 100 pairs of an added spot 1.3 µm above or below and one in the "
          "dendrite, how often the first is farther off (0.35 and 0.7 times as bright as the dendrite); and the median of the judged spots on a dendrite: spine, none, cannot tell")
    on = {w: [q for v in data.values() for q in v["places"] if q["answer"] == w and q["where"] in upright.ON_IT] for w in ("yes", "no", "unsure")}
    signs = np.random.default_rng(0).choice([-1, 1], len(every))
    parts = [np.arange(len(every))[k::4 * a.processes] for k in range(4 * a.processes)]
    with ProcessPoolExecutor(a.processes) as pool:
        got = list(pool.map(tried, [([every[i] for i in part], signs[part], a.long) for part in parts]))
    order = np.argsort(np.concatenate(parts))
    for long, name in got[0]:
        off, *spots = np.concatenate([g[long, name] for g in got])[order].T
        told, one = [pairs(spots[1], spots[0]), pairs(spots[3], spots[2])], ways_to(long)[name]
        judged = [median(np.abs([one(q["seen"]["all"], np.array(q["z"])) for q in on[w]])) for w in on]
        print(f"  {long:4.1f} {name:<22}{median(off):6.2f}   {' '.join(f'{median(off[t]):.2f}' for t in thirds)}   pairs {told[0]:3.0f} {told[1]:3.0f}   judged {' '.join(f'{v:.2f}' for v in judged)}", flush=True)
    print(f"  judged spots on a dendrite: {', '.join(f'{w} {len(v)}, as bright as the dendrite times {quarters([q['ratio'] for q in v])}' for w, v in on.items())}; plain {quarters([q['ratio'] for q in every])}")
    if a.halves:
        print("\n3. The same plain places by halves of the frames, µm: median of all frames; what noise alone would make of it (even against odd frames, half of the difference); noise, movement and activity (first against "
              "last half); how alike the halves are (correlation of the shifts: 1 if all of it is there in the tissue)")
        half = mine(unpacked(a.halves))
        for k, v in half.items():
            some = [q for q in v["places"] if q["answer"] == "plain"]
            for long, name in ((8.0, "gauss darker as now"), (8.0, "gauss darker 4.0"), (8.0, "gauss both 4.0"), (8.0, "sources both"), (8.0, "against both 4")):
                one = ways_to(long)[name]
                got = {h: np.array([one(q["seen"][h], np.array(q["z"])) for q in some]) for h in ("all", "even", "odd", "first", "last")}
                got = {h: np.clip(g, -4, 4) for h, g in got.items()}
                print(f"  {k} {name:<20} {median(np.abs(got['all'])):.2f}   even/odd {median(np.abs(got['even'] - got['odd'])) / 2:.2f}, alike {np.corrcoef(got['even'], got['odd'])[0, 1]:.2f}   "
                      f"first/last {median(np.abs(got['first'] - got['last'])) / 2:.2f}, alike {np.corrcoef(got['first'], got['last'])[0, 1]:.2f}")
            bright = {h: np.array([line(q["seen"][h], np.array(q["z"]), SPOT, "darker").max() for q in some]) for h in ("even", "odd", "first", "last")}
            print(f"  {k} brightness of a spot, one half against the other: even/odd {median(np.abs(np.log(bright['even'] / bright['odd']))):.3f}, first/last {median(np.abs(np.log(bright['first'] / bright['last']))):.3f}")


if __name__ == "__main__":
    main()
