"""The settings of a trigger, the same for a module of the Stim page and for a behaviour event. No numpy: they are read before the logo is shown."""

from __future__ import annotations

import math

from ..stim.base import Field

RECORDING, TRACE, RUNNING, VISUAL, MISMATCH, SCRIPT = "recording", "trace", "running", "visual", "mismatch", "script"
STARTS = {RECORDING: "The start of the recording", TRACE: "A trace", RUNNING: "Running onset", VISUAL: "Visual onset", MISMATCH: "Mismatch", SCRIPT: "Make my own"}
SPEED = (RUNNING, VISUAL, MISMATCH)  # found with the running signal: engine/stim/events.py
ABOVE, BELOW, BETWEEN = "above", "below", "between"
GOES = {ABOVE: "Goes above", BELOW: "Goes below", BETWEEN: "Comes between"}
HERE, LINK = "here", "link"  # the recorder of this computer, or that of another one

FIELDS = (
    Field("goes", "When the trace", choices=GOES, start=ABOVE, tip="A trigger is given when the trace crosses the value below in this direction"),
    Field("level_v", "Level", " V", lo=-10, hi=10, start=2.0, tip="The trigger comes when the trace passes this level. What it is already when it is armed starts nothing"),
    Field("to_v", "And", " V", lo=-10, hi=10, start=5.0, tip="The trace has to be between both"),
    Field("stays_ms", "And stays for", " ms", hi=10000, decimals=1, start=5.0, tip="So long before it counts. Keeps out glitches; the trigger comes later by this time"),
    Field("cm_per_v", "Running signal", " cm/V", start=0.0, empty="Not entered", tip="Way of the ball for one volt of the running channel (of a speed signal: cm/s for one "
          "volt). 0: taken from the VR controller, if its ball is calibrated"),
    Field("rise_cm_s", "Speed rises by", " cm/s", lo=0.01, start=1.4, tip="Within 500 ms"),
    Field("rest_cm_s", "After rest below", " cm/s", start=1.0, tip="Speed from 1500 to 500 ms before"),
    Field("below_cm_s", "Only when slower than", " cm/s", start=0.5, tip="Speed of the animal when the visual stimulus begins"),
    Field("above_cm_s", "Only when faster than", " cm/s", start=2.0, tip="Speed of the animal when the visual flow halts"))
LIMITS = (
    Field("after_s", "Not before", " s", start=0.0, tip="Counted from the start of the recording. Triggers that come sooner are left out"),
    Field("gap_s", "At least between two", " s", start=1.0, tip="From one to the next. Triggers that come sooner are left out, also while the pulses of the last one still run"),
    Field("most", "Highest number", hi=1000000, decimals=0, start=0, empty="No limit", tip="In one recording"))
_SHOWN = {TRACE: ("goes", "level_v", "stays_ms"), RUNNING: ("cm_per_v", "rise_cm_s", "rest_cm_s"), VISUAL: ("cm_per_v", "below_cm_s"),
          MISMATCH: ("cm_per_v", "above_cm_s"), SCRIPT: (), RECORDING: ()}

TRIGGER: dict = {"starts": RECORDING, "channel": "", "unit": "V", "source": HERE, "script": "", **{f.key: f.start for f in (*FIELDS, *LIMITS)}}


def complete(t: dict | None) -> dict:
    return {**TRIGGER, **(t or {})}


def check_values(values: dict) -> None:
    """ValueError if there is something in it that is no setting of a trigger."""
    if unknown := [k for k in values if k not in TRIGGER]:
        raise ValueError(f"A trigger has no setting {', '.join(unknown)}.")
    if values.get("starts", RECORDING) not in STARTS:
        raise ValueError(f"There is no trigger {values['starts']}.")


def with_unit(values: dict, traces) -> dict:
    """New settings; a trace that is chosen brings its unit. traces: see AuxStim.traces."""
    c = next((c for c in traces if c["name"] == values.get("channel")), None)
    return values if c is None else {"unit": c.get("unit", "V"), **values}


def highest_level(unit: str) -> float:
    """Of a trace of the recorder 10 V; the other values can have any size."""
    return 10.0 if unit == "V" else 1e6


def waits(t: dict) -> bool:
    """It is not the start of the recording."""
    return t["starts"] != RECORDING


