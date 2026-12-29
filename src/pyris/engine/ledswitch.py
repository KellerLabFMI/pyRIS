"""LEDs of an imaging setup that are switched by the board of a Listener. No Qt.

For a Main whose own board has no clock for its digital lines (rig2-wf-1c): the camera runs at its own rate, and its exposure output goes to the
Listener's board, which switches the LEDs by itself, from one exposure to the next. No program and no network is between an exposure and its light.

  Main      board.leds_by: listener. LedLink asks before each run, and the camera starts only after the answer that the LEDs are armed.
  Listener  led_switch in its rig file. LedSwitchHost runs a process of its own beside the program, so that nothing of the recorder is in its way.

They talk through two small files beside the file with the running stack ID (current_stack_id_file), as linked.py does: <its name>_leds/asked.json
and answered.json. A slow or broken network can delay the start of a recording or a message, never a light:

  - Armed, the board goes on for as long as exposures come. It is not told anything during a recording.
  - Exposure 0 has the first LED, exposure 1 the second, and so on. The Main gives the frames to the channels by the same rule, with the image counter
    of the camera (exposure_log.EveryExposure). Nothing about it is sent during the recording.
  - The board also samples the exposure output and the lines of the LEDs (Watch). An exposure that was not seen, or a light that was not that of its
    channel, is told to the Main, which says so at once and writes it into the details of the recording. It stops nothing.
  - An LED that stays on goes off when no exposure has come for a while (Main crashed). LEDs in turn are dark without exposures anyway.
  - A request that is older than the program of the Listener is not carried out.
"""

from __future__ import annotations

import json
import math
import multiprocessing as mp
import os
import queue
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .config import resolve_path
from .device import Driver
from .savefile import read_bytes, write_bytes
from .timing import MAX_LEDS

LOOK_S = 0.1  # the files are looked at so often
BEAT_S = 1.0  # so often the Listener says that it is there
SILENT_S = 6.0  # without news for so long it is not
ARM_S = 10.0  # the answer to a request has to come within this time
DARK_S = 5.0  # an LED that stays on goes off when no exposure has come for so long
FIRST_S = 60.0  # and before the first one


# ------------------------------------------------------------------ what is asked for
@dataclass(frozen=True)
class Light:
    """What the LEDs do in one run. leds: their names, in the order of the exposures. Without delay and width the one LED stays on."""
    leds: tuple
    period_s: float  # from one exposure to the next, as the camera says
    delay_s: float = 0.0  # from the start of an exposure to the light
    width_s: float = 0.0

    @property
    def stays_on(self) -> bool:
        return self.width_s <= 0

    def problem(self) -> str:
        if not 1 <= len(self.leds) <= MAX_LEDS or len(set(self.leds)) < len(self.leds):
            return f"one or {MAX_LEDS} different LEDs are possible, not {len(self.leds)}."
        if self.stays_on and len(self.leds) > 1:
            return "only one LED can stay on."
        if not all(math.isfinite(v) and v >= 0 for v in (self.period_s, self.delay_s, self.width_s)) or self.period_s <= 0:
            return "the times are no numbers."
        if self.delay_s + self.width_s >= self.period_s:
            return "the light does not end before the next exposure."
        return ""


