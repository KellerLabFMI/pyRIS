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

from .. import enforced
from ..config import has_opto, save_overrides
from ..journal import commands
from ..savefile import replace
from ..triggers.settings import check_values, complete, waits, with_unit
from .modules import MODULES
from .own import PREFIX, check_module, own_modules
from .places import AUX, Places, valid
from .precision import STIMULATOR, Need, Precision
from .settings import DEVICE

EVENTS_ELSEWHERE = "Triggers are found by the auxiliary recorder: put the line on {there}."
SOUND_ELSEWHERE = "Sound comes from a card of its own: put the line on {there}."
PLACES = {"imaging": "the imaging computer", "aux": "the auxiliary computer"}


@dataclass(frozen=True)
class Play:
    """The pulses of one line in one recording, in samples after its start trigger. off: the first sample that is low again."""
    module: str
    signal: str
    line: str
    on: np.ndarray
    off: np.ndarray
    forms: tuple = ()  # of an analog output: (number of pulses, shape, volts) in turn; empty: TTL


def place_of(cfg: dict, key: str) -> str | int:
    """imaging | aux | number of another Listener: the computer with the lines of this module (places.py)."""
    place = cfg["hardware"].get("opto_from", "imaging") if key == "opto" else (cfg["stim_lines"].get(key) or {}).get("from", "aux")
    if not valid(place) or key == "opto" and place not in PLACES:
        name = "hardware.opto_from" if key == "opto" else f"stim_lines.{key}.from"
        raise ValueError(f"{name}: {place!r} is not one of {', '.join(PLACES)}.")
    return place


@commands(but=("keys", "chosen", "uses", "place", "is_here", "lines", "settings", "rate", "places", "where", "cannot", "own_page", "line_problem", "problems", "edges",
               "state", "plays", "busy", "own_refused", "precision", "look_around", "connected", "added", "trigger", "waits", "one", "traces", "only_recording", "shapes",
               "device", "light", "times_given", "train", "not_by_hand"), name="stim")
