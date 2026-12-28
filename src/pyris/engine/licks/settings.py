"""Settings of the training with licks, each with its explanation, and what makes them unusable.

Nothing about the wiring is preset: a line that is wrong opens a valve or blows at the eye of a mouse.
"""

from __future__ import annotations

import copy
import math

from .harpboard import bare

SPOUTS = {"a": "Spout A", "b": "Spout B"}
OUTPUTS = {"water_a": "Water A", "water_b": "Water B", "puff": "Air puff", "cue": "Cue"}
WATER = ("water_a", "water_b")
GIVES = {"": "Nothing", "water_a": "Water A", "water_b": "Water B", "puff": "Air puff"}
LICKS = {"off": "Not used", "above": "Above the threshold", "below": "Below the threshold", "change": "Away from its mean by more than the threshold"}
STARTS = {"signal": "A signal at an input", "time": "After a random pause", "none": "No trials, only free licks"}
DECIDES = {"first": "The first lick decides", "end": "At the end of the window", "always": "Given at once, whatever the animal does"}

KIND = {"name": "", "channel": "", "from_v": 0.0, "to_v": 0.0,  # its signal begins when the input enters from_v to to_v
        "share": 1.0,  # with a random pause: how often this kind comes, compared with the others
        # what the mouse gets for the first lick at spout A or B, and for no lick; each with its probability
        "a": "", "a_chance": 1.0, "b": "", "b_chance": 1.0, "none": "", "none_chance": 1.0}

# Of the setup. line: Dev1/port0/line8 or Dev1/ctr0, both timed by the board; empty: not known, never driven. longest_ms: a longer opening is refused
VALVES: dict = {o: {"line": "", "longest_ms": 1000.0} for o in OUTPUTS}

LICK_TRAINING: dict = {
    # The inputs of the lick detectors. channel: a name of the list `channels`; empty: not known
    "licks": {s: {"channel": "", "counts": "off" if s == "b" else "above", "threshold_v": 0.0} for s in SPOUTS},
    # ms: how long it is open; 0: not entered. gap_s: at least so long between two openings, others are left out
    "outputs": {o: {"ms": 0.0, "gap_s": 0.0} for o in OUTPUTS},
    "starts": "signal",
    "pause_s": [1.0, 1.0],  # after a trial: shortest and longest. For signals the shortest, in which others are not looked at
    "delay_s": 0.0,  # from the start of a trial until licks count
    "window_s": 1.0,  # so long; 0: until the mouse licks where it gets something
    "decides": "first",
    "while_on": False,  # the trial ends without anything when its signal ends
    "more_after_s": "",  # with "always": more of the same in this trial, for example 2, 2: 2 s after the first and 2 s after the second
    "free_chance": 0.0,  # part of the trials that give their water at the start of the window without a lick
    "kinds": [copy.deepcopy(KIND)],
    "outside": {"a": "", "a_chance": 1.0, "b": "", "b_chance": 1.0},  # licks outside of the trials
    "drink_s": 2.0,  # after water no lick outside of a trial is punished for so long: the mouse drinks
    "most_water": 0,  # the training ends after so many rewards; 0: no limit
}
LONGEST_WINDOW_S = 3600.0


def joined(cfg: dict) -> dict:
    """The settings of the training, each output with its line."""
    s = copy.deepcopy(cfg["lick_training"])
    for o, wired in cfg["valves"].items():
        s["outputs"][o].update(wired, board=cfg.get("hardware", {}).get("valves", "simulated"), harp=cfg.get("harp"), microcontroller=cfg.get("microcontroller"))
    return s


def after(text) -> list[float]:
    """The times in more_after_s. ValueError if there is something else in it."""
    out = [float(t) for t in str(text).replace(";", ",").split(",") if t.strip()]
    if not all(0 < t <= LONGEST_WINDOW_S and math.isfinite(t) for t in out):
        raise ValueError
    return out


def given(s: dict) -> set:
    """The outputs that these settings can use."""
    out = {s["outside"][k] for k in _spouts(s)}
    if s["starts"] != "none":
        out |= {k["none"] for k in s["kinds"]}
        if s["decides"] != "always":
            out |= {k[p] for k in s["kinds"] for p in _spouts(s)}
        if s["starts"] == "time" and s["outputs"]["cue"]["line"]:
            out.add("cue")
    return out - {""}


def _spouts(s: dict) -> list[str]:
    return [p for p in SPOUTS if s["licks"][p]["counts"] != "off"]


def output_problem(name: str, o: dict) -> str:
    """Why this output cannot be opened, or an empty text."""
    from .valves import line_problem
    words = OUTPUTS[name]
    if not str(o["line"]).strip():
        return f"{words}: its line is not entered."
    if why := line_problem(o["line"], float(o["ms"]), o.get("board", "simulated"), o.get("harp"), o.get("microcontroller")):
        return f"{words}: {why}"
    if not float(o["ms"]) > 0:
        return f"{words}: enter how long it is open."
    if float(o["ms"]) > float(o["longest_ms"]):
        return f"{words}: {float(o['ms']):g} ms is more than the {float(o['longest_ms']):g} ms allowed for it."
    return ""


