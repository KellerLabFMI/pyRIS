"""Keeps each saved location at its place while several are recorded for several rounds (tour.py): the tissue drifts by some µm in an hour.

In the first round images are taken at a few depths around each location, before its recording. In every later round the live image there is compared with them:
that says how far the tissue has moved in x, y and z, and the stage follows. What the stage cannot take away, a fraction of a pixel up to a µm, is added to the
targets of the stimulation laser.

It never moves farther from the saved position than `drift.most_um`, and stops the series rather than go on at a place that it does not recognise if light is
to be aimed there. The saved locations stay as they are: the moves hold for this series."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .register import best_depth, find, likeness, move_for

ENOUGH_UM = {"x": 0.4, "y": 0.4, "z_fine": 0.7}  # what is less is not worth a move: about the noise of a measurement
TRIES = 3


@dataclass
class Seen:
    """What a location looked like in the first round."""
    at: dict  # position of the stage
    depths: list  # µm from there
    pictures: list


@dataclass
class Found:
    moved: dict = field(default_factory=dict)  # µm of the stage since the first round
    left_px: tuple = (0.0, 0.0)  # the image is still so far off
    score: float = 0.0
    clear: bool = True

    def words(self) -> str:
        return ", ".join(f"{a.replace('z_fine', 'z')} {v:+.1f}" for a, v in self.moved.items()) + " µm"


def depths_around(cfg: dict) -> list[float]:
    d = cfg["drift"]
    n = max(1, round(float(d["range_um"]) / float(d["step_um"])))
    return [k * float(d["step_um"]) for k in range(-n, n + 1)]


def compare(seen: Seen, halves, both, px_per_um) -> tuple[dict, object, bool]:
    """(move of the stage in µm, match, whether the depth was found within those of the first round)."""
    middle = len(seen.depths) // 2
    rough = find(seen.pictures[middle], both, turn=False)
    if not rough.clear:  # the depth may have changed by much
        rough = max((find(p, both, turn=False) for p in (seen.pictures[0], seen.pictures[-1])), key=lambda m: (m.clear, m.score))
    if not rough.clear:
        return {}, rough, False
    scores = [float(np.mean(likeness(p, *halves, rough))) for p in seen.pictures]
    z, inside = best_depth(seen.depths, scores)
    nearest = int(np.argmin([abs(d - z) for d in seen.depths]))
    match = find(seen.pictures[nearest], both, turn=False)
    if not match.clear:
        return {}, match, False
    x, y = move_for(match.shift, px_per_um)
    return {"x": float(x), "y": float(y), "z_fine": -float(z)}, match, inside  # what is seen now lay at z in the first round


def look(job, home: dict, frames: int) -> Seen:
    """Images around the present place, from above; the stage returns. job: a StageJob with a live view."""
    depths, pictures = depths_around(job.e.cfg), []
    for k, d in enumerate(depths):
        job._to({"z_fine": home["z_fine"] + d}, from_side=k == 0)
        pictures.append(job._both(job._grab(frames)))
    job._to({"z_fine": home["z_fine"]})
    for p in pictures:  # once, not at each comparison
        _ = p.prepared, p.weight
    return Seen({a: home[a] for a in ("x", "y", "z_fine")}, depths, pictures)


def follow(job, seen: Seen, px_per_um, frames: int) -> Found:
    """Moves the stage to where the tissue is now. RuntimeError if that is farther than allowed."""
    most, now = float(job.e.cfg["drift"]["most_um"]), {a: job.e.position()[a] for a in seen.at}
    moved = {a: now[a] - seen.at[a] for a in now}
    for turn in range(TRIES):
        halves = job._grab(frames)
        move, match, inside = compare(seen, halves, job._both(halves), px_per_um)
        if not move:
            return Found(moved, (0.0, 0.0), match.score, False)
        if turn and not inside:
            return Found(moved, (0.0, 0.0), match.score, False)  # still not between the depths of the first round
        if all(abs(v) < ENOUGH_UM[a] for a, v in move.items()) or turn == TRIES - 1:
            break
        new = {a: moved[a] + move[a] for a in moved}
        far = max(new, key=lambda a: abs(new[a]))
        if abs(new[far]) > most:
            raise RuntimeError(f"the tissue has moved by {new[far]:+.1f} µm in {far.replace('_fine', '')} since the first round, more than the allowed {most:g} µm "
                               "(Program settings, Drift correction)")
        at = job._to({a: seen.at[a] + v for a, v in new.items()})
        moved = {a: at[a] - seen.at[a] for a in moved}
    return Found(moved, tuple(float(v) for v in match.shift), match.score, True)
