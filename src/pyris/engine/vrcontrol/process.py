"""The VR controller in a process of its own: as a program, as a page, and for each of several setups on one computer.

    window <-> VRControlProcess  ==pipe==  [process: VRControlEngine] -> ball, outputs, file for the recorder

What one controller does, or a crash of it, cannot reach the others; and neither the window nor another program part shares
Python with the loop that sets the outputs. For the window it is like the engine itself (engine.py): the same commands and the
same values to read. The values are those of the last message from the process, EVERY_S old at most.

If the window's program ends without a word, the process sees it and sets its outputs to 0 V.
"""

from __future__ import annotations

import copy
import itertools
import multiprocessing as mp
import threading
from types import SimpleNamespace

from .. import journal
from ..journal import commands
from ..shutdown import DONE, UNUSED, Checklist, NotUsed, end_process, wait_for
from ..workers import _high_priority, _short_sleeps
from . import calibration
from .engine import VRControlEngine

EVERY_S = 0.03
LIVE = ("feedback", "perturbation", "flow_gain", "playback")  # sections that count at once; the others need a restart
VALUES = ("ball_label", "outputs_label", "device_error", "starting", "mode", "number", "perturbations", "flow_gain", "motion", "speed", "calibration",
          "progress", "slowest_ms", "playback_file")
CRASHED = "The process of this VR controller has ended. Its outputs may have kept their last voltage: check that the virtual reality " \
          "stands still. Connect all on its Devices page starts it again."


# ---------------------------------------------------------------------- in the process
class _Server:
    def __init__(self, cfg: dict, pipe):
        self.engine, self.pipe = VRControlEngine(cfg), pipe
        self._sending = threading.Lock()  # one message at a time, and each has all that is new
        self._logged = self._rows = 0
        self._loaded: dict = {}  # number: a recording that was read for play()
        self._over = threading.Event()

    def _news(self) -> dict:
        e = self.engine
        out = {name: getattr(e, name) for name in VALUES}
        out["ball"], out["outputs"] = _about(e.ball), _about(e.outputs)
        out["turned"] = (e.turned.forward, e.turned.rotation, e.turned.largest, e.turned.per_s)
        out["log"] = e.log[self._logged:]
        self._logged += len(out["log"])
        self._rows, out["rows"] = e.rows_since(self._rows)
        return out

    def _send(self, answer=None) -> None:
        with self._sending:
            self.pipe.send((self._news(), answer))

    def _tell(self):
        while not self._over.wait(EVERY_S):
            try:
                self._send()
            except OSError:
                return  # the window's program is gone: serve() ends too

    def _answer(self, number, name, args) -> None:
        try:
            value, error = getattr(self, f"_{name}")(number, *args) if hasattr(self, f"_{name}") else getattr(self.engine, name)(*args), None
        except Exception as problem:
            value, error = None, (isinstance(problem, ValueError), str(problem) or type(problem).__name__)
        self._send((number, value, error))

    def _load_playback(self, number, file=None):
        self._loaded = {number: self.engine.load_playback(file)}  # only the newest is kept
        return number

    def _play(self, _, which):
        if which not in self._loaded:
            raise RuntimeError("Another recording was read meanwhile. Arm the playback again.")
        self.engine.play(self._loaded.pop(which))

    def _shutdown(self, _):
        return [(i.name, i.text, i.state) for i in self.engine.shutdown().items]

    def serve(self) -> None:
        threading.Thread(target=self._tell, name="values for the window", daemon=True).start()
        try:
            while True:
                number, name, args = self.pipe.recv()
                if name == "settings":
                    for section, values in args[0].items():
                        self.engine.cfg[section].update(values)
                elif name == "load_playback":  # takes a while from a slow drive; a stop must not wait for it
                    threading.Thread(target=self._answer, args=(number, name, args), name="read the recording", daemon=True).start()
                else:
                    self._answer(number, name, args)
                    if name == "shutdown":
                        return
        except (EOFError, OSError, KeyboardInterrupt):
            pass
        finally:
            self._over.set()
            self.engine.shutdown()  # does nothing the second time


def _about(device):
    return None if device is None else {k: getattr(device, k) for k in ("driver", "title", "label", "simulated", "LARGEST") if hasattr(device, k)}


def _run(cfg: dict, pipe) -> None:
    _high_priority()  # the outputs are control signals
    _short_sleeps(True)  # else NI-VISA hands over the reports of the ball in lots, and the outputs stand still for 10 ms each time
    try:
        _Server(cfg, pipe).serve()
    finally:
        _short_sleeps(False)