def problems(s: dict, channels: list[str]) -> list[str]:
    """Why the training cannot be started, in words for the page. s: from joined(). channels: names of the inputs that are read."""
    out = []
    for p in _spouts(s):
        c = s["licks"][p]
        if c["channel"] not in channels:
            out.append(f"{SPOUTS[p]}: choose the input of its lick detector.")
        elif c["counts"] == "change" and not float(c["threshold_v"]) > 0:
            out.append(f"{SPOUTS[p]}: enter a threshold above 0 V.")
    names = [s["licks"][p]["channel"] for p in _spouts(s)]
    if len(names) == 2 and names[0] == names[1] and names[0] and len({s["licks"][p]["counts"] for p in _spouts(s)}) == 1:
        out.append("Both spouts have the same input.")
    trials = s["starts"] != "none"
    if not _spouts(s) and not (trials and s["decides"] == "always"):
        out.append("No spout is used, so there is nothing to train.")
    if trials:
        out += _kind_problems(s, channels)
        low, high = map(float, s["pause_s"])
        if s["starts"] == "time" and high < low:
            out.append("The longest pause is shorter than the shortest.")
        if float(s["window_s"]) == 0 and s["decides"] == "end":
            out.append("Enter how long the window is: without an end there is no decision at its end.")
        if float(s["window_s"]) == 0 and s["decides"] == "first":
            out += [f"{k['name'].strip() or 'The trial'}: nothing is set for a lick, so it would never end." for k in s["kinds"] if not any(k[p] for p in _spouts(s))]
        if s["decides"] == "always":
            try:
                after(s["more_after_s"])
            except ValueError:
                out.append("More rewards: enter times in s with commas between them, for example 2, 2.")
    gives = given(s)
    if not gives - {"cue"}:
        out.append("Nothing is given for anything.")
    lines = {}
    for o in OUTPUTS:
        if o in gives:
            out.append(output_problem(o, s["outputs"][o]))
        if s["outputs"][o]["line"].strip():
            lines.setdefault(bare(s["outputs"][o]["line"]), []).append(OUTPUTS[o])
    cue, delay = s["outputs"]["cue"], float(s["delay_s"])
    if "cue" in gives and "/port0/" in cue["line"] and float(cue["ms"]) > 1000 * delay and \
            any("/port0/" in s["outputs"][o]["line"] for o in gives - {"cue"}):
        out.append("The cue lasts longer than the time until licks count, and lines of port0 are opened one after the other: water would wait for its end. "
                   "Use a counter output for one of them.")
    out += [f"{' and '.join(who)} have the same line." for who in lines.values() if len(who) > 1]
    return [p for p in out if p]


def _kind_problems(s, channels) -> list[str]:
    kinds, out = s["kinds"], []
    if not kinds:
        return ["There is no kind of trial."]
    names = [k["name"].strip() for k in kinds]
    if len(kinds) > 1 and (not all(names) or len(set(names)) < len(names)):
        out.append("Each kind of trial needs a name of its own.")
    if s["starts"] == "time":
        if not sum(float(k["share"]) for k in kinds) > 0:
            out.append("No kind of trial has a share.")
        return out
    for i, k in enumerate(kinds):
        who = names[i] or f"Trial {i + 1}"
        if k["channel"] not in channels:
            out.append(f"{who}: choose the input of its signal.")
        elif not float(k["from_v"]) < float(k["to_v"]):
            out.append(f"{who}: enter between which voltages its signal is.")
        for j, other in enumerate(kinds[:i]):
            if k["channel"] and k["channel"] == other["channel"] and float(k["from_v"]) <= float(other["to_v"]) and float(other["from_v"]) <= float(k["to_v"]):
                out.append(f"{who} and {names[j] or f'Trial {j + 1}'} have the same voltages.")
    return out


def words(s: dict) -> str:
    """The rule in one line, for the files."""
    spouts = _spouts(s)

    def gives(k, parts):
        return ", ".join(f"{what} {GIVES[k[p]].lower()}" + (f" ({100 * float(k[p + '_chance']):g} %)" if float(k[p + "_chance"]) < 1 else "") for p, what in parts if k[p])
    licks = [(p, f"lick {p.upper()}") for p in spouts]
    out = [f"trials: {STARTS[s['starts']].lower()}"]
    if s["starts"] != "none":
        parts = [("none", "always")] if s["decides"] == "always" else [*licks, ("none", "no lick")]
        out += [f"{k['name'] or 'trial'}: {gives(k, parts) or 'nothing'}" for k in s["kinds"]]
        out.append(f"window {float(s['delay_s']):g} s to {float(s['delay_s']) + float(s['window_s']):g} s" if float(s["window_s"]) else f"window from {float(s['delay_s']):g} s until a lick")
        out.append(DECIDES[s["decides"]].lower())
    if outside := gives(s["outside"], licks):
        out.append(f"outside: {outside}")
    return "; ".join(out)
