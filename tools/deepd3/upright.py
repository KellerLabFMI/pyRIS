"""Spines that point straight up or down: do the other depths tell what an image of one depth cannot?

    python upright.py measure numbers.json --judged folder answers.json [--judged folder answers.json ...] [--psf 3.7 0.95] [--plain 150] [--processes 4]
    python upright.py page page_folder numbers.json [--count 100] [--known 12] [--twice 8]
    python upright.py count page_folder answers.json

In one depth such a spine is only a bright spot on its dendrite, and so is a thick part, a crossing or a branch point. A person has to say "cannot tell".
But its light comes from another depth than that of the dendrite on both sides of it. The PSF is too long in z for two spots there, but not for the middle
of the light: that is measured to a small part of the PSF's length, as a single molecule is in a microscope.

measure: folder is one of candidates.py, with candidates.json and the images (name.npy), answers.json what a person has said of its places. From them:
  PSF    how long and how wide the image of a small thing is, in the spines that the person has confirmed and in the dendrites beside all places. That is
         more than the PSF itself by the size of these things and by what moved while a depth was recorded. --psf: another one (z, sideways) for all.
  places where the light of each spot lies: beside its dendrite, or on it. And on it: at the depth of the dendrite, or above or below, or with a third
         process that starts or passes there (branch point, crossing).
  plain  the same for places on dendrites where nothing was marked, chosen by lot. How far above or below the light seems to lie there is the error of the
         method: about as large in most of them, and larger where something was there after all. Above or below is what lies farther off than in 95 of 100
         places that are as bright, by the error of most.
page: the places on a dendrite of which the person could not tell, now with views from the side: along the dendrite and across it, as they were recorded and
sharpened with the PSF (Richardson-Lucy, onto depths 0.5 µm apart). --known: so many of which the person was sure come among them, to see if the
answers stay the same.
count: what became of "cannot tell", and how that fits to the depth of the light.

All in µm, for any distance from one depth to the next. Needs no recording and no graphics card. Run it in the environment of pyRIS:
uv run --extra spines python tools/deepd3/upright.py ...
"""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import candidates
import numpy as np
from scipy import ndimage, optimize

PX = candidates.PX
FWHM = 2 * np.sqrt(2 * np.log(2))  # of a Gaussian with sigma 1
AROUND_UM = 7.5  # of the image around a place, to each side
SOFT_UM = 0.35  # sigma of a smoothing sideways, less than the PSF
ARMS = np.arange(1.3, 2.71, 0.2)  # µm from the spot: there the dendrite is looked at, on both sides
TURNS = np.deg2rad(np.arange(0, 360, 5))
STRAIGHT, FAINT, THIRD = 155, 0.35, 0.45  # degrees between both sides, if the spot is on the dendrite; a side, and a third process, against the brighter side
PASSES_UM = 5.0  # a third process is looked for so far above and below: its light still reaches the dendrite
FINE_UM, ROUNDS = 0.5, 20  # sharpened: from one depth to the next, and so often
WHERE = ("beside a dendrite", "third process", "above or below", "same depth", "no dendrite")


# ---------------------------------------------------------------------- one place
def piece(images, at, step_um):
    """What is around a place (depth, line, pixel): images [depth, line, pixel], their depths in µm from that of the place, and its line and pixel there."""
    n, (y, x) = int(round(AROUND_UM / PX)), (int(round(v)) for v in at[1:])
    top, left = max(0, y - n), max(0, x - n)
    return np.asarray(images[:, top:y + n + 1, left:x + n + 1], np.float32), (np.arange(len(images)) - int(round(at[0]))) * step_um, (at[1] - top, at[2] - left)


def fitted(z, v, near, sigma=0.0, reach=0.0):
    """(height, depth, background, sigma) of a Gaussian in a profile, that starts near a depth. sigma: known, or 0 to be found."""
    use = np.argsort(np.abs(z - near), kind="stable")[:max(5, int((np.abs(z - near) <= (reach or (4 if sigma else 6))).sum()))]
    z, v = z[use], v[use]
    low, height = float(v.min()), max(float(np.ptp(v)), 1e-6)

    def off(p):
        return (p[0] * np.exp(-(z - p[1]) ** 2 / (2 * (sigma or p[3]) ** 2)) + p[2] - v) / height
    start, least, most = [height, near, low], [0, near - 3, -np.inf], [np.inf, near + 3, np.inf]
    if not sigma:
        start, least, most = [*start, 1.4], [*least, 0.2], [*most, 5.0]
    got = optimize.least_squares(off, start, bounds=(least, most), x_scale=[height, 1, height, 1][:len(start)]).x
    return (*got, sigma) if sigma else tuple(got)


