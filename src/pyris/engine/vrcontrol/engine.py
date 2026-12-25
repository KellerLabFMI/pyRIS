"""The engine of the VR controller: the one object that the GUI (or a script) talks to. No Qt in here.

    ball -> [loop: signals.py] -> outputs -> computer of the virtual reality, and auxiliary recorder

Feedback: what the animal runs moves the virtual reality. Playback: the visual flow of an earlier recording is shown,
started by the trigger of the next recording, whatever the animal does; feedback goes on by itself afterwards. Nothing is
saved here. The auxiliary recorder records the signals, and gets the settings through status.py.

The time of a perturbation is that of this computer, as in LabVIEW, exact to some milliseconds. What counts is the recorded
signal.

Script use:
    eng = VRControlEngine(load_config("rigs/rig4-2p-aux/vrcontrol/rig.yaml")); eng.wait_ready()
    eng.start(); ...; eng.start_playback("S1-T123.lvd"); ...; eng.stop(); eng.shutdown()
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import numpy as np

from ... import drivers
from .. import journal
from ..config import resolve_path, save_session
from ..journal import commands
from ..shutdown import Checklist, NotUsed
from ..startup import StartsUp
from . import calibration, status
from .device import Outputs
from .settings import check
from .signals import HALTS, TIMER, Deglitch, FlowGain, Motion, Perturbations, advance, read_playback

SHOWN = ("running", "visual_flow", "rotation", "perturbation")
FEEDBACK = (*SHOWN, "gain")


@commands(but=("wait_ready", "latest", "rows_since"))
class VRControlEngine(StartsUp):
    WAIT_S = 0.004  # for the ball; a perturbation starts and ends at most this late while the ball is at rest
    SHOW_HZ = 100
    SHOWN_S = 60.0

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self._begin_values()
        self._halt = threading.Event()
        self._thread: threading.Thread | None = None
        self._told = None
        self._told_error = ""  # why the recorder does not get the settings
        self._not_zero = ""  # why the outputs may not be at 0 V
        self._end = threading.Event()
        self._teller = threading.Thread(target=self._tell_loop, name="settings for the recorder", daemon=True)
        self._opener = threading.Thread(target=self._open, name="open devices", daemon=True)
        self._opener.start()
        self._teller.start()

    def _begin_values(self) -> None:
        """What the window reads."""
        self.log: list[tuple] = []
        self.ball = self.outputs = None
        self.ball_label = self.outputs_label = ""
        self.device_error = ""
        self.starting = True
        self.mode = ""  # "" | feedback | armed | playback | calibration
        self.number = 0  # of the present perturbation
        self.perturbations = 0  # since the start of feedback
        self.flow_gain = 1.0  # the present factor of the visual flow
        self.motion = (0.0, 0.0)  # mean counts per report: forward, rotation
        self.speed = (0.0, 0.0)  # with a calibrated ball: cm/s forward, degrees/s
        self.calibration: calibration.BallCalibration | None = None
        self.turned = calibration.Turned()  # of the measurement that runs, or the last one
        self.progress = (0.0, 0.0)  # of the playback in s, and its length
        self.slowest_ms = 0.0  # from the ball's report until the outputs are set, since the start
        self.playback_file = ""
        self._lock = threading.Lock()
        self._ring = np.full((round(self.SHOW_HZ * self.SHOWN_S), 1 + len(SHOWN)), np.nan)
        self._at = 0

    # ------------------------------------------------------------------ state
    @property
    def state(self) -> str:
        """starting | idle | live"""
        return "live" if self.mode else "starting" if self.starting else "idle"

    @property
    def runs(self) -> bool:
        """The animal, over the last half second."""
        b = self.cfg["feedback"]
        if self.calibration:
            return abs(self.speed[0]) > float(b["running_threshold_cm_s"])
        return self.motion[0] > float(b["running_threshold"])

    def _msg(self, text: str, level: str = "INFO") -> None:
        self.log.append((time.strftime("%H:%M:%S"), level, str(text)))
        journal.message(self, text, level)

    def wait_ready(self, timeout: float = 30) -> None:
        self._opener.join(timeout)
        if self.device_error:
            raise RuntimeError(self.device_error)

    def _open(self):
        problems = []
        for kind, words in (("ball", "The sensor at the ball"), ("analog_out", "The board")):
            name = "outputs" if kind == "analog_out" else kind
            if getattr(self, name) is not None:
                continue
            try:
                device, label, _ = drivers.connect(self.cfg, kind)
                setattr(self, name, device)
                setattr(self, f"{name}_label", label)
                self._msg(f"{label} is connected.")
                if kind == "ball":
                    self._load_calibration()
            except Exception as error:
                problems.append(f"{words} cannot be used: {str(error) or type(error).__name__}")
                self._msg(problems[-1], "ERROR")
        self.device_error = " ".join(problems)
        self.starting = False

    def _calibration_file(self) -> Path:
        """A simulated ball has a file of its own, so that it never takes the place of a real calibration."""
        return status.file_for(resolve_path(self.cfg, self.cfg["ball"]["calibration_file"]), self.ball.simulated)

    def _load_calibration(self) -> None:
        try:
            self.calibration = calibration.load(self._calibration_file(), calibration.sensor_of(self.cfg, self.ball.driver))
        except ValueError as error:
            self.calibration = None
            self._msg(str(error), "WARNING")

    def connect(self) -> None:
        """Try again to open what is missing."""
        if self.device_error and not self.starting:
            self.starting = True
            self._opener = threading.Thread(target=self._open, name="open devices", daemon=True)
            self._opener.start()

    # ------------------------------------------------------------------ commands
    def start(self) -> None:
        """Feedback. ValueError or RuntimeError if that is not possible."""
        self._ready()
        self._run("feedback")

    def start_playback(self, file=None) -> None:
        """Get a recording ready; it is played when the trigger comes. Ends a running feedback."""
        self.play(self.load_playback(file))

    def load_playback(self, file=None) -> tuple:
        """What play() needs. Reading takes a while from a slow drive; a running feedback goes on meanwhile."""
        self._ready()
        p = self.cfg["playback"]
        file = str(file or p["file"]).strip()
        if not file:
            raise ValueError("Choose the recording to play.")
        path = resolve_path(self.cfg, file)
        if not path.is_file():
            raise ValueError(f"There is no file {path}.")
        c = p["channels"]
        played = [k for k in Outputs.PLAYED if k != "light_playback" or self.cfg["outputs"][k]]  # older recordings have no light
        volts, rate = read_playback(path, {k: c[k] for k in ("shutter", *played)})
        data = np.zeros((len(Outputs.PLAYED), volts.shape[1])), rate
        for k, row in zip(played, volts):
            data[0][Outputs.PLAYED.index(k)] = row
        p["file"] = file
        return data, str(path)

    def play(self, loaded: tuple) -> None:
        self._ready()
        self._run("armed", loaded)

    def start_calibration(self) -> None:
        """Count what the sensor reports while somebody turns the ball (`turned`), until stop(). The outputs stay at 0 V."""
        self._ready()
        self._run("calibration")

    def calibrate(self, forward: list, rotation: list, diameter_cm: float) -> calibration.BallCalibration:
        """Keep the result of these measurements (calibration.measure) for this setup, and use it from now on."""
        if self.mode:
            raise RuntimeError("Stop first.")
        made = calibration.calibration(forward, rotation, diameter_cm, calibration.sensor_of(self.cfg, self.ball.driver), self.calibration)
        calibration.save(self._calibration_file(), made)
        self.calibration = made
        self._msg(f"The ball is calibrated: {abs(made.cm_per_count):.4g} cm per count.")
        return made

    def _ready(self):
        if self.starting:
            raise RuntimeError("The devices are not connected yet.")
        if self.ball is None or self.outputs is None:
            raise RuntimeError(self.device_error)
        check(self.cfg)

    def _run(self, mode, playback=None):
        self.stop()
        self._halt = threading.Event()
        self.mode = mode
        if mode == "calibration":
            self.turned = calibration.Turned()
        self._thread = threading.Thread(target=self._loop, args=(self._halt, playback), name="VR controller", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """All signals to 0 V. Returns when that is done."""
        self._halt.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
            if self._thread.is_alive():
                raise RuntimeError("The controller does not stop. Is the board or the sensor still connected?")

    def make_safe(self) -> None:
        """stop() has set all outputs to 0 V."""

    def save_settings(self) -> None:
        save_session(self.cfg)

    def _startup_steps(self) -> list:
        return [("Sensor", self._start_ball), ("Board", self._start_outputs)]

    def _start_ball(self, item) -> str:
        return f"{self._opened('ball', 'The sensor does not answer.')}: connected"

    def _start_outputs(self, item) -> str:
        """Its driver sets all outputs to 0 V when it opens, and does not open if that fails."""
        return f"{self._opened('outputs', 'The board does not answer. Check that the virtual reality stands still.')}: outputs at 0 V"

    def _opened(self, name: str, late: str) -> str:
        """Its label, once it is there."""
        self._await(lambda: not self.starting, self.READY_S, late)
        if getattr(self, name) is None:
            raise RuntimeError(f"Not connected. {self.device_error}")
        return getattr(self, f"{name}_label")

    def shutdown(self, checklist: Checklist | None = None) -> Checklist:
        """The outputs are at 0 V and the devices closed when this returns. Step by step, see ../shutdown.py."""
        c = checklist if checklist is not None else Checklist()
        if not self._end.is_set():
            self._end_startup()
            c.work(("Outputs", self._end_outputs), ("Settings for the recorder", self._end_teller),
                   ("Sensor", lambda item: self._end_device("ball")), ("Board", lambda item: self._end_device("outputs")))
            for item in c.failed:
                self._msg(f"Closing, {item.name}: {item.text}", "ERROR")
        return c

    def _end_outputs(self, item) -> str:
        self._opener.join(timeout=20)
        ran = bool(self.mode)
        self.stop()
        if self.outputs is None:
            raise NotUsed("The board was not connected")
        if self._not_zero:
            raise RuntimeError(f"They could not be set to 0 V: {self._not_zero}. Check the virtual reality before the next start.")
        return "Stopped, at 0 V" if ran else "At 0 V"

    def _end_teller(self, item) -> str:
        self._end.set()
        self._teller.join(timeout=10)
        if self._teller.is_alive() or self._told_error:
            raise RuntimeError(f"The recorder was not told that the controller has ended: {self._told_error or 'still busy'}")
        return "Told that the controller has ended"

    def _end_device(self, name) -> str:
        device = getattr(self, name)
        if device is None:
            raise NotUsed("Was not connected")
        device.close()
        return "Closed"

    # ------------------------------------------------------------------ the loop
    def _loop(self, halt, playback):
        try:
            self.slowest_ms = 0.0
            if self.mode == "calibration":
                self._count(halt)
                return
            if playback:
                self._play(halt, *playback)
            if not halt.is_set():
                self._feedback(halt)
        except Exception as error:  # a sensor or board that is gone; the mouse sees that nothing moves any more
            self._msg(f"The VR controller has stopped: {str(error) or type(error).__name__}", "ERROR")
        finally:
            try:
                self.outputs.end()
                self._not_zero = ""
            except Exception as error:
                self._not_zero = str(error) or type(error).__name__
                self._msg(f"The outputs could not be set to 0 V: {error}", "ERROR")
            self.mode, self.number, self.motion, self.speed, self.flow_gain = "", 0, (0.0, 0.0), (0.0, 0.0), 1.0

    def _count(self, halt):
        self.ball.start()
        self._msg("Calibration of the ball: counting.")
        while not halt.is_set():
            reports, now = self.ball.read(self.WAIT_S), time.perf_counter()
            for forward, rotation in reports:
                self.turned.add(now, forward, rotation)

    def _filters(self) -> tuple:
        """For the reports of the ball: (forward, rotation) without glitches, their sizes, the speed as it was reported."""
        clean = (Deglitch(), Deglitch()) if self.ball.GLITCHES else (float, float)
        return clean, Motion(), Motion()

    def _moves(self, now, motion, raw) -> None:
        self.motion = motion.mean(now)
        c, per_s = self.calibration, raw.per_s(now)
        self.speed = (per_s[0] * c.cm_per_count, per_s[1] * c.deg_per_count) if c else (0.0, 0.0)

    def _read(self, clean, motion, raw) -> list[tuple[float, float]]:
        """Reports of the ball without glitches: (forward, rotation) in counts."""
        out = []
        for forward, rotation in self.ball.read(self.WAIT_S):
            if self.cfg["feedback"]["restrict_rotation"]:
                rotation = 0
            out.append((clean[0](forward), clean[1](rotation)))
            now = time.perf_counter()
            motion.add(now, *out[-1])
            raw.add(now, forward, rotation)
        return out

    def _feedback(self, halt):
        c = self.cfg
        out = dict.fromkeys(FEEDBACK, 0.0)
        out["gain"] = self.flow_gain = 1.0
        filters, pert, gain = self._filters(), Perturbations(), FlowGain()
        high = True  # the signal that starts perturbations: high from the beginning is no edge
        self.perturbations = 0
        self.outputs.begin(FEEDBACK)
        self.outputs.write(out)
        self.ball.start()
        self.mode = "feedback"
        self._msg("Feedback.")
        while not halt.is_set():
            reports = self._read(*filters)
            now = time.perf_counter()
            p, b, g = c["perturbation"], c["feedback"], c["flow_gain"]
            before, before_gain = self.number, self.flow_gain
            was, high = high, self.outputs.start_level() if p["on"] and p["started_by"] != TIMER else True
            if p["on"]:
                gate = self.outputs.gate() if p["external_gate"] else True
                self.number = pert(now, p, gate, high and not was)
                if high and not was and (before or not gate):
                    self._msg("A signal to start a perturbation did nothing: " + ("the one before still ran." if before else "the gate was closed."), "WARN")
                self.perturbations += bool(self.number) and not before
            elif before or pert.waiting:
                pert, self.number = Perturbations(), 0  # switched on again, it begins with a new interval
            if g["on"]:
                self.flow_gain = gain(now, g, hold=bool(self.number))
            elif before_gain != 1:
                gain, self.flow_gain = FlowGain(), 1.0
            left = float(p["flow_left"]) if self.number == HALTS else 1.0
            for forward, rotation in reports:
                out["running"] = advance(out["running"], forward, b["speed_gain"])
                out["visual_flow"] = advance(out["visual_flow"], forward, b["speed_gain"] * self.flow_gain * left)
                out["rotation"] = advance(out["rotation"], rotation, b["rotation_gain"] * left)
            out["perturbation"], out["gain"] = float(self.number), self.flow_gain
            if reports or self.number != before or self.flow_gain != before_gain:
                self.outputs.write(out)
                self.slowest_ms = max(self.slowest_ms, 1000 * (time.perf_counter() - now))
            self._moves(now, *filters[1:])
            self._show(now, out)

    def _play(self, halt, data, file):
        volts, rate = data
        running, filters = 0.0, self._filters()
        n = volts.shape[1]
        self.playback_file, self.progress = file, (0.0, n / rate)
        self.outputs.begin(("running",))
        self.outputs.write({"running": 0.0})
        self.outputs.arm(volts, rate)
        self.ball.start()
        self._msg(f"{Path(file).name} is ready and waits for the trigger.")
        rows = dict(zip(self.outputs.PLAYED, volts))
        look = 0.0
        done, i = False, 0
        while not halt.is_set() and not done:
            for forward, _ in self._read(*filters):
                running = advance(running, forward, self.cfg["feedback"]["speed_gain"])
                self.outputs.write({"running": running})
            now = time.perf_counter()
            if now >= look:
                look = now + 0.02
                i, done = self.outputs.played()
                self.progress = (i / rate, n / rate)
                if i and self.mode == "armed":
                    self.mode = "playback"
                    self._msg(f"{Path(file).name} is played.")
            self._moves(now, *filters[1:])
            k = min(max(i - 1, 0), n - 1)
            self._show(now, {"running": running, "visual_flow": rows["visual_flow"][k], "rotation": 0.0,
                             "perturbation": rows["perturbation"][k]})
        self._msg("The playback is complete." if done else "The playback was stopped.")
        self.outputs.end()

    # ------------------------------------------------------------------ display
    def _show(self, now, volts):
        with self._lock:
            last = self._ring[(self._at - 1) % len(self._ring), 0]
            if self._at and now - last < 1 / self.SHOW_HZ:
                return
            self._ring[self._at % len(self._ring)] = (now, *(volts[s] for s in SHOWN))
            self._at += 1

    def latest(self, seconds: float) -> tuple[np.ndarray, np.ndarray]:
        """(time in s, 0 is now; volts [samples x SHOWN]): a copy for the display."""
        now = time.perf_counter()
        with self._lock:
            n = min(self._at, len(self._ring))
            v = self._ring[(self._at - n + np.arange(n)) % len(self._ring)]
        v = v[v[:, 0] >= now - seconds]
        return v[:, 0] - now, v[:, 1:]

    def rows_since(self, at: int) -> tuple[int, np.ndarray]:
        """(where to go on next time, what _show() has added since `at`)"""
        with self._lock:
            n = min(self._at - at, len(self._ring))
            return self._at, self._ring[(self._at - n + np.arange(n)) % len(self._ring)]

    # ------------------------------------------------------------------ settings for the auxiliary recorder
    def _tell_loop(self):
        simulated = any(drivers.is_simulated(self.cfg, kind) for kind in ("ball", "analog_out"))
        file, last = status.file_for(resolve_path(self.cfg, self.cfg["vr_controller_file"]), simulated), 0.0
        while True:
            ended = self._end.wait(0.1)
            try:
                lines = status.ach_lines(self.cfg, self.mode or "stopped", self.playback_file, self.calibration)
                if ended or lines != self._told or time.monotonic() - last > status.FRESH_S / 5:
                    status.write(file, not ended, lines)
                    self._told, last, self._told_error = lines, time.monotonic(), ""
            except Exception as error:
                if str(error) != self._told_error:
                    self._told_error = str(error)
                    self._msg(f"The auxiliary recorder does not get the settings: {error}", "ERROR")
            if ended:
                return
