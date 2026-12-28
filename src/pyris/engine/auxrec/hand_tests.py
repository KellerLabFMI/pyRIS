"""The outputs of the auxiliary computer switched by hand, for the panel "Test outputs": the lines of the stimulation, the sound card, and the valves.

They reach an animal or an expensive stimulator, so each has a `risk` and is only switched on after two warnings (gui/risk_dialog.py). One at a time, only
while nothing is listened to, and for TRAIN_S at most. The board times all of it from its memory: a program that stands still leaves nothing on, and a line
is low again when the program is gone (last_resort.py).
"""

from __future__ import annotations

import time

from ..function_generator import SHUTTER_HZ, TRAIN_S, Limits, check_sure, problem, words
from ..licks.settings import OUTPUTS
from ..licks.settings import joined
from ..stim.current import Current
from .pulse_out import HIGH_V, is_digital

LOW_V = 0.1  # of an output that gives a current, a deflection or a wave: enough to see it, little for what is connected
TONE, TONE_S = "tone 1000 Hz, ramp 5 ms", 2.0
ONCE_MS = 100.0  # one opening of a valve for which no time was entered
VALVE_MS = 1.0  # shortest opening
RISKS = {"ect.trigger": "The shock generator gives a real shock.", "ect.eeg_off": "The EEG amplifier is cut off from the animal, or connected to it again.",
         "tms.trigger": "The stimulator gives real magnetic pulses.", "sound.trigger": f"A tone comes out of the speaker, {LOW_V:g} V before its amplifier.",
         "water_a": "The valve opens and water comes out.", "water_b": "The valve opens and water comes out.", "puff": "The valve opens and air comes out.",
         "cue": "Whatever is connected gives its cue."}


class HandTests:
    def __init__(self, engine):
        self.e, self.cfg = engine, engine.cfg
        self._key, self._until = "", 0.0  # what was switched on last, also when its time is over

    # ------------------------------------------------------------------ what there is
    def _entered(self):
        """(key, name, line, kind, module or None, signal or valve)"""
        stim = self.e.stim
        for key in stim.keys():
            m = stim.modules[key]
            if stim.is_here(key):
                for signal, line in stim.lines(key).items():
                    yield f"stim_lines.{key}.{signal}", f"{m.name}: {m.signals[signal]}", line, "sound" if m.board == "sound_out" else "stim", m, signal
        for o, entered in self.cfg["valves"].items():
            if line := str(entered["line"]).strip():
                yield f"valves.{o}.line", OUTPUTS[o], line, "valve", None, o

    def outputs(self) -> list[dict]:
        """As those of the imaging engine, with `risk`: what can happen, in a sentence."""
        now = self._now()
        return [{"key": key, "name": name, "line": line, "kind": kind, "on": key == now, "risk": self._risk(m, which, line)}
                for key, name, line, kind, m, which in self._entered()]

    def _risk(self, module, which, line) -> str:
        if module is None:
            return RISKS[which]
        if known := RISKS.get(f"{module.key}.{which}"):
            return known
        try:
            volts = f" It gets {self._volts(module, which, line):.3g} V."
        except ValueError:  # not a line of a board: refused when it is to be switched
            volts = ""
        return f"What is connected gives a real stimulus.{volts}"

    def _volts(self, module, signal, line) -> float:
        if is_digital(line):
            return HIGH_V
        s = self.e.stim.settings(module.key)
        if isinstance(module, Current):
            per_v, highest = next(((float(s.get(k) or 0), float(s.get("highest_ma") or 0)) for name, _, k in module.pairs if name == signal), (0.0, 0.0))
            return min(LOW_V, highest / per_v) if per_v > 0 and highest > 0 else LOW_V
        if signal != "trigger" or getattr(module, "analog", False):
            return LOW_V if signal in ("galvo_x", "galvo_y", "trigger") else HIGH_V
        return min(HIGH_V, float(s["full_v"])) if module.forms(s) and s.get("full_v") else HIGH_V

    def _now(self) -> str:
        """The output that is on."""
        if not self._key or time.monotonic() >= self._until or (self._key.startswith("valves.") and not self.e.training.by_hand):
            return ""
        return self._key

    def limits(self, key: str) -> Limits:
        kind = next((kind for k, _, _, kind, *_ in self._entered() if k == key), "")
        if kind == "valve":
            return Limits(("pulses",), SHUTTER_HZ, VALVE_MS)
        return Limits(()) if kind == "sound" else Limits()

    # ------------------------------------------------------------------ on and off
    def set(self, key: str, on: bool, wave: dict | None, sure: bool) -> None:
        out = next((o for o in self.outputs() if o["key"] == key), None)
        if out is None:
            raise ValueError(f"No output called {key}.")
        if not on:
            if key == self._key:
                self.off()
            return
        check_sure(out, on, sure)
        if self.e.state != "idle":
            raise RuntimeError("Not while it listens: press Stop first.")
        if armed := (*self.e.stim.armed, *self.e.events.armed):
            raise RuntimeError(f"Not while something is armed ({', '.join(sorted(armed))}): disarm it first.")
        if wave and (why := problem(wave, self.limits(key))):
            raise ValueError(f"{out['name']}: {why}")
        self.off()
        _, module, signal = key.split(".")
        self._key = key
        try:
            seconds = self._valve(module, wave) if out["kind"] == "valve" else self._stim(module, signal, out["line"], wave)
        except Exception:
            self.off()
            raise
        self._until = time.monotonic() + seconds
        self.e._msg(f"Test: {out['name']} ({out['line']}) {words(wave) if wave else 'on'}, for {seconds:g} s at most")

    def _stim(self, key, signal, line, wave) -> float:
        stim, module = self.e.stim, self.e.stim.modules[key]
        if module.board == "sound_out":
            stim.test(key, signal, None, TONE_S, ((1, TONE, LOW_V),))
            return TONE_S
        if why := module.line_problem(line) or stim.line_problem(key, signal, line):
            raise ValueError(f"{module.name}: {why}")
        stim.test(key, signal, wave, TRAIN_S, None if is_digital(line) else self._volts(module, signal, line))
        return TRAIN_S

    def _valve(self, output, wave) -> float:
        o = joined(self.cfg)["outputs"][output]
        longest = float(o["longest_ms"])
        ms = float(wave["width_ms"]) if wave else min(longest, float(o["ms"]) or ONCE_MS)
        if ms > longest:
            raise ValueError(f"{OUTPUTS[output]}: {ms:g} ms is more than the {longest:g} ms allowed for it.")
        self.e.training.test(output, ms, max(1, int(TRAIN_S * wave["hz"])) if wave else 1, 1 / wave["hz"] if wave else ms / 1000)
        return TRAIN_S if wave else ms / 1000 + 0.1

    def off(self) -> None:
        """All low or closed, and the board is free again. Raises if that is not certain."""
        key, self._key = self._key, ""
        if key.startswith("valves."):
            self.e.training.stop()
        elif key:
            self.e.stim.end_test()
