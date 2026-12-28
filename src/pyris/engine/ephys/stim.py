"""The modules of the Stim page that the ephys engine gives itself: patch clamp, by its board and the amplifier; DBS and transcranial, as current
through electrodes of a headstage that can do that (electrical.py).

Lines of TTL stimulators (ECT, TMS, opto) belong to the auxiliary recorder or to the imaging computer, so there is nothing of them here.
"""

from __future__ import annotations

from ... import drivers
from ..journal import commands
from ..stim.control import StimControl
from ..stim.modules import MODULES
from ..stim.precision import in_words
from .electrical import KEYS as ELECTRICAL
from .electrical import MOST_V, Electrical, name_of, volts, with_steps
from .timing import of_command, of_electrodes

NO_LIMITS = "Enter the highest current and the highest charge that these electrodes may get (Settings, Stimulator)."


@commands(but=("keys", "place", "own_page", "lines", "rate", "own_refused", "problems", "programs", "not_armed", "given", "state", "precision", "ask_board",
               "rule_of"), name="stim")
class EphysStim(StimControl):
    here = "aux"

    def __init__(self, engine):
        self.electrical = not engine.cell and drivers.named(engine.cfg, "electrodes").can_stimulate
        super().__init__(engine)

    def _find_modules(self):
        self.modules = {**MODULES, **{k: Electrical(k, self.cfg) for k in ELECTRICAL}} if self.electrical else MODULES

    def keys(self) -> list[str]:
        return ["patch"] if self.e.cell else list(ELECTRICAL) if self.electrical else []

    def place(self, key):
        return self.here

    def own_page(self, key):
        """A protocol is started by itself or by the next recording, without arming."""
        return key == "patch"

    def lines(self, key):
        return {}

    def rate(self):
        return self.e.rate

    def use(self, key, on):
        if key == "patch" and not on and self._protocol():
            raise RuntimeError("Stop the protocol first.")
        super().use(key, on)

    def change(self, key, **values):
        """A rule of the closed loop goes on with its site if that gets another electrode. What a rule starts cannot be taken away from it."""
        def names(sites):
            return [name_of(key, s["electrode"]) if s.get("start") == "event" else "" for s in sites]

        rules, old, new = self.cfg["closed_loop"]["rules"], names(self.settings(key).get("sites", [])), names(values.get("sites", []))
        moved = dict(zip(old, new)) if len(old) == len(new) else {}
        used = {r["output"]: r["name"] for r in rules if r["output"] in old and r["output"] not in new}
        for output, rule in used.items():
            if not moved.get(output):
                raise ValueError(f"The rule {rule} of the closed loop starts {output}. Remove the rule first, or give it another output.")
        super().change(key, **values)
        if used:
            self.e.apply({"closed_loop": {**self.cfg["closed_loop"], "rules": [
                {**r, "output": moved[r["output"]] if r["output"] in used else r["output"]} for r in rules]}})

    def rule_of(self, key, site) -> dict | None:
        """The rule of the closed loop that starts this site: the one that is on, otherwise the first one."""
        rules = [r for r in self.cfg["closed_loop"]["rules"] if r["output"] == name_of(key, site["electrode"])]
        return next((r for r in rules if r["on"]), next(iter(rules), None))

    def set_lines(self, key, place, **lines):
        raise RuntimeError(f"{MODULES[key].name} has no line here.")

    # ------------------------------------------------------------------ steps and delays
    def precision(self, key, us=None):
        return of_command(self.e, us) if key == "patch" else of_electrodes(self.e, self.settings(key)["sites"], key)

    def ask_board(self, key):
        """It was asked when it was connected."""
        if self.e.device_error:
            raise RuntimeError(self.e.device_error)

    def set_step(self, key, us):
        """Of the command. Kept with the other settings of the command."""
        p = self.precision(key, us)
        if us not in p.choices:
            raise ValueError(f"Steps of {in_words(us)} cannot be chosen.")
        if why := p.refused():
            raise RuntimeError(" ".join(why))
        if self._protocol():
            raise RuntimeError("Stop the protocol first.")
        # None: one sample of the inputs, whatever their rate is
        self.e.apply({"command": {**self.cfg["command"], "step_us": us if us < 0.999e6 / self.rate() else None}})
        self.e._msg(f"The command is given in steps of {in_words(us)}.")

    def own_refused(self):
        return "The boards of this program have no line for modules of your own: make them with the auxiliary recorder."

    # ------------------------------------------------------------------ current through electrodes
    def problems(self, key):
        limits = self.cfg.get("stimulator", {})
        if key in ELECTRICAL and not self.e.simulated and None in (limits["limit_ua"], limits["limit_nc"]):
            return [NO_LIMITS]
        out = self.modules[key].problems(self.settings(key), {}, self.rate())
        return out or (self._too_high(key) if key in ELECTRICAL else [])

    def _too_high(self, key) -> list[str]:
        """Electrodes that need more voltage than there is, by the impedances as they were measured last."""
        out, names = [], {c["input"]: c["name"] for c in self.cfg["channels"]}
        for p in self.modules[key].programs(self.settings(key), self.rate()):
            for electrode in filter(None, (p.electrode, p.back)):
                impedance = self.e.impedances.get(names.get(electrode))
                if impedance is None or not impedance[0] > 0:
                    if not self.e.simulated:
                        out.append(f"Measure the impedances first: the one of {electrode} is not known.")
                elif (needs := volts(p, impedance, float(self.cfg["electrodes"]["impedance_hz"]))) > MOST_V:
                    out.append(f"{electrode} needs about {needs:.3g} V for {p.current_ua:g} µA, the headstage has {MOST_V:g} V.")
        return out

    def programs(self, keys) -> list:
        """All sites of these modules together, with the currents that the headstage can give. ValueError if that is not possible."""
        return with_steps([p for k in keys for p in self.modules[k].programs(self.settings(k), self.rate())])

    def _load(self, keys):
        programs = self.programs([k for k in ELECTRICAL if k in keys])
        try:
            self.e._arm(programs)
        except Exception:  # what the window shows as not armed must give nothing, for example if only listening could not begin again
            self.armed.clear()
            try:
                self.e._ask("abort", "arming failed")
            except RuntimeError:  # the board is gone, and its own program ends any current
                pass
            raise

    def abort(self):
        """No current any more, at once, and nothing armed. The recording goes on."""
        armed = bool(self.armed)
        self.armed.clear()
        self.e._ask("abort")
        if armed:
            self.e._msg("The stimulation was stopped.", "WARN")

    def not_armed(self) -> list[str]:
        """Names of the modules that are used and need to be armed, but are not."""
        return [self.modules[k].name for k in self.chosen() if not self.own_page(k) and k not in self.armed]

    def given(self) -> list[tuple[int, int, bool]]:
        """(pulses given, planned, does a train run now) of each site that is armed, in the recording that runs or the last one."""
        return self.e.now.get("stimulation", [])

    def _protocol(self) -> str:
        now = self.e.now
        return "Runs" if now.get("protocol") else "Waits for the next recording" if now.get("armed") else ""

    def state(self, key):
        if key in ELECTRICAL and not self.uses(key):
            return "idle", "Not used"
        return ("active", words) if (words := self._protocol()) else super().state(key)
