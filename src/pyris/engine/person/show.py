"""The process that shows the stimuli to a person. Nothing else runs in it, so neither the window nor the recording can delay a picture, and it cannot delay them.

The engine sends commands: ("start", settings), ("stop",), ("settings", settings), ("open",), ("do", what), ("end",). It gets events back:
("opened", {kind: label}, {kind: error}, {what to enter in a headset}), ("started", plan as numbers, start), ("shown", [(trial, when, name)]), ("over",), ("log", text, level), ("failed", why),
("words", kind, text), ("ended", problem), and of the virtual reality (walk.py) ("walked", rows of walk.HEAD). Numbers that change all the time are in `numbers`: pictures, late, rate_hz.
"""

from __future__ import annotations

import queue
import time

import numpy as np

from ... import drivers
from . import plan as plans
from .settings import NOTHING, WORLD_, amplitude, screen_of
from .walk import Loop, Someone, Walk, in_headset, on_screen, turned
from .world import refused

KINDS = ("person_screen", "person_sound")
LATE_TOLD_S = 10.0


def run(cfg: dict, commands, events, numbers, values=None) -> None:
    """values: replica.Values, for the small picture of the virtual reality in the window."""
    from ..workers import _high_priority, _program_gone
    _high_priority()
    problem, d = "", Show(cfg, commands, events, numbers, values)
    try:
        d.loop(_program_gone)
    except KeyboardInterrupt:
        pass
    except Exception as error:
        problem = str(error) or type(error).__name__
    finally:
        problem = d.close() or problem
        events.put(("ended", problem))


