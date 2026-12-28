"""The outputs of a two-photon setup switched by hand, for the panel "Test outputs".

A wrong moment can burn the sample, wear out the scanner or destroy a PMT. So each has a `risk` and is only switched on after two warnings
(gui/risk_dialog.py); one at a time, only while nothing is scanned, and for TRAIN_S at most. What two warnings cannot make safe is refused: the shutter opens only without
laser light in front of it, because the beam stands still, and nothing else is tried while a PMT is on.

The lines of the scanner's board are switched by its driver in the acquisition process (Scanner.test), which also ends the time if the program stands still
and closes everything if the program is gone. The PMTs have their driver here.
"""

from __future__ import annotations

import time

from ..config import own_outputs
from ..function_generator import GALVO_HZ, JUMP_HZ, OWN_RISK, PIEZO_HZ, SHUTTER_HZ, SHUTTER_MS, TRAIN_S, Limits, check_sure, offset_of, problem, words
from . import flicker
from .scan import GALVOS, MEMS
from .settings import pmt_name

SHUTTER, RESONANCE, PIEZO, OPTO = "scanner.shutter_line", "scanner.resonant_amplitude", "scanner.piezo", "scanner.opto_line"
MIRRORS = {"scanner.galvo_x": "Galvo x", "scanner.galvo_y": "Galvo y"}
MONITOR = {"flicker.line": "Monitor flicker", "flicker.inverted_line": "Monitor flicker, inverted", "flicker.second_line": "Monitor flicker, gate"}
RISKS = {SHUTTER: "The light of the imaging laser can reach the sample at one point that does not move.",
         RESONANCE: "The resonant scanner swings with its full amplitude. The animal can hear it.",
         PIEZO: "The objective moves up and down and can touch the sample.",
         OPTO: "The opto laser shines whenever its emission is on.",
         **dict.fromkeys(MIRRORS, "The mirror moves the beam, and a wrong voltage at another device can damage it."),
         **dict.fromkeys(MONITOR, "The monitor, or a gate at this line, goes on and off in front of the animal.")}
PMT = "Room light destroys a PMT that is on."
NOT_SEEN = "pyRIS cannot see whether the detectors are on: switch them off at their supply first, because light destroys them."


