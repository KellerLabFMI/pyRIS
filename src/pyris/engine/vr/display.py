"""The process that draws. Nothing else runs in it, so that neither the window nor another program part delays a picture.

For each picture: wait until shortly before the projector takes the next one, read the position, draw, show, set the marker
outputs. So the position on the screen is as new as it can be.

The engine sends commands: ("show", settings, start of a common sequence or None), ("screen", settings), ("move", settings of the screen, only to
try it), ("blank",), ("open",), ("end",).
It gets events back:
("opened", {kind: label}, {kind: error}), ("log", text, level), ("stopped", reason), ("ended", problem). Numbers that
change all the time are in Shared. The small pictures in the window are drawn by another process (replica.py), which gets only numbers from here.
"""

from __future__ import annotations

import queue
import time

from ... import drivers
from .settings import FOLLOWS
from .stimuli import GREY, Position, Sequence, screen_picture, stripes_picture, tunnel_picture

KINDS = ("vr_screen", "vr_position", "vr_marker")
NUMBERS = ("pictures", "late", "rate_hz", "units", "volts", "shown", "on", "condition", "showing", "slowest_ms", "spread_v")


class Shared:
    """Numbers, written by the process that draws and read by the window."""

    def __init__(self, ctx):
        self._numbers = ctx.Array("d", len(NUMBERS), lock=False)

    def put(self, **values) -> None:
        for name, value in values.items():
            self._numbers[NUMBERS.index(name)] = float(value)

    def get(self) -> dict:
        return dict(zip(NUMBERS, self._numbers[:]))


def run(cfg: dict, commands, events, shared: Shared, values, position=None) -> None:
    """The whole life of the process. values: replica.Values. position: takes the place of the driver of the position (inputs.py)."""
    problem = ""
    d = Display(cfg, commands, events, shared, values, position)
    try:
        d.loop()
    except KeyboardInterrupt:
        pass
    except Exception as error:
        problem = str(error) or type(error).__name__
    finally:
        problem = d.close() or problem
        events.put(("ended", problem))