def measure(images, z, at, psf_um):
    """images [depth, line, pixel] around a place, z their depths (µm, 0: that of the place), at: its line and pixel. psf_um: (z, sideways), widths at half height.
    Lengths in µm. shift, third_dz, extra_dz: how much deeper than the dendrite on both sides the light of the spot, of a third process and of what is more than the
    dendrite lies; ratio, third: how bright they are against it."""
    sigma = psf_um[0] / FWHM
    soft = ndimage.gaussian_filter(images, (0, SOFT_UM / PX, SOFT_UM / PX))
    soft -= np.percentile(soft, 10, axis=(1, 2), keepdims=True)
    weight = np.exp(-z ** 2 / (2 * sigma ** 2))
    flat = np.tensordot(weight / weight.sum(), soft, 1)
    r, y, x = int(round(0.4 / PX)), int(round(at[0])), int(round(at[1]))
    y0, x0 = max(0, y - r), max(0, x - r)
    part = flat[y0:y + r + 1, x0:x + r + 1]
    y, x = (int(a + b) for a, b in zip(np.unravel_index(part.argmax(), part.shape), (y0, x0)))
    around = (y + np.outer(np.sin(TURNS), ARMS) / PX, x + np.outer(np.cos(TURNS), ARMS) / PX)
    ring = np.stack([ndimage.map_coordinates(a, around, order=1, mode="nearest").mean(1) for a in soft])  # [depth, direction]
    bright = ndimage.gaussian_filter1d(weight @ ring / weight.sum(), 1.5, mode="wrap")
    apart = np.abs((np.arange(len(TURNS)) - np.arange(len(TURNS))[:, None] + len(TURNS) // 2) % len(TURNS) - len(TURNS) // 2) * 5  # degrees between two directions
    one = int(bright.argmax())
    other = int(np.where(apart[one] >= 100, bright, -np.inf).argmax())
    near = np.abs(z) <= PASSES_UM  # a third process may be at another depth
    weights = np.exp(-(z[near][:, None] - z) ** 2 / (2 * sigma ** 2))
    more = ndimage.gaussian_filter1d(weights @ ring / weights.sum(1, keepdims=True), 1.5, mode="wrap")
    more[:, np.minimum(apart[one], apart[other]) < 35] = -np.inf
    deep, third = np.unravel_index(more.argmax(), more.shape)
    beside = (ring[:, one] + ring[:, other]) / 2
    dendrite, spot, last = fitted(z, beside, 0, sigma), fitted(z, soft[:, y, x], 0, sigma), fitted(z, ring[:, third], z[near][deep], sigma)
    high = max(dendrite[0], 1e-6)
    out = {"dendrite": dendrite[0], "depth": dendrite[1], "shift": spot[1] - dendrite[1], "ratio": spot[0] / high, "arms": bright[other] / max(bright[one], 1e-6),
           "straight": float(apart[one][other]), "third": last[0] / high, "third_dz": last[1] - dendrite[1]}
    extra = spot[0] - dendrite[0]
    out["extra_dz"] = float(np.clip((spot[0] * spot[1] - dendrite[0] * dendrite[1]) / extra - dendrite[1], -6, 6)) if extra > 0.1 * high else 0.0
    ahead = np.array([np.sin(TURNS[one]) - np.sin(TURNS[other]), np.cos(TURNS[one]) - np.cos(TURNS[other])])
    out["turn"] = float(np.rad2deg(np.arctan2(*ahead)))  # of the dendrite in the image
    out["line"], out["pixel"] = y - at[0], x - at[1]  # of the spot, from the place
    out["long"] = fitted(z, beside, dendrite[1])[3] * FWHM
    across, t = np.arange(-1.5, 1.51, PX), TURNS[one]
    lines = (y + (ARMS[:, None] * np.sin(t) + across * np.cos(t)) / PX, x + (ARMS[:, None] * np.cos(t) - across * np.sin(t)) / PX)
    out["wide"] = fitted(across, ndimage.map_coordinates(images[int(np.abs(z - dendrite[1]).argmin())], lines, order=1, mode="nearest").mean(0), 0.0, reach=1.5)[3] * FWHM
    return {k: float(v) for k, v in out.items()}


def size_of_spot(images, z, at):
    """(length in z, width in the narrowest direction) in µm of a small bright thing, at half height."""
    k, y, x = int(np.abs(z).argmin()), int(round(at[0])), int(round(at[1]))
    r = int(round(0.4 / PX))
    soft = ndimage.gaussian_filter(images, (0, 1, 1))
    part = soft[k, max(0, y - r):y + r + 1, max(0, x - r):x + r + 1]
    y, x = (int(a + b) for a, b in zip(np.unravel_index(part.argmax(), part.shape), (max(0, y - r), max(0, x - r))))
    s = np.arange(-1.0, 1.01, PX)
    wide = [fitted(s, ndimage.map_coordinates(images[k], (y + s * np.sin(t) / PX, x + s * np.cos(t) / PX), order=1, mode="nearest"), 0.0, reach=1.0)[3]
            for t in np.deg2rad(np.arange(0, 180, 15))]
    return fitted(z, soft[:, y, x], 0.0)[3] * FWHM, min(wide) * FWHM


def where(n, beyond):
    """One of WHERE. n: from measure(). beyond: a shift that is more than an error."""
    if n["arms"] < FAINT or not FAINT < n["ratio"] < 1 / FAINT:
        return "no dendrite"
    if n["straight"] < STRAIGHT:
        return "beside a dendrite"
    if n["third"] >= THIRD:
        return "third process"
    return "above or below" if abs(n["shift"]) > beyond else "same depth"


# ---------------------------------------------------------------------- sharper, and from the side
def sharpened(images, z, psf_um, rounds=ROUNDS, beyond_um=2.0):
    """Richardson-Lucy deconvolution onto depths FINE_UM apart: the light there that, blurred by the PSF, gives the images at the depths that were recorded.
    Gives it and its depths, from beyond_um before the first image to as much after the last."""
    sigma, side = psf_um[0] / FWHM, psf_um[1] / FWHM / PX
    to = np.arange(z.min() - beyond_um, z.max() + beyond_um + 1e-6, FINE_UM)
    seen_from = np.exp(-(z[:, None] - to) ** 2 / (2 * sigma ** 2)).astype(np.float32)
    seen_from /= seen_from.sum(1).max()
    whole = seen_from.sum(0)[:, None, None]

    def blurred(a):
        return ndimage.gaussian_filter(a, (0, side, side), mode="nearest")
    seen = np.maximum(images - np.percentile(images, 1), 0) + 1e-3 * images.std()
    light = np.tensordot(seen_from.T, blurred(seen), 1) / whole
    for _ in range(rounds):
        light *= blurred(np.tensordot(seen_from.T, seen / np.maximum(np.tensordot(seen_from, blurred(light), 1), 1e-9), 1)) / whole
    return light, to


def from_the_side(images, z, at, turn, depth, um=candidates.CROP_UM, count=candidates.SEEN):
    """[depth, along]: a cut through a place in the direction `turn` (degrees), 0.5 µm thick, `depth` in the middle, with the same µm for a pixel both ways. The first
    depths are at the top."""
    along = ((np.arange(count) + 0.5) / count - 0.5) * um
    ahead, side = np.array([np.sin(np.deg2rad(turn)), np.cos(np.deg2rad(turn))]) / PX, np.array([-np.cos(np.deg2rad(turn)), np.sin(np.deg2rad(turn))]) / PX
    rows = np.mean([[ndimage.map_coordinates(a, (at[0] + along * ahead[0] + o * side[0], at[1] + along * ahead[1] + o * side[1]), order=1, mode="nearest") for a in images]
                    for o in (-0.25, 0.0, 0.25)], 0)
    where_ = np.interp(along + depth, z, np.arange(len(z)))
    cut = ndimage.map_coordinates(rows, np.meshgrid(where_, np.arange(count), indexing="ij"), order=1)
    cut[(along + depth < z.min()) | (along + depth > z.max())] = 0  # nothing was recorded there
    return cut


# ---------------------------------------------------------------------- many places
def plain(images, taken, count, step_um, rng):
    """Up to count places (depth, line, pixel) on dendrites, by lot, at least 2 µm from those in `taken`, each at the depth where the dendrite is brightest."""
    out, edge = [], int(AROUND_UM / PX) + 1
    for k in rng.permutation(np.arange(1, len(images) - 1))[:8]:
        plane = np.asarray(images[k], np.float32)
        yy, xx, yx = (ndimage.gaussian_filter(plane, 3, order=o) for o in ((2, 0), (0, 2), (1, 1)))
        middle, off = (yy + xx) / 2, np.hypot((yy - xx) / 2, yx)
        ridge = off - middle  # how much darker it gets to both sides of a line
        line = (ridge > np.percentile(ridge[::3, ::3], 97)) & (np.abs(middle + off) < 0.3 * ridge)
        line[:edge] = line[-edge:] = line[:, :edge] = line[:, -edge:] = False
        spots, mine = np.argwhere(line), 0
        near = [p[1:] for p in taken if abs(p[0] - k) * step_um <= 6]
        for y, x in spots[rng.permutation(len(spots))[:20 * count]]:
            some = np.asarray(images[max(0, k - 2):k + 3, y - 2:y + 3, x - 2:x + 3], np.float32).mean((1, 2))
            if some.argmax() != min(k, 2) or any(np.hypot(y - a, x - b) * PX < 2 for a, b in near):
                continue
            near.append((y, x))
            out.append((float(k), float(y), float(x)))
            mine += 1
            if mine >= int(np.ceil(count / 8)):
                break
    return out[:count]


def step_of(places):
    """µm from one depth to the next, from the places that candidates.py has written."""
    at = np.array([(round(p["voxel"][0]), p["z_um"]) for p in places], float)
    if np.ptp(at[:, 0]) == 0:
        raise SystemExit(f"{places[0]['recording']}: all places are at one depth, so nobody can tell how far one depth is from the next. Use --step")
    return abs(float(np.polyfit(*at.T, 1)[0]))


def of_recording(job):
    """The numbers of all places of one recording, of plain ones, and the PSF."""
    file, places, psf_um, step_um, many, seed = job
    images, rng = np.load(file, mmap_mode="r"), np.random.default_rng(seed)
    step_um = step_um or step_of(places)
    first = psf_um or (3.7, 0.95)
    others = plain(images, [p["voxel"] for p in places], many, step_um, rng)
    pieces = [piece(images, at, step_um) for at in [p["voxel"] for p in places] + others]
    numbers = [measure(a, z, at, first) for a, z, at in pieces]
    spots = [size_of_spot(*one) for one, p in zip(pieces, places) if p["answer"] == "yes"]
    beside = [n for n in numbers if n["straight"] >= STRAIGHT and n["arms"] >= 0.5]
    bright = sorted(beside, key=lambda n: -n["dendrite"])[:max(1, len(beside) // 2)]
    about = {"step_um": step_um, "spines": len(spots), "dendrites": len(bright), "long_spines": [v[0] for v in spots], "wide_spines": [v[1] for v in spots],
             "long_dendrites": [n["long"] for n in bright], "wide_dendrites": [n["wide"] for n in bright]}
    about["psf_um"] = psf_um or (float(np.median(about["long_dendrites"])), float(np.percentile(about["wide_dendrites"], 10)))
    if not psf_um:
        numbers = [measure(a, z, at, about["psf_um"]) for a, z, at in pieces]
    rest = [n for n in numbers[len(places):] if where(n, 0) in ("same depth", "above or below") and n["arms"] >= 0.5 and 0.7 < n["ratio"] < 1.5]
    return about, numbers[:len(places)], rest


def beyond(n, rest, some=40):
    """What 95 of 100 plain places as bright as this one would stay below, if all had the error of the usual one."""
    if not rest:
        return np.inf
    far = np.abs(np.log(np.maximum([r["dendrite"] for r in rest], 1e-6)) - np.log(max(n["dendrite"], 1e-6)))
    return 1.96 / 0.6745 * float(np.median(np.abs([rest[i]["shift"] for i in np.argsort(far)[:some]])))


def three(v, digits=2):
    return " ".join(f"{q:.{digits}f}" for q in np.percentile(v, (25, 50, 75))) if len(v) else "-"


def kept(file):
    return json.loads(Path(file).read_text(encoding="utf-8"))


def measured(a):
    by, folders = {}, {}
    for folder, answers in a.judged:
        said = {k: v["answer"] if isinstance(v, dict) else v for k, v in kept(answers).items()}
        for p in kept(folder / "candidates.json")["places"]:
            if p["id"] in said:
                by.setdefault(p["recording"], []).append({**p, "folder": str(folder), "answer": said[p["id"]]})
                folders[p["recording"]] = folder
    jobs = [(folders[name] / f"{name}.npy", some, a.psf and tuple(a.psf), a.step, a.plain, k) for k, (name, some) in enumerate(sorted(by.items()))]
    out = {"psf": {}, "places": [], "plain": {}}
    print("name: PSF used (z x sideways). Length in z of confirmed spines | of the dendrites. Width of confirmed spines | of the dendrites (quarter, middle, three quarters)")
    with ProcessPoolExecutor(a.processes) as pool:
        for name, (about, numbers, rest) in zip(sorted(by), pool.map(of_recording, jobs)):
            out["psf"][name], out["plain"][name] = about, rest
            print(f"  {name}, {about['step_um']:.2g} µm steps: {about['psf_um'][0]:.1f} x {about['psf_um'][1]:.2f}. {three(about['long_spines'], 1)} | {three(about['long_dendrites'], 1)}. "
                  f"{three(about['wide_spines'])} | {three(about['wide_dendrites'])}. {about['spines']} spines, {len(rest)} plain places", flush=True)
            for p, n in zip(by[name], numbers):
                limit = beyond(n, rest)
                out["places"].append({**p, "numbers": n, "limit": limit, "where": where(n, limit)})
            for i, r in enumerate(rest):
                r["limit"] = beyond(r, rest[:i] + rest[i + 1:])
    a.numbers.write_text(json.dumps(out, indent=1), encoding="utf-8")
    table(out["places"], [r for rest in out["plain"].values() for r in rest])


def table(places, rest):
    words = {"yes": "spine", "no": "none", "unsure": "cannot tell"}
    print("\nWhere the light of a place lies" + "".join(f"{words[k]:>14}" for k in words))
    for one in WHERE:
        print(f"  {one:<30}" + "".join(f"{sum(p['answer'] == k and p['where'] == one for p in places):>14}" for k in words))
    print("\nOn a dendrite, without a third process: how far above or below it, in µm (quarter, middle, three quarters), and how many are called above or below")
    for k in words:
        some = [p for p in places if p["answer"] == k and p["where"] in ("above or below", "same depth")]
        print(f"  {words[k]:<30}{three([abs(p['numbers']['shift']) for p in some])}   {sum(p['where'] == 'above or below' for p in some)} of {len(some)}")
    print(f"  {'plain places':<30}{three([abs(r['shift']) for r in rest])}   {sum(abs(r['shift']) > r['limit'] for r in rest)} of {len(rest)}")


# ---------------------------------------------------------------------- the page
def page(a):
    if (a.out / "candidates.json").exists():
        raise SystemExit(f"{a.out} already has candidates.json: take another folder, the answers belong to it")
    a.out.mkdir(parents=True, exist_ok=True)
    known, rng = kept(a.numbers), np.random.default_rng(a.seed)
    on_it = [p for p in known["places"] if p["where"] in WHERE[1:4]]

    def lot(some, count):
        return [some[i] for i in rng.permutation(len(some))[:count]]
    chosen = lot([p for p in on_it if p["answer"] == "unsure"], a.count)
    for k in ("yes", "no"):
        chosen += lot([p for p in on_it if p["answer"] == k], a.known // 2)
    out = []
    for p in sorted(chosen, key=lambda p: p["recording"]):
        images, about, n = np.load(Path(p["folder"]) / f"{p['recording']}.npy", mmap_mode="r"), known["psf"][p["recording"]], p["numbers"]
        some, z, at = piece(images, p["voxel"], about["step_um"])
        turn, spot = (n["turn"] + 90) % 180 - 90, (at[0] + n["line"], at[1] + n["pixel"])
        light, to = sharpened(some, z, about["psf_um"])

        def sides(low, high):
            sharp = [from_the_side(light, to, spot, t, n["depth"]) for t in (turn, turn + 90)]
            dark, white = np.percentile(light, 20), np.percentile(sharp[0], 99.8)
            return [(s - dark) / max(white - dark, 1e-6) for s in sharp] + [(from_the_side(some, z, spot, t, n["depth"]) - low) / max(high - low, 1e-6) for t in (turn, turn + 90)]
        k = int(round(p["voxel"][0]))
        near = np.asarray(images[max(0, k - 1):k + 2], np.float32)
        out.append({**{key: p[key] for key in ("recording", "test", "kind", "stands_for", "p", "voxel", "z_um", "y_um", "x_um")}, "turn": turn,
                    "was": {"folder": p["folder"], "id": p["id"], "answer": p["answer"], "where": p["where"], "shift": n["shift"], "limit": p["limit"]},
                    "picture": candidates.picture(near, (min(k, 1), *p["voxel"][1:]), sides)})
    about = {"networks": kept(Path(chosen[0]["folder"]) / "candidates.json")["networks"], "um_per_px": PX, "kinds": {}}
    candidates.written(a.out, out, about, a.twice, rng, a.letter)


def counted(a):
    places = {p["id"]: p for p in kept(a.page / "candidates.json")["places"]}
    said = {k: v["answer"] if isinstance(v, dict) else v for k, v in kept(a.answers).items()}
    twice = [(said[k[:-6]], v) for k, v in said.items() if k.endswith("-again") and k[:-6] in said]
    if twice:
        print(f"shown twice: {len(twice)}, the same answer {sum(x == y for x, y in twice)} times, spine and no spine {sum({x, y} == {'yes', 'no'} for x, y in twice)} times")
    print(f"{'before':<14}{'where the light lies':<22}{'spine':>8}{'none':>8}{'cannot tell':>14}")
    for before, word in (("unsure", "cannot tell"), ("yes", "spine"), ("no", "none")):
        for one in WHERE[1:4]:
            now = [said[k] for k, p in places.items() if k in said and p["was"]["answer"] == before and p["was"]["where"] == one]
            if now:
                print(f"{word:<14}{one:<22}{now.count('yes'):>8}{now.count('no'):>8}{now.count('unsure'):>14}")
    told = [(said[k] == "yes", abs(p["was"]["shift"]) / p["was"]["limit"]) for k, p in places.items() if k in said and p["was"]["answer"] == "unsure" and said[k] != "unsure"]
    yes, no = ([v for y, v in told if y == want] for want in (True, False))
    if yes and no:
        pairs = np.mean([(a > b) + (a == b) / 2 for a in yes for b in no])
        print(f"told now, {len(yes)} spines and {len(no)} that are none: the light of the spine is farther from the depth of the dendrite in {100 * pairs:.0f} of 100 pairs (50: by chance)")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parts = p.add_subparsers(required=True)
    c = parts.add_parser("measure")
    c.add_argument("numbers", type=Path, help="new .json")
    c.add_argument("--judged", type=Path, nargs=2, action="append", required=True, metavar=("folder", "answers"), help="of candidates.py")
    c.add_argument("--psf", type=float, nargs=2, metavar=("z", "sideways"), help="µm, widths at half height, in place of the estimate")
    c.add_argument("--step", type=float, default=0.0, help="µm from one depth to the next, if it cannot be read from the places")
    c.add_argument("--plain", type=int, default=150, help="so many places on dendrites where nothing is, in each recording")
    c.add_argument("--processes", type=int, default=4)
    c.set_defaults(do=measured)
    c = parts.add_parser("page")
    c.add_argument("out", type=Path)
    c.add_argument("numbers", type=Path, help="of measure")
    c.add_argument("--count", type=int, default=100)
    c.add_argument("--known", type=int, default=12, help="so many of which the person was sure, half of them spines")
    c.add_argument("--twice", type=int, default=8, help="so many come a second time")
    c.add_argument("--letter", default="s")
    c.add_argument("--seed", type=int, default=1)
    c.set_defaults(do=page)
    c = parts.add_parser("count")
    c.add_argument("page", type=Path)
    c.add_argument("answers", type=Path)
    c.set_defaults(do=counted)
    a = p.parse_args()
    a.do(a)


if __name__ == "__main__":
    main()
