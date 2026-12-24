"""Which stimulation is used, what is set for it, and whether it is armed. One object per engine (engine.stim), read by the Stim page.

Only the modules whose line is on this computer are controlled here (`here`). Of the others the page says where they are controlled.
A subclass says what its board can do and plays the pulses.

Arming: ECT, TMS and the other triggers go out only in a recording that was started while their module was armed. A new setting, a new
line, or a new start of the program disarms. A module that is used but not armed stops the recording from starting, or, on an
auxiliary computer, which cannot refuse a recording, is told as an error.
"""

from __future__ import annotations

import copy
import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..config import has_opto, save_overrides
from ..journal import commands
from .modules import MODULES

PLACES = {"imaging": "the imaging computer", "aux": "the auxiliary computer"}


@dataclass(frozen=True)
class Play:
    """The pulses of one line in one recording, in samples after its start trigger. off: the first sample that is low again."""
    module: str
    signal: str
    line: str
    on: np.ndarray
    off: np.ndarray


def place_of(cfg: dict, key: str) -> str:
    """imaging | aux: the computer with the lines of this module."""
    place = cfg["hardware"].get("opto_from", "imaging") if key == "opto" else cfg["stim_lines"][key]["from"]
    if place not in PLACES:
        name = "hardware.opto_from" if key == "opto" else f"stim_lines.{key}.from"
        raise ValueError(f"{name}: {place!r} is not one of {', '.join(PLACES)}.")
    return place


@commands(but=("keys", "chosen", "uses", "place", "is_here", "lines", "settings", "rate", "cannot", "own_page", "line_problem", "problems", "edges",
               "state", "plays", "busy"), name="stim")