class Watch:
    """Was the light of every exposure that of its channel? From samples of the exposure output and of the lines of the LEDs.

    The exposures of the camera are counted by time: two periods between two edges mean that one was not seen. Exposure k belongs to channel
    k % n, whatever the board made of it."""

    def __init__(self, light: Light, rate: float):
        self.light, self.period = light, light.period_s * rate
        self.exposures = 0  # of the camera, seen or not, whose light is known
        self.unseen = self.extra = self.wrong = 0
        self.first_wrong: int | None = None
        self.seen = 0  # edges
        self._k = 0  # number of the exposure that is going on
        self._at: int | None = None  # its start
        self._lit: set = set()
        self._pos = 0
        self._last = None  # the last sample of each line

    def feed(self, exposing, lit) -> None:
        """exposing: n samples; lit: one row of n samples for each LED."""
        now = np.vstack([np.asarray(exposing, bool), np.asarray(lit, bool)])
        n = now.shape[1]
        if not n:
            return
        before = np.zeros((len(now), 1), bool) if self._last is None else self._last
        rises = np.diff(np.hstack([before, now]).astype(np.int8), axis=1) > 0
        events = [(int(i), row) for row in range(len(now)) for i in np.flatnonzero(rises[row])]
        for i, row in sorted(events):  # the exposure before a light at the same sample
            if row == 0:
                self._exposure(self._pos + i, now[1:, i])
            else:
                self._lit.add(row - 1)
        self._last, self._pos = now[:, -1:], self._pos + n

    def _exposure(self, t: int, lit_now) -> None:
        steps = 1
        if self._at is not None:
            dt = t - self._at
            if dt < 0.5 * self.period and self.seen > 1:
                self.extra += 1
                return
            steps = max(1, round(dt / self.period))
            if self.seen == 1 and abs(dt / self.period - steps) > 0.1:
                # the first edge came before the camera ran: no frame belongs to it, but the LEDs have counted it
                self.extra += 1
                self._k, steps = -1, 1
            else:
                self._judge(self._k)
                self.unseen += steps - 1
                if steps > 1:
                    self._count_wrong(self._k + 1, steps - 1)  # no light at all
            self._k += steps
        self.exposures = self._k
        self.seen += 1
        self._at = t
        self._lit = {j for j in range(len(self.light.leds)) if lit_now[j]} if self.light.stays_on else set()

    def _judge(self, k: int) -> None:
        if self._lit != {k % len(self.light.leds)}:
            self._count_wrong(k, 1)

    def _count_wrong(self, k: int, n: int) -> None:
        self.first_wrong = k if self.first_wrong is None else self.first_wrong
        self.wrong += n

    def report(self) -> dict:
        return {"exposures": self.exposures, "seen": self.seen, "unseen": self.unseen, "extra": self.extra, "wrong": self.wrong,
                "first_wrong": self.first_wrong}


def problems(report: dict) -> list[str]:
    """In words, from what Watch reports."""
    out = []
    if report.get("wrong"):
        out.append(f"{report['wrong']} exposures did not have the light of their channel, from exposure {report['first_wrong']} on (counted from 0, both "
                   "channels together): from there the channels can be exchanged or dark. The auxiliary recorder has the true signals")
    if report.get("unseen"):
        out.append(f"the Aux computer's board did not see {report['unseen']} exposures. Check the cable of the exposure output")
    if report.get("extra"):
        out.append(f"{report['extra']} pulses on the Aux computer's exposure input were no exposures")
    if report.get("blind"):
        out.append(f"the light of the exposures was not checked to the end: {report['blind']}")
    return out


# ------------------------------------------------------------------ the board of the Listener
class LedSwitch(Driver):
    """Switches LEDs with the exposures of a camera, in hardware. For the drivers in drivers/led_switch/."""

    RATE = 20000.0  # samples per second of the lines that are watched

    def __init__(self, cfg: dict, **_):
        self.cfg = cfg
        self.lines = dict(cfg["led_switch"]["leds"])  # name of an LED: its output
        self.label = self.title
        self.watch: Watch | None = None
        self.blind = ""  # why the lines are not watched any more

    def open(self) -> str:
        """Find the board, all LEDs off. Returns its name."""
        raise NotImplementedError

    def start(self, light: Light) -> None:
        """Ready for the first exposure when this returns."""
        problem = light.problem()
        if unknown := [name for name in light.leds if name not in self.lines]:
            problem = f"{', '.join(unknown)} is not entered here (led_switch.leds has {', '.join(self.lines) or 'none'})."
        if problem:
            raise ValueError(problem)
        self.off()
        self.watch, self.blind = Watch(light, self.RATE), ""
        self._start(light)

    def look(self) -> None:
        """Look at the samples since the last call. An error here switches nothing: the lights do not need it."""
        if self.watch is None or self.blind:
            return
        try:
            got = self._samples()
            if got is not None:
                self.watch.feed(got[0], got[1:])
        except Exception as error:
            self.blind = str(error) or type(error).__name__

    def report(self) -> dict:
        return {**(self.watch.report() if self.watch else {}), "blind": self.blind}

    def off(self) -> None:
        """All LEDs off, at once."""
        raise NotImplementedError

    def close(self) -> None:
        self.off()

    def _start(self, light: Light) -> None:
        raise NotImplementedError

    def _samples(self):
        """New samples: a row for the exposure output, then one for each LED of the run. None: nothing new."""
        raise NotImplementedError


