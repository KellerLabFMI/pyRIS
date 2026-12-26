"""Puts what a person has said of single places (files as those of candidates.py) into the folder of Quests, as answered images of "Spine by me": so the
training of Quests (tools/quests) learns from it, too.

    python into_quests.py SHARED --setup SETUP --by NAME --judged folder answers.json [--judged folder answers.json ...]
                          [--same 1001 1004 1009] [--same ...] [--leave-out 1010 ...]

SHARED: the folder of Quests. Its folder spines/SETUP gets images like those of the game, 17 x 17 µm in five depths, with the judged places in them as marks,
and the answers of NAME to them. Nobody has looked there if something is missing, so what else is in these images is not learned.

--same: parts of the names of recordings of one place of the tissue; Quests never compares two networks where one of them has learned from another day.
--leave-out: parts of the names of recordings that are kept for a test of one's own.

All folders have to be given at once, because places of two of them that lie together come into one image. Questions are never changed, as somebody may have
answered them; so if there are any of an earlier run, the program stops.

Run it in the environment of pyRIS: uv run python tools/deepd3/into_quests.py ...
"""

import argparse
import json
from pathlib import Path

import numpy as np
import second_look

from pyris.engine.quests import files
from pyris.engine.quests.making import AROUND, AT_EDGE, TILE, _whole_numbers
from pyris.engine.quests.play import Play

FIRST = 500  # number of the first image of a recording. Those that Quests makes itself begin at 0
SHAPE, HALF, EDGE = np.array([2 * AROUND + 1, TILE, TILE]), np.array([AROUND, TILE // 2, TILE // 2]), np.array([1, AT_EDGE, AT_EDGE])


def boxes(places, shape, rng):
    """[(corner, places in it)]: images that show each place once, not always in the middle. What lies at the edge of the field cannot be asked about."""
    left, out = list(places), []
    while left:
        by = np.array([0, *rng.integers(-1, 2, 2)]) * (TILE // 2 - 3 * AT_EDGE - 8)
        corner = np.clip(np.rint(left[0]["voxel"]).astype(int) - HALF + by, 0, np.array(shape) - SHAPE)
        inside = [p for p in left if ((np.array(p["voxel"]) >= corner + EDGE) & (np.array(p["voxel"]) <= corner + SHAPE - 1 - EDGE)).all()]
        if inside:
            out.append((corner, inside))
        left = [p for p in left[1:] if not any(p is q for q in inside)]
    return out


def depths(folder, name, count):
    """µm of each depth, from the places of this recording: what a page has kept of the z series."""
    known = {round(p["voxel"][0]): p["z_um"] for p in json.loads((folder / "candidates.json").read_text(encoding="utf-8"))["places"] if p["recording"] == name}
    if len(known) < 2:
        raise SystemExit(f"{folder} does not say how far apart the depths of {name} are")
    return np.polyval(np.polyfit(list(known), list(known.values()), 1), np.arange(count))


def marked(game, at):
    """[depth, line, pixel] with the number of the place to which each voxel belongs: what a click there would give, and of two places the nearer one.
    The voxel that was judged belongs to its place too, also when the outline ends beside it: that one follows the brightest light near the click."""
    whose = np.stack([game.grown(*one) for one in at])
    for mask, one in zip(whose, at):
        mask[tuple(np.rint(one).astype(int))] = True
    away = np.stack([sum(((v - c) / r) ** 2 for v, c, r in zip(np.ogrid[tuple(slice(0, n) for n in SHAPE)], one, game.reach())) for one in at])
    return np.where(whose.any(0), np.where(whose, away, np.inf).argmin(0) + 1, 0).astype(np.uint16)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("shared", type=Path)
    p.add_argument("--setup", required=True)
    p.add_argument("--by", required=True, help="who has answered")
    p.add_argument("--judged", type=Path, nargs=2, action="append", required=True, metavar=("folder", "answers"))
    p.add_argument("--same", nargs="+", action="append", default=[], help="parts of the names of recordings of one place")
    p.add_argument("--leave-out", nargs="+", default=[], help="parts of the names of recordings")
    a = p.parse_args()
    of = {}
    for place in second_look.judged(a.judged, a.same, every=True):
        if not any(part in place["recording"] for part in a.leave_out):
            of.setdefault(place["recording"], []).append(place)
    there = {e.recording for e in files.look(a.shared, "spines").values() if int(e.name.rpartition("__")[2]) >= FIRST}
    if old := sorted(there & {files.recording_of(files.name_for(name, FIRST)) for name in of}):
        raise SystemExit(f"There are questions of an earlier run already, of {', '.join(old)}. Take another folder, or delete them if nobody has answered them.")
    made, said = 0, []
    for name, places in sorted(of.items()):
        folder = places[0]["folder"]
        images, says = np.load(folder / f"{name}.npy", mmap_mode="r"), {}
        z_um = depths(folder, name, len(images))
        for p in places:  # said on two pages: the later one counts
            says[tuple(p["voxel"])] = p
        for number, (corner, inside) in enumerate(boxes(list(says.values()), images.shape, np.random.default_rng(1)), FIRST):
            box = tuple(slice(k, k + n) for k, n in zip(corner, SHAPE))
            q = files.Question("spines", a.setup, name, _whole_numbers(np.asarray(images[box], np.float32)), um=(second_look.PX,) * 2, z_um=z_um[box[0]].astype(np.float32),
                               made="tools/deepd3", place=inside[0]["tissue"], name=files.name_for(name, number))
            at = np.array([p["voxel"] for p in inside], np.float32) - corner
            q.marks, q.places, q.sure = marked(Play(q), at), at, np.array([max(p["p"]) for p in inside], np.float32)
            game, answers = Play(q), [files.UNSURE if not p["told"] else files.YES if p["yes"] else files.NO for p in inside]
            for one in answers:
                game.say(one)
            game.say(files.UNSURE)  # is one missing? Nobody has looked
            files.write_answer(a.shared, q, game.answer(a.by))
            made += 1
            said += answers
    print(f"{made} images of {len(of)} recordings and {len({p['tissue'] for some in of.values() for p in some})} places of the tissue: {said.count(files.YES)} spines, "
          f"{said.count(files.NO)} that are none, {said.count(files.UNSURE)} of which one cannot tell. "
          f"Not in them: {sum(map(len, of.values())) - len(said)}, at the edge of a field, or shown on two pages.")


if __name__ == "__main__":
    main()