class StimControl:
    here = "imaging"
    finds_triggers = False  # True: this program sees the traces, so its modules can wait for a trigger

    def __init__(self, engine):
        self.e = engine
        self.cfg = engine.cfg
        self.armed: set[str] = set()
        self.trains_given: dict[str, int] = {}  # module -> how often
        self._places: Places | None = None  # read when somebody asks
        self._find_modules()

    # ------------------------------------------------------------------ what there is
    @property
    def parts(self) -> list:
        """See joined.py."""
        return [self]

    def keys(self) -> list[str]:
        """The modules of this setup. All but opto can be moved to any setup."""
        return [k for k, m in self.modules.items() if (k != "opto" or has_opto(self.cfg)) and (m.everywhere or k in self.cfg["stim_lines"])
                and (not k.startswith(PREFIX) or self.is_here(k))]

    def _find_modules(self) -> None:
        self.modules = {**MODULES, **own_modules(self.cfg)}  # with those that a user has made on this computer

    def place(self, key: str) -> str | int:
        return place_of(self.cfg, key)

    def places(self) -> Places:
        """The computers of this setup, for the page and for messages."""
        if self._places is None:
            self._places = Places(self.cfg, self.here)
        return self._places

    def where(self, key: str) -> str:
        """The computer with the lines of this module, in a sentence."""
        return self.places().said(self.place(key))

    def _to_aux(self, words: str) -> str:
        """A message that sends the user to the computer with the auxiliary recorder."""
        return words.format(there=self.places().said(AUX))

    def is_here(self, key: str) -> bool:
        return self.place(key) == self.here

    def own_page(self, key: str) -> bool:
        """The engine itself plans and plays this module, without arming."""
        return key == "opto" and self.here == "imaging"

    def lines(self, key: str) -> dict:
        """signal -> line, of those that are entered."""
        entered = self.cfg["stim_lines"].get(key) or {}
        return {s: str(entered[s]).strip() for s in self.modules[key].signals if str(entered.get(s) or "").strip()}

    def connected(self, key: str) -> dict:
        """What was entered about the devices at its lines. 0: nothing."""
        entered = self.cfg["stim_lines"].get(key) or {}
        return {f.key: float(entered.get(f.key) or 0) for f in self.modules[key].device}

    def settings(self, key: str) -> dict:
        return {**self.modules[key].defaults(), **(self.cfg["stim"].get(key) or {}), **self.connected(key)}

    def device(self, key: str) -> dict:
        """What was entered about the device of this module: DEVICE in settings.py. A channel with the name of the module is taken for its own."""
        known = {**DEVICE, **((self.cfg["stim"].get("devices") or {}).get(key) or {})}
        if not known["channel"]:
            name = self.modules[key].name.lower()
            known["channel"] = next((c["name"] for c in self.cfg.get("channels") or () if c["name"].lower() == name), "")
        return known

    def set_device(self, key: str, **values) -> None:
        self._free(key)
        devices = self.cfg["stim"].get("devices") or {}
        self.cfg["stim"]["devices"] = {**devices, key: {**(devices.get(key) or {}), **{k: values[k] for k in values if k in DEVICE}}}

    def light(self, key: str) -> str:
        """Its light in words, empty: not known."""
        d = self.device(key)
        return ", ".join(x for x in (str(d["light"]).strip(), f"{float(d['mw']):g} mW" if float(d["mw"]) else "") if x)

    def times_given(self, key: str) -> int:
        """How often its pulses began since the program was started, in recordings and by hand."""
        return self.trains_given.get(key, 0)

    def train(self, key: str) -> list[Play]:
        """What is given by hand: one train, without the pause before it. ValueError: why there is none."""
        module, lines = self.modules[key], self.lines(key)
        s = module.one_train(self.settings(key))
        if problems := module.problems(s, lines, self.rate()):
            raise ValueError(" ".join(problems))
        edges, forms = module.edges(s, self.rate()), module.forms(s, self.rate())
        return [Play(key, signal, lines.get(signal, ""), on, off, forms.get(signal, ())) for signal, (on, off) in edges.items()]

    def not_by_hand(self, key: str) -> str:
        """Why no train can be given by hand now, or an empty text."""
        return f"Only pyRIS on {self.places().said(AUX)} gives a train by hand."

    def by_hand(self, key: str) -> None:
        raise RuntimeError(self.not_by_hand(key))

    def look_around(self, at_once: bool = False) -> None:
        """Asked now and then while the page is seen: what other programs say that counts for the settings here."""

    def rate(self) -> float:
        """Samples per second of the board that plays the pulses."""
        return float(self.cfg["board"]["sample_rate_hz"])

    def precision(self, key: str, us: float | None = None) -> Precision:
        """How exactly this module is timed, and what that needs; us: with this step in place of the present one."""
        return Precision(1e6 / self.rate())

    def set_step(self, key: str, us: float) -> None:
        """Another step for the pulses, where precision() gives a choice."""
        raise RuntimeError("The step of the pulses cannot be chosen here.")

    def ask_board(self, key: str) -> None:
        """Look up what the board of this module can do, for precision(). Nothing is switched."""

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
    def added(self) -> list[str]:
        """The modules that the page shows: those that were added, also if their line is on another computer, and whatever is used."""
        keys, added = self.keys(), self.cfg["stim"].get("added") or []
        return [*(k for k in dict.fromkeys(added) if k in keys), *(k for k in keys if k not in added and self.uses(k))]

    def add(self, key: str) -> None:
        """Onto the page, and into the experiment if its line is on this computer."""
        self._free(key)
        if key not in self.added():
            self.cfg["stim"]["added"] = [*self.added(), key]
        if self.is_here(key):
            self.use(key, True)

    def take_off(self, key: str) -> None:
        """Off the page and out of the experiment. Its settings and lines stay."""
        self._free(key)
        added = [k for k in self.added() if k != key]
        if self.uses(key):
            self.use(key, False)
        self.cfg["stim"]["added"] = added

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
            raise RuntimeError(f"{self.modules[key].name} is controlled on {self.where(key)}.")
        self._disarm(key)
        use = [k for k in self.cfg["stim"]["use"] if k != key]
        self.cfg["stim"]["use"] = [*use, key] if on else use

    def change(self, key: str, **values) -> None:
        """New settings of a module. It has to be armed again."""
        self._free(key)
        known = self.modules[key].defaults()
        unknown = [k for k in values if k not in known]
        if unknown:
            raise ValueError(f"{self.modules[key].name} has no setting {', '.join(unknown)}.")
        self._disarm(key)
        self.cfg["stim"][key] = {**{k: v for k, v in self.settings(key).items() if k in known}, **values}

    def trigger(self, key: str) -> dict:
        """What starts its pulses: engine/triggers/settings.py, TRIGGER."""
        module = self.modules[key]
        t = module.trigger(self.settings(key), complete((self.cfg["stim"].get("triggers") or {}).get(key)))
        return {**t, "most": 1} if module.once and waits(t) else t

    def waits(self, key: str) -> bool:
        """A trigger starts it, and not the recording."""
        return waits(self.trigger(key))

    def only_recording(self, key: str) -> str:
        """Why nothing but the recording can start this module as it is set, or an empty text."""
        return self.modules[key].not_with_triggers(self.settings(key)) if self.finds_triggers else self._to_aux(EVENTS_ELSEWHERE)

    def set_trigger(self, key: str, **values) -> None:
        """What starts its pulses. It has to be armed again."""
        self._free(key)
        check_values(values)
        before = self.waits(key)
        self._disarm(key)
        triggers = self.cfg["stim"].setdefault("triggers", {})
        triggers[key] = {**complete(triggers.get(key)), **with_unit(values, self.traces(values.get("source") or self.trigger(key)["source"]))}
        if self.waits(key) and not before:
            self.change(key, **self.modules[key].without_pause(self.settings(key)))

    def traces(self, source: str = "here") -> list[dict]:
        """What can give a trigger: the traces of the auxiliary recorder, each as in its cfg["channels"], and then the values of the other sources (engine/triggers/live.py)
        with their unit, group (what it comes from) and place (which computer). source: whose recorder, engine/triggers/settings.py, HERE or LINK."""
        return []

    def latest(self, names, seconds: float, source: str = "here"):
        """Of these traces (time in s, 0 is now; [samples x names]). Only a program that finds triggers has them."""
        import numpy as np
        return np.zeros(0), np.zeros((0, len(names)))

    def one(self, key: str) -> list[Play]:
        """What one trigger starts, in samples after it. Empty if the settings are impossible."""
        module, s, lines = self.modules[key], self.settings(key), self.lines(key)
        if module.problems(s, lines, self.rate()):
            return []
        edges, forms = module.one(s, self.rate())
        return [Play(key, signal, lines[signal], on, off, forms.get(signal, ())) for signal, (on, off) in edges.items() if signal in lines]

    def set_lines(self, key: str, place: str, **lines) -> None:
        """Where the lines of a module are, and what is connected to them (Module.device). Kept for the next start. A line belongs to the board of one
        computer: with another computer, those that are not given are empty again."""
        self._free(key)
        if key == "opto" and place != self.place(key):
            raise ValueError("Where the opto line is, is set in Settings, General.")
        if not valid(place):
            raise ValueError(f"There is no computer {place!r} in this setup.")
        module = self.modules[key]
        old = {**self.lines(key), **self.connected(key)} if place == self.place(key) else {}
        new = {s: str(lines.get(s, old.get(s, "")) or "").strip() for s in module.signals}
        connected = {f.key: float(lines.get(f.key, old.get(f.key, 0)) or 0) for f in module.device}
        for f in module.device:
            if not f.lo <= connected[f.key] <= f.hi:  # also not a number
                raise ValueError(f"{module.name}, {f.name}: from {f.lo:g} to {f.hi:g}{f.suffix}.")
        if place == self.here:
            taken = {}
            for signal, line in new.items():
                if line:
                    problem = module.line_problem(line) or self.line_problem(key, signal, line) or self._taken(key, line) or (
                        f"{line} is entered twice." if line.lower() in taken else "")
                    if problem:
                        raise ValueError(f"{module.name}, {module.signals[signal]}: {problem}")
                    taken[line.lower()] = signal
        self._disarm(key)
        entry = {**({} if key == "opto" else {"from": place}), **new, **connected}
        enforced.allow(self.cfg, {"stim_lines": {**self.cfg["stim_lines"], key: entry}})
        self.cfg["stim_lines"][key] = entry
        save_overrides(self.cfg, {"stim_lines": copy.deepcopy(self.cfg["stim_lines"])})

    def _taken(self, key: str, line: str) -> str:
        for other in self.keys():
            if other != key and self.is_here(other) and not self.own_page(other):
                for signal, used in self.lines(other).items():
                    if used.lower() == line.lower():
                        return f"{line} is the {self.modules[other].signals[signal]} of {self.modules[other].name}."
        return ""

    # ------------------------------------------------------------------ modules of the user (own.py)
    def own_refused(self) -> str:
        """Why no module can be made on this computer, or an empty text."""
        return ""

    def _check_own(self, key, name, output, lowest_v, highest_v) -> dict:
        if self.own_refused():
            raise RuntimeError(self.own_refused())
        name = str(name).strip()
        problem = check_module(name, output, float(lowest_v), float(highest_v)) or (
            f"There is a module {name} already." if name.lower() in (m.name.lower() for k, m in self.modules.items() if k != key) else "")
        if problem:
            raise ValueError(problem)
        return {"name": name, "output": output, "lowest_v": float(lowest_v), "highest_v": float(highest_v)}

    def _keep_own(self, key, what, lines) -> None:
        enforced.allow(self.cfg, {"stim_modules": {**(self.cfg.get("stim_modules") or {}), key: what}, "stim_lines": {**self.cfg["stim_lines"], key: lines}})
        self.cfg.setdefault("stim_modules", {})[key] = what
        self.cfg["stim_lines"][key] = lines
        self._find_modules()
        save_overrides(self.cfg, {k: copy.deepcopy(self.cfg[k]) for k in ("stim_modules", "stim_lines")})

    def create(self, name: str = "", output: str = "digital", lowest_v: float = 0.0, highest_v: float = 5.0, sensory: bool = False) -> str:
        """A new module with a function generator, on this computer. sensory: on the page Sensory stimuli. Its line is set with set_lines. Returns its key."""
        if self.busy():
            raise RuntimeError("Not while a recording runs.")
        taken = {m.name.lower() for m in self.modules.values()}
        name = name or next(n for n in (f"Module {i}" for i in range(1, 10000)) if n.lower() not in taken)
        what = self._check_own("", name, output, lowest_v, highest_v) | ({"sensory": True} if sensory else {})
        old = self.cfg.get("stim_modules") or {}
        key = next(k for k in (f"{PREFIX}{i}" for i in range(1, 10000)) if k not in old)
        self.cfg["stim"].pop(key, None)
        self._forget_trigger(key)
        self._keep_own(key, what, {"from": self.here, "trigger": ""})
        self.cfg["stim"]["added"] = [*self.added(), key]
        return key

    def _forget_trigger(self, key: str) -> None:
        (self.cfg["stim"].get("triggers") or {}).pop(key, None)

    def edit(self, key: str, name: str, output: str, lowest_v: float, highest_v: float) -> None:
        """Another name, kind of output or limits. With another kind of output its line is empty again."""
        self._free(key)
        if not key.startswith(PREFIX):
            raise ValueError(f"{self.modules[key].name} is a module of pyRIS and cannot be changed.")
        what = self._check_own(key, name, output, lowest_v, highest_v) | ({"sensory": True} if self.modules[key].sensory else {})
        self._disarm(key)
        same = output == self.modules[key].output
        self._keep_own(key, what, {"from": self.here, "trigger": self.lines(key).get("trigger", "") if same else ""})

    def remove(self, key: str) -> None:
        """Delete a module that was made here, with its line and its steps."""
        self._free(key)
        if not key.startswith(PREFIX):
            raise ValueError(f"{self.modules[key].name} is a module of pyRIS and cannot be deleted.")
        self.take_off(key)
        self.cfg["stim"].pop(key, None)
        self._forget_trigger(key)
        self._keep_own(key, None, {"from": self.here, "trigger": ""})  # None: also if the settings of the setup have it

    # ------------------------------------------------------------------ pulses
    def problems(self, key: str) -> list[str]:
        """Why this module cannot be armed as it is set."""
        if not self.is_here(key):
            return [f"It is controlled on {self.where(key)}."]
        cannot = self.cannot(key)
        if cannot:
            return [cannot]
        module, lines, out = self.modules[key], self.lines(key), []
        if "trigger" not in lines:
            out.append("Its line is not set.")
        for signal, line in lines.items():
            problem = module.line_problem(line) or self.line_problem(key, signal, line) or self._taken(key, line)
            if problem:
                out.append(f"{module.signals[signal]}: {problem}")
        s = self.settings(key)
        return [*out, *module.problems(s, lines, self.rate()), *module.refused(s, lines)]

    def edges(self, key: str, rate: float | None = None) -> dict:
        """signal -> (on, off) of its pulses in a recording, also of signals without a line. Empty if the settings are impossible, or if a trigger starts them:
        when, nobody knows before."""
        module, s, rate = self.modules[key], self.settings(key), rate or self.rate()
        return {} if self.waits(key) or module.problems(s, self.lines(key), rate) else module.edges(s, rate)

    def shapes(self, key: str) -> tuple[dict, dict]:
        """(edges, forms) for the plot: in the recording, or after one trigger."""
        module, s = self.modules[key], self.settings(key)
        if not self.waits(key):
            return self.edges(key), module.forms(s, self.rate())
        return ({}, {}) if module.problems(s, self.lines(key), self.rate()) else module.one(s, self.rate())

    def plays(self, keys) -> list[Play]:
        out = []
        for key in keys:
            lines, forms = self.lines(key), self.modules[key].forms(self.settings(key), self.rate())
            out += [Play(key, s, lines[s], on, off, forms.get(s, ())) for s, (on, off) in self.edges(key).items() if s in lines]
        return out

    # ------------------------------------------------------------------ arming
    def arm(self, key: str) -> None:
        self._free(key)
        if not self.uses(key):
            raise RuntimeError(f"{self.modules[key].name} is not chosen for the experiment.")
        if self.own_page(key):
            raise RuntimeError("Opto stimulation follows its plan. It is not armed.")
        problems = self.problems(key)
        if problems:
            raise ValueError(f"{self.modules[key].name} cannot be armed. " + " ".join(problems))
        self._load({*self.armed, key})
        self.armed.add(key)
        self.e._msg(f"{self.modules[key].name} is armed{' for one recording' if self.modules[key].once else ''}.")

    def disarm(self, key: str) -> None:
        if self.busy():
            raise RuntimeError("A recording runs: Stop ends the stimulation with it.")
        self._disarm(key)

    def _disarm(self, key: str) -> None:
        if key in self.armed:
            self.armed.discard(key)
            self._load(set(self.armed))
            self.e._msg(f"{self.modules[key].name} is no longer armed.")

    def abort(self) -> None:
        """No more pulses, at once. Here the pulses are part of the recording, so it ends as well."""
        self.e.stop()

    def _load(self, keys: set) -> None:
        """Get the board ready for these modules, where that has to be done before the recording."""

    def recorded(self) -> None:
        """After a recording: what is armed for one recording only has to be armed again."""
        for key in [k for k in self.armed if self.modules[k].once]:
            self._disarm(key)

    def state(self, key: str) -> tuple[str, str]:
        """(status kind, words) for the page."""
        if not self.is_here(key):
            return "idle", f"On {self.where(key)}"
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

    def precision(self, key, us=None):
        cannot = self.cannot(key)
        needs = (Need(f"Digital lines with {self.rate():,.0f} samples per second", None, "tried when the board is connected (Settings, Board)."),
                 STIMULATOR)
        return Precision(1e6 / self.rate(), after_start="none, the pulses are played together with the triggers of the cameras",
                         needs=(Need("A line on this computer", False, cannot),) if cannot else needs, limit="It is one sample of the board (Settings, Board).")

    def cannot(self, key):
        module, s = self.modules[key], self.settings(key)
        if module.board != "pulse_out":
            return self._to_aux(SOUND_ELSEWHERE)
        if self.waits(key):
            return self._to_aux(EVENTS_ELSEWHERE)
        if {"trigger", *self.lines(key)} & set(module.forms(s)):
            return "The analog outputs of this board belong to the galvos. " + self._to_aux(
                "Make this output digital, or use {there}." if key.startswith(PREFIX) else "Put the lines on {there}.")
        return self._to_aux("The camera of this setup runs at its own rate, without a common clock with the board. Pulses are not possible yet: "
                            "put the line on {there}.") if self.e.camera_timed and not self.own_page(key) else ""

    def own_refused(self):
        return self._to_aux("The camera of this setup runs at its own rate: make modules on {there}.") if self.e.camera_timed else ""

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
            name, page, problems = self.modules[key].name, self.modules[key].page, self.problems(key)
            if problems:
                raise ValueError(f"{name} is chosen on the page {page}, but cannot be given. " + " ".join(problems))
            if key not in self.armed:
                raise RuntimeError(f"{name} is chosen on the page {page}, but not armed. Arm it, or leave it out.")
            end = max(int(off.max()) for _, off in self.edges(key).values()) / self.rate()
            if end > seconds:
                raise ValueError(f"{name} ends after {end:.2f} s, the recording after {seconds:.2f} s. Record longer or change the pulses.")
        return self.plays(keys)


