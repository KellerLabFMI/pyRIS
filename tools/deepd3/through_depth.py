"""The light through the depths along dendrites, as numbers: to find out what the depth of the light in upright.py depends on in real tissue.

    python through_depth.py light.txt --judged folder answers.json [--judged folder answers.json ...] [--plain 60] [--processes 4]
    python through_depth.py halves.txt --judged ... --halves recording.bin [more.bin ...] [--um 0.27 0.54]

For each judged place, and for places on dendrites chosen by lot (as in upright.py), the light at 17 places along the dendrite (-4 to 4 µm from the spot), at 7
places across it (-1.35 to 1.35 µm) and in all depths up to 16 µm above and below. --halves: the same places once more in images of only the even and the odd
frames of each depth, and of the first and the last half of them: what differs between two halves is noise, activity or movement, what is in both is there.
The recordings are only read. One line of text is written: JSON, packed. unpacked() reads it.

Run it in the environment of pyRIS: uv run --extra spines python tools/deepd3/through_depth.py ...
"""

import argparse
import base64
import json
import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import upright
from scipy import ndimage

from pyris.engine.playback import open_movie
from pyris.engine.twophoton import spines, stacklook, zlayout, zstack

ALONG, ASIDE, DEEP_UM = np.arange(-4, 4.01, 0.5), np.arange(-1.35, 1.36, 0.45), 16.0
GUESS = 6.0, 1.0  # µm, the PSF for finding what a spot stands on
KEPT = "spot", "noise", "one", "other", "third", "corner", "turn", "line", "pixel", "dendrite", "depth", "climb", "shift", "ratio", "extra_dz"


def through(images, z, at, n):
    """[along, aside, depth] of the light, smoothed sideways as in upright.py."""
    (line, aside), _ = upright.courses(n, at)
    use = np.flatnonzero(np.abs(z) <= DEEP_UM + 1e-6)
    along = ((np.arange(line.shape[1]) + 0.5) / line.shape[1] - 0.5) * upright.candidates.CROP_UM
    columns = [np.flatnonzero(np.abs(along - s) <= 0.2) for s in ALONG]
    out = np.empty((len(ALONG), len(ASIDE), len(use)), np.float32)
    for k, d in enumerate(use):
        soft = ndimage.gaussian_filter(images[d], upright.SOFT_UM / upright.PX)
        for j, o in enumerate(ASIDE):
            row = ndimage.map_coordinates(soft, line + o / upright.PX * aside, order=1, mode="nearest")
            out[:, j, k] = [row[c].mean() for c in columns]
    return out, z[use]


def packed(a):
    low, high = float(a.min()), float(a.max())
    return {"low": low, "high": high, "shape": a.shape, "light": base64.b64encode(np.round((a - low) / max(high - low, 1e-9) * 255).astype(np.uint8).tobytes()).decode()}


def unpacked(file):
    data = json.loads(zlib.decompress(base64.b64decode(Path(file).read_text())))
    for one in data.values():
        for p in one["places"]:
            for key, v in p["seen"].items():
                p["seen"][key] = np.frombuffer(base64.b64decode(v["light"]), np.uint8).reshape(v["shape"]) / 255 * (v["high"] - v["low"]) + v["low"]
    return data


def halves(path, um, images):
    """{name: images as those of candidates.py, and in line with them} from half of the frames of each depth."""
    movie = open_movie(path)
    layout = zlayout.layout_of(movie, um)
    found, blank, out = stacklook.look([movie], layout), np.array(movie.blank), {}
    number = np.arange(movie.n) % layout.frames
    for name, left_out in (("even", number % 2 == 1), ("odd", number % 2 == 0), ("first", number >= layout.frames // 2), ("last", number < layout.frames // 2)):
        movie.blank = blank | left_out
        stack = zstack.read_stack(movie, layout, shifts=found.shifts if found.moves else None, elsewhere=found.elsewhere, without=found.dark)
        some = spines.resampled(stack.images, stack.size_um, (upright.PX, upright.PX))[0]
        if some.shape != images.shape:
            raise SystemExit(f"{Path(path).name}: {some.shape}, but the images of the places are {images.shape}")
        for d, image in enumerate(some):  # each half is in line with itself only
            some[d] = zstack.placed(image, zstack.Aligner(np.asarray(images[d], np.float32), 12)(image, fine=True))
        out[name] = some
    return out


def of_recording(job):
    name, file, places, many, seed, recording, um = job
    images, step_um = np.load(file, mmap_mode="r"), upright.step_of(places)
    some = [(p["id"], p["answer"], p["voxel"]) for p in places]
    lot = upright.plain(images, [p["voxel"] for p in places], 4 * many, step_um, np.random.default_rng(seed))
    parts, out, plain = halves(recording, um, images) if recording else {}, [], 0
    for one, answer, at in some + [("", "plain", at) for at in lot]:
        piece, z, spot = upright.piece(images, at, step_um)
        n = upright.measure(piece, z, spot, GUESS)
        what = upright.where(n, 0.3)
        if answer == "plain":
            if what not in ("same depth", "above or below") or n["other"] < 0.5 * n["one"] or not 0.7 < n["ratio"] < 1.5 or plain == many:
                continue
            plain += 1
        light, depths = through(piece, z, spot, n)
        seen = {"all": packed(light), "across": packed(np.stack(n["profiles"][1:]))}
        for half, whole in parts.items():
            seen[half] = packed(through(upright.piece(whole, at, step_um)[0], z, spot, n)[0])
        out.append({"id": one, "answer": answer, "voxel": [float(v) for v in at], "where": what, "z": depths.round(2).tolist(), "seen": seen, **{k: round(float(n[k]), 4) for k in KEPT}})
    return name, {"step_um": step_um, "places": out}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("out", type=Path)
    p.add_argument("--judged", type=Path, nargs=2, action="append", required=True, metavar=("folder", "answers"))
    p.add_argument("--halves", nargs="+", default=[], help="recordings (.bin) of which the frames are taken by halves; only these are looked at")
    p.add_argument("--um", nargs=2, type=float, default=(0.0, 0.0))
    p.add_argument("--plain", type=int, default=60)
    p.add_argument("--processes", type=int, default=4)
    a = p.parse_args()
    by, folders, paths = {}, {}, {Path(f).stem: f for f in a.halves}
    for page, (folder, answers) in enumerate(a.judged, 1):
        said = upright.answers_in(answers)
        for one in upright.kept(folder / "candidates.json")["places"]:
            if one["id"] in said and (not paths or one["recording"] in paths):
                by.setdefault(one["recording"], []).append({**one, "id": f"{page} {one['id']}", "answer": said[one["id"]]})
                folders[one["recording"]] = folder
    jobs = [(name, folders[name] / f"{name}.npy", some, a.plain, k, paths.get(name), tuple(a.um)) for k, (name, some) in enumerate(sorted(by.items()))]
    with ProcessPoolExecutor(a.processes) as pool:
        data = {}
        for name, one in pool.map(of_recording, jobs):
            data[name] = one
            print(f"{name}: {len(one['places'])} places, {sum(p['answer'] == 'plain' for p in one['places'])} of them plain", flush=True)
    text = base64.b64encode(zlib.compress(json.dumps(data).encode(), 9)).decode()
    a.out.write_text(text, encoding="ascii")
    print(f"{a.out}: {len(text) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
