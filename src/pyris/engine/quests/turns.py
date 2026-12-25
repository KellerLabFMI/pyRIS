"""Which image comes next.

The setups look at the animal in their own way: the cameras for the behaviour stand on other sides and are closer or further away, the microscopes
have their own pixels. A network that is to work on all of them has to see all of them. So the setup with the fewest answered images comes
first, and of this setup the recording with the fewest; new recordings come in by themselves.

Now and then somebody gets an image that others have answered already. How often the answers are the same says how much can be expected of a
network.
"""

from __future__ import annotations

from collections import Counter

import numpy as np

from .files import Entry

AGAIN = 8  # every so many, one that others have answered


def choose(entries, me: str, n: int, before: int = 0, without=(), seed: int | None = None) -> list[Entry]:
    """The next n questions for me, fewer if there are not so many. before: how many I have answered. without: names that are taken already."""
    chance = np.random.default_rng(seed)
    entries = list(entries)
    taken = set(without)
    mine = [e for e in entries if me not in e.by and (e.setup, e.name) not in taken]
    mine = [mine[k] for k in chance.permutation(len(mine))]
    new, others = [e for e in mine if not e.by], [e for e in mine if e.by]
    of_setup = Counter({e.setup: 0 for e in entries}) + Counter()
    of_setup.update(e.setup for e in entries if e.by)
    of_recording = Counter((e.setup, e.recording) for e in entries if e.by)
    out: list[Entry] = []
    for k in range(before, before + n):
        pool = others if others and (not new or k % AGAIN == AGAIN - 1) else new
        if not pool:
            break
        e = min(pool, key=lambda e: (of_setup[e.setup], of_recording[e.setup, e.recording]))  # among equals the first, which is by chance
        pool.remove(e)
        out.append(e)
        of_setup[e.setup] += 1
        of_recording[e.setup, e.recording] += 1
    return out


def shares(entries) -> dict[str, tuple[int, int]]:
    """{setup: (answered images, all images)}, for the table on the page."""
    out: dict[str, list[int]] = {}
    for e in entries:
        s = out.setdefault(e.setup, [0, 0])
        s[0] += bool(e.by)
        s[1] += 1
    return {k: tuple(v) for k, v in sorted(out.items())}


def by_person(entries) -> Counter:
    """{person: images that they have answered}"""
    return Counter(p for e in entries for p in e.by)
