"""Two kinds of imaging on one setup that share the optical path, such as widefield and two-photon through one objective: only one of them can be active.
No Qt in here.

Each engine asks other_light() before anything shines, scans or detects, and refuses with the reason that it gets. It is asked in the engine and not only by the
buttons, because a recording can also be started by a trigger. What counts as active is light_in_use of the other engine: a run of any kind, a light that is
switched on by hand, and the PMTs, which the light of a widefield LED can destroy. Switching off is never refused.

The setup says it in the rig file of the part (rigs.py): `rig: {beside: shared}` or `separate`. Without a word, or with another one, it is shared."""

from __future__ import annotations

from pathlib import Path

SHARED, SEPARATE = "shared", "separate"
ANSWER_S = 1.0  # a light or a PMT that was just switched on counts as on, until the device has told


def path_of(word) -> str:
    return SEPARATE if word == SEPARATE else SHARED


def taken(others: dict) -> str:
    """Why an engine has to stay dark now, or an empty text. others: name -> engine, those on the same optical path."""
    for name, engine in others.items():
        if why := engine.light_in_use:
            return f"{name} uses the shared optical path now ({why}). Stop it or switch it off first: only one of them can be active."
    return ""


def guarded(path: Path) -> bool:
    """Is this the rig file of a part that must not be opened without its setup?"""
    from .config import around_part, read_yaml
    return around_part(path) is not None and bool((read_yaml(path).get("rig") or {}).get("beside"))