class NoBoardStim(StimControl):
    """Two-photon: the pulses of the opto laser are planned by the engine; nothing else can be played by its board yet."""

    def rate(self):
        """Lines of the scanner, by which the pulses are timed."""
        from ..twophoton.scan import line_rate
        return line_rate(self.cfg)

    def precision(self, key, us=None):
        from ..twophoton.beam import pixel_rate_hz, same_beam
        cannot = self.cannot(key)
        if key == "opto" and same_beam(self.cfg) and not cannot:
            return Precision(1e6 / pixel_rate_hz(self.cfg), after_start="none, the pulses are counted in pixels of the scanner", needs=(STIMULATOR,),
                             limit="A pulse of the imaging beam begins and ends with a pixel of the scan. A shorter time for a pixel gives finer steps.")
        return Precision(1e6 / self.rate(), after_start="none, the pulses are counted in lines of the scanner",
                         needs=(Need("A line on this computer", False, cannot),) if cannot else (STIMULATOR,),
                         limit=self._to_aux("A pulse begins and ends with a line of the scanner. For steps of 10 µs put the line of the laser on {there}."))

    def cannot(self, key):
        return "" if self.own_page(key) else \
            self._to_aux("The board of the scanner cannot give these pulses yet. Put the line on {there}.")

    def own_refused(self):
        return self._to_aux("The board of the scanner plays only opto: make modules on {there}.")

    def for_recording(self, seconds: float = 0) -> list[Play]:
        keys = [k for k in self.chosen() if not self.own_page(k)]
        if keys:
            m = self.modules[keys[0]]
            raise ValueError(f"{m.name} is chosen on the page {m.page}. {self.cannot(keys[0])}")
        return []