class Display:
    def __init__(self, cfg, commands, events, shared, values, position=None):
        self.position_link, self.values = position, values
        self.try_on = False  # simulated devices, but the picture is shown on a real screen
        self.cfg, self.commands, self.events, self.shared = cfg, commands, events, shared
        self.devices: dict = {}
        self.labels: dict = {}
        self.showing = ""  # one of settings.STIMULI, or nothing: only the grey
        self.position, self.sequence = Position(), None
        self._slowest = 0.0

    # ------------------------------------------------------------------ devices
    def open(self) -> None:
        errors = {}
        for kind in KINDS:
            if kind in self.devices:
                continue
            try:
                if kind == "vr_position" and self.position_link is not None:
                    self.labels[kind] = self.position_link.open()
                    self.devices[kind] = self.position_link
                    continue
                if kind == "vr_screen" and self.try_on:
                    self._try_screen()
                    continue
                self.devices[kind], self.labels[kind], _ = drivers.connect(self.cfg, kind)
            except Exception as error:
                errors[kind] = str(error) or type(error).__name__
        self.events.put(("opened", dict(self.labels), errors))

    def close(self) -> str:
        """Returns what went wrong."""
        problems = []
        for kind in reversed(KINDS):
            if kind in self.devices:
                try:
                    self.devices.pop(kind).close()
                except Exception as error:
                    problems.append(f"{kind}: {error}")
        return "; ".join(problems)

    # ------------------------------------------------------------------ commands
    def _command(self, name, *args) -> bool:
        """False: the end."""
        if name == "end":
            return False
        if name == "open":
            self.open()
        elif name == "screen":
            self.cfg["screen"].update(args[0])
        elif name == "move":
            self._move(*args)
        elif name == "show":
            self.cfg.update(args[0])
            self.showing = self.cfg["stimulus"]
            self.position = Position()
            self.sequence = None if self.showing in FOLLOWS else Sequence(self.showing, self.cfg[self.showing], common=args[1])
            self._slowest = 0.0
            self.shared.put(late=0, shown=0, units=0)
        elif name == "blank":
            self._blank()
        return True

    def _move(self, screen: dict, try_on: bool) -> None:
        """To another screen of the computer."""
        self._blank()
        self.cfg["screen"].update(screen)
        self.try_on = try_on
        self.labels.pop("vr_screen", None)
        if "vr_screen" in self.devices:
            self.devices.pop("vr_screen").close()
        self.open()

    def _try_screen(self) -> None:
        screen = drivers.load("vr_screen", "displays" if self.cfg["screen"]["shape"] == "flat" else "projector")(self.cfg)
        screen.strict = False
        try:
            self.labels["vr_screen"] = f"{screen.open()}, to try it"
        except Exception:
            screen.close()
            raise
        self.devices["vr_screen"] = screen

    def _blank(self):
        self.showing, self.sequence = "", None
        self.shared.put(on=0, showing=0)
        if "vr_marker" in self.devices:
            self._mark([0.0] * len(self.cfg["marker"]["lines"]))

    def _mark(self, volts):
        if volts:
            self.devices["vr_marker"].write(volts)

    # ------------------------------------------------------------------ the loop
    def loop(self) -> None:
        self.open()
        last, running = time.perf_counter(), True
        while running:
            try:
                while running:
                    running = self._command(*self.commands.get(block="vr_screen" not in self.devices))
            except queue.Empty:
                pass
            if not running or "vr_screen" not in self.devices:
                continue
            last = self._picture(last)

    def _picture(self, last: float) -> float:
        """Show one. Returns the time when it was taken."""
        screen = self.devices["vr_screen"]
        due = last + screen.period_s
        wait = due - float(self.cfg["screen"]["margin_ms"]) / 1000 - time.perf_counter()
        if wait > 0:
            time.sleep(wait)
        began, showing = time.perf_counter(), self.showing
        try:
            what, marks = self._what(began)
        except Exception as error:  # the board: the picture stops, and says so
            self._stopped(error)
            what, marks = {"scene": GREY, "blank": float(self.cfg["screen"]["background"]) / 255}, None
        picture = {**screen_picture(self.cfg), **what}
        screen.show(picture)
        now = time.perf_counter()
        if not screen.waits:
            if now < due:
                time.sleep(due - now)
            now = max(due, time.perf_counter())
        if marks is not None:
            try:
                self._mark(marks)
            except Exception as error:
                self._stopped(error)
        self._count(now, now - last, screen.period_s, now - began, showing)
        self.values.put(picture)
        return now

    def _what(self, now) -> tuple[dict, list | None]:
        """Values for the shader, and the voltages of the marker lines if they change with this picture."""
        if self.showing in FOLLOWS:
            volts, stripes = self.devices["vr_position"].read(), self.showing == "stripes"
            gain = {"units_per_volt": self.cfg["stripes"]["cm_per_volt"]} if stripes else {}
            units = self.position(volts, {**self.cfg["position"], **gain})
            self.shared.put(units=units, volts=volts, spread_v=self.position.spread(now, volts))
            return stripes_picture(self.cfg["stripes"], units) if stripes else tunnel_picture(self.cfg["tunnel"], units), None
        if self.sequence is not None:
            s = self.sequence
            marks = s.volts(len(self.cfg["marker"]["lines"])) if s(now) else None
            self.shared.put(shown=s.shown, on=s.on, condition=s.index)
            if marks is not None and s.on:
                self.events.put(("log", f"{'Patch' if s.kind == 'patches' else 'Grating'} {s.shown}: {s.cfg['conditions'][s.index]}", "SHOWN"))
            return s.picture(now), marks
        return {"scene": GREY, "blank": float(self.cfg["screen"]["background"]) / 255}, None

    def _stopped(self, error):
        self.showing, self.sequence = "", None
        self.shared.put(on=0, showing=0)
        self.events.put(("stopped", str(error) or type(error).__name__))

    def _count(self, now, took, period, delay, showing):
        n = self.shared.get()
        late = max(0, round(took / period) - 1) if showing and showing == self.showing and n["showing"] else 0
        rate = 1 / took if took > 0 else 0.0
        if late:
            self.events.put(("late", late))
        self._slowest = max(self._slowest, 1000 * delay) if showing else 0.0
        self.shared.put(pictures=n["pictures"] + 1, late=n["late"] + late, slowest_ms=self._slowest, showing=bool(self.showing),
                        rate_hz=rate if not n["rate_hz"] else 0.95 * n["rate_hz"] + 0.05 * rate)
