"""What the user changes in the tables of the page Channels: names and descriptions, lines and boards of inputs and outputs.

A name or a description is only a label (line_notes) and counts at once. A line or a board is a setting of a device: it is checked and saved, and used after a restart,
because devices are opened at the start. The lines of the stimulation and of the valves have their own checks and count at once, as on their pages.
"""

from __future__ import annotations

import copy

from ..drivers import catalogue
from . import enforced
from .config import save_overrides
from .waveforms import OutputLines


def save(engine, lines: list, entered: list[dict]) -> str:
    """lines: catalogue.Line, as they were shown. entered: name, line, device and what of each. Returns what has happened, in words. ValueError or RuntimeError if
    something cannot be: of the settings nothing is changed then."""
    _free(engine)
    cfg = engine.cfg
    wanted = {**cfg, **(cfg.get("_pending") or {})}
    notes, new, changed, now = copy.deepcopy(cfg.get("line_notes") or {}), wanted, {}, []
    for x, e in zip(lines, entered):
        e = {k: str(v).strip() for k, v in e.items()}
        for key, old in (("name", x.name), ("what", x.what)):
            if e[key] != old:
                notes.setdefault(x.key, {})[key] = e[key]
        if not notes.get(x.key, {}).get("name", "-"):  # empty: called as before
            notes[x.key].pop("name")
        if e["line"].lower() == x.line.lower() and e["device"] == catalogue.board_name(x.device):
            continue
        if x.path[:1] in (("stim_lines",), ("valves",)):
            now.append((x, catalogue.whole_line(x, e["line"], e["device"])))
            continue
        sections = catalogue.with_line(new, x, e["line"], e["device"])
        new = {**new, **sections}
        changed.update(sections)
    _check(new, wanted)
    notes = {k: v for k, v in notes.items() if v}
    labels = notes != (cfg.get("line_notes") or {})
    enforced.allow(cfg, changed)  # before anything counts
    _at_once(engine, now)
    if changed or labels:
        save_overrides(cfg, {**changed, **({"line_notes": notes} if labels else {})})
    if labels:
        cfg["line_notes"] = notes
    if changed:
        cfg.setdefault("_pending", {}).update(copy.deepcopy(changed))
        return "Saved. Restart the program to use the new lines."
    return "Applied and saved." if now or labels else "Nothing was changed."


# ------------------------------------------------------------------ outputs added and removed
NEW = "new"


def on_stim_board(engine) -> bool:
    return getattr(getattr(engine, "stim", None), "here", "") == "aux" and "pulse_out" in engine.cfg["hardware"]


def addable(engine) -> list[tuple]:
    """(key, words, name of the board) of the outputs that can be added: NEW, or one that this program knows and that has no line yet."""
    cfg = engine.cfg
    if not callable(getattr(engine, "set_output", None)):
        return []
    if not on_stim_board(engine):
        kind = catalogue.own_output_kind(cfg)
        if not kind:
            return []
        wanted = {**cfg, **(cfg.get("_pending") or {})}
        board = str((wanted.get(kind) or {}).get("device") or "")
        gone = [k for k, n in (cfg.get("line_notes") or {}).items() if n.get("removed")]
        return [(NEW, "New output", board)] + [(".".join(map(str, p.path)), p.label, board) for p in (catalogue.places(wanted) if gone else ())  # places() loads the drivers
                                               if ".".join(map(str, p.path)) in gone and not p.value(wanted)]
    from .licks.settings import OUTPUTS
    board, stim = str(cfg["pulse_out"].get("device") or ""), engine.stim
    out = [(NEW, "New output", board)]
    for key in stim.keys():
        module = stim.modules[key]
        if key in cfg["stim_lines"] and stim.is_here(key):
            out += [(f"stim_lines.{key}.{s}", f"{module.name}: {words}", board) for s, words in module.signals.items() if s not in stim.lines(key)]
    return out + [(f"valves.{o}.line", OUTPUTS[o], board) for o, v in cfg["valves"].items() if not str(v["line"]).strip()]


def _check(new: dict, old: dict) -> None:
    """ValueError if two signals have the same line, also with a simulated board, whose lines catalogue.problems() does not know: the program could not start."""
    if wrong := [t for t in catalogue.problems(new) if t not in catalogue.problems(old)]:
        raise ValueError(" ".join(wrong))
    if catalogue.own_output_kind(new) == "board":
        OutputLines.from_config(new)


def _free(engine) -> None:
    if engine.state == "recording":
        raise RuntimeError("Not during a recording.")
    if engine.state == "idle" and callable(getattr(engine, "tests_off", None)):
        engine.tests_off()  # the line that is changed may be the one that is on