HEAD = ("module", "signal", "line", "pulse", "on_s", "off_s", "on_sample", "off_sample", "shape", "volts")


def write_given(path: Path, plays, rate: float, first: int = 0, before: int | None = None, end: int | None = None, frame_of=None,
                frame_names=(), called=(), called_end: int | None = None, seen=()) -> int:
    """The pulses that began in this file (its first sample is `first`, the next file begins at `before`), counted from its start trigger;
    end: the board stopped there. called: (Play, s of the trigger of each of its pulses), for a column event_s; called_end: their board stopped there. seen: Plays that
    another program gave, not cut off at end. Returns how many; without any there is no file. It is there as a whole or not at all."""
    rows = []
    for p, end, events in [*((p, end, ()) for p in plays), *((p, called_end, events) for p, events in called), *((p, None, ()) for p in seen)]:
        shapes = [(shape, f"{volts:g}") for count, shape, volts in p.forms for _ in range(count)]
        for k, (on, off) in enumerate(zip(p.on.tolist(), p.off.tolist())):
            if first <= on and (before is None or on < before) and (end is None or on < end):
                off = off if end is None else min(off, end)
                a, b = on - first, off - first
                rows.append([p.module, p.signal, p.line, k + 1, f"{a / rate:.6f}", f"{b / rate:.6f}", a, b, *(shapes[k] if shapes else ("ttl", "")), *(frame_of(a) if frame_of else ()),
                             *([f"{events[k] - first / rate:.4f}" if len(events) else ""] if called else [])])
    if rows:
        rows.sort(key=lambda r: r[6])
        part = path.with_name(f"{path.name}.part")  # whoever finds the file finds all of it
        with open(part, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow([*HEAD, *(f"frame_{n}" for n in frame_names), *(["event_s"] if called else [])])
            w.writerows(rows)
        replace(part, path)
    return len(rows)