class Show:
    MARGIN_S = 0.004  # a picture is drawn so long before the screen takes it

    WALKED = 30  # rows of the way are given on together

    def __init__(self, cfg, commands, events, numbers, values=None):
        self.cfg, self.commands, self.events, self.numbers, self.values = cfg, commands, events, numbers, values
        self.devices: dict = {}
        self.labels: dict = {}
        self.errors: dict = {}  # of what could not be opened
        self.outlet = None  # markers for other programs
        self.plan = None
        self.start = 0.0
        self._told = -1  # the newest trial whose picture was shown
        self._last = 0.0
        self._words = None
        self._next = None  # settings that count once nothing is shown
        self._late_told = 0.0
        self.walk = self._who = self._tone = None  # of the virtual reality on a flat screen
        self._ways: list = []

    # ------------------------------------------------------------------ devices
    def open(self) -> None:
        errors = {}
        for kind in KINDS:
            if kind in self.devices or self.cfg["hardware"].get(kind, "none") == "none":
                continue
            try:
                self.devices[kind], self.labels[kind], _ = drivers.connect(self.cfg, kind)
            except Exception as error:
                errors[kind] = str(error) or type(error).__name__
        screen, self.errors = self.devices.get("person_screen"), errors
        self._last = time.perf_counter()
        self.events.put(("opened", dict(self.labels), errors, screen.address() if screen is not None and screen.by_itself else {}))

    def close(self) -> str:
        problems = []
        self._no_outlet()
        for kind in reversed(KINDS):
            if (device := self.devices.pop(kind, None)) is not None:
                try:
                    device.close()
                except Exception as error:
                    problems.append(f"{kind}: {error}")
        return "; ".join(problems)

    def _no_outlet(self) -> None:
        outlet, self.outlet = self.outlet, None
        if outlet is not None:
            outlet.close()

    @property
    def simulated(self) -> bool:
        return drivers.is_simulated(self.cfg, "person_screen")

    # ------------------------------------------------------------------ commands
    def _command(self, name, *args) -> bool:
        """False: the end."""
        if name == "end":
            return False
        try:
            if name == "open":
                self.open()
            elif name == "start":
                self._start(*args)
            elif name == "settings":
                self._next = args[0]
            elif name == "stop":
                self._stop()
            elif name == "do":
                screen = self.devices.get("person_screen")
                if screen is not None and screen.by_itself:
                    try:
                        text, level = screen.do(*args), "INFO"
                    except Exception as error:  # what is being shown goes on
                        text, level = str(error) or type(error).__name__, "ERROR"
                    self.events.put(("opened", dict(self.labels), self.errors, screen.address()))
                    if text:
                        self.events.put(("log", text, level))
        except Exception as error:
            self._halt()
            self.events.put(("failed", str(error) or type(error).__name__))
        return True

    def _start(self, settings: dict) -> None:
        from .device import sounds_of
        self._halt()
        self.cfg["person_stimuli"], self._next = settings, None
        screen, sound = self.devices.get("person_screen"), self.devices.get("person_sound")
        if screen is None and sound is None:
            raise RuntimeError("There is no screen, headset or sound card for the stimuli.")
        alone = screen is not None and screen.by_itself  # the headset has its own sound
        if screen is not None and not alone:
            screen_of(settings, self.simulated)  # refuses if a measure is missing
        world = settings["show"] == WORLD_
        if world:
            w = settings["world"]
            if screen is None:
                raise RuntimeError("There is no screen or headset for the virtual reality.")
            if why := refused(w, alone or self.simulated):
                raise RuntimeError(why)
        plan = (Walk if world else plans.make)(settings, screen.LEAD_S if alone else 0.2)
        if world:
            self._start_world(plan, screen, sound, alone)
            return
        if screen is None and any(c["pattern"] != NOTHING for c in plan.conditions):
            raise RuntimeError("There is no screen for the pictures.")
        sounds = any(c["tone_hz"] for c in plan.conditions)
        if sounds and sound is None and not alone:
            raise RuntimeError("There is no sound card for the sounds (Settings, Stimuli for a participant).")
        self._no_outlet()
        if name := str(settings["stream"]).strip():
            from ...drivers.scalp import Outlet
            self.outlet = Outlet(name)
        for k in range(3):
            self.numbers[k] = 0.0
        self.start = time.perf_counter()
        if alone:
            sounds_of(plan, 0.0, 1000)  # refuses a level that cannot be given
            screen.give(plan, self.start)
        elif sound is not None and (sounds or settings["sound"]["pulse"] != "none"):
            sound.give(sounds_of(plan, self.start, sound.rate, drivers.is_simulated(self.cfg, "person_sound")))
        self.plan, self._told, self._last = plan, -1, time.perf_counter()  # making it took longer than a picture
        self.events.put(("started", {"seed": plan.seed, "trials": len(plan), "lasts_s": plan.lasts, **plan.as_json(), "names": [c["name"] for c in plan.conditions]}, self.start))

    def _start_world(self, plan: Walk, screen, sound, alone: bool) -> None:
        r, s = plan.world["reward"], plan.settings["sound"]
        self._tone = None
        if r["tone_hz"] and plan.kind == "tunnel_2d" and not alone:
            from .device import tone
            if sound is None:
                raise RuntimeError("There is no sound card for the sound at the target (Settings, Stimuli for a participant).")
            a = tone(r["tone_hz"], r["tone_ms"], amplitude({**r, "name": "The tone at the target"}, s, drivers.is_simulated(self.cfg, "person_sound")), s["ramp_ms"], sound.rate)
            self._tone = np.stack([a, a], 1)
        self._no_outlet()
        if name := str(plan.settings["stream"]).strip():
            from ...drivers.scalp import Outlet
            self.outlet = Outlet(name)
        for k in range(3):
            self.numbers[k] = 0.0
        self.start = time.perf_counter()
        if alone:
            screen.give(plan, self.start)
        self.plan, self.walk, self._who, self._told, self._ways, self._last = plan, Loop(plan.plan), Someone(plan.plan), -1, [], time.perf_counter()
        self.events.put(("started", {"seed": plan.seed, "trials": 0, "lasts_s": plan.lasts, "title": plan.plan["title"], "begins": [plan.begins]}, self.start))

    def _halt(self) -> None:
        """Grey and silence."""
        self.plan, self.walk = None, None
        self._give_way(1)
        if (sound := self.devices.get("person_sound")) is not None:
            sound.stop()
        screen = self.devices.get("person_screen")
        if screen is not None and screen.by_itself:
            screen.stop()

    def _stop(self) -> None:
        self._halt()
        self.events.put(("over", False))

    # ------------------------------------------------------------------ the loop
    def loop(self, gone=lambda: False) -> None:
        """gone: has the program that began this one crashed? Then nobody could stop it any more."""
        self.open()
        running, looked = True, time.monotonic()
        while running:
            if time.monotonic() - looked > 1:
                looked = time.monotonic()
                if gone():
                    return
            draws = (screen := self.devices.get("person_screen")) is not None and not screen.by_itself
            try:
                running = self._command(*self.commands.get(timeout=0.01) if not draws else self.commands.get_nowait())
                continue
            except queue.Empty:
                pass
            try:
                if draws:
                    self._picture(screen)
                self._listen()
            except Exception as error:
                if self.plan is None:
                    raise
                self._halt()
                self.events.put(("failed", str(error) or type(error).__name__))

    def _picture(self, screen) -> None:
        due = self._last + screen.period_s
        if (wait := due - self.MARGIN_S - time.perf_counter()) > 0:
            time.sleep(wait)
        if self.plan is None and self._next is not None:
            self.cfg["person_stimuli"], self._next = self._next, None
        plan, settings = self.plan, self.cfg["person_stimuli"]
        if due < time.perf_counter():  # after a delay: the next one that the screen can take
            due = time.perf_counter() + screen.period_s / 2
        # half a picture is added, so that a trial begins with the picture that is nearest to its time
        t = due + screen.period_s / 2 - self.start
        base = {**plans.screen_values(screen_of(settings, self.simulated or plan is None)), **plans.dot_of(settings)}
        if isinstance(plan, Walk):
            self._world_picture(screen, plan, base, due, t - plan.begins)
            return
        k = -1
        if plan is None:
            picture = {"grey": float(settings["grey"]), "sensor_on": 0.0, **plans.EMPTY}
        else:
            k, on = plan.at(t)
            picture = plans.picture_of(plan, k, on, t)
        now = self._put(screen, {**base, **picture}, due)
        if plan is not None and k > self._told:
            if k > self._told + 1:
                self.events.put(("log", f"Trials {self._told + 2} to {k} were not shown: the computer was too slow.", "ERROR"))
            self._told = k
            if plan.conditions[plan.which[k]]["pattern"] != NOTHING or not plan.conditions[plan.which[k]]["tone_hz"]:
                self._shown([(k, now)])

    def _put(self, screen, picture: dict, due: float) -> float:
        """Returns when it was shown."""
        screen.show(picture)
        now = time.perf_counter()
        if not screen.waits:
            if now < due:
                time.sleep(due - now)
            now = max(due, time.perf_counter())
        self._count(now - self._last, screen.period_s)
        self._last = now
        return now

    def _world_picture(self, screen, plan: Walk, base: dict, due: float, t: float) -> None:
        loop, blank = self.walk, {"scene": 0, "blank": plan.plan["background"]}
        going = 0.0 <= t < plan.lasts - plan.begins
        picture = loop.step(t, self._who(t) if self.simulated else (0.0,) * 5) if going else blank
        if going or loop.t is not None:
            values = on_screen(plan, loop, picture, base)
        else:
            values = {"shape": 2, "background": blank["blank"], "turned": turned(0.0), "away": 0.0, "sensor_on": 0.0, **{k: base[k] for k in ("flat_screen", "eye", "sensor", "gamma")}, **blank}
        values["fixation"] = base["fixation"]
        now = self._put(screen, values, due)
        if self.values is not None:
            self.values.put(values)
        if not going:
            return
        if loop.reward and self._tone is not None:
            self.devices["person_sound"].give([(0, now, self._tone)])
        told, loop.told = loop.told, []
        self._shown([(self._told + 1 + k, now, name) for k, name in enumerate(told)])
        self._told += len(told)
        self._ways.append([now, *loop.row(float(plan.world["eye_height_m"]))])
        self._give_way(self.WALKED)

    def _give_way(self, least: int) -> None:
        if len(self._ways) >= least:
            self.events.put(("walked", self._ways))
            self._ways = []

    def _look(self, look: dict | None) -> None:
        """What the headset draws, for the window: the middle 90 degrees of the view."""
        if self.values is None or look is None or not isinstance(self.plan, Walk):
            return
        self.values.put(in_headset(self.plan, look))

    def _count(self, took: float, period: float) -> None:
        n = self.numbers
        n[0] += 1
        if self.plan is not None and (late := round(took / period) - 1) > 0:
            n[1] += late
            if time.monotonic() - self._late_told > LATE_TOLD_S:
                self._late_told = time.monotonic()
                self.events.put(("log", f"Pictures came late, {n[1]:.0f} since the start: the one before stayed on the screen.", "WARN"))
        n[2] = 1 / took if not n[2] else 0.95 * n[2] + 0.05 / max(took, 1e-6)

    def _listen(self) -> None:
        """What the sound card and the headset have done."""
        screen, sound = self.devices.get("person_screen"), self.devices.get("person_sound")
        if sound is not None:
            told, plan = sound.told(), self.plan
            if plan is not None and not isinstance(plan, Walk):  # with a picture, the picture counts
                self._shown([(k, at) for k, at in told if plan.conditions[plan.which[k]]["pattern"] == NOTHING and plan.conditions[plan.which[k]]["tone_hz"]])
            if text := sound.problem():
                self.events.put(("log", text, "ERROR"))
        if screen is not None and screen.by_itself:
            words = screen.words()
            if words != self._words:
                self._words = words
                self.events.put(("words", *words))
            if told := screen.told():
                self._shown(told)
            if walked := screen.walked():
                self.events.put(("walked", walked))
            self._look(screen.look())
        if self.plan is not None and time.perf_counter() > self.start + self.plan.lasts + 0.5 + (screen is not None and screen.by_itself):
            self._halt()
            self.events.put(("over", True))

    def _shown(self, told: list[tuple]) -> None:
        if not told or self.plan is None:
            return
        rows = told if isinstance(self.plan, Walk) else [(k, at, self.plan.name(k)) for k, at in told if 0 <= k < len(self.plan)]
        if self.outlet is not None:
            for _, at, name in rows:
                self.outlet.send(name, at)
        self.events.put(("shown", rows))