def _note(cfg: dict, key: str, **words) -> None:
    """What is empty is taken out."""
    notes = copy.deepcopy(cfg.get("line_notes") or {})
    own = {k: v for k, v in {**notes.pop(key, {}), **words}.items() if v}
    cfg["line_notes"] = {**notes, **({key: own} if own else {})}
    save_overrides(cfg, {"line_notes": cfg["line_notes"]})


def _pend(cfg: dict, sections: dict) -> None:
    save_overrides(cfg, sections)
    cfg.setdefault("_pending", {}).update(copy.deepcopy(sections))


def add(engine, key: str, name: str, line: str, board: str, what: str) -> str:
    """key: of addable(). Returns what has happened, in words. ValueError or RuntimeError if it cannot be: nothing is changed then."""
    cfg, name, line, board, what = engine.cfg, name.strip(), line.strip().strip("/"), board.strip(), what.strip()
    if key not in [k for k, *_ in addable(engine)]:
        raise ValueError("This output cannot be added here.")
    if not name or len(name) > 30 or not name.isprintable():
        raise ValueError("Enter a name of at most 30 letters.")
    if not line:
        raise ValueError("Enter a line, such as port0/line8.")
    _free(engine)
    if on_stim_board(engine):
        path = tuple(key.split("."))
        whole = catalogue.whole_line(catalogue.Line(name, "", "", "", path=path), line, board)
        if key == NEW:
            made = engine.stim.create(name, "analog" if "/ao" in whole.lower() else "digital")
            path = "stim_lines", made, "trigger"
            try:
                engine.stim.set_lines(made, engine.stim.here, trigger=whole)
            except Exception:
                engine.stim.remove(made)
                raise
        else:
            _at_once(engine, [(catalogue.Line(name, "", "", "", path=path), whole)])
        _note(cfg, ".".join(path), name=name, what=what)
        return "Added and saved."
    wanted = {**cfg, **(cfg.get("_pending") or {})}
    if key == NEW:
        entries = dict(wanted.get(catalogue.EXTRA) or {})
        made = next(k for k in (f"out{i}" for i in range(1, 1000)) if k not in entries)
        path = catalogue.EXTRA, made, "line"
        wanted = {**wanted, catalogue.EXTRA: {**entries, made: {"name": name, "line": ""}}}
    else:
        path = next(p.path for p in catalogue.places(wanted) if ".".join(map(str, p.path)) == key)
    place = next(p for p in catalogue.places(wanted) if p.path == path)
    now = str((wanted.get(catalogue.BOARD_OF.get(place.kind)) or {}).get("device") or "")
    if board and now and board.lower() != now.lower() and not place.wire.full:
        raise ValueError(f"This program gives its outputs with {now}. Leave {now} as the device.")
    sections = catalogue.with_line(wanted, catalogue.Line(name, "", now, "", path=path, kind=place.kind), line, board)
    _check({**wanted, **sections}, wanted)
    _pend(cfg, sections)
    _note(cfg, ".".join(map(str, path)), name="" if key == NEW else name, what=what, removed=False)
    return "Added and saved. Restart the program to use it."


def cannot_remove(engine, x) -> str:
    """Why this output cannot be removed, or an empty text."""
    if x.path[:1] in (("stim_lines",), ("valves",), (catalogue.EXTRA,)):
        return ""
    place = next((p for p in catalogue.places(engine.cfg) if p.path == x.path), None)
    if not x.path or place is None or place.needed:
        return f"{x.name} belongs to a device of this setup. Remove the device in the start window with Change setup."
    return ""


def remove(engine, x) -> str:
    """The line is free again. An output that this program knows can be added again, and keeps its name. Returns what has happened, in words."""
    if why := cannot_remove(engine, x):
        raise ValueError(why)
    _free(engine)
    cfg = engine.cfg
    if x.path[0] == "stim_lines" and x.path[1] in (cfg.get("stim_modules") or {}):
        engine.stim.remove(x.path[1])
        _note(cfg, x.key, name="", what="")
        return "Removed and saved."
    if x.path[0] in ("stim_lines", "valves"):
        _at_once(engine, [(x, "")])
        return "Removed and saved."
    wanted = {**cfg, **(cfg.get("_pending") or {})}
    if x.path[0] == catalogue.EXTRA:
        _pend(cfg, {catalogue.EXTRA: {**(wanted.get(catalogue.EXTRA) or {}), x.path[1]: None}})
        _note(cfg, x.key, name="", what="")
    else:
        _pend(cfg, catalogue.with_line(wanted, x, "", ""))
        _note(cfg, x.key, removed=True)
    return "Removed and saved. It counts after a restart of the program."


def _at_once(engine, lines) -> None:
    stim: dict = {}
    for x, line in lines:
        if x.path[0] == "valves":
            engine.training.set_line(x.path[1], line)
        else:
            stim.setdefault(x.path[1], {})[x.path[2]] = line
    for key, its in stim.items():
        engine.stim.set_lines(key, engine.stim.place(key), **its)