# ------------------------------------------------------------------ messages
def letters(cfg: dict) -> Path | None:
    """The folder with the two files. None: there is no common folder."""
    name = str(cfg.get("current_stack_id_file") or "").strip()
    if not name:
        return None
    file = resolve_path(cfg, name)
    return file.with_name(f"{file.stem}_leds")


class Mailbox:
    """Writes one file and reads another, in a thread of its own: a server that is gone can hold it for minutes, and nobody waits for it."""

    def __init__(self, folder: Path, own: str, other: str):
        self.folder, self.own, self.other = Path(folder), own, other
        self.heard: dict | None = None
        self.heard_at = float("-inf")  # when it was new
        self.looked = False  # the other file was looked for at least once
        self.error = ""
        self._say = self._said = None
        self._end, self._wake = threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._run, name="LED messages", daemon=True)
        self._thread.start()

    def tell(self, message: dict) -> None:
        self._say = message
        self._wake.set()

    def close(self) -> None:
        self._end.set()
        self._wake.set()
        self._thread.join(2)

    def _run(self) -> None:
        while True:
            self._wake.wait(LOOK_S)
            self._wake.clear()
            last = self._end.is_set()
            try:
                say = self._say
                if say is not self._said:
                    if not self.folder.parent.is_dir():
                        raise FileNotFoundError(f"{self.folder.parent} cannot be reached")
                    write_bytes(self.folder / self.own, json.dumps(say).encode())
                    self._said = say
                if not last:
                    self._read()
                self.error = ""
            except (OSError, ValueError) as error:
                self.error = str(error)
            if last:
                return

    def _read(self) -> None:
        try:
            told = json.loads(read_bytes(self.folder / self.other).decode())
        except FileNotFoundError:
            told = None
        if told is not None and told != self.heard:
            self.heard, self.heard_at = told, time.monotonic()
        self.looked = True


# ------------------------------------------------------------------ the Main
@dataclass
class LedLink:
    """The Main's side. Every call returns at once."""
    cfg: dict
    token: str = ""
    light: Light | None = None
    _box: Mailbox | None = field(default=None, repr=False)
    _n: int = 0
    _asked: float = 0.0

    def __post_init__(self):
        folder = letters(self.cfg)
        if folder is not None:
            self._box = Mailbox(folder, "asked.json", "answered.json")

    def not_ready(self) -> str:
        """Why no recording can start, or an empty text."""
        if self._box is None:
            return "The LEDs are switched by the Aux computer, but no common folder is set for the two computers (Settings, Main and Aux)."
        told = self._box.heard
        if told is None or time.monotonic() - self._box.heard_at > SILENT_S:
            return ("The LEDs are switched by the Aux computer, and it does not answer. Start pyRIS there with hardware, and check that both computers reach "
                    f"the common folder{f' ({self._box.error})' if self._box.error else ''}.")
        if told.get("state") == "failed" and not told.get("token"):
            return f"The LEDs are switched by the Aux computer, whose board is not ready: {told.get('why')}"
        if missing := [x["name"] for x in self.cfg["leds"] if x["name"] not in (told.get("leds") or ())]:
            return f"The Aux computer does not know {', '.join(missing)}: enter the output there (led_switch.leds in its rig file)."
        return ""

    def ask(self, light: Light) -> None:
        self._n += 1
        self.token, self.light, self._asked = f"{os.getpid()}-{time.time():.3f}-{self._n}", light, time.monotonic()
        self._box.tell({"token": self.token, "leds": list(light.leds), "period_s": light.period_s, "delay_s": light.delay_s, "width_s": light.width_s})

    def _answer(self) -> dict:
        told = self._box.heard if self._box is not None else None
        return told if told and self.token and told.get("token") == self.token else {}

    def armed(self) -> bool:
        """The LEDs wait for the first exposure. RuntimeError if they will not."""
        told = self._answer()
        if told.get("state") == "failed":
            raise RuntimeError(f"The Aux computer could not get the LEDs ready: {told.get('why')}")
        if told.get("state") == "armed":
            return True
        if time.monotonic() - self._asked > ARM_S:
            raise RuntimeError(self.not_ready() or "The Aux computer did not get the LEDs ready in time. Start again.")
        return False

    def report(self) -> dict:
        """What the Listener has seen of the run asked for last."""
        return dict(self._answer().get("report") or {})

    def lost(self) -> str:
        """During a run: why the LEDs may be off, or an empty text. Silence alone is none: the board needs no messages."""
        told = self._box.heard if self._box is not None else None
        if self.light is None or not told:
            return ""
        if told.get("token") != self.token:
            return "the Aux computer's program was restarted, so the LEDs are off"
        return f"the LEDs are off: {told.get('why')}" if told.get("state") in ("failed", "off") else ""

    def off(self) -> None:
        """The run is over. The report stays."""
        if self._box is not None and self.light is not None:
            self.light = None
            self._box.tell({"token": self.token, "off": True})

    def ended(self) -> bool:
        """The Listener has told all it knows about the run."""
        return self._answer().get("state") == "off"

    def close(self) -> None:
        self.off()
        if self._box is not None:
            self._box.close()