class StimControl:
    here = "imaging"

    def __init__(self, engine):
        self.e = engine
        self.cfg = engine.cfg
        self.armed: set[str] = set()

    # ------------------------------------------------------------------ what there is
    def keys(self) -> list[str]:
        """The modules of this setup. All but opto can be moved to any setup."""
        return [k for k in MODULES if k != "opto" or has_opto(self.cfg)]

    def place(self, key: str) -> str:
        return place_of(self.cfg, key)

    def is_here(self, key: str) -> bool:
        return self.place(key) == self.here

    def own_page(self, key: str) -> bool:
        """The engine itself plans and plays this module, without arming."""
        return key == "opto" and self.here == "imaging"

    def lines(self, key: str) -> dict:
        """signal -> line, of those that are entered."""
        entered = self.cfg["stim_lines"][key]
        return {s: str(entered[s]).strip() for s in MODULES[key].signals if str(entered.get(s) or "").strip()}

    def settings(self, key: str) -> dict:
        return {**MODULES[key].defaults(), **(self.cfg["stim"].get(key) or {})}

    def rate(self) -> float:
        """Samples per second of the board that plays the pulses."""
        return float(self.cfg["board"]["sample_rate_hz"])

    def cannot(self, key: str) -> str:
        """Why the board of this computer cannot play this module at all, or an empty text."""
        return ""

    def line_problem(self, key: str, signal: str, line: str) -> str:
        """Why this line cannot be used, or an empty text."""
        return ""

    def busy(self) -> bool:
        """Settings that the running recording uses must not change."""
        return self.e.state not in ("idle", "live", "starting")

    # ------------------------------------------------------------------ what is chosen and set
    def uses(self, key: str) -> bool:
        """Chosen for the experiment, and controlled by this program."""
        return key in self.cfg["stim"]["use"] and key in self.keys() and self.is_here(key)

    def chosen(self) -> list[str]:
        return [k for k in self.keys() if self.uses(k)]

    def _free(self, key: str) -> None:
        if key not in self.keys():
            raise ValueError(f"This setup has no {key} stimulation.")
        if self.busy():
            raise RuntimeError("Not while a recording runs.")

    def use(self, key: str, on: bool) -> None:
        """Choose this module for the experiment, or leave it out."""
        self._free(key)
        if on and not self.is_here(key):
            raise RuntimeError(f"{MODULES[key].name} is controlled on {PLACES[self.place(key)]}.")
        self._disarm(key)
        use = [k for k in self.cfg["stim"]["use"] if k != key]
        self.cfg["stim"]["use"] = [*use, key] if on else use

    def change(self, key: str, **values) -> None:
        """New settings of a module. It has to be armed again."""
        self._free(key)
        known = MODULES[key].defaults()
        unknown = [k for k in values if k not in known]
        if unknown:
            raise ValueError(f"{MODULES[key].name} has no setting {', '.join(unknown)}.")
        self._disarm(key)
        self.cfg["stim"][key] = {**self.settings(key), **values}

    def set_lines(self, key: str, place: str, **lines) -> None:
        """Where the lines of a module are. Kept for the next start. A line belongs to the board of one computer: with another
        computer, those that are not given are empty again."""
        self._free(key)
        if key == "opto" and place != self.place(key):
            raise ValueError("Where the opto line is, is set in Settings, General.")
        if place not in PLACES:
            raise ValueError(f"{place!r} is not one of {', '.join(PLACES)}.")
        module = MODULES[key]
        old = self.lines(key) if place == self.place(key) else {}
        new = {s: str(lines.get(s, old.get(s, "")) or "").strip() for s in module.signals}
        if place == self.here:
            taken = {}
            for signal, line in new.items():
                if line:
                    problem = self.line_problem(key, signal, line) or self._taken(key, line) or (
                        f"{line} is entered twice." if line.lower() in taken else "")
                    if problem:
                        raise ValueError(f"{module.name}, {module.signals[signal]}: {problem}")
                    taken[line.lower()] = signal
        self._disarm(key)
        entry = {**({} if key == "opto" else {"from": place}), **new}
        self.cfg["stim_lines"][key] = entry
        save_overrides(self.cfg, {"stim_lines": copy.deepcopy(self.cfg["stim_lines"])})

    def _taken(self, key: str, line: str) -> str:
        for other in self.keys():
            if other != key and self.is_here(other) and not self.own_page(other):
                for signal, used in self.lines(other).items():
                    if used.lower() == line.lower():
                        return f"{line} is the {MODULES[other].signals[signal]} of {MODULES[other].name}."
        return ""

    # ------------------------------------------------------------------ pulses
    def problems(self, key: str) -> list[str]:
        """Why this module cannot be armed as it is set."""
        if not self.is_here(key):
            return [f"It is controlled on {PLACES[self.place(key)]}."]
        cannot = self.cannot(key)
        if cannot:
            return [cannot]
        module, lines, out = MODULES[key], self.lines(key), []
        if "trigger" not in lines:
            out.append("Its line is not set.")
        for signal, line in lines.items():
            problem = self.line_problem(key, signal, line) or self._taken(key, line)
            if problem:
                out.append(f"{module.signals[signal]}: {problem}")
        return out + module.problems(self.settings(key), lines, self.rate())

    def edges(self, key: str, rate: float | None = None) -> dict:
        """signal -> (on, off) of its pulses, also of signals without a line. Empty if the settings are impossible."""
        module, s, rate = MODULES[key], self.settings(key), rate or self.rate()
        return {} if module.problems(s, self.lines(key), rate) else module.edges(s, rate)

    def plays(self, keys) -> list[Play]:
        out = []
        for key in keys:
            lines = self.lines(key)
            out += [Play(key, s, lines[s], on, off) for s, (on, off) in self.edges(key).items() if s in lines]
        return out

    # ------------------------------------------------------------------ arming
    def arm(self, key: str) -> None:
        self._free(key)
        if not self.uses(key):
            raise RuntimeError(f"{MODULES[key].name} is not chosen for the experiment.")
        if self.own_page(key):
            raise RuntimeError("Opto stimulation follows its plan. It is not armed.")
        problems = self.problems(key)
        if problems:
            raise ValueError(f"{MODULES[key].name} cannot be armed. " + " ".join(problems))
        self._load({*self.armed, key})
        self.armed.add(key)
        self.e._msg(f"{MODULES[key].name} is armed{' for one recording' if MODULES[key].once else ''}.")

    def disarm(self, key: str) -> None:
        if self.busy():
            raise RuntimeError("A recording runs: Stop ends the stimulation with it.")
        self._disarm(key)

    def _disarm(self, key: str) -> None:
        if key in self.armed:
            self.armed.discard(key)
            self._load(set(self.armed))
            self.e._msg(f"{MODULES[key].name} is no longer armed.")

    def abort(self) -> None:
        """No more pulses, at once. Here the pulses are part of the recording, so it ends as well."""
        self.e.stop()

    def _load(self, keys: set) -> None:
        """Get the board ready for these modules, where that has to be done before the recording."""

    def recorded(self) -> None:
        """After a recording: what is armed for one recording only has to be armed again."""
        for key in [k for k in self.armed if MODULES[k].once]:
            self._disarm(key)

    def state(self, key: str) -> tuple[str, str]:
        """(status kind, words) for the page."""
        if not self.is_here(key):
            return "idle", f"On {PLACES[self.place(key)]}"
        if self.own_page(key):
            return ("ok", "Used") if self.uses(key) else ("idle", "Not used")
        if not self.uses(key):
            return "idle", "Not used" if "trigger" in self.lines(key) else "Not used, line not set"
        if key in self.armed:
            return ("active", "Runs with the recording") if self.e.state == "recording" else ("ok", "Armed")
        problems = self.problems(key)
        return ("warning", problems[0]) if problems else ("warning", "Not armed")


