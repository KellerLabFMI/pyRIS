"""Engine of a fiber photometry setup: the widefield engine with one camera, whose image holds the ends of the fibers.

What comes on top:
  fibers      circular ROIs, in sensor pixels; their means come from the camera process with every frame (tap.py)
  fiber scan  the board steps the laser over a grid, one frame per point; gives the galvo voltages of every fiber (scan.py)
  protocol    laser pulses on chosen fibers, all timed by the board together with the camera triggers (stimulation.py)
  by hand     aim and laser light also while the live view runs

The frames are started by the board, or by the camera itself (board.frames_started_by: camera). A camera at its own rate exposes
without a pause, so there are no protocols then; the fiber scan waits at each point for a frame that began with the mirrors at rest.

The board switches the light with the laser's TTL line. The laser's power is set over USB, before each trial and never while
light can come out. If the laser does not confirm it in time, there is no more light in this recording; the recording goes on.
"""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from types import SimpleNamespace

import numpy as np

from . import fiber_sets, protocol as protocols, stimulation
from .. import journal
from ..config import pixel_bits
from ..engine import Engine
from ..files import recording_names
from ..galvo_steps import Steps
from ..journal import commands
from ..opto import PulseTable
from ..timing import build_schedule, full_roi, min_cycle_ticks
from ..waveforms import OutputLines, calibration_generator, steps_time
from ... import drivers
from .fiberfile import add_to_config_h5, now_text
from .scan import FiberScan, moved, result_for_config


@commands(but=("poll", "plan", "expand_opto", "light_state", "region", "in_image", "new_samples", "new_stim_events", "protocol_problems",
               "fibers_outside", "scan_moved", "trial_words", "fiber_volts", "aim_known"))