class NoLink:
    """With simulated devices: the simulated board of the Main lights the LEDs, and the Listener is not needed."""
    token, light = "simulated", None

    def not_ready(self):
        return ""

    def ask(self, light):
        if problem := light.problem():
            raise ValueError(problem)

    def armed(self):
        return True

    def report(self):
        return {}

    def lost(self):
        return ""

    def off(self): ...

    def ended(self):
        return True

    def close(self): ...


# ------------------------------------------------------------------ the Listener
class Switcher:
    """The Listener's side, without its process: step() again and again."""

    def __init__(self, cfg: dict, say=lambda kind, text: None):
        from ..drivers import connect
        self.say = say
        self.box = Mailbox(letters(cfg), "answered.json", "asked.json")
        self.device, self.token, self.state, self.why = None, "", "ready", ""
        self._first, self._beat, self._told_at, self._told = True, 0, float("-inf"), None
        self._seen, self._seen_at = 0, 0.0
        self.names = list(cfg["led_switch"]["leds"])
        try:
            self.device, label, _ = connect(cfg, "led_switch")
            say("opened", f"{label} switches the LEDs of the Main: {', '.join(self.names)}.")
        except Exception as error:
            self.state, self.why = "failed", str(error) or type(error).__name__
            say("failed", f"The LEDs of the Main cannot be switched: {self.why}")

    def step(self) -> None:
        if self.box.looked:
            asked = self.box.heard
            if self._first:  # from before this program: nothing is switched on for it
                self._first = False
                self._old = (asked or {}).get("token")
            elif asked and self.device is not None and asked.get("token") != self._old:
                self._do(asked)
        if self.state == "armed":
            self.device.look()
            self._in_use()
        report = self.device.report() if self.device is not None else {}
        now, told = time.monotonic(), (self.token, self.state, self.why, bool(report.get("wrong") or report.get("unseen") or report.get("extra")))
        if told != self._told or now - self._told_at > BEAT_S:
            self._beat += 1
            self._told, self._told_at = told, now
            self.box.tell({"count": f"{os.getpid()}-{self._beat}", "token": self.token, "state": self.state, "why": self.why, "leds": self.names, "report": report})

    def _do(self, asked: dict) -> None:
        if asked.get("off"):
            if self.token == asked["token"] and self.state == "armed":
                self.device.look()
                self._off("the Main has ended the recording")
            return
        if asked["token"] == self.token:
            return
        self.token = asked["token"]
        try:
            light = Light(tuple(map(str, asked["leds"])), float(asked["period_s"]), float(asked["delay_s"]), float(asked["width_s"]))
            self.device.start(light)
        except Exception as error:
            self.state, self.why = "failed", str(error) or type(error).__name__
            try:
                self.device.off()
            except Exception as again:
                self.why += f" The LEDs may be on: {again}"
            self.say("failed", f"The LEDs of the Main could not be made ready: {self.why}")
            return
        self.state, self.why, self._seen, self._seen_at = "armed", "", 0, time.monotonic()
        self.say("armed", f"{' and '.join(light.leds)} {'on' if light.stays_on else 'in turn' if len(light.leds) > 1 else 'with every exposure'}, for the Main.")

    def _in_use(self) -> None:
        """An LED that stays on does not stay on for a Main that is gone. Only what the board has seen counts, not the network."""
        if not self.device.watch.light.stays_on or self.device.blind:
            return
        now, seen = time.monotonic(), self.device.watch.seen
        if seen != self._seen:
            self._seen, self._seen_at = seen, now
        elif now - self._seen_at > (max(DARK_S, 5 * self.device.watch.light.period_s) if seen else FIRST_S):
            self._off("no exposures came any more" if seen else "no exposure came")

    def _off(self, why: str) -> None:
        self.state, self.why = "off", why
        try:
            self.device.off()
        except Exception as error:
            self.state, self.why = "failed", f"the LEDs could not be switched off: {error}"
            self.say("failed", f"The LEDs of the Main could not be switched off: {error}. Switch them off by hand.")
            return
        self.say("off", f"LEDs off: {why}.")

    def close(self) -> str:
        problem = ""
        if self.device is not None:
            try:
                self.device.close()
            except Exception as error:
                problem = str(error) or type(error).__name__
        self.box.tell({"count": f"{os.getpid()}-end", "token": self.token, "state": "failed", "why": "pyRIS was closed on the Aux computer.", "leds": self.names,
                       "report": self.device.report() if self.device is not None else {}})
        self.box.close()
        return problem