class ImagingStim(StimControl):
    """On the widefield board, whose digital lines carry the whole recording: the pulses are part of what the board plays."""

    def cannot(self, key):
        return "The camera of this setup runs at its own rate, without a common clock with the board. Pulses are not possible yet: " \
               "put the line on the auxiliary computer." if self.e.camera_timed and not self.own_page(key) else ""

    def line_problem(self, key, signal, line):
        from ..waveforms import OutputLines, line_bit
        try:
            bit = line_bit(line) if line.lower().startswith("port0/line") else None
        except ValueError:
            bit = None
        if bit is None or not 0 <= bit < 32:
            return f"{line} is not a line of the board's port0 (port0/line0 to port0/line31)."
        try:
            used = OutputLines.from_config(self.cfg).used()
        except ValueError as error:
            return str(error)
        return f"{line} is the line of {used[bit]}." if bit in used else ""

    def for_recording(self, seconds: float) -> list[Play]:
        """The pulses of the recording that starts now. Raises if one of the chosen modules cannot give all of its pulses."""
        keys = [k for k in self.chosen() if not self.own_page(k)]
        for key in keys:
            name, problems = MODULES[key].name, self.problems(key)
            if problems:
                raise ValueError(f"{name} is chosen on the Stim page, but cannot be given. " + " ".join(problems))
            if key not in self.armed:
                raise RuntimeError(f"{name} is chosen on the Stim page, but not armed. Arm it, or leave it out.")
            end = max(int(off.max()) for _, off in self.edges(key).values()) / self.rate()
            if end > seconds:
                raise ValueError(f"{name} ends after {end:.2f} s, the recording after {seconds:.2f} s. Record longer or change the pulses.")
        return self.plays(keys)


class NoBoardStim(StimControl):
    """Two-photon: the pulses of the opto laser are planned by the engine; nothing else can be played by its board yet."""

    def cannot(self, key):
        return "" if self.own_page(key) else \
            "The board of the scanner cannot give these pulses yet. Put the line on the auxiliary computer."

    def for_recording(self, seconds: float = 0) -> list[Play]:
        keys = [k for k in self.chosen() if not self.own_page(k)]
        if keys:
            raise ValueError(f"{MODULES[keys[0]].name} is chosen on the Stim page. {self.cannot(keys[0])}")
        return []


HEAD = ("module", "signal", "line", "pulse", "on_s", "off_s", "on_sample", "off_sample")


def write_given(path: Path, plays, rate: float, first: int = 0, before: int | None = None, end: int | None = None, frame_of=None,
                frame_names=()) -> int:
    """The pulses that began in this file (its first sample is `first`, the next file begins at `before`), counted from its start trigger;
    end: the board stopped there. Returns how many; without any there is no file."""
    rows = []
    for p in plays:
        for k, (on, off) in enumerate(zip(p.on.tolist(), p.off.tolist())):
            if first <= on and (before is None or on < before) and (end is None or on < end):
                off = off if end is None else min(off, end)
                a, b = on - first, off - first
                rows.append([p.module, p.signal, p.line, k + 1, f"{a / rate:.6f}", f"{b / rate:.6f}", a, b, *(frame_of(a) if frame_of else ())])
    if rows:
        rows.sort(key=lambda r: r[6])
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow([*HEAD, *(f"frame_{n}" for n in frame_names)])
            w.writerows(rows)
    return len(rows)
