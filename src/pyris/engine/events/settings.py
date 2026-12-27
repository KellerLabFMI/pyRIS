"""Settings of the behaviour events, each with its explanation. No numpy: they are read before the logo is shown."""

from __future__ import annotations

from ..licks.valves import line_problem
from ..triggers import settings as triggers

LAB = {"puff": "Air puff", "water_a": "Water A", "water_b": "Water B"}  # their lines are those of the training: cfg["valves"]
PREFIX = "own_"  # keys of those that a user has made
LONGEST_MS = 1000.0  # of a new one

EVENT: dict = {"ms": 0.0, "trigger": {**triggers.TRIGGER, "starts": triggers.TRACE}}  # ms: how long its line is high each time; 0: not entered
BEHAVIOUR_EVENTS: dict = {
    "added": [],  # those that the page shows, in this order
    "set": {},  # key -> EVENT
}
OWN_EVENTS: dict = {}  # of the setup: key -> {name, line, longest_ms}. line: Dev1/port0/line8 or Dev1/ctr0, both timed by the board
STARTS = {**triggers.STARTS, triggers.RECORDING: "At fixed times"}


def problems(name: str, wired: dict, s: dict, cfg: dict, traces=None) -> list[str]:
    """Why this event cannot be armed. wired: line and longest_ms; s: like EVENT."""
    out, t = [], s["trigger"]
    if not str(wired["line"]).strip():
        out.append("Its line is not set.")
    elif why := line_problem(wired["line"], float(s["ms"]), cfg["hardware"].get("valves", "simulated"), cfg.get("harp"), cfg.get("microcontroller")):
        out.append(why)
    if not float(s["ms"]) > 0:
        out.append("Enter how long it is open.")
    elif float(s["ms"]) > float(wired["longest_ms"]):
        out.append(f"{float(s['ms']):g} ms is more than the {float(wired['longest_ms']):g} ms allowed for {name}.")
    if triggers.waits(t):
        return out + triggers.problems(t, cfg, traces)
    if int(t["most"]) != 1 and not float(t["gap_s"]) > 0:
        out.append("Enter the time between two.")
    return out


def words(s: dict) -> str:
    """The rule in one line, for the files."""
    t = s["trigger"]
    when = triggers.words(t) if triggers.waits(t) else f"at fixed times, first after {float(t['after_s']):g} s, one every {float(t['gap_s']):g} s" + (
        f", {int(t['most'])} times" if int(t["most"]) else "")
    return f"{float(s['ms']):g} ms {when}"