def needs(t: dict) -> set:
    """The settings that count; the page hides the others."""
    if not waits(t):
        return set()
    out = {*_SHOWN[t["starts"]], *(f.key for f in LIMITS)}
    if t["starts"] == TRACE:
        out |= {"channel"} | ({"to_v"} if t["goes"] == BETWEEN else set())
    return out


def problems(t: dict, cfg: dict, traces=None) -> list[str]:
    """What is missing or wrong. cfg: of the auxiliary recorder. traces: the names of the traces, None: those of cfg."""
    names = [c["name"] for c in cfg["channels"]] if traces is None else list(traces)
    if t["starts"] not in STARTS:
        return [f"There is no trigger {t['starts']}."]
    if not waits(t):
        return []
    out = []
    numbers = [f for f in (*FIELDS, *LIMITS) if not f.choices]
    limit = {k: highest_level(t["unit"]) for k in ("level_v", "to_v")}
    if any(not math.isfinite(float(t[f.key])) or not -limit.get(f.key, -f.lo) <= float(t[f.key]) <= limit.get(f.key, f.hi) for f in numbers):
        out.append("A value of the trigger is outside of what is possible.")
    if t["starts"] == TRACE:
        if not str(t["channel"]).strip():
            out.append("Choose the trace that gives the trigger.")
        elif t["channel"] not in names:
            out.append(f"There is no trace {t['channel']}.")
        if t["goes"] not in GOES:
            out.append(f"A trace cannot go {t['goes']}.")
        if t["goes"] == BETWEEN and not float(t["level_v"]) < float(t["to_v"]):
            out.append("Enter between which two levels the trace has to be.")
    elif t["starts"] == SCRIPT:
        from .script import look_at
        out += look_at(t["script"], tuple(names)).problems
    else:
        out += _speed_problems(t, cfg, names)
    return out


def _speed_problems(t, cfg, names) -> list[str]:
    out = []
    for what in dict.fromkeys((RUNNING, t["starts"])):
        channel = str(cfg["events"][what]["channel"]).strip()
        words = {RUNNING: "running signal", VISUAL: "visual stimulus", MISMATCH: "halt of the visual flow"}[what]
        if not channel:
            out.append(f"The input with the {words} is not known (events.{what}.channel in the settings of this setup).")
        elif channel not in names:
            out.append(f"There is no input {channel}, which should have the {words}.")
    if cfg["events"][RUNNING]["gives"] not in ("position", "speed"):
        out.append("events.running.gives has to be position or speed.")
    if not float(t["cm_per_v"]) > 0:
        out.append("Enter the running signal in cm for one volt, or calibrate the ball in the VR controller.")
    return out


def how_late(ms, t: dict, values=()) -> str:
    """What was measured, in words. ms: from the sample with the trigger to the order to the board. Nobody but the script knows which sample made it say yes.
    values: (source, s until its values are known here), of those that this trigger needs beside the recorder's traces."""
    more = "".join(f". {title}: its values are {in_ms(s)} old when they come" for title, s in values)
    ms = sorted(ms)
    if not ms:
        return more[2:]
    return f"Measured{', from the newest sample that the script had' if t['starts'] == SCRIPT else ''}: {ms[len(ms) // 2]:.1f} ms, {ms[-1]:.1f} at most{more}"


def in_ms(seconds: float) -> str:
    ms = 1000 * seconds
    return f"{ms:.1f} ms" if ms < 10 else f"{ms:.0f} ms"


def words(t: dict) -> str:
    """The trigger in one line, for the files."""
    if not waits(t):
        return ""
    if t["starts"] == TRACE:
        v = f"{float(t['level_v']):g}" + (f" and {float(t['to_v']):g}" if t["goes"] == BETWEEN else "")
        out = f"when {t['channel']} {GOES[t['goes']].lower()} {v}{' ' * bool(t['unit'])}{t['unit']} for {float(t['stays_ms']):g} ms"
    elif t["starts"] == SCRIPT:
        out = "by a script"
    else:
        out = f"when {t['starts']}, " + ", ".join(f"{k} {float(t[k]):g}" for k in _SHOWN[t["starts"]])
    if t["source"] == LINK and t["starts"] in (TRACE, SCRIPT):
        out += " with the traces of another computer"
    most = f", at most {int(t['most'])} times" if int(t["most"]) else ""
    return f"{out}, not before {float(t['after_s']):g} s, at least {float(t['gap_s']):g} s between two{most}"