class HandTests:
    def __init__(self, engine):
        self.e, self.cfg = engine, engine.cfg
        self._key, self._until = "", 0.0
        self._gain: tuple | None = None  # (PMT, gain before)

    # ------------------------------------------------------------------ what there is
    def _entered(self) -> list[tuple]:
        """(key, name, line, kind). The axes of a MEMS mirror are not among them: a wave that is not made for it breaks it."""
        cfg, s = self.cfg, self.cfg["scanner"]
        mirrors = cfg["scan"]["mirrors"]
        rows = [(SHUTTER, "Shutter of the imaging laser", s["shutter_line"], "shutter")]
        if self.e.resonant:
            rows.append((RESONANCE, "Resonant scanner", s["resonant_amplitude"], "scanner"))
        if mirrors != MEMS:
            rows += [(key, name, s[key.split(".")[1]], "galvo") for key, name in MIRRORS.items() if key != "scanner.galvo_x" or mirrors == GALVOS]
            rows.append((PIEZO, "Piezo", s["piezo"], "galvo"))
        if self.e.has_opto and not self.e.same_beam:
            rows.append((OPTO, "TTL input of the opto laser", s["opto_line"], "trigger"))
        rows += [(key, name, cfg["flicker"][key.split(".")[1]], "trigger") for key, name in MONITOR.items()]
        rows += [(f"extra_outputs.{k}.line", o["name"], o["line"], "own") for k, o in own_outputs(cfg).items()]
        for k, d in enumerate(cfg["detectors"]) if not self.e.pmts_by_hand else ():
            rows += [(f"detectors.{k}.on_line", f"{pmt_name(cfg, k)} on", d.get("on_line"), "detector"),
                     (f"detectors.{k}.gain_line", f"{pmt_name(cfg, k)} gain", d.get("gain_line"), "detector")]
        return [(key, name, str(line).strip(), kind) for key, name, line, kind in rows if str(line or "").strip()]

    def outputs(self) -> list[dict]:
        """As those of the imaging engine, with `risk`: what can happen, in a sentence."""
        more = f" {NOT_SEEN}" if self.e.pmts_by_hand else ""
        return [{"key": key, "name": name, "line": line, "kind": kind, "on": self._on(key), "risk": (OWN_RISK if kind == "own" else RISKS.get(key, PMT)) + more}
                for key, name, line, kind in self._entered()]

    def _on(self, key: str) -> bool:
        if key == RESONANCE:
            return self.e.resonance_since is not None
        if key.startswith("detectors."):
            _, k, what = key.split(".")
            state = self.e.links["detector"].state if self.e.links["detector"].connected else {}
            return bool((state.get("on" if what == "on_line" else "gain") or [0] * (int(k) + 1))[int(k)])
        return key == self._key

    def limits(self, key: str) -> Limits:
        s = self.cfg["scanner"]
        if key == PIEZO:
            low, high = (float(v) for v in self.cfg["piezo"]["limit_v"])
            return Limits(("sine", "triangle"), PIEZO_HZ, 0.0, 0.0, high, low + min(1.0, (high - low) / 2), high - low, low)
        if key in MIRRORS:
            ends = [float(v) for v in s["galvo_x_v" if key.endswith("x") else "galvo_v"]]
            most = float(s["galvo_limit_v"])
            return Limits(("sine", "triangle", "square", "ramp_up", "ramp_down"), GALVO_HZ, 0.0, JUMP_HZ, most, sum(ends) / 2, 2 * most)
        if key == SHUTTER:
            return Limits(max_hz=SHUTTER_HZ, shortest_ms=max(SHUTTER_MS, float(s["shutter_open_ms"])))
        return Limits().by_software() if key == OPTO or key in MONITOR or key.startswith("extra_outputs.") else Limits(())

    @property
    def busy(self) -> str:
        """The output that is tried now, or an empty text."""
        return next((name for key, name, *_ in self._entered() if key == self._key), "") if self._key else ""

    # ------------------------------------------------------------------ on and off
    def set(self, key: str, on: bool, wave: dict | None, sure: bool) -> None:
        out = next((o for o in self.outputs() if o["key"] == key), None)
        if out is None:
            raise ValueError(f"No output called {key}.")
        check_sure(out, on, sure)
        if self.e.state != "idle" or self.e.busy_with:
            raise RuntimeError(f"Not now: {self.e.busy_with or 'images are taken'}. Press Stop first.")
        if not on:
            self.off() if key == self._key else self._put(key, False, None)
            return
        if out["kind"] == "galvo" and wave is None:
            raise ValueError(f"{out['name']}: choose what it does.")
        if wave:
            if why := problem(wave, self.limits(key)):
                raise ValueError(f"{out['name']}: {why}")
            if out["kind"] == "galvo":
                wave = {**wave, "offset_v": float(offset_of(wave, self.limits(key)))}
        if key == PIEZO and wave:
            self.e.check_piezo((float(wave["offset_v"]) - abs(float(wave["amplitude_v"])), float(wave["offset_v"]) + abs(float(wave["amplitude_v"]))))
        self.off()
        self._allowed(key)
        self._key, self._until = key, time.monotonic() + TRAIN_S
        try:
            self._put(key, True, wave)
        except Exception:
            self._key = ""
            raise
        self.e._msg(f"Test: {out['name']} ({out['line']}) {words(wave) if wave else 'on'}, for {TRAIN_S:g} s at most")

    def _allowed(self, key: str) -> None:
        e = self.e
        e._require_light()  # no other engine uses the optical path
        e._need("detector" if key.startswith("detectors.") else "scanner")
        if not key.startswith("detectors.") and any(e.light_state()["pmts"]):
            raise RuntimeError("Switch the PMTs off first: light that reaches one that is on destroys it.")
        if key == SHUTTER:
            laser, power = e.links["imaging_laser"], e.links["power"]
            if not (laser.connected and laser.state.get("shutter") in (False, 0) or power.connected and power.state.get("percent") == 0):
                raise RuntimeError("The beam would stand still on the sample. Close the shutter of the laser or set its power to 0 % first.")
        if key in MONITOR and flicker.is_timed(e.flicker["mode"], self.cfg):
            raise RuntimeError("Switch the monitor flicker off first.")

    def _put(self, key: str, on: bool, wave) -> None:
        e = self.e
        if key == RESONANCE:
            e.set_resonance(on)
        elif key.startswith("detectors."):
            _, k, what = key.split(".")
            k = int(k)
            if what == "on_line":
                if on:
                    e._pmt_asked = time.monotonic()
                e.links["detector"].do(lambda d: d.set_on(k, on), f"on{k}")
                return
            gain = float(self.cfg["detectors"][k]["default_percent"])
            if on and not gain > 0:
                raise ValueError(f"{pmt_name(self.cfg, k)}: its start value is 0 % (Settings).")
            if self._gain is None:
                self._gain = k, float((e.links["detector"].state.get("gain") or [0.0] * (k + 1))[k])
            e.links["detector"].do(lambda d: d.set_gain(k, gain if on else 0.0), f"gain{k}")
        elif on:
            e.commands.put(("test", (key, wave)))
        else:
            e.commands.put(("tests_off",))
            if key in MONITOR and e.flicker["mode"] != "off":
                e.commands.put(("flicker", (e.flicker["mode"], e.flicker["times"])))

    def off(self) -> None:
        """Everything that was tried: closed, dark, parked. A gain is again as it was."""
        key, self._key = self._key, ""
        if key and not key.endswith("gain_line"):
            self._put(key, False, None)
        if self._gain is not None:
            (k, gain), self._gain = self._gain, None
            self.e.links["detector"].do(lambda d: d.set_gain(k, gain), f"gain{k}")

    def ended(self, key: str) -> None:
        """The acquisition process has ended it, because its time was over or it failed."""
        if key == self._key:
            self._key = ""

    def poll(self) -> None:
        if self._key and time.monotonic() >= self._until:
            self.off()