# ---------------------------------------------------------------------- in the program with the window
@commands(but=("wait_ready",))
class VRControlProcess(VRControlEngine):
    """All that reads is that of VRControlEngine; what does something is told to the process."""

    TIMEOUT_S = 30.0  # a stop may wait 10 s for the board

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self._begin_values()
        self._numbers = itertools.count(1)
        self._waiting: dict = {}  # number of the command: {"done": Event, "answer": ...}
        self._sending = threading.Lock()
        self._closing = False
        self._last: list | None = None  # what came out when the process closed its devices
        self._no_answer = ""  # why nothing came out
        self._start_process()

    def _start_process(self) -> None:
        self.ended = self._closed = False  # _closed: it has closed its devices, as it was told
        ctx = mp.get_context("spawn")
        self._pipe, theirs = ctx.Pipe()
        self._sent = self._live_settings()
        self.process = ctx.Process(target=_run, args=(copy.deepcopy(self.cfg), theirs), name="pyRIS VR controller", daemon=True)
        self.process.start()
        theirs.close()  # so that the end of the process is seen here
        self._listener = threading.Thread(target=self._listen, name="VR controller: values", daemon=True)
        self._listener.start()

    # ------------------------------------------------------------------ messages
    def _live_settings(self) -> dict:
        return copy.deepcopy({k: self.cfg[k] for k in LIVE})

    def _send_settings(self) -> None:
        """The window writes into the settings; what has changed goes to the process. _sending is held."""
        now = self._live_settings()
        if now != self._sent:
            self._pipe.send((0, "settings", (now,)))
            self._sent = now

    def _listen(self):
        try:
            while True:
                if self._pipe.poll(EVERY_S / 2):
                    news, answer = self._pipe.recv()
                    self._take(news)
                    if answer and (asked := self._waiting.pop(answer[0], None)):
                        asked["answer"] = answer[1:]
                        self._closed = asked["name"] == "shutdown"
                        asked["done"].set()
                if not self._closing:
                    with self._sending:
                        self._send_settings()
        except (EOFError, OSError):
            pass
        self.mode, self.number, self.motion, self.speed, self.starting = "", 0, (0.0, 0.0), (0.0, 0.0), False
        if not self._closed:
            self.ball = self.outputs = None
            self.device_error = CRASHED
            self._msg(CRASHED, "ERROR")
        self.ended = True
        for number in list(self._waiting):
            self._waiting.pop(number)["done"].set()

    def _take(self, news: dict) -> None:
        for name in VALUES:
            setattr(self, name, news[name])
        self.ball, self.outputs = (SimpleNamespace(**d) if d else None for d in (news["ball"], news["outputs"]))
        t = calibration.Turned()
        t.forward, t.rotation, t.largest, t.per_s = news["turned"]
        self.turned = t
        for when, level, text in news["log"]:
            self.log.append((when, level, text))
            journal.message(self, text, level)
        with self._lock:
            for row in news["rows"]:
                self._ring[self._at % len(self._ring)] = row
                self._at += 1

    def _ask(self, name: str, *args):
        """Have the process do it. Its answer or its error; the values here are then those after it."""
        if self.ended:
            raise RuntimeError(CRASHED)
        number, asked = next(self._numbers), {"name": name, "done": threading.Event(), "answer": None}
        self._waiting[number] = asked
        try:
            with self._sending:
                self._send_settings()
                self._pipe.send((number, name, args))
        except OSError:
            self._waiting.pop(number, None)
            raise RuntimeError(CRASHED) from None
        # reading a recording takes as long as it takes, closing as long as its own waits
        patience = {"load_playback": None, "shutdown": 2 * self.TIMEOUT_S}.get(name, self.TIMEOUT_S)
        while not asked["done"].wait(0.2 if patience is None else patience) and patience is None and not self.ended:
            pass
        if not asked["done"].is_set() and not self.ended:
            self._waiting.pop(number, None)
            raise RuntimeError("The process of this VR controller does not answer. Check that the virtual reality stands still.")
        if asked["answer"] is None:
            raise RuntimeError(CRASHED)
        value, error = asked["answer"]
        if error:
            raise (ValueError if error[0] else RuntimeError)(error[1])
        return value

    # ------------------------------------------------------------------ commands
    def wait_ready(self, timeout: float = 30) -> None:
        wait_for(lambda: not self.starting, timeout)
        if self.starting or self.device_error:
            raise RuntimeError(self.device_error or "The devices do not answer.")

    def connect(self) -> None:
        """Try again to open what is missing. A process that has ended is started again."""
        if not self.ended:
            self._ask("connect")
        elif not self._closing:
            self.starting, self.device_error = True, ""
            self._pipe.close()
            self._start_process()

    def start(self) -> None:
        self._ask("start")

    def load_playback(self, file=None):
        return self._ask("load_playback", None if file is None else str(file))

    def play(self, loaded) -> None:
        self._ask("play", loaded)

    def start_calibration(self) -> None:
        self._ask("start_calibration")

    def calibrate(self, forward: list, rotation: list, diameter_cm: float) -> calibration.BallCalibration:
        return self._ask("calibrate", forward, rotation, diameter_cm)

    def stop(self) -> None:
        if not self.ended:  # after its end the log says what to check
            self._ask("stop")

    def shutdown(self, checklist: Checklist | None = None) -> Checklist:
        """The outputs are at 0 V, the devices closed and the process ended when this returns."""
        c = checklist if checklist is not None else Checklist()
        if not self._closing:
            self._end_startup()
            self._closing = True
            names = ("Outputs", "Settings for the recorder", "Sensor", "Board")
            c.work(*((name, lambda item: self._came_out(item.name)) for name in names), ("Process", self._end_process))
            for item in c.failed:
                self._msg(f"Closing, {item.name}: {item.text}", "ERROR")
        return c

    def _came_out(self, name: str) -> str:
        if self._no_answer:  # one that hangs is waited for once, not for each line of the checklist
            raise RuntimeError(self._no_answer)
        if self._last is None:
            try:
                self._last = self._ask("shutdown")
            except RuntimeError as error:
                self._no_answer = str(error)
                raise
        text, state = next((text, state) for n, text, state in self._last if n == name)
        if state == UNUSED:
            raise NotUsed(text)
        if state != DONE:
            raise RuntimeError(text)
        return text

    def _end_process(self, item) -> str:
        by_itself = end_process(self.process, 20)
        self._listener.join(timeout=5)
        self._pipe.close()
        if not by_itself:
            raise RuntimeError("It had to be ended. Check that the virtual reality stands still.")
        return "Ended"