def switch_worker(cfg: dict, commands, status) -> None:
    """In a process of its own: the recorder beside it can neither slow it down nor take it with it."""
    from .workers import _high_priority, _program_gone
    _high_priority()
    switcher = Switcher(cfg, lambda kind, text: status.put((kind, text)))
    while not _program_gone():
        try:
            commands.get(timeout=0.02)
            break
        except queue.Empty:
            pass
        try:
            switcher.step()
        except Exception as error:  # of a message: the lights go on
            status.put(("error", f"Messages about the LEDs of the Main: {error}"))
            time.sleep(1)
    problem = switcher.close()
    if _program_gone():
        status.cancel_join_thread()
    elif problem:
        status.put(("failed", f"The LEDs of the Main could not be switched off: {problem}. Switch them off by hand."))


def switches(cfg: dict) -> bool:
    """This computer switches the LEDs of a Main. Not with simulated devices: a Main of the lab must never take one for real."""
    return not cfg.get("_simulate") and (cfg.get("hardware") or {}).get("led_switch", "none") not in ("none", "simulated")


class LedSwitchHost:
    """For the window of the Listener: starts the process and passes on what it says."""

    def __init__(self, cfg: dict, tell):
        """tell(text, level)"""
        self.tell, self.process = tell, None
        self.busy = False  # LEDs are on, or wait for the camera
        if letters(cfg) is None:
            tell("The LEDs of the Main cannot be switched: no common folder is set (Settings, Main and Aux).", "ERROR")
            return
        ctx = mp.get_context("spawn")
        self.commands, self.status = ctx.Queue(), ctx.Queue()
        self.process = ctx.Process(target=switch_worker, name="pyris-leds", daemon=True, args=({k: v for k, v in cfg.items() if k != "_pending"}, self.commands, self.status))
        self.process.start()

    def _pass_on(self) -> None:
        while True:
            try:
                kind, text = self.status.get_nowait()
            except queue.Empty:
                return
            self.busy = kind == "armed" or self.busy and kind not in ("off", "failed")
            self.tell(text, "ERROR" if kind in ("failed", "error") else "INFO")

    def poll(self) -> None:
        if self.process is None:
            return
        self._pass_on()
        if not self.process.is_alive():
            self.process = None
            self._pass_on()  # what it said last
            self.tell("The process that switches the LEDs of the Main has ended: check that they are off, then restart pyRIS here.", "ERROR")

    def close(self) -> None:
        process, self.process = self.process, None
        if process is not None:
            self.commands.put("end")
            process.join(10)
            if process.is_alive():
                process.terminate()
                self.tell("The process that switches the LEDs of the Main did not answer and was ended: check that they are off.", "ERROR")
            self._pass_on()  # it may say at the end that they could not be switched off