class FiberEngine(Engine):
    QUICK = True
    WATCH_S = 1.0  # the laser is asked for its state this often
    RECONNECT_S = 5.0
    LIVE_BUFFER_S = 0.3  # aiming by hand reaches the mirrors after this time
    EMISSION_S = 20.0  # an OBIS can take several seconds from the command to the light

    def __init__(self, cfg: dict):
        cfg["storage"].update(online_compression=False, record_nwb=False)  # its formats are not those of .wid
        cfg["raw_ending"] = ""  # TIFF stays TIFF
        self.fibers: list = []  # traces.Roi in sensor pixels
        self.fiber_set = ""  # the name that recordings get; it says if the set was changed
        self.rois_version = 0
        self.scan: FiberScan | None = None  # the last one, also while it runs
        self.scan_result: dict | None = None  # of the last complete one
        self.trial = None  # the trial that runs, protocol.Trial
        self.stim_error = ""  # why the stimulation of this recording has ended
        self.hand_laser = False  # laser light by hand
        self.hand_volts = tuple(float(v) for v in cfg["galvo"]["park_v"])
        self.laser_state = {"problem": "", "emission": False, "power_mw": 0.0, "answered": 0.0}
        self._run_plan = None  # (Protocol, Schedule, PulseTable) of the recording that is being started
        self._scan_problem = ""  # why the fiber scan has to end
        self._steps = None  # of a fiber scan with a camera at its own rate: the points, and where it is
        self._waiting_scan = None  # until when the emission must have come on
        self._samples, self._stim_events, self._stim_left = [], [], []
        self._watch_over = threading.Event()
        super().__init__(cfg)
        if cfg["fiber"]["set"]:
            try:
                self.load_fiber_set(cfg["fiber"]["set"])
            except (OSError, ValueError, KeyError) as error:
                self._msg(f"The fiber set {cfg['fiber']['set']} could not be loaded: {error}", "WARN")
        threading.Thread(target=self._watch_laser, name="laser", daemon=True).start()

    # ------------------------------------------------------------------ timing
    def plan(self, params=None):
        """Frame rate and exposure are both fixed: the frame must also hold the laser pulse. A camera at its own rate starts
        the next frame at once: there the rate follows from the exposure."""
        params = params or self.params()
        params = replace(params, mode="simultaneous", simultaneous_led="continuous", enforce="exposure")
        if self.camera_timed:
            return super().plan(params)
        rate = params.sample_rate_hz
        return build_schedule(params, self.sensor, max(1, round(params.exposure_s * rate)), max(1, round(rate / params.fps)))

    def start_full_frame(self):
        """Live view of the whole sensor, as fast as its readout allows."""
        params = replace(self.params(), roi=None, mode="simultaneous", simultaneous_led="continuous", enforce="exposure")
        if self.camera_timed:
            return self.start_live(params)
        need, _ = min_cycle_ticks(params, self.sensor, round(params.exposure_s * params.sample_rate_hz))
        return self.start_live(replace(params, fps=min(params.fps, params.sample_rate_hz / need)))

    def region(self, params=None) -> tuple[int, int, int]:
        """(x, y, binning) of the camera region, as in fiber_sets.py."""
        params = params or self.params()
        roi = params.roi or full_roi(self.sensor)
        return roi.x0, roi.y0, params.binning

    # ------------------------------------------------------------------ fibers
    def set_fibers(self, rois, set_name: str = "") -> None:
        """rois: in sensor pixels. set_name: the saved set that they are."""
        if self.state in ("recording", "calibrating"):
            raise RuntimeError("The fibers are fixed while a recording or a fiber scan runs.")
        self.fibers, self.fiber_set = [replace(r) for r in rois], set_name
        self.rois_version += 1
        self._samples.clear()
        if self.state == "live":
            self.cam_cmd[0].put(("rois", self.rois_version, self.in_image(self._live_params)))

    def in_image(self, params=None) -> list:
        """The fibers in pixels of the image."""
        return fiber_sets.to_image(self.fibers, self.region(params))

    def _folder(self, key):
        from ..config import resolve_path
        return resolve_path(self.cfg, self.cfg["fiber"][key])

    def load_fiber_set(self, name: str) -> None:
        self.set_fibers(fiber_sets.load_fiber_set(self._folder("sets_folder"), name, region=(0, 0, 1)), name)
        self.cfg["fiber"]["set"] = name

    def save_fiber_set(self, name: str) -> None:
        fiber_sets.save_fiber_set(self._folder("sets_folder"), name, self.fibers, region=(0, 0, 1))
        self.fiber_set = self.cfg["fiber"]["set"] = fiber_sets.check_name(name)

    def delete_fiber_set(self, name: str) -> None:
        fiber_sets.delete_fiber_set(self._folder("sets_folder"), name)
        if self.cfg["fiber"]["set"] == name:
            self.fiber_set = self.cfg["fiber"]["set"] = ""

    def color_fiber(self, number: int, color: str) -> None:
        """Only how it is drawn: nothing is measured anew."""
        self.fibers = [replace(r, color=color) if r.number == number else r for r in self.fibers]

    def fibers_outside(self) -> list[str]:
        """Names of the fibers that are not fully in the recorded region."""
        roi = self.params().roi or full_roi(self.sensor)
        return [r.name for r in self.fibers if r.x - r.radius < roi.x0 or r.y - r.radius < roi.y0
                or r.x + r.radius > roi.x0 + roi.width or r.y + r.radius > roi.y0 + roi.height]

    # ------------------------------------------------------------------ traces
    def new_samples(self):
        """(frame numbers, means (frames, fibers)) since the last call. Numbers count from 1 at each start of the camera."""
        got, self._samples = self._samples, []
        if not got:
            return np.zeros(0, dtype=int), np.zeros((0, len(self.fibers)))
        return np.concatenate([n for n, _ in got]), np.concatenate([m for _, m in got])

    def new_stim_events(self) -> list[tuple]:
        """(frame number, mW) of the stimulations that started since the last call."""
        got, self._stim_events = self._stim_events, []
        return got

    def _handle(self, src, kind, data) -> None:
        if kind == "traces":
            version, numbers, means = data
            if version != self.rois_version:
                return  # of the ROIs before a change
            if self.state == "calibrating":
                if self.camera_timed:
                    self._point_measured(numbers, means)
                    return
                for number, row in zip(numbers, means):  # frame 1 is the background, before the first point
                    self.scan.add(number - 2, [row[self._scan_columns]])
                return
            self._samples.append((numbers, means))
            while self._stim_left and self._stim_left[0][0] <= numbers[-1] and not self.stim_error:
                self._stim_events.append(self._stim_left.pop(0))
            return
        super()._handle(src, kind, data)
        if src == "board" and self._steps is not None:
            if kind == "static":
                self._at_point(data)
            elif kind == "error":
                self._scan_problem = str(data)
        if src == "board" and kind == "static" and self.state in ("idle", "starting"):  # the board tells it at the end of a run too
            self.hand_volts, self.hand_laser = tuple(data["galvo"]), bool(data["laser"])

    # ------------------------------------------------------------------ live view and recording
    def _job_common(self, params, sched, gen) -> dict:
        return {**super()._job_common(params, sched, gen), "rois": (self.rois_version, self.in_image(params))}

    def _follows(self, cam, recording) -> bool:
        """Only in recordings, for the time of each exposure: by hand, the mirrors move on the board's own clock."""
        return recording and super()._follows(cam, recording)

    def _generator(self, sched, n_cycles, table=None, **kw):
        gen = super()._generator(sched, n_cycles, table, **kw)
        if len(gen.table.laser_on) or gen.follows is not None:
            self.hand_volts = tuple(gen.park)
        else:
            gen.by_hand = (*self.hand_volts, False)
        if n_cycles is None:
            gen.buffer_s = self.LIVE_BUFFER_S
        return gen

    def start_live(self, params=None):
        self._live_params = params or self.params()
        self._forget_run()
        return super().start_live(params)

    def _forget_run(self) -> None:
        self._require_idle()
        self._samples, self._stim_events, self._stim_left = [], [], []
        self.trial, self.stim_error, self.hand_laser = None, "", False

    def expand_opto(self, schedule, duration_s):
        return self._run_plan[2] if self._run_plan else PulseTable.empty(), []

    def start_recording(self, params=None, duration_s=None, notes="", stack: int | None = None) -> dict:
        """Without stimulation, for duration_s. stack: see Engine."""
        if params is not None:
            raise ValueError("Set the timing before the recording.")  # the files and the ROIs follow the settings
        if self.has_opto and self._run_plan is None and self.hand_laser:
            self.set_light(False)
        self._forget_run()
        outside = self.fibers_outside()
        if outside:
            raise ValueError(f"Not fully inside the recorded region: {', '.join(outside)}.")
        problem = "" if self._run_plan is None else self.laser.check()
        if problem:
            raise RuntimeError(problem)
        return super().start_recording(None, duration_s, notes, stack)

    # ------------------------------------------------------------------ protocols
    def protocol_problems(self, p, need_scan: bool = True) -> list:
        """protocol.Problem of all that keeps this protocol from running, and warnings."""
        sched = self.plan()
        frame_ms = 1000 * sched.cycle_s
        if self.camera_timed:
            return [protocols.Problem(True, self.NO_PULSES)]
        found = set(self.fiber_volts()) if need_scan else None
        out = protocols.check_protocol(p, {r.number: r.name for r in self.fibers if not r.is_background},
                                       self.laser.max_mw if self.laser.connected else float(self.cfg["laser"]["max_power_mw"]),
                                       frame_ms, found)
        texts = list(sched.errors) + stimulation.problems(sched, self.cfg)
        ahead = 1000 * (float(self.cfg["board"]["buffer_s"]) + 0.3)
        if len({c.power_mw for c in p.conditions}) > 1 and p.pre_ms < ahead:
            texts.append(f"The laser power is set during the pre time: with different powers it must be at least {ahead:g} ms.")
        if need_scan and self.scan_result is None:
            texts.append("The laser aim is not known. Run Find fibers first.")
        elif need_scan and self.scan_moved():
            texts.append(f"Moved since the fiber scan: {', '.join(self.scan_moved())}. Run Find fibers again.")
        return [protocols.Problem(True, t) for t in texts] + out

    NO_PULSES = ("The camera runs at its own rate and exposes without a pause, so there is no dark gap for the laser pulses. For a "
                 "protocol the board has to start the frames (Settings, Cameras).")

    def aim_known(self) -> tuple[bool, str]:
        return bool(self.fiber_volts()), self.scan_result["message"] if self.scan_result else "Run Find fibers before a protocol."

    def fiber_volts(self) -> dict:
        """{fiber number: (x, y) in V} of the fibers that the last scan found."""
        return {f["number"]: (f["x_v"], f["y_v"]) for f in (self.scan_result or {}).get("fibers", ()) if f["found"]}

    def start_protocol(self, p, seed: int | None = None, notes: str = "", stack: int | None = None) -> dict:
        """Recording with the stimulation of this protocol, for as long as it takes."""
        self._require_idle()
        if not self.stim.uses("opto"):
            raise RuntimeError("Opto is left out of this experiment on the Stimulation page. Use it there, or choose no protocol.")
        problems = [x.text for x in self.protocol_problems(p) if x.is_error]
        if problems:
            raise ValueError("The protocol cannot run.\n" + "\n".join(problems))
        sched = self.plan()
        schedule = protocols.make_schedule(p, seed, 1000 * sched.cycle_s)
        table = stimulation.pulse_table(schedule, self.fiber_volts(), {r.number: (r.x, r.y) for r in self.fibers}, sched, self.cfg)
        self._run_plan = p, schedule, table
        try:
            out = self.start_recording(duration_s=schedule.total_frames * sched.cycle_s, notes=notes, stack=stack)
            self._stim_left = [(t.stim_frame + 1, float(t.condition.power_mw)) for t in schedule.trials]
            threading.Thread(target=self._set_powers, args=(self.job, schedule), name="laser power", daemon=True).start()
        finally:
            self._run_plan = None
        return {**out, "seed": schedule.seed, "trials": len(schedule.trials)}

    def trial_words(self) -> str:
        """What the protocol does now."""
        plan = (self.job or {}).get("protocol")
        if self.state != "recording" or not plan:
            return ""
        if self.stim_error:
            return self.stim_error
        n, t = len(plan[1].trials), self.trial
        if t is None:
            return f"Baseline, then {n} trials"
        return f"Trial {t.number} of {n}: fiber {t.condition.fiber} {t.condition.name}, {t.condition.power_mw:g} mW"

    def _frames_seen(self) -> int:
        """Frames of this run that the camera has given, without waiting for a message."""
        return int(self.static_state[len(self.static_state) - self.n_cams])

    def _set_powers(self, job, schedule) -> None:
        """Thread: in the pre time of every trial, set the power and have the laser confirm it."""
        powers = {t.condition.power_mw for t in schedule.trials}
        ahead = float(self.cfg["board"]["buffer_s"]) * job["schedule"].fps + 5  # frames until a block reaches the output

        def over():
            return self.job is not job or job.get("stop_requested") or self.stim_error or job.get("board_done")
        for trial in schedule.trials:
            while self._frames_seen() <= trial.start_frame:
                if over():
                    return
                time.sleep(0.005)
            self.trial = trial
            mw, words = float(trial.condition.power_mw), "it did not answer in time"
            try:
                self.laser.set_power(mw)
                while True:
                    if over():
                        return
                    if len(powers) > 1 and self._frames_seen() > trial.stim_frame - ahead:
                        raise RuntimeError(words)
                    told = self.laser.read_power()
                    words = self.laser.check()
                    if words:
                        raise RuntimeError(words)
                    words = f"it says {told:g} mW instead of {mw:g} mW"
                    if abs(told - mw) <= max(0.01, 0.005 * mw):
                        words = "its emission is not on"
                        if self.laser.read_emission():
                            break
                    if self._frames_seen() > trial.stim_frame:
                        raise RuntimeError(words)
                    time.sleep(0.05)
            except Exception as error:
                if not over():
                    self._stimulation_ends(f"trial {trial.number}: {error}")
                return

    def _stimulation_ends(self, why: str) -> None:
        self.stim_error = f"No more stimulation, the recording goes on. Laser: {why}"
        self._light_out()
        self._msg(self.stim_error, "ERROR")

    def _light_out(self) -> None:
        """No laser light from now on, in the board and over USB, whatever plays."""
        self.board_cmd.put(("block_laser",))
        if self.state in ("idle", "starting") and self.hand_laser:
            self.board_cmd.put(("static", {"laser": False}))
        self.hand_laser = False
        try:
            self.laser.set_emission(False)
        except Exception:
            pass  # that is why it is blocked in the board too

    def _run_problems(self, job):
        problems, exposures = super()._run_problems(job)
        return problems + ([self.stim_error] if self.stim_error else []), exposures

    # ------------------------------------------------------------------ files
    def _details_spec(self, job, part, e) -> dict:
        return {}  # the _aux.h5 has the times of every image

    def _file_names(self, cfg, stack, chans) -> dict:
        names = recording_names(cfg, stack, [e["suffix"] for e in chans], [e["camera"] for e in chans])
        while any((names["folder"] / f"{names['base']}{end}").exists() for end in ("_config.h5", "_aux.h5")):
            raise RuntimeError(f"{names['base']}_config.h5 already exists in {names['folder']}: nothing is written over.")
        folder, base = names["wid0"].parent, names["base"]
        names.update(wid0=folder / f"{base}.tif", wii0=folder / f"{base}_config.h5", aux0=folder / f"{base}_aux.h5")
        return names

    def _part_specs(self, job, part) -> dict:
        if self._run_plan:
            job["protocol"] = self._run_plan[:2]
        out = super()._part_specs(job, part)
        spec = out[0]["outputs"][0]
        spec["fiber"] = {"aux": str(part["names"]["aux0"]), "config": self._config_h5(job, part)}
        del spec["wii_extra"]
        return out

    def _config_h5(self, job, part) -> dict:
        cfg, sched, params, info = job["cfg"], job["schedule"], job["params"], self.cam_info[0] or {}
        roi, cam = params.roi or full_roi(self.sensor), cfg["cameras"][0]
        sections = {"galvo_calibration": result_for_config(self.scan_result) if self.fiber_volts() else {},
                    "session": dict(job["session"], notes=job["notes"], stack_id=part["stack"], profile=cfg.get("_profile", "")),
                    "experiment_recipe": {"frame_rate_hz": sched.fps, "exposure_ms": 1000 * sched.exposure_s, "rows": roi.height,
                                          "columns": roi.width, "pulse_ms": float(cfg["fiber"]["pulse_ms"]),
                                          "margin_ms": float(cfg["fiber"]["margin_ms"]),
                                          "pulse_delay_ms": 1000 * stimulation.gap(sched, cfg)[0] / sched.sample_rate_hz},
                    "settings": {k: v for k, v in cfg.items() if not k.startswith("_")},
                    "devices": {k: str(v) for k, v in (cfg.get("_devices") or {}).items()}}
        if "protocol" in job:
            p, schedule = job["protocol"]
            sections["protocol"] = {"name": p.name, "seed": int(schedule.seed), "n_trials": len(schedule.trials),
                                    "planned_frames": int(schedule.total_frames), "frame_ms": float(schedule.frame_ms),
                                    "protocol_yaml": protocols.to_yaml(p),
                                    "tables": {"trials": protocols.schedule_table(schedule, part["first"], part["frames"])}}
        if job["n_files"] > 1:
            sections["recording"] = {"file": part["index"] + 1, "files": job["n_files"], "first_stack_id": job["parts"][0]["stack"],
                                     "first_frame": part["first"], "frames": job["n_frames"],
                                     "description": "This movie is one of several of the same recording, without a gap between them. "
                                                    "first_frame: how many frames of the recording are in the movies before. The trials "
                                                    "are those whose stimulation starts in this movie, and their frames count from its start."}
        camera = {"exposure_ms": 1000 * sched.exposure_s, "frame_rate_hz": sched.fps, "binning": params.binning, "roi_x": roi.x0,
                  "roi_y": roi.y0, "roi_width": roi.width, "roi_height": roi.height, "bit_depth": pixel_bits(cfg),
                  "readout_ms": 1000 * sched.readout_s, "offset_counts": self.offset_counts, "fan_speed": cam["fan_speed"],
                  "temperature_setpoint_c": cam["temperature_c"], "sensor_temperature_c": "",
                  "serial": info.get("serial", "")}
        return {"stack_name": part["names"]["base"], "fps": sched.fps, "acquisition_start": "" if part["index"] else now_text(), "camera_settings": camera,
                "camera_model": info.get("model", ""), "trigger_mode": "internal" if self.camera_timed else "external", "fiber_set": self.fiber_set,
                "rois": self.in_image(params), "sections": sections}

    @property
    def offset_counts(self) -> float:
        """What the camera adds to every pixel."""
        return float((self.cam_info[0] or {}).get("offset_counts") or self.cfg["cameras"][0].get("offset_counts", 100))

    def _save_part(self, job, part, run_problems=None, exposures=None) -> None:
        super()._save_part(job, part, run_problems, exposures)
        if self.stim_error:
            add_to_config_h5(part["names"]["wii0"], {"stimulation_problem": self.stim_error,
                                                     "stimulation_stopped_in_trial": self.trial.number if self.trial else 0})

    def _save_stimulation(self, names) -> None:
        pass  # the protocol, its trials and the aim are in the _config.h5

    # ------------------------------------------------------------------ fiber scan
    def scan_moved(self) -> list[str]:
        """Fibers whose voltage does not hold any more, because their ROI has moved since the scan."""
        used = [r for r in self.fibers if not r.is_background]
        return moved(self.scan_result, used, (0, 0, 1)) if self.scan_result else []

    def run_fiber_scan(self) -> None:
        """Find the galvo voltages of every fiber with the laser at the power set by hand."""
        self._require_idle()
        self._require_light()
        self._require_devices({0})
        rois = [r for r in self.fibers if not r.is_background]
        if not rois:
            raise RuntimeError("There are no fibers. Draw one circle on each fiber first.")
        outside = self.fibers_outside()
        if outside:
            raise ValueError(f"Not fully inside the recorded region: {', '.join(outside)}.")
        if not self.laser.connected:
            raise RuntimeError("The laser is not connected.")
        problem = self.laser.check()
        if problem:
            raise RuntimeError(problem)
        scan = FiberScan(rois, (0, 0, 1), self.cfg["fiber"]["scan"], self.cfg["galvo"]["limit_v"])
        self._scan_columns = [i for i, r in enumerate(self.fibers) if not r.is_background]
        self.tests_off()
        self._forget_run()
        self._laser_on(float(self.cfg["fiber"]["power_mw"]))
        self.scan, self.state, self._scan_problem = scan, "calibrating", ""
        self._waiting_scan = time.time() + self.EMISSION_S
        self.laser_state["emission"] = False

    def poll(self):
        if self._waiting_scan is not None:
            if self.laser_state["emission"]:
                self._waiting_scan = None
                self._next_grid()
            elif time.time() > self._waiting_scan or not self.laser.connected:
                self._end_scan("the laser does not say that its emission is on")
        if self.state == "calibrating" and self.job is not None and not self.job.get("stop_requested"):
            if self._steps is not None and time.monotonic() - self._steps["since"] > self.NO_FRAME_S:
                self._scan_problem = self._scan_problem or "no camera frames arrive"
            if self._scan_problem:
                self.job["error"] = self._scan_problem
                self.stop()
        return super().poll()

    def _next_grid(self) -> None:
        """The next run of the scan, or its end."""
        try:
            volts = self.scan.next_volts()
            if volts is None:
                self._end_scan()
                return
            if self.camera_timed:
                self._start_steps(volts)
                return
            params = replace(self.params(), mode="simultaneous", simultaneous_led="continuous", enforce="exposure")
            rate, exp = params.sample_rate_hz, round(params.exposure_s * params.sample_rate_hz)
            settle = round((float(self.cfg["galvo"]["settle_us"]) * 1e-6 + 1e-3) * rate)
            need, _ = min_cycle_ticks(params, self.sensor, exp)
            steps = Steps.of(self.cfg["galvo"], self.cfg["laser"], rate)
            sched = build_schedule(params, self.sensor, exp, need + settle + steps_time(steps, volts) + 1)
            if not sched.ok:
                raise ValueError("\n".join(sched.errors))
            gen, n = calibration_generator(sched, OutputLines.from_config(self.cfg), volts, self.cfg["galvo"]["park_v"], settle,
                                           power_mw=self.laser.power_mw, power_analog=self._power_analog(), steps=steps)
            self.cam_progress = [{} for _ in range(self.n_cams)]
            self.cam_cmd[0].put(("start", {**self._job_common(params, sched, gen), "calib": {"n_frames": n, "spots": False},
                                           "preview_names": [self.previews[0].name], "n_outputs": 1}))
            self.job = {"kind": "calibration", "cams": [0], "armed": set(), "gen": gen, "volts": volts, "camera": 0,
                        "schedule": sched, "waiting_board": True}
            self._wait_armed()
            self._run_board(gen)
        except Exception as error:
            if self.state == "calibrating":
                self._end_scan(str(error))

    # A camera at its own rate: the laser stays on, the mirrors go to a point, and the first frame that began after they were there
    # counts (as in FiberQuest). The camera's frames are the clock; it runs until the last grid is done.
    NO_FRAME_S = 5.0
    FRAMES_PASSED = 3  # one is being read out when the mirrors arrive, one is exposing; the third began afterwards

    def _start_steps(self, volts) -> None:
        if self._steps is None:
            params = self.params()
            sched = self.plan(params)
            if not sched.ok:
                raise ValueError("\n".join(sched.errors))
            self.cam_progress = [{} for _ in range(self.n_cams)]
            alone = SimpleNamespace(camera_waits=True, follows=None, focus=None)  # nothing is played for it
            common = {**self._job_common(params, sched, alone), "rois_every_s": 0.0}
            self.job = {"kind": "calibration", "cams": [0], "armed": set(), "schedule": sched, "camera": 0, "waiting_board": False,
                        "running_since": time.time()}
            self.cam_cmd[0].put(("start", {**common, "calib": {"n_frames": None, "spots": False},
                                           "preview_names": [self.previews[0].name], "n_outputs": 1}))
            self._wait_armed()
            self.cam_cmd[0].put(("go",))
        self._steps = {"volts": volts, "k": 0, "from": None, "since": 0.0}
        self._to_point()

    def _to_point(self) -> None:
        self._steps["since"] = time.monotonic()
        self.board_cmd.put(("static", {"galvo": tuple(float(v) for v in self._steps["volts"][self._steps["k"]]), "laser": True}))

    def _at_point(self, static) -> None:
        s = self._steps
        if s["from"] is None and static["laser"] and np.allclose(static["galvo"], s["volts"][s["k"]]):
            s["from"] = int(static["seen"][-self.n_cams]) + self.FRAMES_PASSED

    def _point_measured(self, numbers, means) -> None:
        s = self._steps
        if s is None or s["from"] is None or numbers[-1] < s["from"]:
            return
        self.scan.add(s["k"], [means[np.searchsorted(numbers, s["from"])][self._scan_columns]])
        s["k"], s["from"] = s["k"] + 1, None
        if s["k"] < len(s["volts"]):
            self._to_point()
        else:
            self._next_grid()

    def _finish_calibration(self) -> None:
        job = self.job
        if not (job.get("board_done") or job.get("error") or job.get("stop_requested")):
            return  # asked again with the next poll: the board has to end this run before it plays the next one
        self.job = None
        why = job.get("error") or (job["results"].get(0) or {}).get("error") or ("Stop was pressed" if job.get("stop_requested") else "")
        if why:
            self._end_scan(why)
        else:
            self._next_grid()

    def _end_scan(self, why: str = "") -> None:
        self._waiting_scan, self.job = None, None
        if self._steps is not None:
            self._steps = None
            self.cam_cmd[0].put(("stop",))
            self.board_cmd.put(("static", {"laser": False, "galvo": tuple(self.cfg["galvo"]["park_v"])}))
        self._laser_off()
        self.state = "idle"
        result = self.scan.finish(why)
        if not why:
            self.scan_result = result
        self._msg(f"Fiber scan: {result['message']}", "WARN" if why else "INFO")

    def stop(self) -> None:
        self.hand_laser = False
        if self._waiting_scan is not None:
            self._end_scan("Stop was pressed")
            return
        super().stop()
        if self._steps is not None:  # there is no run of the board that ends and switches the light off
            self.board_cmd.put(("safe", True))

    # ------------------------------------------------------------------ laser and mirrors by hand
    def set_laser_power(self, power_mw: float) -> None:
        """Refused above the maximum, and while light can come out."""
        power_mw = float(power_mw)
        self.laser.check_power(power_mw)
        if self.state == "calibrating" or (self.job or {}).get("protocol"):
            raise RuntimeError("The power is set by the program now.")
        if self.hand_laser:
            raise RuntimeError("Switch the laser light off before changing its power.")
        if self.laser.connected:
            self.laser.set_power(power_mw)
        self.cfg["fiber"]["power_mw"] = power_mw

    def set_light(self, on: bool) -> None:
        """Laser light by hand at the power that is set, where the mirrors point."""
        if on:
            problem = self.laser.check() if self.laser.connected else "The laser is not connected."
            if problem:
                raise RuntimeError(problem)
        self._by_hand(self.hand_volts, bool(on))

    def aim(self, x_v: float, y_v: float) -> None:
        self._by_hand((float(x_v), float(y_v)), self.hand_laser)

    def aim_at_fiber(self, number: int) -> None:
        volts = self.fiber_volts().get(number)
        if volts is None:
            raise ValueError("The fiber scan has not found this fiber.")
        self.aim(*volts)

    def aim_pixel(self, sx, sy, laser=False, power_mw=None):
        """Any place of the sensor, with the fit of the fiber scan."""
        from .scan import apply_affine
        fit = (self.scan_result or {}).get("sensor_to_volts")
        if fit is None:
            raise RuntimeError("The fiber scan gave no volts-to-pixels fit: it needs 3 fibers that are not on one line.")
        volts = tuple(float(v) for v in apply_affine(fit, [sx, sy])[0])
        self.aim(*volts)
        return volts

    def park(self) -> None:
        self.aim(*self.cfg["galvo"]["park_v"])

    def _by_hand(self, volts, on: bool) -> None:
        limit = float(self.cfg["galvo"]["limit_v"])
        if not all(abs(v) <= limit for v in volts):  # nor what is not a number
            raise ValueError(f"{volts[0]:.2f}, {volts[1]:.2f} V is outside the galvo limits (±{limit:g} V).")
        if self.state == "calibrating" or (self.job or {}).get("protocol"):
            raise RuntimeError("The program moves the mirrors now.")
        if on:
            self._require_light()
        self._require_devices(())
        if self.job is not None and getattr(self.job.get("gen"), "follows", None) is not None:
            raise RuntimeError("In this recording the board only follows the exposures of the camera: aim before it.")
        if on and not self.hand_laser:
            self._laser_on(float(self.cfg["fiber"]["power_mw"]))
        if self.state == "idle":
            self.board_cmd.put(("static", {"galvo": volts, "laser": on}))
        else:
            self.board_cmd.put(("hand", volts, on))
        off = self.hand_laser and not on
        self.hand_volts, self.hand_laser = tuple(volts), on
        if off:
            self._laser_off()

    @property
    def light_in_use(self) -> str:
        return super().light_in_use or ("the laser is switched on by hand" if self.hand_laser else "")

    def light_state(self) -> dict:
        out = super().light_state()
        if self.hand_laser and out["laser"]["status"] == "off":
            out["laser"]["status"] = "on"
        return out

    def make_safe(self, keep_shutters: bool = True) -> None:
        self.hand_laser = False
        super().make_safe(keep_shutters)

    # ------------------------------------------------------------------ the laser watches itself
    def _watch_laser(self) -> None:
        """Thread: what the laser says about itself, so that nobody has to wait for it. No answer or a problem means no light."""
        tried = time.monotonic()
        while not self._watch_over.wait(0.2 if self._waiting_scan is not None else self.WATCH_S):
            laser = self.laser
            if not laser.connected:
                if time.monotonic() - tried > self.RECONNECT_S and self.state in ("idle", "live") and self.board_ok:
                    tried = time.monotonic()
                    self._reconnect(laser)
                continue
            try:
                state = {"problem": laser.check(), "emission": laser.read_emission(), "power_mw": laser.read_power()}
            except Exception as error:
                if self._watch_over.is_set() or self.laser is not laser:
                    return
                laser.connected, laser.message = False, f"Laser not connected: {error}"
                state = {"problem": laser.message, "emission": False, "power_mw": 0.0}
            lit = self.hand_laser or (self.job or {}).get("protocol") or self.state == "calibrating"
            if state["problem"] and lit and not self.stim_error:
                if (self.job or {}).get("protocol"):
                    self._stimulation_ends(state["problem"])
                else:
                    self._light_out()
                    self._scan_problem = state["problem"]
                    self._msg(f"Laser light off: {state['problem']}", "ERROR")
            elif state["problem"] and state["problem"] != self.laser_state["problem"]:
                self._msg(state["problem"], "WARN")
            self.laser_state = {**state, "answered": time.time()}

    def _reconnect(self, old) -> None:
        try:
            old.close()  # its port must be free
        except Exception:
            pass
        try:
            laser, _, device = drivers.connect(self.cfg, "laser")
        except Exception as error:
            old.message = f"Laser not connected: {error}"
            return
        if self._watch_over.is_set():
            laser.close()
            return
        drivers.apply(self.cfg, device)
        self.laser = journal.device("opto laser", laser)
        self.guard.add("laser", self._msg)
        self._msg(f"Laser connected: {laser.label}")

    def _start_laser(self, item) -> str:
        words = super()._start_laser(item)
        problem = self.laser.check() or self.laser.message
        if problem:
            raise RuntimeError(problem)
        return words

    def shutdown(self, checklist=None):
        self._watch_over.set()
        return super().shutdown(checklist)
