"""Spines that point straight up or down: do the other depths tell what an image of one depth cannot?

    python upright.py measure numbers.json --judged folder answers.json [--judged folder answers.json ...] [--psf 6 1] [--plain 150] [--processes 4]
    python upright.py page page_folder numbers.json [--count 120] [--known 12] [--twice 10]
    python upright.py count page_folder answers.json
    python upright.py take page_folder answers.json new_folder

In one depth such a spine is only a bright spot on its dendrite, and so is a thick part, a crossing or a branch point. A person has to say "cannot tell".
But its light comes from another depth than that of the dendrite on both sides of it. The PSF is too long in z for two spots there, but not for the middle
of the light: that is measured to a small part of the PSF's length, as a single molecule is in a microscope.

measure: folder is one of candidates.py, with candidates.json and the images (name.npy), answers.json what a person has said of its places. From them:
  places what a spot stands on: from it the brightest ways outwards are followed, as far as 3 µm, also around a bend. Two ways to opposite sides are its
         dendrite. Then its light is at the depth of the dendrite, or above or below, or a third process starts or passes there (branch point, crossing).
         With one way it is at an end, or a spine that is seen from the side. Of all light, that of the darker side 1.35 µm beside the dendrite is taken off.
  plain  the same for places on dendrites where nothing was marked, chosen by lot. How far above or below the light seems to lie there is the error of the
         method: about as large in most of them, and larger where something was there after all. Above or below is what lies farther off than in 95 of 100
         places that are as bright, by the error of most.
  PSF    how long (z) and wide (sideways) the image of a small thing is: that of the thin dendrites at the plain places of each recording, many laid over each
         other, so that what lies around each of them becomes an even background. --psf: another one for all, at half height in µm.
page: the places of which the person could not tell, first those on a dendrite, now with views from the side: along the dendrite, around its bends, as it was
recorded, sharpened with the PSF (Richardson-Lucy, onto depths 0.5 µm apart), and without the light of the dendrite; and across it. --known: so many of which
the person was sure come among them, to see if the answers stay the same.
count: what became of "cannot tell", and how that fits to the depth of the light.
take: the answers files of measure once more, with what the person can tell now in place of "cannot tell".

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
THICK_UM = 1.2  # what is thicker than twice this is no dendrite, and taken off
FAR = np.arange(0.6, 5.01, 0.2)  # µm from the spot: so far a way outwards is followed for the views from the side
REACH = FAR[FAR < 3.1]  # and so far to tell what is a dendrite
ARMS = (REACH > 1.25) & (REACH < 2.75)  # there its light is looked at
TURNS = np.deg2rad(np.arange(0, 360, 5))
BESIDE_UM = 1.35  # from the middle of a dendrite to its side
ACROSS = np.arange(-1.35, 1.36, PX)
PASSES_UM = 4.0  # a third process is looked for so far above and below: its light still reaches the dendrite
FINE_UM, ROUNDS = 0.5, 20  # sharpened: from one depth to the next, and so often
WHERE = ("no clear dendrite", "at an end", "beside a dendrite", "third process", "above or below", "same depth")
ON_IT = WHERE[3:]
_far = int(np.ceil(THICK_UM / PX))
DISK = np.hypot(*np.mgrid[-_far:_far + 1, -_far:_far + 1]) * PX <= THICK_UM


# ---------------------------------------------------------------------- one place
def piece(images, at, step_um):
    """What is around a place (depth, line, pixel): images [depth, line, pixel], their depths in µm from that of the place, and its line and pixel there."""
    n, (y, x) = int(round(AROUND_UM / PX)), (int(round(v)) for v in at[1:])
    top, left = max(0, y - n), max(0, x - n)
    return np.asarray(images[:, top:y + n + 1, left:x + n + 1], np.float32), (np.arange(len(images)) - int(round(at[0]))) * step_um, (at[1] - top, at[2] - left)


def fitted(z, v, sigma=0.0, reach=0.0):
    """(height, depth, sigma) of a Gaussian on an even background, in the light v at the depths z. It starts at 0. sigma: known, or 0 to be found."""
    use = np.argsort(np.abs(z), kind="stable")[:max(5, int((np.abs(z) <= (reach or 1.1 * FWHM * sigma)).sum()))]
    z, v = z[use], v[use]
    low, height = float(v.min()), max(float(np.ptp(v)), 1e-6)

    def off(p):
        return (p[0] * np.exp(-(z - p[1]) ** 2 / (2 * (sigma or p[3]) ** 2)) + p[2] - v) / height
    start, least, most = [height, 0, low], [0, -3, -np.inf], [np.inf, 3, np.inf]
    if not sigma:
        start, least, most = [*start, reach / 4], [*least, reach / 40], [*most, reach]
    got = optimize.least_squares(off, start, bounds=(least, most), x_scale=[height, 1, height, 1][:len(start)]).x
    return float(got[0]), float(got[1]), sigma or float(got[3])


def turned(a, b):
    """Degrees between two directions, given as numbers in TURNS."""
    n = len(TURNS)
    return np.abs((np.asarray(a) - b + n // 2) % n - n // 2) * (360 // n)


def ways(rays, taken=()):
    """For each direction the brightest way outwards that ends there: how bright it is all along (a fifth of it may be darker), its mean, and [reach, way] its
    direction. rays [reach, direction]: the light around a spot. taken: ways from which the new ones stay 40 degrees away."""
    rays, every = rays.copy(), np.arange(len(TURNS))
    for way in taken:
        for k, t in enumerate(way):
            rays[k, turned(every, t) < 40] = -np.inf
    total, before = rays[0], np.zeros(rays.shape, int)
    for k in range(1, len(rays)):  # one step of 5 degrees for each step outwards
        some = np.stack([total, np.roll(total, 1), np.roll(total, -1)])
        before[k] = (every - np.array([0, 1, -1])[some.argmax(0)]) % len(TURNS)
        total = some.max(0) + rays[k]
    way = np.empty(rays.shape, int)
    way[-1] = every
    for k in range(len(rays) - 1, 0, -1):
        way[k - 1] = before[k][way[k]]
    return np.sort(rays[np.arange(len(rays))[:, None], way], axis=0)[len(rays) // 5], total / len(rays), way


def measure(images, z, at, psf_um):
    """images [depth, line, pixel] around a place, z their depths (µm, 0: that of the place), at: its line and pixel. psf_um: (z, sideways), widths at half height.
    Lengths in µm. one, other, third: how bright the ways outwards are, against spot and noise. shift, extra_dz: how much deeper than the dendrite on both sides
    the light of the spot, and of what is more than the dendrite, lies; ratio: how bright the spot is against it."""
    sigma = psf_um[0] / FWHM
    soft = ndimage.gaussian_filter(images, (0, SOFT_UM / PX, SOFT_UM / PX))

    def seen_at(depth):
        """What is thin, at one depth."""
        weight = np.exp(-(z - depth) ** 2 / (2 * sigma ** 2))
        flat = np.tensordot(weight / weight.sum(), soft, 1)
        return flat - ndimage.grey_opening(flat, footprint=DISK, mode="nearest")
    here = seen_at(0)
    r, y, x = int(round(0.5 / PX)), int(round(at[0])), int(round(at[1]))
    y0, x0 = max(0, y - r), max(0, x - r)
    part = here[y0:y + r + 1, x0:x + r + 1]
    y, x = (int(a + b) for a, b in zip(np.unravel_index(part.argmax(), part.shape), (y0, x0)))

    def rays(flat, reach=REACH):
        return ndimage.map_coordinates(flat, (y + np.outer(reach, np.sin(TURNS)) / PX, x + np.outer(reach, np.cos(TURNS)) / PX), order=1, mode="nearest")
    bright, mean, way = ways(rays(here))
    mid, one = int(np.abs(REACH - 1.5).argmin()), int((bright + mean).argmax())
    opposite = np.minimum(turned(np.arange(len(TURNS)), one), turned(way[mid], way[mid][one])) >= 100
    other = int(np.where(opposite, bright + mean, -np.inf).argmax()) if opposite.any() else (one + len(TURNS) // 2) % len(TURNS)
    a, b = way[:, one], way[:, other] if opposite.any() else np.full(len(REACH), other)
    outer = REACH >= 1.4  # nearer to the spot a third way would be the flank of the dendrite
    third = max(ways(rays(seen_at(d))[outer], (a[outer], b[outer]))[0].max() for d in (-PASSES_UM, 0.0, PASSES_UM) if z.min() <= d <= z.max())
    ahead = [sum(sign * f(TURNS[w[ARMS]]).mean() for sign, w in ((1, a), (-1, b))) for f in (np.sin, np.cos)]
    turn = float(np.arctan2(*ahead))

    def farther(w):
        some = rays(here, FAR)
        some[:len(w)][turned(np.arange(len(TURNS)), w[:, None]) > 0] = -np.inf  # as far as it is known
        _, mean, way = ways(some)
        return way[:, mean.argmax()].tolist()

    def light(points, aside):
        """Through the depths: that of some points of a dendrite, less that of its darker side. aside: the direction there."""
        got = np.stack([ndimage.map_coordinates(s, np.concatenate([points + k * BESIDE_UM / PX * aside for k in (0, 1, -1)], 1), order=1, mode="nearest") for s in soft])
        got = got.reshape(len(z), 3, -1)
        darker = 1 + np.tensordot(np.exp(-z ** 2 / (2 * sigma ** 2)), got[:, 1:], 1).argmin(0)
        return (got[:, 0] - np.take_along_axis(got, darker[None, None], 1)[:, 0]).mean(1)

    def arm(w):
        points = np.stack([y + REACH[ARMS] * np.sin(TURNS[w[ARMS]]) / PX, x + REACH[ARMS] * np.cos(TURNS[w[ARMS]]) / PX])
        step = np.gradient(points, axis=1)
        aside = np.stack([step[1], -step[0]]) / np.maximum(np.hypot(*step), 1e-6)
        across.append(ndimage.map_coordinates(images[int(np.abs(z).argmin())], points[:, None] + ACROSS[:, None] / PX * aside[:, None], order=1, mode="nearest").mean(1))
        profiles.append(light(points, aside))
        return fitted(z, profiles[-1], sigma)[:2]
    across, profiles = [], []
    (high_a, depth_a), (high_b, depth_b) = arm(a), arm(b)
    spot = fitted(z, light(np.array([[y], [x]], float), np.array([[np.cos(turn)], [-np.sin(turn)]])), sigma)
    high, depth = max((high_a + high_b) / 2, 1e-6), (depth_a + depth_b) / 2
    extra = spot[0] - high
    out = {"spot": here[y, x], "noise": np.percentile(here, 75), "one": bright[one], "other": bright[other] if opposite.any() else 0.0, "third": third,
           "corner": turned(a[mid], b[mid]), "turn": np.rad2deg(turn), "line": y - at[0], "pixel": x - at[1], "dendrite": high, "depth": depth, "climb": depth_b - depth_a,
           "shift": spot[1] - depth, "ratio": spot[0] / high, "extra_dz": np.clip((spot[0] * spot[1] - high * depth) / extra - depth, -6, 6) if extra > 0.1 * high else 0.0}
    return {**{k: float(v) for k, v in out.items()}, "ways": [farther(a), farther(b)], "profiles": (sum(profiles) / 2, *across)}


def where(n, beyond):
    """One of WHERE. n: from measure(). beyond: a shift that is more than an error."""
    clear = 2 * n["noise"]
    if n["one"] < max(0.15 * n["spot"], clear):
        return "no clear dendrite"
    if n["other"] < max(0.35 * n["one"], 0.12 * n["spot"], clear):
        return "at an end"
    if 1.5 * np.cos(np.deg2rad(n["corner"] / 2)) > 0.5:  # µm from the spot to the dendrite
        return "beside a dendrite"
    if n["third"] > max(0.6 * n["other"], clear):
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


def courses(n, at, um=candidates.CROP_UM, count=candidates.SEEN):
    """Two lines through the spot of a place, um long: along its dendrite, around its bends and then straight on, and across it. Each is [line or pixel, count] and
    the direction to its side there. n: from measure(), at: line and pixel of the place."""
    spot, along = np.array([at[0] + n["line"], at[1] + n["pixel"]]), ((np.arange(count) + 0.5) / count - 0.5) * um
    corners = [spot[:, None]]
    for w, at_end in zip(n["ways"], (True, False)):
        t = TURNS[np.array(w)]
        out = np.stack([np.sin(t), np.cos(t)]) * FAR / PX
        last = out[:, -1] - out[:, -5]
        out = spot[:, None] + np.column_stack([out, out[:, -1] + last / np.hypot(*last) * um / PX])
        corners = [*corners, out] if at_end else [out[:, ::-1], *corners]
    corners = np.concatenate(corners, 1)
    far = np.r_[0, np.cumsum(np.hypot(*np.diff(corners, axis=1)))] * PX
    far -= far[len(FAR) + 1]  # 0 at the spot
    line = np.stack([np.interp(along, far, c) for c in corners])
    line = np.stack([ndimage.gaussian_filter1d(c, 0.3 / um * count, mode="nearest") for c in line])
    step = np.gradient(line, axis=1)
    aside = np.stack([step[1], -step[0]]) / np.maximum(np.hypot(*step), 1e-6)
    middle = aside[:, count // 2, None]
    return (line, aside), (spot[:, None] - middle * along / PX, np.repeat(np.stack([middle[1], -middle[0]]), count, 1))


def from_the_side(images, z, course, depth, um=candidates.CROP_UM):
    """[depth, along]: a cut through a place along one of courses(), 0.5 µm thick, `depth` in the middle, with the same µm for a pixel both ways. The first
    depths are at the top."""
    line, aside = course
    count = line.shape[1]
    down = depth + ((np.arange(count) + 0.5) / count - 0.5) * um
    rows = np.mean([[ndimage.map_coordinates(a, line + o / PX * aside, order=1, mode="nearest") for a in images] for o in (-0.25, 0.0, 0.25)], 0)
    cut = ndimage.map_coordinates(rows, np.meshgrid(np.interp(down, z, np.arange(len(z))), np.arange(count), indexing="ij"), order=1)
    cut[(down < z.min()) | (down > z.max())] = 0  # nothing was recorded there
    return cut


def without_dendrite(cut, um=candidates.CROP_UM):
    """What is left of a cut along a dendrite if the light of the dendrite on both sides of the spot is taken off, and how bright that is.
    A spine that points up or down is then alone, above or below the middle; a thick part is in the middle."""
    along = ((np.arange(cut.shape[1]) + 0.5) / cut.shape[1] - 0.5) * um
    left, right = (cut[:, (side * along > REACH[ARMS][0]) & (side * along < REACH[ARMS][-1])].mean(1, keepdims=True) for side in (-1, 1))
    share = np.clip(0.5 + along / 4, 0, 1)
    return cut - (1 - share) * left - share * right, float(np.ptp((left + right) / 2))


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


def psf_of(some):
    """(z, sideways) µm at half height, from plain places: rows of (their numbers from measure(), the depths of their images)."""
    def together(rows, reach):
        """FWHM of all profiles (places, light, height, middle), laid over each other at their middles. A few that have more around them do not count for much."""
        x = np.concatenate([at - middle for at, _, _, middle in rows])
        v = np.concatenate([light / max(high, 1e-6) for _, light, high, _ in rows])
        use = np.abs(x) <= reach

        def off(p):
            return p[0] * np.exp(-(x[use] - p[1]) ** 2 / (2 * p[3] ** 2)) + p[2] - v[use]
        return float(optimize.least_squares(off, [1, 0, 0, reach / 4], bounds=([0, -reach / 4, -1, reach / 40], [2, reach / 4, 1, reach]), loss="soft_l1", f_scale=0.05).x[3]) * FWHM
    wide = [[fitted(ACROSS, v, reach=ACROSS[-1]) for v in n["profiles"][1:]] for n, _ in some]
    thin = np.argsort([np.mean([s for *_, s in w]) for w in wide])[:max(5, len(some) // 3)]
    side = together([(ACROSS, v, high, at) for i in thin for (high, at, _), v in zip(wide[i], some[i][0]["profiles"][1:])], 1.2)
    long = 6.0
    for _ in range(3):  # the middle of the light depends a little on the length
        fits = [fitted(z, n["profiles"][0], long / FWHM) for n, z in some]
        long = together([(z, n["profiles"][0], high, depth) for (n, z), (high, depth, _) in zip(some, fits) if abs(depth) < 2], 9.0)
    return long, side


def of_recording(job):
    """The numbers of all places of one recording, and of plain ones."""
    file, places, psf_um, step_um, many, seed = job
    images, rng = np.load(file, mmap_mode="r"), np.random.default_rng(seed)
    step_um = step_um or step_of(places)

    def good(pieces, psf_um):
        out = []
        for one in pieces:
            n = measure(*one, psf_um)
            if where(n, 0) in ("same depth", "above or below") and n["other"] >= 0.5 * n["one"] and 0.7 < n["ratio"] < 1.5:
                out.append((n, one))
                if len(out) == many:
                    break
        return out
    rest = good((piece(images, at, step_um) for at in plain(images, [p["voxel"] for p in places], 4 * many, step_um, rng)), psf_um or (6.0, 1.0))
    if not psf_um:
        if len(rest) < 5:
            raise SystemExit(f"{Path(file).name}: only {len(rest)} plain places on dendrites, too few for the PSF. Give --psf")
        psf_um = psf_of([(n, one[1]) for n, one in rest])
        rest = good([one for _, one in rest], psf_um)
    numbers = [measure(*piece(images, p["voxel"], step_um), psf_um) for p in places] + [n for n, _ in rest]
    for n in numbers:
        del n["profiles"]
    return {"step_um": step_um, "psf_um": psf_um}, numbers[:len(places)], numbers[len(places):]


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


def answers_in(file):
    return {k: v["answer"] if isinstance(v, dict) else v for k, v in kept(file).items()}


def measured(a):
    by, folders = {}, {}
    for folder, answers in a.judged:
        said = answers_in(answers)
        for p in kept(folder / "candidates.json")["places"]:
            if p["id"] in said:
                by.setdefault(p["recording"], []).append({**p, "folder": str(folder), "answers": str(answers), "answer": said[p["id"]]})
                folders[p["recording"]] = folder
    jobs = [(folders[name] / f"{name}.npy", some, a.psf and tuple(a.psf), a.step, a.plain, k) for k, (name, some) in enumerate(sorted(by.items()))]
    out = {"about": {}, "places": [], "plain": {}}
    print("name: PSF (z x sideways, µm). In plain places: how far above or below the dendrite the light seems to lie, in µm (quarter, middle, three quarters)")
    with ProcessPoolExecutor(a.processes) as pool:
        for name, (about, numbers, rest) in zip(sorted(by), pool.map(of_recording, jobs)):
            out["about"][name], out["plain"][name] = about, rest
            print(f"  {name}, {about['step_um']:.2g} µm steps: {about['psf_um'][0]:.1f} x {about['psf_um'][1]:.2f}. {three([abs(r['shift']) for r in rest])} in {len(rest)}", flush=True)
            for p, n in zip(by[name], numbers):
                limit = beyond(n, rest)
                out["places"].append({**p, "numbers": n, "limit": limit, "where": where(n, limit)})
            for i, r in enumerate(rest):
                r["limit"] = beyond(r, rest[:i] + rest[i + 1:])
    a.numbers.write_text(json.dumps(out, indent=1), encoding="utf-8")
    table(out["places"], [r for rest in out["plain"].values() for r in rest])


def table(places, rest):
    words = {"yes": "spine", "no": "none", "unsure": "cannot tell"}
    print("\nWhat a spot stands on           " + "".join(f"{words[k]:>14}" for k in words))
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

    def lot(some, count):
        return [some[i] for i in rng.permutation(len(some))[:count]]
    chosen = lot([p for p in known["places"] if p["answer"] == "unsure" and p["where"] in ON_IT], a.count)
    chosen += lot([p for p in known["places"] if p["answer"] == "unsure" and p["where"] not in ON_IT], a.count - len(chosen))
    for k in ("yes", "no"):
        chosen += lot([p for p in known["places"] if p["answer"] == k and p["where"] in ON_IT], a.known // 2)
    out = []
    for p in sorted(chosen, key=lambda p: p["recording"]):
        images, about, n = np.load(Path(p["folder"]) / f"{p['recording']}.npy", mmap_mode="r"), known["about"][p["recording"]], p["numbers"]
        some, z, at = piece(images, p["voxel"], about["step_um"])
        both, depth = courses(n, at), n["depth"] if p["where"] in ON_IT else 0.0
        light, to = sharpened(some, z, about["psf_um"])

        def sides(low, high):
            along, across = (from_the_side(light, to, course, depth) for course in both)
            dark, white = np.percentile(light, 20), np.percentile(along, 99.8)
            raw = from_the_side(some, z, both[0], depth)
            more, dendrite = without_dendrite(along)
            middle = more[:, candidates.SEEN * 2 // 5:candidates.SEEN * 3 // 5]
            return [(along - dark) / max(white - dark, 1e-6), more / max(np.percentile(middle, 99), 0.2 * dendrite, 1e-6), (raw - low) / max(high - low, 1e-6),
                    (across - dark) / max(white - dark, 1e-6)]
        k = int(round(p["voxel"][0]))
        near = np.asarray(images[max(0, k - 1):k + 2], np.float32)
        way = 50 + 100 * PX / candidates.CROP_UM * (both[0][0][::-1, ::8] - np.array(at)[::-1, None])  # x and y in the picture, in hundredths of it
        out.append({**{key: p[key] for key in ("recording", "test", "kind", "stands_for", "p", "voxel", "z_um", "y_um", "x_um")}, "way": way.T.round(1).tolist(),
                    "was": {"folder": p["folder"], "answers": p["answers"], "id": p["id"], "answer": p["answer"], "where": p["where"], "shift": n["shift"], "limit": p["limit"]},
                    "picture": candidates.picture(near, (min(k, 1), *p["voxel"][1:]), sides)})
    about = {"networks": kept(Path(chosen[0]["folder"]) / "candidates.json")["networks"], "um_per_px": PX, "kinds": {}}
    candidates.written(a.out, out, about, a.twice, rng, a.letter)


def counted(a):
    places, said = {p["id"]: p for p in kept(a.page / "candidates.json")["places"]}, answers_in(a.answers)
    twice = [(said[k[:-6]], v) for k, v in said.items() if k.endswith("-again") and k[:-6] in said]
    if twice:
        print(f"shown twice: {len(twice)}, the same answer {sum(x == y for x, y in twice)} times, spine and no spine {sum({x, y} == {'yes', 'no'} for x, y in twice)} times")
    print(f"{'before':<14}{'what it stands on':<22}{'spine':>8}{'none':>8}{'cannot tell':>14}")
    for before, word in (("unsure", "cannot tell"), ("yes", "spine"), ("no", "none")):
        for one in WHERE:
            now = [said[k] for k, p in places.items() if k in said and p["was"]["answer"] == before and p["was"]["where"] == one]
            if now:
                print(f"{word:<14}{one:<22}{now.count('yes'):>8}{now.count('no'):>8}{now.count('unsure'):>14}")
    told = [(said[k] == "yes", abs(p["was"]["shift"]) / p["was"]["limit"]) for k, p in places.items()
            if k in said and p["was"]["answer"] == "unsure" and said[k] != "unsure" and p["was"]["where"] in WHERE[4:]]
    yes, no = ([v for y, v in told if y == want] for want in (True, False))
    if yes and no:
        pairs = np.mean([(a > b) + (a == b) / 2 for a in yes for b in no])
        print(f"told now, {len(yes)} spines and {len(no)} that are none: the light of the spine is farther from the depth of the dendrite in {100 * pairs:.0f} of 100 pairs (50: by chance)")


def taken(a):
    places, said, files = {p["id"]: p["was"] for p in kept(a.page / "candidates.json")["places"]}, answers_in(a.answers), {}
    a.out.mkdir(parents=True, exist_ok=True)
    for k, was in places.items():
        old = files.setdefault((was["folder"], was["answers"]), kept(was["answers"]))
        if was["answer"] == "unsure" and said.get(k) in ("yes", "no"):
            old[was["id"]] = {"answer": said[k], "from the side": True}
    for (folder, answers), old in files.items():
        file = a.out / f"{Path(folder).name}.json"
        if file.exists():
            raise SystemExit(f"{file} is there already: take another folder")
        file.write_text(json.dumps(old, indent=1), encoding="utf-8")
        print(f"{file}: {sum(isinstance(v, dict) and 'from the side' in v for v in old.values())} new answers in place of \"cannot tell\", for {folder}")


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
    c.add_argument("--count", type=int, default=120)
    c.add_argument("--known", type=int, default=12, help="so many of which the person was sure, half of them spines")
    c.add_argument("--twice", type=int, default=10, help="so many come a second time")
    c.add_argument("--letter", default="s")
    c.add_argument("--seed", type=int, default=1)
    c.set_defaults(do=page)
    c = parts.add_parser("count")
    c.add_argument("page", type=Path)
    c.add_argument("answers", type=Path)
    c.set_defaults(do=counted)
    c = parts.add_parser("take")
    c.add_argument("page", type=Path)
    c.add_argument("answers", type=Path)
    c.add_argument("out", type=Path, help="new folder")
    c.set_defaults(do=taken)
    a = p.parse_args()
    a.do(a)


if __name__ == "__main__":
    main()
