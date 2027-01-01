"""The laser for optogenetics. On the imaging computer it has a page of its own (targets, laser power). On an auxiliary computer it is a line with pulses:
the same trains again and again, or trials by chance.

Trials by chance, as several of the lab's LabVIEW programs gave them (randomised opto, opto with mismatches): a trial comes after a random interval and has
light of the laser or, for comparison, of another lamp that the animal sees as well. Its duration, pulse rate and power are drawn from lists. With a line to
the VR controller (outputs.start there), light and mismatches are paired. All of it is drawn before the recording, so the board plays it like any other
pulses, by its own clock.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

from .base import PULSES, Field, Module
from .pattern import MOST_PULSES, Timing
from .sound import numbers

if TYPE_CHECKING:  # see pattern.py
    pass

TRAINS, TRIALS = "trains", "trials"
KINDS = ("alone", "with", "before", "mismatch")  # light alone, with a mismatch, before a mismatch; a mismatch without light
SHARES = {f"share_{k}": k for k in KINDS}
MISMATCH_S = 0.1  # length of the signal to the VR controller, which looks at it every few ms
TTL_V = 5.0  # of a trigger that an analog output gives: pulse_out.HIGH_V


@dataclass(frozen=True)
class Trial:
    start_s: float
    kind: str
    laser: bool  # False: control light, or no light in a mismatch
    seconds: float = 0.0  # of light
    hz: float = 0.0  # 0: steady
    power: float = 100.0  # %


def deal(rng, values: list, n: int) -> list:
    """n of the values in random order, each as often as the others, or once more."""
    k, rest = divmod(n, len(values))
    out = [*values * k, *(values[i] for i in rng.permutation(len(values))[:rest])]
    return [out[i] for i in rng.permutation(n)]


def shared_out(n: int, weights: dict) -> dict:
    """n in whole numbers in these proportions."""
    total = sum(weights.values())
    out = {k: math.floor(n * w / total) for k, w in weights.items()}
    for k in sorted(weights, key=lambda k: out[k] - n * weights[k] / total)[:n - sum(out.values())]:
        out[k] += 1
    return out


def _light(at: float, seconds: float, hz: float, pulse_ms: float) -> Timing:
    """The light of one trial: pulses, or one that lasts for all of it."""
    if hz > 0:
        return Timing(start_delay_s=at, pulse_ms=pulse_ms, inter_hz=hz, train_on_s=seconds)
    return Timing(start_delay_s=at, pulse_ms=1000 * seconds, inter_hz=1 / seconds, train_on_s=seconds)


class Opto(Module):
    key, name = "opto", "Opto"
    about = "Pulses for the optogenetic laser, in trains or as trials by chance. The power is set at the laser; on an analog output it can differ between trials."
    signals = {"trigger": "Trigger line", "control": "Control light line", "mismatch": "Mismatch line"}
    fields = (
        Field("when", "Light", choices={TRAINS: "Trains", TRIALS: "Trials by chance"}, start=TRAINS,
              tip="Trains: the same again and again. Trials by chance: at random intervals, with laser or control light"),
        *PULSES,
        Field("trials", "Trials", lo=1, hi=10000, decimals=0, start=100, tip="In one recording"),
        Field("interval_s", "Mean interval", " s", lo=0.1, start=10.0, tip="From the end of a trial to the start of the next. A mismatch lasts as long as the VR "
              "controller is told, so leave time for it"),
        Field("interval_range_s", "Range (±)", " s", start=5.0, tip="The interval is drawn between the mean minus this and the mean plus this"),
        Field("laser_percent", "Laser in", " % of trials", hi=100, decimals=0, start=50,
              tip="Of the trials with light. The others get the control light or, without a line for it, no light at all"),
        Field("durations_s", "Durations (s)", text=True, start="1", tip="Of the light in a trial. Each one comes equally often, in random order"),
        Field("rates_hz", "Pulse rates (Hz)", text=True, start="20", tip="Each one comes equally often, in random order. 0: steady light"),
        Field("powers", "Powers (%)", text=True, start="100", tip="Of the laser, each one equally often. Below 100 only with an analog output that sets the power"),
        Field("full_v", "Volts for 100 %", " V", lo=0.01, hi=10, start=TTL_V, tip="On an analog output. What the laser takes: see its manual"),
        Field("share_alone", "Share light alone", hi=1000, decimals=0, start=1, tip="How often trials of this kind come, compared with the other kinds. 0: never"),
        Field("share_with", "Share with mismatch", hi=1000, decimals=0, start=0, tip="Both begin together, to some milliseconds"),
        Field("share_before", "Share before mismatch", hi=1000, decimals=0, start=0, tip="Light first, the mismatch begins later"),
        Field("share_mismatch", "Share mismatch alone", hi=1000, decimals=0, start=0, tip="Trials without light"),
        Field("lead_s", "Light before mismatch by", " s", start=1.0, tip="From the start of the light to the start of the mismatch"),
        Field("seed", "Order", hi=99999, decimals=0, start=0, empty="New each time", tip="New each time: drawn again for each recording. A number gives the same trials "
              "again. The number that was used is in the .ach file (drawn_with)"))
    _start = {"pulse_ms": 5.0, "inter_hz": 20.0}
    _trains = {"when", *(f.key for f in PULSES)}
    _trials = ({f.key for f in fields} - _trains) | {"when", "start_delay_s", "pulse_ms"}

    def defaults(self):
        times = Timing()
        return {f.key: f.start if f.start is not None else self._start.get(f.key, getattr(times, f.key)) for f in self.fields}

    def draws(self, s) -> bool:
        """The pulses are drawn by chance, anew for each recording."""
        return s["when"] == TRIALS and not int(s["seed"])

    def not_with_triggers(self, s):
        return "Trials by chance are planned for a whole recording: start them with the recording, or choose Trains." if s["when"] == TRIALS else ""

    def short(self, s):
        return f"{int(s['trials'])} trials by chance" if s["when"] == TRIALS else super().short(s)

    def one_train(self, s):
        if s["when"] == TRIALS:
            raise ValueError("Trials by chance are planned for a whole recording. Choose Trains to give one by hand.")
        return super().one_train(s)

    def needs(self, s, lines):
        if s["when"] != TRIALS:
            return self._trains
        steady = self._list(s["rates_hz"]) == [0.0]
        out = {"pulse_ms"} if steady else set()
        if not lines.get("trigger", "ao").split("/")[-1].lower().startswith("ao") and not self._graded(s):
            out |= {"powers", "full_v"}
        if not int(s["share_before"]):
            out.add("lead_s")
        return self._trials - out

    @staticmethod
    def _list(text) -> list[float]:
        try:
            return numbers(text)
        except ValueError:
            return []

    def _graded(self, s) -> bool:
        """The laser needs an analog output, for its power."""
        return s["when"] == TRIALS and (set(self._list(s["powers"])) != {100.0} or float(s["full_v"]) != TTL_V)

    # ------------------------------------------------------------------ what is wrong
    def problems(self, s, lines, rate):
        s = {**self.defaults(), **s}
        if s["when"] == TRAINS:
            return super().problems(s, lines, rate)
        if s["when"] != TRIALS:
            return [f"There is no light {s['when']}."]
        out = []
        for key, words, low, high in (("durations_s", "The duration of the light", 0.0001, 3600), ("rates_hz", "The pulse rate", 0, 1e5),
                                      ("powers", "The power in %", 0.001, 100)):
            try:
                values = numbers(s[key])
            except ValueError as error:
                out.append(str(error))
                continue
            if not values or not all(low <= v <= high for v in values):
                out.append(f"{words} has to be between {low:g} and {high:g}.")
        if not float(s["interval_s"]) > float(s["interval_range_s"]) >= 0:
            out.append("The range has to be smaller than the mean interval.")
        if float(s["start_delay_s"]) < 0 or float(s["lead_s"]) < 0:
            out.append("The first trial cannot come before the start trigger, nor the light after its mismatch.")
        if int(s["trials"]) < 1 or not any(int(s[k]) > 0 for k in SHARES) or any(int(s[k]) < 0 for k in SHARES):
            out.append("At least one trial, and one kind with a share above 0.")
        if not 0 <= float(s["laser_percent"]) <= 100:
            out.append("The laser comes in 0 to 100 % of the trials.")
        if not 0 < float(s["full_v"]) <= 10:
            out.append("The laser gets 10 V at most.")
        if out:
            return out
        most = 1
        for seconds in dict.fromkeys(numbers(s["durations_s"])):
            for hz in dict.fromkeys(numbers(s["rates_hz"])):
                t = _light(1.0, seconds, hz, float(s["pulse_ms"]))
                most = max(most, t.bursts_per_train)
                out += [p for p in t.problems(rate) if p not in out]
        if most * int(s["trials"]) > MOST_PULSES:
            out.append(f"More than {MOST_PULSES:,} pulses are possible.")
        if not out and not any(n for (_, laser), n in self._counts(s).items() if laser):
            out.append("No trial has light of the laser.")
        return out

    def refused(self, s, lines):
        if s["when"] != TRIALS:
            return []
        out = []
        if any(int(s[k]) for k in SHARES if k != "share_alone") and "mismatch" not in lines:
            out.append("Mismatches need a line to the VR controller.")
        if self._graded(s) and "trigger" in lines and not lines["trigger"].split("/")[-1].lower().startswith("ao"):
            out.append("Other powers than 100 %, or other volts than 5, need an analog output for the laser, for example Dev1/ao3.")
        return out

    # ------------------------------------------------------------------ trials
    def _counts(self, s) -> dict:
        """(kind, laser) -> how many trials. Only their order is by chance."""
        out = {}
        for kind, n in shared_out(int(s["trials"]), {k: int(s[share]) for share, k in SHARES.items()}).items():
            laser = 0 if kind == "mismatch" else round(n * float(s["laser_percent"]) / 100)
            out[kind, True], out[kind, False] = laser, n - laser
        return out

    def plan(self, s) -> tuple[Trial, ...]:
        """The trials of one recording. s: also with drawn_with, the number that they are drawn with if `seed` is 0."""
        keys = sorted(self._trials) + ["drawn_with"]
        return _plan(self, tuple((k, s[k]) for k in keys if k in s))

    def edges(self, s, rate):
        if s["when"] != TRIALS:
            return super().edges(s, rate)
        import numpy as np
        light = {True: [], False: []}
        mismatch = []
        for t in self.plan(s):
            if t.kind != "mismatch":
                light[t.laser].append(_light(t.start_s, t.seconds, t.hz, float(s["pulse_ms"])).ticks(rate))
            if t.kind != "alone":
                on = round((t.start_s + (float(s["lead_s"]) if t.kind == "before" else 0)) * rate)
                mismatch.append((np.array([on]), np.array([on + round(MISMATCH_S * rate)])))
        all_of = {"trigger": light[True], "control": light[False], "mismatch": mismatch}
        return {signal: tuple(np.concatenate(x) for x in zip(*pairs)) for signal, pairs in all_of.items() if pairs}

    def forms(self, s, rate=None):
        if not self._graded(s):
            return {}
        return {"trigger": tuple((_light(0, t.seconds, t.hz, float(s["pulse_ms"])).bursts_per_train, "square", float(s["full_v"]) * t.power / 100)
                                 for t in self.plan(s) if t.laser)}

    def note(self, s):
        if s["when"] != TRIALS or self.problems(s, {}, 1e5):
            return ""
        n = self._counts(s)
        laser, control = (sum(k for (kind, on), k in n.items() if on == which and kind != "mismatch") for which in (True, False))
        paired = sum(k for (kind, _), k in n.items() if kind != "alone")
        mean = self.plan(s)[-1].start_s / 60
        return f"{laser} trials with the laser, {control} with the control light (none without a line for it)" + (f", {n['mismatch', False]} without light. {paired} have a mismatch" if paired else "") + \
            f". The last one begins after about {mean:.0f} min." + (" The order shown here is drawn again after each recording." if self.draws(s) else "")

    def words(self, s):
        shown = self.needs(s, {}) | {"drawn_with"}
        return super().words({k: " ".join(str(v).replace(",", " ").split()) if k in ("durations_s", "rates_hz", "powers") else v for k, v in s.items() if k in shown})


@lru_cache(maxsize=8)
def _plan(module: Opto, settings: tuple) -> tuple[Trial, ...]:
    import numpy as np
    s = dict(settings)
    rng = np.random.default_rng(int(s["seed"]) or int(s.get("drawn_with", 1)))
    values = [numbers(s[k]) for k in ("durations_s", "rates_hz", "powers")]
    trials = []
    for (kind, laser), n in module._counts(s).items():
        if kind == "mismatch":
            trials += [(kind, False, 0.0, 0.0, 100.0)] * n
        else:
            seconds, hz, power = (deal(rng, v, n) for v in values)
            trials += zip([kind] * n, [laser] * n, seconds, hz, power if laser else [100.0] * n)
    waits = float(s["interval_s"]) + float(s["interval_range_s"]) * rng.uniform(-1, 1, len(trials))
    out, at = [], float(s["start_delay_s"])
    for i, wait in zip(rng.permutation(len(trials)), waits.tolist()):
        t = Trial(at, *trials[i])
        out.append(t)
        mismatch = {"alone": 0.0, "before": float(s["lead_s"]) + MISMATCH_S}.get(t.kind, MISMATCH_S)
        at += max(t.seconds, mismatch) + wait
    return tuple(out)
