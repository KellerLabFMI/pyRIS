"""The two-photon engine: the one object that the GUI (or a script) talks to. No Qt in here.

The scanner and the digitizer are in a process of their own, which also writes the files (worker.py). The slow devices
have a thread each (link.py): PMTs, imaging laser, laser power, stage, opto laser. A z series is led by one more thread:
it moves the stage, sets power and gain, and then tells the process how many frames to save; which frames these are is
decided there, by their numbers.

Script use:
    eng = TwoPhotonEngine(load_config("rigs/rig2-2p/rig.yaml")); eng.wait_ready()
    eng.start_recording(); eng.wait_idle(); eng.shutdown()
"""

from __future__ import annotations

import copy
import json
import multiprocessing as mp
import queue
import threading
import time
from collections import deque
from dataclasses import replace
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace

from .. import enforced, journal, lightpath, stackid
from ... import drivers
from ..confocal.pinhole import OUT
from ..config import check_save_folder, on_aux, plays_opto, resolve_path, rig_name, save_overrides, save_session
from ..calibration import GalvoCalibration
from ..journal import commands
from ..endings import raw_ending, said
from ..framelog import ENDING
from ..files import SavedLater, check_disks, record_folder, recording_folders, records_folder, write_png16
from ..guard import SWITCHED, Guard
from ..lostframes import LostFrames, remove
from ..follows import unseen
from ..notes import Notes
from ..nwbmovie import recover, takes_all_room
from ..opto import OptoPlan
from ..stim.control import NoBoardStim
from ..playback import Player, Region
from ..shutdown import Checklist, NotUsed, end_process, files_told, wait_for
from ..startup import StartsUp
from ..savefile import replace as replace_file
from ..triggers.quick import Quick
from . import beam, flicker, fret, lens, piezo, slm
from .acquisition import Acquisition, plan_acquisition
from .binfile import ini_values, scan_block, write_frames_csv
from .devices import AXES, LOCKED, NOT_TAKEN, WORLD, by_one_photon, check_light, depth_um, locked, measured_nm, mw_at, pulse_nj, reaches_focus, shutter_words
from .finder import Finder
from .focusfinder import FocusFinder
from .fretjob import FretCalibration
from .gridslide import GridSlide
from .framedetails import FrameDetails
from .hand_tests import HandTests
from .link import Link
from .mouse import MousePlaces
from .head import HeadCalibration, geometry
from .imagewatch import ImageWatch
from .opto import Pulses, make_pulses, write_stim
from .pixelsize import PixelSize
from .placeimage import PlaceImage, check_place
from .plate import UNKNOWN
from .powerlog import PowerMeasurement
from .psf import PsfMeasurement
from .rois import LiveTraces, moved, save_rois
from .scan import GALVOS, MEMS, RESONANT, ScanPlan, chosen_roi, line_shift, make_plan, set_timing, snap_roi, waveforms_of
from .settings import photons, pmt_name
from .stage import StageMap, depth, moves
from .stagevalues import StageValues
from .tour import Tour, present_settings
from .worker import BinPreview, scan_worker

HANDED_OVER = "Left to it in pyRIS."  # why the control box has the stage
LOOK_AT_IT = ("Look at the microscope now, before anything else is moved. Is the objective or the stage touching something? Has the controller power, and are its "
              "cables in? pyRIS moves nothing until you press Take control.")
INTERRUPTED = "The connection was interrupted, so pyRIS did not see where it went."
NAMES = {"scanner": "Scanner", "digitizer": "Digitizer", "detector": "PMTs", "imaging_laser": "Imaging laser",
         "power": "Laser power", "stage": "Stage", "laser": "Opto laser", "power_meter": "Power meter", "lifetime": "Photon timing unit",
         "pinhole": "Pinhole", "slm": "Light modulator", "piezo": "Piezo for the focus"}


@commands(but=("poll", "read_leader", "latest_frame", "device_state", "power_mw", "pulse_nj", "focus_nj", "opto_pulses", "light_state", "position",
               "shown_position", "way_to", "plan", "roi_from_drawing", "update_display", "set_registered", "set_corrected", "change_correction", "regions_now", "bytes_of",
               "outputs", "wave_limits", "check_depths", "check_piezo", "piezo_not_counted", "check_channels", "check_space", "still_needs", "need_stage_control", "finished_files", "wait_ready", "wait_idle"))
class TwoPhotonEngine(StartsUp):
    FOCUS_ROOM = 1.1  # so much more than the limit at the focus is left on while the stage moves: its position is an estimate, too
    DRIFT_EVERY_S = 0.5  # at most so often the ROIs are told where the animal is
    HANGS_S = 30.0, 10.0  # during a scan it says something ten times a second. Silent for so long, or after Stop: it hangs
    SILENT_S = 30  # at the end of the program: the acquisition process gives no sign of life
    READING_MAX_WAITING = 10  # frames waiting: playback pauses

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.other_needs = lambda: []  # (folder, bytes) that recordings of the page ephys will write meanwhile
        self.other_light = lambda: ""  # why nothing may shine or detect now: another engine uses the same optical path (lightpath.py)
        self.meanwhile = None  # called while a slow file server is asked: looks after the recordings of other engines
        self._pmt_asked = -lightpath.ANSWER_S  # when a PMT was last switched on: it answers a moment later
        self.told = False  # the stack ID of the newest recording is where those who record along read it
        self.before_start = lambda: None  # what has to run before the first image, with the stack ID that read_leader gives
        self.state = "starting"  # starting | idle | live | recording
        self.log: list[tuple] = []
        self.alarms: deque = deque()  # critical warnings that the window has not shown yet (gui/alarm_box.py)
        self.session: dict = {}
        self.recordings: list[dict] = []
        self.notes = Notes("imaging", self._msg)
        self.job: dict | None = None
        self.last_result: dict | None = None
        self.progress: dict = {}
        self.channels = [c["suffix"] for c in cfg["channels"]]
        self.saved_channels = list(self.channels)  # those ticked on the Acquire page: the next recording has files of these
        self.scan_state: dict[str, dict] = {}  # scanner, digitizer: {"label"} or {"error"}
        self.layer = 0  # on screen
        self.live_limit: float | None = None  # see limit_live
        self.flicker = {"mode": "off", "times": []}  # of the monitor; off at every start
        self.resonance_since: float | None = None  # time.monotonic() when the resonant scanner went on; None: it is off
        self.opto_plan = OptoPlan()  # pulses of the opto laser in the next recording; never kept for the next start
        self.has_opto, self.opto_on_aux = plays_opto(cfg), on_aux(cfg)  # by pyRIS; by the auxiliary computer
        self.kinds = tuple(k for k in drivers.kinds(cfg) if k not in ("power_meter", "piezo") and (k not in ("laser", "slm") or self.has_opto))
        for kind in (*self.kinds, *(["laser"] if self.opto_on_aux else [])):  # its wavelength counts on the Optics page
            drivers.apply(cfg, drivers.expected(cfg, kind))
        lens.set_reach(cfg)
        set_timing(cfg)
        self.resonant = cfg["scan"]["mirrors"] == RESONANT
        cfg.update(_surface_um=None, _z_um=None, _piezo_from_v=None)  # here from the start: the devices copy cfg in their threads, so no key may come later
        self._piezo_volts = ()  # of the last scan
        folder = Path(cfg["_path"]).parent if cfg.get("_path") else None
        self.map = StageMap()
        self._no_map = ""
        if folder is not None:
            name = "stage_simulated.yaml" if drivers.is_simulated(cfg, "stage") else "stage.yaml"
            try:
                self.map = StageMap.load(folder / name)
            except Exception as error:  # a damaged file must not be written over
                self._msg(f"The saved stage locations cannot be read, new ones will not be kept: {error}", "ERROR")
        self.stim = NoBoardStim(self)  # the modules of the Stim page; opto_plan is that of the module opto
        self.has_scan_head = self.has_opto and beam.aims(cfg)  # events have targets
        self.same_beam = self.has_opto and beam.same_beam(cfg)  # it is the imaging beam that goes there
        self.calibration = beam.Field(cfg) if self.same_beam else None  # of the scan head
        self.holograms = self.has_opto and slm.present(cfg)
        self._shower, self._shown_until = None, 1  # writes the patterns during a run; number of the next pattern
        self._calibration_file = None
        if self.has_scan_head and not self.same_beam and folder is not None:
            name = Path(cfg["slm" if self.holograms else "galvo"]["calibration_file"])
            tried = drivers.is_simulated(cfg, "scanner") or self.holograms and drivers.is_simulated(cfg, "slm")
            self._calibration_file = folder / (f"{name.stem}_simulated{name.suffix}" if tried else name)
            try:
                self.calibration = GalvoCalibration.load(self._calibration_file)
            except Exception as error:
                self._msg(f"The calibration of the opto scan head cannot be read: {error}", "ERROR")
        self.distortion = GridSlide(self, folder)
        self.fret = FretCalibration(self)
        self.focus_finder = FocusFinder(self)
        self._corrected_at = None  # focus for which the ROIs were last placed
        self.head = HeadCalibration(self)
        self.finder = Finder(self)
        self.place_image = PlaceImage(self)
        self.pixel_size = PixelSize(self)
        self.stage_values = StageValues(self)
        self.mouse = MousePlaces(self, self.map)  # while a mouse is chosen, self.map is the one of the mouse
        self.psf = PsfMeasurement(self)
        self.tour = Tour(self)
        self.sample_power = PowerMeasurement(self)
        self.sample_power.log  # noqa: B018 - read now: the limit in mW holds from the start
        self.by_hand = HandTests(self)  # the panel Test outputs
        self.traces = LiveTraces()
        self.shutter_open: bool | None = None  # that of the microscope, as the scanner has switched it. None: not known
        self.regions: list[Region] = []  # drawn for the live traces, in pixels of the full field; not saved
        self.reference = None  # {"images", "roi", "name", "place"} of the chosen location, to be found again
        self._run = 0
        self._target = None  # of the last step by hand: axis, position, time
        self._stops = 0  # how often the stage was stopped: a move that was ordered before that is dropped
        self._released = NOT_TAKEN  # as Stage.released, when it was last read
        self._way = None  # of a go-to that is still going on
        self._closing = threading.Event()
        self._closed: dict | None = None  # when the acquisition process has closed its devices: what went wrong
        self._parked = False
        self._parking = None  # the thread that parks the scanner when the acquisition process has died
        self._nm = None  # the wavelength that the laser is tuned to, until it is there
        self._heard = time.monotonic()  # the last message of the acquisition process
        self._stop_asked = 0.0
        self._reading_from = 0.0
        self.player = Player(busy=self._playback_waits, gentle=lambda: self.state == "recording",
                             folders=lambda: recording_folders(self.cfg), records=lambda: records_folder(self.cfg))

        self.pmts_by_hand = drivers.named(cfg, "detector").by_hand  # pyRIS can neither switch nor set the detectors, nor see whether they are on
        if self.pmts_by_hand:
            cfg["zseries"]["gain_on"] = False  # chosen when there were others
        ctx = mp.get_context("spawn")
        max_px = int(cfg["scan"]["pixels"]) * int(cfg["scan"]["lines"])
        self.previews = [BinPreview(None, max_px, create=True) for _ in self.channels]
        self.registering, self.drift, self._drift_told = False, (0, 0), 0.0  # set_registered
        self._seq = [-1] * len(self.previews)
        self.world = ctx.Array("d", len(WORLD), lock=False)
        self.commands, self.status_q, self._steps = ctx.Queue(), ctx.Queue(), ctx.Queue()
        self.quick = Quick(ctx)  # (key of the ROIs, when the frame came, means), for triggers
        self.process = ctx.Process(target=scan_worker, name="pyris-scan", daemon=True,
                                   args=(cfg, self.commands, self.status_q, self._steps, [p.name for p in self.previews],
                                         max_px, self.world, self.quick))
        self.process.start()
        self.commands = journal.told(self, "scanner and digitizer", self.commands, but=("display", "grab"))
        self.guard = Guard(cfg)  # switches PMTs, power and lasers off if this process is gone
        self.guard.follow(self.process)
        self.nm_range = (float(cfg["imaging_laser"]["min_nm"]), float(cfg["imaging_laser"]["max_nm"]))
        self.links = {k: self._link(k) for k in self.kinds if k not in ("scanner", "digitizer", "lifetime")}
        self.image_watch = ImageWatch(self)  # does the image agree with the stage?
        if "stage" in self.links:
            self.image_watch.start()
        self.flim = None  # fluorescence lifetimes, only with a photon timing unit
        if "lifetime" in self.kinds:
            from .flim.control import Flim
            self.flim = Flim(self)

    # ------------------------------------------------------------------ devices
    def _link(self, kind: str) -> Link:
        def connect():
            if kind == "power" and not drivers.is_simulated(self.cfg, kind) and drivers.named(self.cfg, kind).light_while_opening:
                self._close_light()
            links = {} if kind == "laser" else {"world": self.world}
            dev, _, found = drivers.connect(self.cfg, kind, **links)
            drivers.apply(self.cfg, found)
            lens.set_reach(self.cfg)
            if kind in SWITCHED and (kind != "imaging_laser" or dev.has_shutter(self.cfg["imaging_laser"])):
                self.guard.add(kind, self._msg)
            if kind == "stage" and dev.released == NOT_TAKEN:
                if self._released != NOT_TAKEN:  # connected again
                    dev.released = self._released or INTERRUPTED
                elif dev.simulated and self.cfg["simulation"]["stage_taken"]:
                    dev.take()
            if kind == "imaging_laser":  # the range that the laser itself gave
                self.nm_range = (float(dev.d["min_nm"]), float(dev.d["max_nm"]))
            return dev
        read = self._read_stage if kind == "stage" else (lambda d: d.status())
        return Link(NAMES[kind], connect, read, {"stage": 0.1, "power": 0.1}.get(kind, 0.5))

    def _close_light(self) -> None:
        """Before the laser power is connected, in its thread. Raises if no shutter is known to keep the light from the sample."""
        def close(d):
            d.set_shutter(False)
            return d.status()
        end, why = time.monotonic() + self.READY_S, "the imaging laser is not connected"
        while time.monotonic() < end and not self._closing.is_set():
            laser = getattr(self, "links", {}).get("imaging_laser")  # the links are made one after the other
            if laser is not None and laser.connected:
                if laser.do(close, quiet=True).result(self.ANSWER_S)["shutter"] in (False, 0):  # None: it does not say
                    return
                why = "the imaging laser does not say that its shutter is closed"
            scanner = self.scan_state.get("scanner") or {}  # it closes its shutter when it opens, and opens that only for a scan
            if "label" in scanner and self.cfg["scanner"]["shutter_line"]:
                return
            if laser is not None and laser.answered and not laser.connected and scanner:
                break
            time.sleep(0.05)
        raise RuntimeError(f"not connected, because the plate lets all light through while it finds its zero: {why}, and the scanner gives no shutter line that "
                           "pyRIS could keep closed. Connect the laser first, or enter the line of the shutter (Settings, Scanner)")

    def _read_stage(self, d) -> dict:
        try:
            at = d.read()
        finally:
            if d.released and d.released not in (self._released, LOCKED, NOT_TAKEN):
                self._way = self._target = None
                if d.critical:
                    if d.stuck_since is not None:  # else it moved without an order: there is nothing that it did not follow
                        self.image_watch.stuck(d.stuck_since)
                    self.critical(f"Stage: {d.released} {LOOK_AT_IT}", log=False)
                self._msg(f"Stage: {d.released} The control box has it now: pyRIS moves nothing until you press Take control.",
                          "INFO" if d.released == HANDED_OVER else "ERROR")
                self._note(f"stage left to the control box: {d.released}")
            self._released = d.released
        return {**at, "axes": d.axes, "released": d.released, "room": d.room}

    @property
    def stage_unseen(self) -> str:
        """What cannot be noticed with this stage, in words; empty if it measures its position or is not moved from here."""
        d = self.links["stage"].driver if "stage" in self.links else None
        return "" if d is None or self.stage_released == LOCKED else unseen(d.position_is)

    def critical(self, text: str, log: bool = True) -> None:
        """Something may be damaged: the window shows it in front of everything until somebody has seen it."""
        self.alarms.append(text)
        if log:
            self._msg(text, "ERROR")

    def image_does_not_follow(self, why: str) -> None:
        """From image_watch, in its thread. Stops the stage, but ends nothing that is recorded or goes on at several locations: an image alone is less certain
        than the readings."""
        if self.state == "recording" or self.tour.busy or self.stage_released:
            self.critical(f"Stage: {why} Look at the microscope now. pyRIS has not stopped anything" + ("." if self.stage_released else ": press Stop if something is wrong."))
            return
        self.links["stage"].do(lambda d: d.release(why), quiet=True, first=True)
        self.critical(f"Stage: {why} It was stopped. {LOOK_AT_IT}", log=False)

    def _msg(self, text: str, level: str = "INFO") -> None:
        self.log.append((time.strftime("%H:%M:%S"), level, str(text)))
        journal.message(self, text, level)

    def device_state(self, kind: str) -> dict:
        """{"connected", "label", "error"} for the Devices page; connected None: not known yet."""
        if kind in self.links:
            link = self.links[kind]
            return {"connected": link.connected if link.answered else None, "label": link.label, "error": link.error}
        s = self.flim.state if kind == "lifetime" else self.scan_state.get("scanner" if kind == "piezo" else kind)  # which plays its voltage
        return {"connected": None if s is None else "error" not in s, "label": (s or {}).get("label", ""),
                "error": (s or {}).get("error", "")}

    def connect_devices(self) -> None:
        """Try again to open what is not connected."""
        self._require_idle()
        for link in self.links.values():
            link.reopen()
        if any("error" in self.scan_state.get(k, {}) for k in ("scanner", "digitizer")):
            if not self.process.is_alive():
                raise RuntimeError("The acquisition process has ended: restart the program.")
            self.scan_state = {k: v for k, v in self.scan_state.items() if "error" not in v}
            self.commands.put(("open",))
        if self.flim:
            self.flim.reopen()
        self._told = {k for k in self.kinds if self.device_state(k)["connected"]}  # these stay as they are
        self.state = "starting"

    def _need(self, *kinds) -> None:
        for k in kinds:
            s = self.device_state(k)
            if not s["connected"]:
                raise RuntimeError(f"{NAMES[k]}: not connected{': ' + s['error'] if s['error'] else ''}. "
                                   "Check it on the Devices page.")

    @property
    def sensor(self):
        """The full field, as the pages that all engines share ask for it."""
        return SimpleNamespace(width=int(self.cfg["scan"]["pixels"]), height=int(self.cfg["scan"]["lines"]))

    @property
    def simulated(self) -> bool:
        return any(drivers.is_simulated(self.cfg, k) for k in ("scanner", "digitizer"))

    @property
    def test_numbers(self) -> bool:
        return self.simulated or not self.cfg["stack_id_folder"]

    @property
    def _parked_words(self) -> str:
        return {RESONANT: "galvo parked, resonant scanner off", GALVOS: "galvos parked", MEMS: "MEMS mirror stands still"}[self.cfg["scan"]["mirrors"]]

    # ---- outputs by hand (hand_tests.py)
    @property
    def board_ok(self) -> bool:
        return bool(self.device_state("scanner")["connected"])

    def outputs(self) -> list[dict]:
        return self.by_hand.outputs()

    def wave_limits(self, key: str):
        return self.by_hand.limits(key)

    def set_output(self, key: str, on: bool, power_mw: float | None = None, wave: dict | None = None, sure: bool = False) -> None:
        """power_mw: as other engines have it, here it means nothing. sure: both warnings were confirmed."""
        self.by_hand.set(key, on, wave, sure)

    def tests_off(self) -> None:
        self.by_hand.off()

    # ---- laser and detectors
    @property
    def wavelength_nm(self) -> float:
        return float(self.links["imaging_laser"].state.get("wavelength_nm") or 0)

    def set_wavelength(self, nm: float) -> None:
        self._not_recording("The wavelength")
        self._not_finding()  # what is measured or recorded at several locations is for one wavelength
        lo, hi = self.nm_range
        if not lo <= nm <= hi:
            raise ValueError(f"{nm:g} nm is outside {lo:g} to {hi:g} nm.")
        if self.same_beam and self.job is not None and self.job.get("pulses") is not None:
            raise RuntimeError("The wavelength stays as it is while a stimulation with the imaging beam runs: its power was calculated for this one.")
        self._check_light(self.percent, nm)  # the same % can be more light there
        self._nm = float(nm)
        self.links["imaging_laser"].do(lambda d: d.set_wavelength(nm), "nm")
        self._note(f"Wavelength {nm:g} nm")

    def set_dispersion(self, value: float | None) -> None:
        """Of the pulses, in the unit that the laser tells. None: the laser follows its own curve again."""
        self._not_recording("The dispersion compensation")
        self._not_finding()  # shorter pulses give a brighter image at the same power
        self._not_measuring_power()
        self.links["imaging_laser"].do(lambda d: d.follow_curve() if value is None else d.set_dispersion(value), "dispersion")
        self._note("Dispersion compensation by the laser's curve" if value is None else f"Dispersion compensation {value:g}")

    def _on_the_way(self, wanted: float | None = None) -> list[float]:
        """The wavelengths that the light can have now: while the laser tunes, all up to the one it goes to."""
        now = self.wavelength_nm
        if wanted is None:
            if self._nm is not None and abs(now - self._nm) < 1.5:
                self._nm = None
            wanted = now if self._nm is None else self._nm
        lo, hi = sorted((now, wanted))
        return [now, wanted, *(v for v in measured_nm(self.cfg["power"], self.cfg.get("_power_curves")) if lo < v < hi)]

    @property
    def percent(self) -> float | None:
        """Laser power now. None: a wave plate that is turned in steps, whose places with the least and the most light are not found yet (plate.py)."""
        state = self.links["power"].state
        return None if "steps" in state and "percent" not in state else float(state.get("percent") or 0.0)

    def _check_light(self, percent: float | None, wanted: float | None = None, z_um: float | None = None) -> None:
        """Without a percentage the usual limit in mW cannot hold, and the user looks at the light, as before the first measurement. The stricter ones stay: they
        give no light that nobody knows, which any percentage above 0 says to them."""
        self._note_depth()
        for nm in self._on_the_way(wanted):
            if percent is None:
                power = self.cfg["power"]
                if by_one_photon(self.cfg, nm) or power.get("max_pulse_nj") is not None or power.get("max_focus_nj") is not None:
                    raise ValueError(f"{UNKNOWN} Until then there is no light, because of the limits for one photon or for the energy of a pulse.")
                continue
            check_light(self.cfg, percent, nm, z_um)

    def set_surface(self, here: bool = True) -> None:
        """The surface of the sample is in focus now (or: forget it). For the depth of the focus, and with it the energy of a pulse there. Not kept: the next
        animal has another one."""
        at = self.position()
        if here and "z_fine" not in at and "z_coarse" not in at:
            raise RuntimeError("The position of the stage in z is not known.")
        self.cfg["_surface_um"] = depth(at) if here else None
        self._note_depth()
        self._note(f"Surface of the sample at {depth(at):.1f} µm" if here else "Surface of the sample not known", key="surface")

    def _note_depth(self) -> None:
        at = self.position()
        self.cfg["_z_um"] = depth(at) if "z_fine" in at or "z_coarse" in at else None

    @property
    def depth_um(self) -> float | None:
        """Of the focus below the surface, without the piezo."""
        self._note_depth()
        return depth_um(self.cfg)

    def focus_nj(self, percent: float) -> float | None:
        """About the energy of a pulse at the focus. None: not known."""
        nj = self.pulse_nj(percent)
        return None if nj is None or self.depth_um is None or not self.cfg["imaging_laser"].get("attenuation_um") else nj * reaches_focus(self.cfg)

    def _watch_focus(self) -> None:
        """The stage went up while there was light, perhaps by hand: at the focus a pulse has more energy there. A z series was checked before, with all its depths."""
        self._note_depth()
        most, job = self.cfg["power"].get("max_focus_nj"), self.job
        if most is None or job is None or job["stop"].is_set() or job.get("leader") is not None:
            return
        nj = self.pulse_nj(self.percent)
        if nj is not None and nj * reaches_focus(self.cfg) > self.FOCUS_ROOM * float(most):
            self._msg(f"Stopped, because the stage went up: a pulse has about {nj * reaches_focus(self.cfg):.3g} nJ at the focus there, and {float(most):g} nJ are allowed "
                      "(power.max_focus_nj). Lower the laser power first.", "ERROR")
            self.stop()

    def set_scan_shutter(self, is_open: bool) -> None:
        """That of the microscope, during Live. A recording has it open from its first to its last image: it is the start signal of the auxiliary recorder. Without a
        scan the beam would stand still on one point of the sample, and burn it."""
        if self.state == "recording":
            raise RuntimeError("The shutter stays open during a recording. To close it, press Stop.")
        if self.state != "live":
            raise RuntimeError("Press Live first: it opens the shutter while the beam moves. Without a scan the beam would stand still on one point of the sample.")
        self.commands.put(("shutter", bool(is_open)))

    def set_laser_shutter(self, is_open: bool) -> None:
        """The laser's own shutter. The one of the microscope follows the scan."""
        if is_open:
            self._not_measuring_power()
            self._not_testing()
        self.links["imaging_laser"].do(lambda d: d.set_shutter(is_open), "shutter")
        self._note(f"Laser shutter {'opened' if is_open else 'closed'}")

    def power_mw(self, percent: float | None) -> float | None:
        """mW at the sample, None where it was not measured."""
        if percent is None:
            return None
        return mw_at(self.cfg["power"], percent, self.wavelength_nm, self.cfg.get("_power_curves"))

    def pulse_nj(self, percent: float) -> float | None:
        """Energy of a pulse at the surface of the sample. None: the power was not measured, or the number of pulses is not entered."""
        return pulse_nj(self.cfg, self.power_mw(percent))

    def set_power(self, percent: float) -> None:
        if not 0 <= percent <= float(self.cfg["power"]["max_percent"]):
            raise ValueError(f"Laser power {percent:g} % is outside 0 to {float(self.cfg['power']['max_percent']):g} %.")
        self._not_compensated("power_on", "The laser power")
        if percent:
            self._not_testing()
        self._not_measuring_power()
        self._not_on_the_way()
        if self.percent is None:
            raise RuntimeError(UNKNOWN)
        self._check_light(percent)
        self.links["power"].do(lambda d: d.set_percent(percent), "power")
        self._note(f"Laser power {percent:g} %", key="power")

    # ---- a wave plate that is turned in steps (plate.py)
    def _free_plate(self) -> None:
        if "steps" not in self.links["power"].state:
            raise RuntimeError("The laser power control of this setup is not turned in steps, or not connected.")
        self._not_measuring_power()
        self._not_on_the_way()

    def turn_plate(self, counts: int) -> None:
        """Back if negative. Also during a recording, which notes it."""
        self._free_plate()
        self._not_testing()
        self.links["power"].do(lambda d: d.turn(counts), "power")
        self._note(f"Wave plate turned by {counts:+d} counts")

    def mark_plate(self, most: bool) -> None:
        """The light is the most, or the least, where it stands. With both marks it goes to 0 %."""
        self._not_recording("The marks of the wave plate")
        self._free_plate()
        self.links["power"].do(lambda d: d.mark(most), "mark")

    def forget_plate(self) -> None:
        """Its marks. It stays where it is."""
        self._not_recording("The marks of the wave plate")
        self._free_plate()
        self.links["power"].do(lambda d: d.forget(), "mark")

    def set_second_power(self, percent: float) -> None:
        """Of the second laser, that takes turns with the imaging laser."""
        self._not_measuring_power()
        self._not_on_the_way()
        self.links["power"].driver.check_second(percent)
        self.links["power"].do(lambda d: d.set_second(percent), "second power")
        self._note(f"{self.cfg['second_laser']['name']} {percent:g} %", key="second power")

    def second_mw(self, percent: float) -> float | None:
        full = self.cfg["second_laser"]["mw_at_full"]
        return None if full is None else percent / 100 * float(full)

    def set_lasers(self, n: int) -> None:
        """1: the imaging laser alone. 2: both take turns, frame by frame. For the next scan."""
        self._not_recording("The number of lasers")
        if n == 2 and not self.cfg["second_laser"]["present"]:
            raise ValueError("This setup has no second imaging laser.")
        self.cfg["acquisition"]["lasers"] = int(n)

    def set_pinhole(self, um: float) -> None:
        """Only on a setup for confocal imaging with one photon."""
        self._not_recording("The pinhole")
        self.links["pinhole"].do(lambda d: d.choose(um), "pinhole")
        self._note(f"Pinhole {um:g} µm")

    def set_gain(self, k: int, percent: float) -> None:
        self._not_compensated("gain_on", "The PMT gain")
        self._not_on_the_way()
        self.links["detector"].do(lambda d: d.set_gain(k, percent), f"gain{k}")
        self._note(f"{pmt_name(self.cfg, k)} gain {percent:g} %", key=f"gain{k}")

    def set_pmt(self, k: int, on: bool) -> None:
        if on:
            self._not_measuring_power()
            self._not_testing()
            self._require_light()
            self._pmt_asked = time.monotonic()
        self.links["detector"].do(lambda d: d.set_on(k, on), f"on{k}")
        self._note(f"{pmt_name(self.cfg, k)} {'on' if on else 'off'}")

    def set_opto(self, on: bool, power_mw: float | None = None) -> None:
        if on:
            self._not_measuring_power()
            self._not_testing()
            self._require_light()

        def do(d):
            if power_mw is not None:
                d.set_power(power_mw)
            d.set_emission(on)
        self.links["laser"].do(do, "opto")
        self._note(f"Opto laser {'on' if on else 'off'}" + (f", {power_mw:g} mW" if on and power_mw is not None else ""), key="opto")

    def opto_pulses(self, scan: ScanPlan, plan: OptoPlan, duration_s: float | None = None) -> tuple[Pulses | None, list, list]:
        """(pulses, errors, warnings) of a plan with the present settings."""
        if not self.has_opto:
            return None, ["the opto laser is controlled by the auxiliary computer (Settings, General)." if self.opto_on_aux
                          else "This setup has no opto laser (Settings, General)."], []
        if flicker.is_timed(self.flicker["mode"], self.cfg):
            return None, ["not while the monitor flickers: the NI board has only one timing for digital lines. Switch the flicker off."], []
        if self.calibration_outdated and any(ev.targets for ev in plan.events):
            return None, ["the settings of the scanner have changed since the {} was calibrated. Calibrate it again.".format("hologram" if self.holograms else "scan head")], []
        if self.same_beam and plan.events and abs(self._on_the_way()[1] - self.wavelength_nm) >= 1.5:
            return None, ["the laser is still tuning, and the power at the sample depends on the wavelength. Wait until it is there."], []
        return make_pulses(plan, self.cfg, scan.line_rate_hz, duration_s, self.calibration, self.wavelength_nm, self.cfg.get("_power_curves"))

    def set_resonance(self, on: bool) -> None:
        """The resonant scanner alone. It stays on until this or the end of the program; a scan and the monitor flicker turn it on, too."""
        self._need("scanner")
        if not self.resonant:
            raise ValueError("This setup has no resonant scanner.")
        if not on:
            if self.job is not None or self.state != "idle":
                raise RuntimeError("The resonant scanner cannot be turned off while images are taken. Press Stop first.")
            if flicker.is_timed(self.flicker["mode"], self.cfg):
                raise RuntimeError("The pulses of the resonant scanner are the clock of the monitor flicker. Turn the flicker off first.")
        self._swings(on)  # corrected when the board refuses
        self.commands.put(("resonance", on))
        self._note(f"Resonant scanner {'on' if on else 'off'}")

    def _swings(self, on: bool) -> None:
        self.resonance_since = (self.resonance_since or time.monotonic()) if on else None

    def set_flicker(self, mode: str) -> None:
        """Of the monitor: off (lit all the time), flicker or dark. It goes on between the scans."""
        if mode not in flicker.MODES:
            raise ValueError(f"Monitor flicker: {mode}?")
        self._need("scanner")
        if mode == "flicker" and not flicker.possible(self.cfg):
            raise ValueError("The monitor can only flicker with a resonant mirror: its pulses are the clock.")
        times = []
        if flicker.is_timed(mode, self.cfg):
            times = flicker.times_of(self.cfg)
            wrong = flicker.problem(times, self.cfg)
            if wrong:
                raise ValueError(wrong)
            if self.job is not None and self.job.get("pulses") is not None:
                raise RuntimeError("The monitor cannot flicker while opto pulses are played: the NI board has only one timing for digital lines.")
        self.flicker = {"mode": mode, "times": times}  # corrected when the board refuses
        self.commands.put(("flicker", (mode, times)))
        self._note({"off": "Monitor lit all the time", "dark": "Monitor dark",
                    "flicker": f"Monitor flicker, {' / '.join(map(str, times))} µs"}[mode])

    def set_flicker_times(self, times=None) -> None:
        """Lit, dark, lit, dark after the pulse of a period, in µs; None: calculated. They belong to the setup and are kept."""
        self._not_recording("The times of the monitor flicker")
        times = flicker.calculated(self.cfg) if times is None else [int(t) for t in times]
        wrong = flicker.problem(times, self.cfg)
        if wrong:
            raise ValueError(wrong)
        enforced.allow(self.cfg, {"flicker": {"timing_us": times}})
        self.cfg["flicker"]["timing_us"] = times
        waiting = self.cfg.get("_pending") or {}
        if "flicker" in waiting:  # lines that were changed in Settings and wait for a restart
            waiting["flicker"]["timing_us"] = list(times)
        if flicker.is_timed(self.flicker["mode"], self.cfg):
            self.set_flicker(self.flicker["mode"])
        save_overrides(self.cfg, {"flicker": waiting.get("flicker") or self.cfg["flicker"]})

    @property
    def calibration_outdated(self) -> bool:
        return self.calibration is not None and self.calibration.made_with != geometry(self.cfg)

    def set_calibration(self, calibration: GalvoCalibration) -> None:
        """Of the scan head. The one before stays beside it, with .old at the end."""
        self.calibration, file = calibration, self._calibration_file
        if file is None:
            return
        new = file.with_suffix(".tmp")
        calibration.save(new)
        if file.exists():
            replace_file(file, file.with_name(file.name + ".old"))
        replace_file(new, file)

    def _arm_opto(self, pulses: Pulses) -> Pulses:
        """Power and emission before the start. Its TTL line stays low until the first pulse, so there is no light yet. With holograms the first pattern is
        on the light modulator before that."""
        self._check_first_use(pulses)
        if pulses.patterns:
            pulses = self._first_pattern(pulses)

        def do(d):
            d.set_power(pulses.power_mw)
            d.set_emission(True)
            d.wait_for_light(float(pulses.on[0]) / pulses.line_rate_hz if len(pulses.on) else 0.0)
        try:
            link = self.links["laser"]
            link.do(do, quiet=True).result(timeout=5 + getattr(link.driver, "START_S", 0.0))
        except Exception as error:
            self.make_safe()
            raise RuntimeError(f"Opto laser: {str(error) or 'no answer'}") from None
        return pulses

    def _check_first_use(self, pulses: Pulses) -> None:
        """What the laser itself does not know of: the light also goes through the modulator of the imaging laser, or over the light modulator, and their first
        checks may not be done (firstuse.py)."""
        if pulses.visit is not None and len(pulses.visit.percent) and (first := getattr(self.links["power"].driver, "first_use", None)):
            first.check("Power of a pulse", float(max(pulses.visit.percent)), "percent")
        if pulses.patterns and (first := getattr(self.links["slm"].driver, "first_use", None)):
            first.check("Laser power on the light modulator", 100 * pulses.power_mw / float(self.cfg["laser"]["max_power_mw"]), "percent")

    def _first_pattern(self, pulses: Pulses) -> Pulses:
        self._need("slm")
        self._no_patterns()
        pulses = replace(pulses, show_from=self._shown_until)
        shower = slm.Shower(self.links["slm"], self.world, slm.Optics.of(self.cfg), pulses, float(self.cfg["slm"]["settle_ms"]) / 1000,
                            lambda text: self._msg(text, "ERROR"))
        self._shown_until += len(shower.order)
        self._shower = shower
        try:
            shower.start()
        except Exception as error:
            self.make_safe()
            raise RuntimeError(f"Light modulator: {str(error) or 'no answer'}") from None
        return pulses

    def _no_patterns(self) -> None:
        shower, self._shower = self._shower, None
        if shower is None:
            return
        shower.stop()
        if shower.slowest_s * 1000 > float(self.cfg["slm"]["write_ms"]):
            self._msg(f"The light modulator took up to {shower.slowest_s * 1000:.0f} ms for a pattern, longer than the {float(self.cfg['slm']['write_ms']):g} ms in the "
                      "settings (slm.write_ms). Enter more there: else pulses can stay dark.", "WARN")

    def light_state(self) -> dict:
        """What is lit and what detects right now, for the light path on the Optics page."""
        laser, power, pmt, opto = (self.links[k].state if k in self.links and self.links[k].connected else {}
                                   for k in ("imaging_laser", "power", "detector", "laser"))
        percent = self.percent if power else 0.0
        return {"state": self.state, "scanning": self.state in ("live", "recording"),
                "nm": float(laser.get("wavelength_nm") or 0), "laser_shutter": laser.get("shutter", False) not in (False, 0),
                "laser_shutter_words": shutter_words(laser),
                "percent": None if percent is None else round(percent, 1), "mw": self.power_mw(percent) if laser else None, "nj": self.pulse_nj(percent) if laser else None,
                "pmts": [None if self.pmts_by_hand else False] * len(self.channels) if not pmt.get("on") else [bool(on) for on in pmt["on"]],  # None: not known
                "opto": bool(opto.get("emission")), "opto_mw": float(opto.get("power_mw") or 0)}

    def _not_recording(self, what):
        if self.state == "recording":
            raise RuntimeError(f"{what} cannot be changed during a recording.")

    def _not_finding(self):
        for job in (self.finder, self.focus_finder, self.place_image, self.pixel_size, self.psf, self.sample_power, self.distortion, self.fret):
            if job.busy:
                raise RuntimeError(f"{job.busy}: wait, or press Stop.")
        self._not_touring()

    def _not_measuring_power(self):
        if self.sample_power.busy:
            raise RuntimeError("The laser power at the sample is being measured: wait, or press Stop.")

    def _not_testing(self):
        """The shutter may be open and the beam stands still, or a PMT is on."""
        if name := self.by_hand.busy:
            raise RuntimeError(f"An output is tried by hand ({name}): switch it off first, page Channels.")

    def _not_touring(self):
        if self.tour.busy and not self.tour.starting:
            raise RuntimeError(f"{self.tour.busy}: wait, or press Stop.")

    def _not_on_the_way(self):
        """To the next location, where power and gain are set to the values of that one."""
        if self.tour.busy and self.state != "recording":
            raise RuntimeError(f"{self.tour.busy}: wait, or press Stop.")

    @property
    def busy_with(self) -> str:
        """The job that has the stage or the live view for itself, in words."""
        return (self.finder.busy or self.focus_finder.busy or self.place_image.busy or self.pixel_size.busy or self.psf.busy or self.head.busy or self.tour.busy
                or self.sample_power.busy or self.distortion.busy or self.fret.busy or self.stage_values.busy)

    def _cancel_jobs(self) -> None:
        for job in (self.finder, self.focus_finder, self.place_image, self.pixel_size, self.psf, self.tour, self.sample_power, self.distortion, self.fret):
            job.cancel()

    def _not_calibrating(self):
        if self.head.busy:
            raise RuntimeError(f"{self.head.busy}: wait, or press Stop.")

    def _not_compensated(self, key, what):
        if self.state == "recording" and self.job["plan"].uses_z and self.job["cfg"]["zseries"][key]:
            raise RuntimeError(f"{what} is set by the depth compensation during this recording.")

    def _note(self, text, key=None) -> None:
        """What was changed during a recording is saved with it."""
        if self.state == "recording" and self.job:
            changes = self.job["changes"]
            frame = int(self.progress.get("saved", 0))
            if key and changes and changes[-1].get("key") == key and time.time() - changes[-1]["time"] < 1:
                changes.pop()  # one move of a slider is one change
            changes.append({"key": key, "time": time.time(), "frame": frame, "text": text})

    # ---- stage
    def position(self) -> dict:
        """As the controller counts it: axis -> µm."""
        return {a: v for a, v in self.links["stage"].state.items() if a in AXES}

    def shown_position(self) -> dict:
        return self.map.relative(self.position())

    def go(self, target: dict) -> None:
        """One axis or several at once, absolute as the controller counts. For steps by hand; go_to is for places."""
        self._stage_free()
        stage = self.links["stage"]
        target = {a: float(v) for a, v in target.items() if a in stage.state["axes"]}
        stage.driver.check(target)
        if self.state == "live" and self.job["scan"].planes_um and "z_fine" in target:
            lens.check_planes(self.cfg, self.job["scan"], target["z_fine"])  # those that are imaged now
        self._way = None
        self.order_stage(target)

    def order_stage(self, target: dict, quiet: bool = False):
        """Future: False if the move was dropped, because Stop was pressed while it waited."""
        stops = self._stops

        def move(d):
            if stops != self._stops:
                return False
            d.move_to(target)
            return True
        return self.links["stage"].do(move, quiet=quiet)

    def halt_stage(self) -> None:
        """Before everything that waits; moves that wait are dropped."""
        self._stops += 1
        self.links["stage"].do(lambda d: d.stop(), first=True)

    @property
    def stage_released(self) -> str:
        """Why the control box has the stage; empty: pyRIS moves it."""
        return self.links["stage"].state.get("released", "")

    @property
    def stage_room(self) -> dict:
        """axis: (low, high), how far it still may go from here, both positive; empty while the control box has it."""
        room, at = dict(self.links["stage"].state.get("room") or {}), self.position()
        return {a: (max(0.0, at[a] - low), max(0.0, high - at[a])) for a, (low, high) in room.items() if a in at}

    @property
    def stage_locked(self) -> bool:
        """pyRIS moves the stage at no time, see devices.locked. Changed in the settings, for the next start."""
        return locked(self.cfg)

    def lock_stage(self) -> None:
        """At once: stops, and moves nothing until it was allowed in the settings and the program was started again."""
        self.cfg["stage"]["shared_line"] = True
        self._cancel_jobs()
        self._way = self._target = None
        self._stops += 1
        if self.links["stage"].connected:
            self.links["stage"].do(lambda d: d.release(LOCKED), first=True)

    def leave_stage(self) -> None:
        """To the control box: stops, and moves nothing until take_stage()."""
        self._cancel_jobs()
        self._way = self._target = None
        self._stops += 1
        self.links["stage"].do(lambda d: d.release(HANDED_OVER), first=True)

    def take_stage(self) -> None:
        self.links["stage"].do(lambda d: d.take())

    def _stage_free(self) -> None:
        self._not_recording("The stage position")
        self._not_finding()
        self._not_calibrating()
        if self.stage_locked:
            raise RuntimeError(LOCKED)
        if not self.links["stage"].connected:
            raise RuntimeError(f"Stage: not connected. {self.links['stage'].error}")
        self.need_stage_control()

    def need_stage_control(self) -> None:
        if self.stage_locked:
            raise RuntimeError(LOCKED)
        if self.stage_released:
            raise RuntimeError("The control box has the stage: press Take control on the Stage panel first.")

    def go_to(self, at: dict, only_z: bool = False) -> None:
        """To a saved place. Its depth is fine + coarse z, and only fine z moves; coarse z stays where the user left it."""
        self._stage_free()
        if only_z:
            at = {a: v for a, v in at.items() if a.startswith("z")}
        way = self.way_to(at, self.position())
        self._way = mark = object()
        threading.Thread(target=self._go_steps, args=(way, mark), name="stage way", daemon=True).start()

    def way_to(self, at: dict, now: dict) -> list[dict]:
        """The steps of a go-to from `now`. ValueError if it is refused."""
        stage, s = self.links["stage"], self.cfg["stage"]
        turn = float(at.get("rotation", 0.0)) - now.get("rotation", float(at.get("rotation", 0.0)))
        if abs(turn) > 0.5:  # turning it by itself, close to the animal, is not for a go-to
            raise ValueError(f"That place was saved with the rotation {abs(turn):.1f}° farther to the {'right' if turn > 0 else 'left'}. Go-to "
                             "does not turn anything: turn it by hand first, with room around the objective.")
        if "z_fine" in now and any(a.startswith("z") for a in at):
            by = depth(at) - depth(now)
            if abs(by) > float(s["max_goto_um"]):
                raise ValueError(f"That z is {abs(by):,.0f} µm {'deeper' if by > 0 else 'higher'}. Go-to moves only fine z, at most "
                                 f"{float(s['max_goto_um']):g} µm: first bring coarse z nearer at the microscope.")
        for a in ("x", "y"):
            if a in at and a in now and abs(at[a] - now[a]) > float(s["max_goto_xy_um"]):
                raise ValueError(f"That place is {abs(at[a] - now[a]):,.0f} µm away in {a}. Go-to moves at most {float(s['max_goto_xy_um']):g} µm: "
                                 "check that the stage still counts as when it was saved, then go nearer by hand.")
        play, low = float(s["backlash_um"]), s["axes"].get("z_fine", {}).get("min")
        way = moves(now, at, play)
        if low is not None and way and "z_fine" in way[-1]:  # as much play as there is room for
            way = moves(now, at, max(0.0, min(play, way[-1]["z_fine"] - float(low))))
        for step in way:
            try:
                stage.driver.check(step)
            except ValueError as error:
                raise ValueError(f"{error} Go-to moves only fine z: change coarse z at the microscope first."
                                 if "z_fine" in step else str(error)) from None
        return way

    @property
    def on_the_way(self) -> bool:
        """A go-to has not ended yet."""
        return self._way is not None

    def _z_now(self) -> float:
        at = self.position()
        if not any(a.startswith("z") for a in at):
            raise RuntimeError("The stage gives no z position.")
        return depth(at)

    def zero_z(self) -> None:
        """The relative z counts from here. Nothing moves, and neither the origin nor saved places change."""
        self.map.set_zero_z(self._z_now())

    @property
    def relative_z(self) -> float | None:
        """Fine + coarse z from where it was last set to 0. None: it never was, or the stage gives no z."""
        at = self.position()
        if self.map.zero_z is None or not any(a.startswith("z") for a in at):
            return None
        return depth(at) - self.map.zero_z

    def keep_z(self) -> None:
        """Remember this z (fine + coarse), for example before the objective is lifted."""
        at = self.position()
        self.mouse.check()
        self.map.keep_z(self._z_now())
        self._msg(f"z kept: {depth(self.map.relative(at)):.1f} µm (fine + coarse)")

    def go_to_z(self, z: float | None = None) -> None:
        """To a depth (fine + coarse), or to the one that was kept."""
        if z is None:
            self.mouse.check()
        z = self.map.kept_z if z is None else z
        if z is None:
            raise RuntimeError("No z was kept.")
        self.go_to({"z_fine": float(z)})

    def _go_steps(self, steps, way) -> None:
        try:
            for step in steps:
                self._move_and_wait(step, lambda: self._way is not way)
        except Exception as error:
            self._msg(f"Stage: {str(error) or 'no answer'}", "ERROR")
        finally:
            if self._way is way:
                self._way = None

    def _move_and_wait(self, target: dict, cancelled) -> bool:
        """Until the stage says that it is there and stands still: within the tolerance it can still be moving. Asks the stage; no
        frame is timed by this."""
        stage, s = self.links["stage"], self.cfg["stage"]
        near = {a: float(s["tolerance_deg" if a == "rotation" else "tolerance"]) for a in target}
        if cancelled():
            return False
        if self.order_stage(target, quiet=True).result(timeout=10) is False:
            return False
        end, last = time.monotonic() + float(self.cfg["stage"]["timeout_s"]), None
        while not cancelled():
            at = stage.do(lambda d: d.follow(), quiet=True).result(timeout=10)
            if last is not None and all(abs(at[a] - v) <= near[a] and abs(at[a] - last[a]) <= near[a] / 4 for a, v in target.items()):
                return True
            last = at
            if time.monotonic() > end:
                self.give_up_stage(f"It did not reach {', '.join(f'{a} {v:g}' for a, v in target.items())}.")
            time.sleep(0.02)
        return False

    def give_up_stage(self, why: str) -> None:
        """Somebody has to look at it: stops it, and no job may move it on or back."""
        self.links["stage"].do(lambda d: d.release(why), quiet=True, first=True).result(timeout=10)
        raise RuntimeError(why)

    def step_stage(self, axis: str, by: float) -> None:
        """Relative to where the axis is on its way to, so that several clicks add up."""
        now = self.position()
        if axis not in now:
            raise RuntimeError(f"The stage has no axis {axis}.")
        last = self._target
        start = last[1] if last and last[0] == axis and time.monotonic() - last[2] < 1.0 else now[axis]
        self.go({axis: start + by})
        self._target = (axis, start + by, time.monotonic())

    def stop_stage(self) -> None:
        self._cancel_jobs()
        self._way = self._target = None
        self.halt_stage()

    def set_origin(self, images: dict | None = None) -> None:
        """images: of place_image, taken here. With a mouse they become the reference images of its origin."""
        at = self.position()
        if not at:
            raise RuntimeError("The stage gives no position.")
        if self.mouse.mouse:
            self.mouse.set_origin(images)
        else:
            self.map.set_origin(at)
        self._msg("Origin of the stage set at the current location")

    def save_location(self, name: str = "", images: dict | None = None):
        """images: of place_image, taken here, to find it again: in the folder of the mouse, or without one in the folder for records."""
        at = self.position()
        if not at:
            raise RuntimeError("The stage gives no position.")
        self.mouse.check()
        check_place(images, at)
        place = self.map.add(at, name, self.session.get("subject_id", ""), chosen_roi(self.cfg),
                             {"on": True, **present_settings(self, at)})
        if self.mouse.mouse:
            self.mouse.store(place, images)
            self.map.save()
        elif images:
            place.kept = {"file": str(self._save_images(images))}
            self.map.save()
        return place

    def save_image(self, place, images: dict) -> None:
        """A new reference image for the saved location at which the stage is."""
        self.mouse.check()
        if place is not self.mouse.here():
            raise RuntimeError(f"The stage is not at {place.name}: go there first.")
        check_place(images, self.position())
        if self.mouse.mouse:
            self.mouse.store(place, images)
        else:
            place.kept = {**place.kept, "file": str(self._save_images(images)), "turned": 0.0}
        place.at = {a: round(float(v), 3) for a, v in self.position().items()}
        if place.kept.get("origin"):
            self.map.origin = dict(place.at)
        self.map.save()

    def _save_images(self, images: dict) -> Path:
        folder, stamp, n = records_folder(self.cfg), time.strftime("%Y%m%d_%H%M%S"), 1
        folder.mkdir(parents=True, exist_ok=True)
        while (path := folder / f"{stamp}{f'_{n}' if n > 1 else ''}_rois.json").exists():
            n += 1
        scan, _ = self.plan()
        roi, full = (scan.shown, scan.full) if scan else ((0, 0, 0, 0), (0, 0))
        return save_rois(path, roi, full, images, self._stage_info(), "The reference image of a saved location.")[0]

    def keep_location(self, place):
        """A place of the loaded file becomes a saved location of this setup, with what was recorded there if the file says it."""
        self.mouse.check()
        names, name, n = {x.name for x in self.map.locations}, place.name, 2
        while name in names:
            name, n = f"{place.name} ({n})", n + 1
        record = place.record if "kind" in place.record else present_settings(self, place.at)
        new = self.map.add(place.at, name, place.mouse, place.roi, {**record, "on": True})
        if place.kept.get("file") and not self.mouse.mouse:
            new.kept = {"file": str(place.kept["file"])}
            self.map.save()
        return new

    # ------------------------------------------------------------------ planning, ROIs, display
    def plan(self, settings: dict | None = None, opto: OptoPlan | None = None) -> tuple[ScanPlan | None, Acquisition]:
        """What the present settings give, or those of one of several locations (tour.py), with its own stimulation; what is wrong with them is in .errors."""
        opto = self.opto_plan if opto is None else opto
        try:
            scan = make_plan(self.cfg)
            waveforms_of(self.cfg, scan)
            self.check_piezo(piezo.volts_of(scan))
            if scan.planes_um and "z_fine" in self.position():
                lens.check_planes(self.cfg, scan, self.position()["z_fine"])
        except ValueError as error:
            return None, Acquisition(self.cfg["acquisition"]["type"], errors=[str(error)])
        nm = max(self._on_the_way(), key=lambda v: mw_at(self.cfg["power"], 100, v, self.cfg.get("_power_curves")) or 0)  # the one with the most light
        plan = plan_acquisition(settings or self.cfg, scan, nm)
        if self.stim.uses("opto") and opto.events:
            if plan.uses_z:
                plan.errors.append("Opto stimulation needs a time series: during a z series the stage moves between the depths. "
                                   "Delete the events or choose Time series.")
            else:
                plan.pulses, errors, warnings = self.opto_pulses(scan, opto, plan.seconds)
                plan.errors += [f"Opto stimulation, {e}" for e in errors]
                plan.warnings += warnings
        return scan, plan

    def check_piezo(self, volts) -> None:
        """ValueError if the piezo would bring the objective deeper than the stage may go."""
        stage = self.links["stage"].driver if "stage" in self.links else None
        piezo.check(self.cfg, self.position() if stage is not None else {}, stage.d["axes"].get("z_fine") if stage is not None else None, volts)

    def piezo_not_counted(self) -> str:
        """What is missing to compare the way of the piezo with the travel of the stage; empty: nothing, or there is no piezo."""
        cfg, stage = self.cfg, self.links["stage"].driver if "stage" in self.links else None
        if lens.present(cfg) or not cfg["scanner"].get("piezo"):
            return ""
        missing = [words for words, there in (
            ("how many µm the piezo moves for 1 V, and in which direction (Settings, Scanner)", piezo.um_per_v(cfg) is not None),
            ("the allowed travel of fine z (Settings, Stage)", stage is not None and (stage.d["axes"].get("z_fine") or {}).get("max") is not None),
            ("the place of the stage, which gives none now", "z_fine" in self.position() if stage is not None else False)) if not there]
        return "; ".join(missing)

    def _count_piezo(self) -> None:
        """For fine z: with the voltages that are chosen, and with those of the last scan, because the piezo stands there until the next one."""
        stage = self.links["stage"].driver if "stage" in self.links else None
        if stage is not None:
            stage.below_um = piezo.below_highest(self.cfg, (*piezo.chosen_volts(self.cfg), *self._piezo_volts))

    def set_averaging(self, lines: int, frames: int, pixel_us: float | None = None) -> None:
        """For the next scan. pixel_us: dwell time, only with two galvos."""
        self._not_recording("Averaging")
        self.cfg["acquisition"].update(line_average=int(lines), frame_average=int(frames))
        if pixel_us is not None and not self.resonant:
            self.cfg["acquisition"]["pixel_us"] = float(pixel_us)
            set_timing(self.cfg)

    def set_line_offset(self, samples: int) -> None:
        """Samples added to the start delay, so that the lines of both directions fit. At once in live view."""
        self._not_recording("The phase offset")
        if int(self.cfg["digitizer"]["start_delay"]) + int(samples) < 0:
            raise ValueError("The phase offset would start the lines before their trigger.")
        self.cfg["acquisition"]["line_offset"] = int(samples)
        if self.state == "live":
            self.commands.put(("line_offset", int(samples)))

    def line_offset_from(self, images) -> int:
        """The offset at which the two directions would fit in these images: of the running live view, without the flyback."""
        if self.job and self.job["scan"].line_average > 1:
            raise RuntimeError("Each line on the screen is now the mean of both scan directions, so their offset cannot be seen. Set Line averaging to "
                               "Off, press Measure phase, and set it again.")
        first = int(self.cfg["scan"]["flyback_lines"])
        shift, sure = max((line_shift(a, first) for a in images), key=lambda x: x[1], default=(0.0, 0.0))
        if sure < 0.2:
            raise RuntimeError("The images show too little to measure the phase offset. Go to bright cells or average more frames.")
        return self.line_offset_for(shift)

    def line_offset_for(self, shift: float) -> int:
        """The offset at which lines fit that are now so many pixels apart."""
        # one sample more moves the lines of one direction to the left and those of the other to the right
        return int(self.cfg["acquisition"]["line_offset"]) + round(shift * float(self.cfg["digitizer"]["samples_per_pixel"]) / 2)

    def roi_from_drawing(self, *roi) -> list[int]:
        """The imaging region that shows what was drawn: the lines of the flyback come on top."""
        x, y, w, h = roi
        top = max(0, y - int(self.cfg["scan"]["flyback_lines"]))
        return list(snap_roi((x, top, w, y + h - top), self.cfg["scan"]))

    def _display(self, recording: bool | None = None, **extra) -> dict:
        """recording: that is about to begin."""
        d, on, hz = self.cfg["display"], True, 20.0
        if self.state == "recording" if recording is None else recording:
            on, hz = bool(d["live_during_recording"]) and self.live_limit != 0, float(d["live_rate_hz"])
            hz = min(hz, self.live_limit or hz)
        average = int(self.cfg["acquisition"]["average"])
        if self.registering and self.job:  # the rest is averaged after the images were moved; of one image on screen to the next the animal hardly moves
            average = min(average, max(1, round(self.job["scan"].rate_hz / max(hz, 0.1))))
        return {"on": on, "hz": hz, "average": average, "layer": self.layer, **extra}

    def update_display(self) -> None:
        """After a change of the averaging, the layer on screen, or the live view during recording."""
        if self.flim:
            self.flim.show_again()
        if self.job:
            more = {} if self.regions else self._traced(self.job["scan"])
            self.commands.put(("display", self._display(**more)))

    def set_registered(self, on: bool, drift=(0, 0)) -> None:
        """The images on screen are registered (engine/registration.py). drift: (lines, pixels) by which they are moved, without what is fast: the ROIs, which are
        drawn on them, read their live traces there. Called again and again."""
        drift = tuple(drift) if on else (0, 0)
        now = time.monotonic()
        if (bool(on), drift) == (self.registering, self.drift) or on == self.registering and now - self._drift_told < self.DRIFT_EVERY_S:
            return
        self.registering, self.drift, self._drift_told = bool(on), drift, now
        if self.job:
            self.commands.put(("display", self._display(**self._traced(self.job["scan"]))))

    def regions_now(self) -> list:
        """The ROIs where their cells are in the images as they come."""
        regions = self.regions
        if self.distortion.on and self.job:
            regions = self._bent(self.job["scan"], back=False)
        return [moved(r, -self.drift[1], -self.drift[0]) for r in regions] if any(self.drift) else regions

    def _bent(self, scan, back: bool) -> list:
        """The ROIs from the corrected images on those as they are scanned; back: the other way. One that lies outside becomes a point beside the image,
        so that the traces stay those of the same ROIs."""
        out = []
        for r in self.regions:
            c = self.distortion.of(scan, r.layer)
            out.append(r if c is None else c.region(r, back) or replace(r, shape="rect", x=-10.0, y=-10.0, width=1.0, height=1.0, corners=()))
        return out

    def set_corrected(self, on: bool) -> None:
        """The images on screen are corrected for the distortion of the mirror from now on, or not any more. The ROIs stay on their cells."""
        on = bool(on) and self.distortion.usable
        if on == self.distortion.on:
            return
        scan = self.job["scan"] if self.job else self.plan()[0]
        if self.regions and scan is not None and self.distortion.usable:
            regions = self._bent(scan, back=on)
            self.distortion.on = on
            self.set_regions([r for r in regions if r.x > 0 or r.y > 0])
        self.distortion.on = on

    def change_correction(self, change) -> None:
        """change(): another measurement holds afterwards. The ROIs stay on their cells."""
        on = self.distortion.on
        self.set_corrected(False)
        change()
        self.set_corrected(on)

    def _follow_focus(self) -> None:
        """With another focus the ROIs lie on other pixels of the images as they are scanned."""
        if not (self.distortion.on and self.regions and self.job and self.state in ("live", "recording")):
            return
        at = round(self.distortion.focus_of(self.job["scan"], 0) / 2)
        if at != self._corrected_at:
            self._corrected_at = at
            self.commands.put(("display", self._display(**self._traced(self.job["scan"]))))

    def set_live_during_recording(self, on: bool) -> None:
        self.cfg["display"]["live_during_recording"] = bool(on)
        self.update_display()

    def limit_live(self, hz: float | None) -> None:
        """The closed loop needs the computer (gui/live_view.py): at most so many images per second for the screen while recording, 0: none."""
        self.live_limit = hz
        if self.state == "recording":
            self.update_display()

    def set_regions(self, regions) -> None:
        """ROIs in pixels of the full field. Their live traces start again."""
        self.regions = list(regions)
        self.traces.set_regions(self.regions)
        if self.flim:
            self.flim.show_again()
        if self.job:
            self.commands.put(("display", self._display(**self._traced(self.job["scan"]))))

    def _in_frame(self, scan) -> list:
        _, _, w, h = scan.roi
        return [moved(r, -scan.roi[0], -scan.roi[1]) for r in self.regions_now()] or \
            [Region("Whole image", "rect", w / 2, h / 2, width=w, height=h, layer=self.layer)]

    def _traced(self, scan) -> dict:
        """The ROIs for the live traces. None in the small field for beads: they are places of the full field."""
        return {"regions": self._in_frame(scan) if scan.zoom == 1 else [], "key": self.traces.key}

    def latest_frame(self, i: int):
        got = self.previews[i].get(self._seq[i])
        if got is None:
            return None
        self._seq[i] = got[0]
        return got[1], got[2]

    def _stage_info(self) -> dict:
        m = self.finder.px_per_um
        return {"position": self.position(), "origin": dict(self.map.origin), "mouse": self.session.get("subject_id", ""),
                "px_per_um": None if m is None else m.tolist(), "locations": self.map.to_dict()["locations"]}

    def save_snapshot(self, frames: dict) -> list[str]:
        """The images on screen as 16 bit PNG (negative values are 0) in records_folder/snapshots."""
        import numpy as np
        folder = records_folder(self.cfg) / "snapshots"
        folder.mkdir(parents=True, exist_ok=True)
        saved, at = [], time.strftime("%Y%m%d_%H%M%S")
        at = next(a for a in (at, *(f"{at}-{n}" for n in range(2, 1000))) if not any((folder / f"{a}_{name}.png").exists() for name in frames))  # two in one second
        for name, frame in frames.items():
            saved.append(f"{at}_{name}.png")
            write_png16(folder / saved[-1], np.clip(frame, 0, None).astype(np.uint16))
        self._msg(f"Snapshot: {', '.join(saved)} in {folder}")
        return saved

    # ------------------------------------------------------------------ run
    def _require_idle(self) -> None:
        if self.state != "idle":
            raise RuntimeError(f"Not possible now ({self.state}).")
        self.by_hand.off()
        self._not_touring()
        self._not_measuring_power()

    def _require_light(self) -> None:
        """Before anything shines or detects. Switching off is never refused."""
        if why := self.other_light():
            raise RuntimeError(why)

    @property
    def light_in_use(self) -> str:
        """What this engine does now that needs the optical path for itself, or an empty text. A PMT that is on counts: the light of another
        engine can destroy it."""
        if self.state not in ("idle", "starting"):
            return self.state
        now = self.light_state()
        if any(now["pmts"]) or time.monotonic() - self._pmt_asked < lightpath.ANSWER_S:
            return "PMTs are on"
        return self.busy_with or (f"{self.by_hand.busy} is tried by hand" if self.by_hand.busy else "") or ("the opto laser is on" if now["opto"] else "")

    def _timing(self) -> dict:
        """Two galvos: what follows from the dwell time of a pixel, for the devices in the acquisition process."""
        return {} if self.resonant else {k: self.cfg["digitizer"][k] for k in ("samples_per_pixel", "sample_rate_mhz", "start_delay")}

    def _begin(self, scan, kind, **job) -> dict:
        self._require_light()  # each scan comes through here, also those of the jobs that move the stage
        self.check_piezo(piezo.volts_of(scan))
        self._piezo_volts = piezo.volts_of(scan)
        self.by_hand.off()
        self._run += 1
        self.job = {"kind": kind, "run": self._run, "scan": scan, "stop": threading.Event(), "errors": [], **job}
        self.progress = {}
        if scan.zoom == 1:
            self.layer = min(self.layer, scan.layers - 1)
        self.traces.clear()
        return self.job

    def start_live(self, test: OptoPlan | None = None) -> ScanPlan:
        """test: pulses of the opto laser to try out, timed from the first image. Nothing is saved."""
        self._require_idle()
        self._require_light()
        self._not_calibrating()
        self._need("scanner", "digitizer")
        scan, plan = self.plan()
        if scan is None:
            raise ValueError("\n".join(plan.errors))
        self._check_light(self.percent)
        pulses = None
        if test is not None:
            self._need("laser")
            pulses, errors, _ = self.opto_pulses(scan, test)
            if errors:
                raise ValueError("\n".join(errors))
        self._start_live(scan, pulses)
        return scan

    def _start_live(self, scan, pulses=None, means=()) -> dict:
        """means: [first, end) of frames whose mean images come through _steps."""
        job = self._begin(scan, "live", pulses=pulses)
        if pulses is not None:
            try:
                pulses = job["pulses"] = self._arm_opto(pulses)
            except Exception:
                self.job = None
                raise
        if self.flim:
            self.flim.begin(scan, job)
        self.state = "live"
        self.commands.put(("start", {"run": job["run"], "plan": scan, "pulses": pulses, "means": list(means), "timing": self._timing(),
                                     "line_offset": self.cfg["acquisition"]["line_offset"],
                                     "display": self._display(**self._traced(scan))}))
        return job

    def check_depths(self, plan: Acquisition, now: dict) -> None:
        """Can fine z reach all depths of a z series, with coarse z where it is?"""
        for v in (plan.depths[0], plan.depths[-1]) if plan.uses_z else ():
            self.links["stage"].driver.check({"z_fine": v - float(now.get("z_coarse", 0.0))})
            if lens.present(self.cfg):
                lens.check_planes(self.cfg, make_plan(self.cfg), v)
        first = getattr(self.links["stage"].driver, "first_use", None) if plan.uses_z else None
        if first and first.most("um") is not None:  # not in the middle of a recording
            raise ValueError(f"No z series yet. {first.why('um')}")
        for percent in sorted({s.power for s in plan.segments if s.power is not None}):
            self.links["power"].driver.check(percent)

    @property
    def file_bytes_per_s(self) -> float:
        """How fast the file of one channel and layer grows, with the present settings."""
        scan = self.plan()[0]
        return scan.frame_bytes * scan.rate_hz if scan else 0.0

    def bytes_of(self, scan: ScanPlan, plan: Acquisition) -> int:
        return plan.rounds * scan.layers * scan.frame_bytes * len(self.saved_channels)

    def still_needs(self) -> list[tuple]:
        """(folder, bytes) that the running recording will still write."""
        job = self.job
        if self.state != "recording" or not job or not job["channels"]:
            return []
        scan, plan = job["scan"], job["plan"]
        done = int(self.progress.get("saved", 0))
        if takes_all_room(job["cfg"]):
            done = max(done, sum(p["rounds"] for p in job["parts"]) * scan.layers)
        frames = max(0, plan.rounds * scan.layers - done)
        return [(resolve_path(job["cfg"], job["cfg"]["save_folder"]), frames * scan.frame_bytes * len(job["channels"]))]

    def check_channels(self) -> None:
        if not self.saved_channels:
            raise ValueError("No channel is ticked, so nothing would be recorded. Tick at least one above the images.")

    def check_space(self, need: int) -> None:
        if need:
            check_save_folder(self.cfg)
        problem = check_disks([(resolve_path(self.cfg, self.cfg["save_folder"]), need)] * bool(need) + self.other_needs(), float(self.cfg["min_free_disk_gb"]),
                              also=[records_folder(self.cfg)], meanwhile=self.meanwhile)
        if problem:
            raise RuntimeError(problem)

    def start_recording(self, notes: str = "", settings: dict | None = None, place: dict | None = None, stack: int | None = None,
                        opto: OptoPlan | None = None) -> dict:
        """settings, place, opto: of one of several locations, see tour.py. The stage is there already. stack: the stack ID that the program which leads
        this recording has taken."""
        self._require_idle()
        self._require_light()
        self._not_finding()
        self._not_calibrating()
        if self._way is not None:
            raise RuntimeError("The stage is still on its way: wait, or press Stop stage.")
        self._need("scanner", "digitizer")
        self.stim.for_recording()
        saved = [s for s in self.channels if s in self.saved_channels]  # stays so until the end, also in the next files
        settings = settings or self.cfg
        if not saved:  # the scanner runs, because its shutter line is the start signal; nothing is written, so there is no second file
            settings = {**settings, "storage": {**settings["storage"], "max_file_min": 1e6}}
        led = stackid.Led.of(stack, self.read_leader, self._msg, self.meanwhile)
        if led and settings["acquisition"]["type"] != "time":
            led.shares = False  # a stack of depths stays in one file
        elif led and saved:
            settings = {**settings, "storage": {**settings["storage"], "limit_file": True, "max_file_min": led.minutes}}
        scan, plan = self.plan(settings, opto)
        if plan.errors:
            raise ValueError("\n".join(plan.errors))
        self._check_light(self.percent)  # the limit may be known only since it was set
        if dark := self.links["power"].driver.still_dark() if self.links["power"].connected else "":
            if stack is None:
                raise RuntimeError(f"{dark}: wait until it is there, otherwise the first images are dark.")
            self._msg(f"{dark}: the first images are dark.", "WARN")  # the other programs record already
        z = settings["zseries"]
        if plan.uses_z:
            if z["gain_on"] and self.pmts_by_hand:
                raise RuntimeError("The gain cannot follow the depth: the detectors are set by hand on this setup.")
            self._need("stage", *(["power"] if z["power_on"] else []), *(["detector"] if z["gain_on"] else []))
            if z["power_on"] and self.percent is None:
                raise RuntimeError(f"The laser power cannot follow the depth. {UNKNOWN}")
            stage = self.links["stage"]
            self.need_stage_control()
            if "z_fine" not in stage.state["axes"]:
                raise RuntimeError("The stage has no fine z axis.")
            self.check_depths(plan, self.position())
            if not z["power_on"]:  # the same power everywhere, so its highest place counts
                self._check_light(self.percent, z_um=min(plan.depths))
        self.check_space(self.bytes_of(scan, plan) + (self.flim.bytes_for(plan.seconds) if self.flim else 0))
        if plan.pulses is not None:
            self._need("laser")
            self.links["laser"].driver.check_power(plan.pulses.power_mw)
        cfg = copy.deepcopy({k: v for k, v in settings.items() if k != "_pending"})
        try:
            if plan.pulses is not None:  # first: no stack ID is used up if the laser does not answer
                plan.pulses = self._arm_opto(plan.pulses)
            names = stackid.in_time(lambda: self._new_files(cfg, saved, stack), meanwhile=self.meanwhile)
            self.told = led is not None or self._tell_auxiliary(cfg, names["base"], [names["stack"]])
            if place:
                place = {**place, "first_stack_id": place["first_stack_id"] or names["stack"]}
            job = self._begin(scan, "record", plan=plan, cfg=cfg, channels=saved, notes=notes, parts=[], started=time.time(), changes=[], pulses=plan.pulses,
                              opto_plan=copy.deepcopy(self.opto_plan if opto is None else opto), place=place, led=led, given=stack is not None, reserve=None, units=0, wanted=None,
                              session=dict(self.session), at_start=self._settings_now(), segments_done=0, rounds_at=[], writing=threading.Lock(),
                              restarts=self.restarts(cfg, plan) and bool(saved) and led is None)
            job["saved_later"] = SavedLater(lambda part: self._save_part(job, part, ended=False), lambda text: self._msg(text, "WARN"))
            part = self._add_part(job, names)
            start = {"run": job["run"], "plan": scan, "pulses": plan.pulses, "rounds": plan.rounds, "sizes": [n * scan.layers for n in plan.files], "restarts": job["restarts"],
                     "timing": self._timing(), "details": self._wants_details(job),
                     "line_offset": self.cfg["acquisition"]["line_offset"], "part": self._part_spec(job, part),
                     "display": self._display(True, **self._traced(scan))}
            self.before_start()
            if self.flim:
                self.flim.begin(scan, job)
        except Exception:
            self.job = None
            if plan.pulses is not None:
                self.make_safe()
            raise
        self.state = "recording"
        self._reading_from = time.time() + 5
        if not plan.uses_z:
            start["segment"] = {"number": 0, "rounds": plan.segments[0].rounds, "skip": 0, "not_before": 0}
        self.commands.put(("start", start))
        if len(plan.files) > 1:
            self._reserve_next(job)
        if plan.uses_z:
            while True:  # of an earlier recording
                try:
                    self._steps.get_nowait()
                except queue.Empty:
                    break
            job["leader"] = threading.Thread(target=self._lead, args=(job,), name="z series", daemon=True)
            job["leader"].start()
        self._msg(f"Recording {names['base']} ({', '.join(saved) or 'without images'}): {plan.rounds} frames per channel"
                  + (f" and layer, {scan.layers} layers" if scan.layers > scan.lasers else ", two lasers in turn" if scan.lasers > 1 else "")
                  + (f", {len(plan.depths)} depths" if plan.uses_z else "")
                  + (f", in {len(plan.files)} files" if len(plan.files) > 1 else ""))
        return {"base": names["base"], "frames": plan.rounds, "files": len(plan.files), "seconds": plan.seconds}

    def _lead(self, job) -> None:
        """Moves the stage, sets power and gain, then has the frames of this depth saved."""
        plan, z, stop = job["plan"], job["cfg"]["zseries"], job["stop"]
        home, before, complete = job["at_start"]["stage"]["position"], job["at_start"], False
        coarse = float(home.get("z_coarse", 0.0))  # stays; the depths are fine + coarse
        low = job["cfg"]["stage"]["axes"].get("z_fine", {}).get("min")

        def from_above(z, cancelled):
            """With the play of the axis taken up, as in the steps downwards."""
            above = z - float(job["cfg"]["stage"]["backlash_um"])
            return (self._move_and_wait({"z_fine": above if low is None else min(z, max(above, float(low)))}, cancelled)
                    and self._move_and_wait({"z_fine": z}, cancelled))
        deeper = plan.depths[-1] >= plan.depths[0]
        try:
            for k, s in enumerate(plan.segments):
                if s.power is not None and s.power < self.links["power"].state.get("percent", 0):
                    self._set_power(s.power, stop)  # less light before the stage goes up
                first = deeper and (k == 0 or s.z_um < plan.segments[k - 1].z_um)  # of a stack that goes down
                if not (from_above if first else lambda z, c: self._move_and_wait({"z_fine": z}, c))(s.z_um - coarse, stop.is_set):
                    return
                if s.power is not None:
                    self._set_power(s.power, stop)
                if s.gains is not None:
                    for d, g in enumerate(s.gains):
                        self.links["detector"].do(lambda x, d=d, g=g: x.set_gain(d, g), quiet=True).result(timeout=10)
                self.commands.put(("segment", {"number": k, "rounds": s.rounds, "skip": max(1, int(z["settle_frames"])),
                                               "not_before": s.start_round}))
                while True:
                    if stop.is_set():
                        return
                    try:
                        _, kind, done = self._steps.get(timeout=0.1)
                    except queue.Empty:
                        continue
                    if kind == "segment_done" and done["number"] == k:
                        break
                job["segments_done"] = k + 1
                job["rounds_at"].append(done["round"])
            complete = True
        except Exception as error:
            if not stop.is_set():
                why = str(error) or "a device did not answer"
                self._msg(f"The z series was stopped: {why}", "ERROR")
                job["errors"].append(f"the z series was stopped: {why}")
                self.commands.put(("stop",))
        finally:
            # as it was before; after Stop or an error the stage stands still. Each step also if another one failed
            def back_home():
                if not complete:
                    self.halt_stage()
                elif z["go_back"] and "z_fine" in home:
                    from_above(home["z_fine"], lambda: bool(job.get("stopped")))
            for wanted, step in ((True, back_home),
                                 (z["power_on"] and "percent" in before["power"], lambda: self._set_power(before["power"]["percent"], self._closing)),
                                 (z["gain_on"], lambda: [self.links["detector"].do(lambda x, d=d, g=g: x.set_gain(d, g))
                                                         for d, g in enumerate(before["detector"].get("gain", []))])):
                if wanted and not self._closing.is_set():
                    try:
                        step()
                    except Exception as error:
                        self._msg(f"After the z series: {str(error) or 'a device did not answer'}", "ERROR")

    def _set_power(self, percent, stop) -> None:
        power = self.links["power"]
        power.do(lambda d: d.set_percent(percent), quiet=True).result(timeout=10)
        end = time.monotonic() + 20
        while not stop.is_set() and not power.do(lambda d: d.arrived(), quiet=True).result(timeout=10):
            if time.monotonic() > end:
                raise RuntimeError(f"the laser power did not reach {percent:g} %")
            time.sleep(0.02)

    def stop(self) -> None:
        """End live view or recording: shutter closed, galvo parked; files stay valid."""
        self._cancel_jobs()
        self.by_hand.off()
        self._stop_scan()

    def _stop_scan(self) -> None:
        """The scan alone, not the job it belongs to."""
        if self.job is not None:
            self.job["stop"].set()
            self.job["stopped"] = True
            self._stop_asked = time.monotonic()
            self.commands.put(("stop",))

    def make_safe(self) -> None:
        """After Stop there is no light and nothing moves; the opto laser is switched off as well."""
        if "laser" in self.links and self.links["laser"].connected:
            self.links["laser"].do(lambda d: d.set_emission(False), "opto")
        self._no_patterns()

    # ------------------------------------------------------------------ files
    def _new_files(self, cfg, channels, given: int | None = None) -> dict:
        """The next stack ID and its file names, "bin" and "ini" for each of these channels. One whose files exist is passed over: nothing is written over.
        given: the one that another program has taken."""
        info = {"setup": rig_name(cfg), "experimenter": self.session.get("experimenter", ""), "mouse": self.session.get("subject_id", "")}
        while True:
            stack = given if given is not None else stackid.take_next(cfg, self.test_numbers, info)
            folder, base = resolve_path(cfg, cfg["save_folder"]), f"{cfg['file_prefix']}{stack}"
            about = record_folder(records_folder(cfg), base)
            movie, about_it = (".nwb", ".nwb") if cfg["storage"].get("record_nwb") else (raw_ending(cfg, ".bin"), ".ini")  # NWB has its settings inside
            files = {"json": folder / f"{base}_acq.json", "bin": [folder / f"{base}_{s}{movie}" for s in channels],
                     "ini": [folder / f"{base}_{s}{about_it}" for s in channels], "rois": about / f"{base}_rois.json",
                     "stim": about / f"{base}_stim.csv", "opto": about / f"{base}_opto.yaml",
                     "calibration": about / f"{base}_galvo_calibration.yaml", "details": about / f"{base}{ENDING}"}
            if given is not None:  # files of the other program are there
                there = any(f.exists() for v in files.values() for f in (v if isinstance(v, list) else [v]))
            else:
                there = any(any(f.glob(f"{base}_*")) for f in (folder, about))
            if not there:
                folder.mkdir(parents=True, exist_ok=True)
                about.mkdir(parents=True, exist_ok=True)
                return {"stack": stack, "base": base, "folder": folder, "records": about, **files}
            if given is not None:
                raise RuntimeError(f"There are files of {base} already.")
            self._msg(f"{base} already exists: this stack ID is not used again.", "WARN")

    def _follower_file(self, cfg) -> Path:
        """Where those who record along read the stack ID."""
        if self.simulated:  # an auxiliary program on a real setup must not see it
            return records_folder(cfg) / f"{Path(cfg['current_stack_id_file']).stem}_test.json"
        return resolve_path(cfg, cfg["current_stack_id_file"])

    @property
    def not_found(self) -> str:
        """Why the device that takes the data does not answer. Empty: it does, or it is not known yet."""
        s = self.device_state("scanner")
        return (s["error"] or "no answer") if s["connected"] is False else ""

    def read_leader(self) -> dict | None:
        """What a program that records along reads, see stackid.read_current."""
        file = self._follower_file(self.cfg)
        if self.simulated and not file.parent.is_dir():
            return None  # made with the first recording; on a real setup a missing folder is a file server that cannot be reached
        return stackid.read_current(file)

    def _tell_auxiliary(self, cfg, recording, stack_ids) -> bool:
        try:
            stackid.write_current(self._follower_file(cfg), recording, rig_name(cfg), stack_ids)
        except OSError as error:  # the recording does not depend on it
            self._msg(f"The stack ID could not be written for the auxiliary program: {error}", "WARN")
            return False
        return True

    def restarts(self, cfg, plan) -> bool:
        """Is each file of this recording a scan of its own, so that the auxiliary recorder makes a file for each (scanner.restart_for_each_file)? Not a
        z series, and not with pulses or lifetimes, which are counted from the start of the scan."""
        return bool(cfg["scanner"]["restart_for_each_file"] and not plan.uses_z and len(plan.files) > 1 and plan.pulses is None
                    and not (self.flim and self.flim.record and self.flim.connected))

    def _add_part(self, job, names) -> dict:
        i, files = len(job["parts"]), job["plan"].files
        part = {"index": i, "unit": job["units"], "names": names, "first": sum(files[:i]), "rounds": files[i], "started": 0.0, "saved": False,
                "result": None}
        job["parts"].append(part)
        job["units"] += 1
        return part

    def _part_spec(self, job, part) -> dict:
        cfg, scan, names = job["cfg"], job["scan"], part["names"]
        now = job["at_start"]
        started = job["started"] + part["first"] / scan.rate_hz
        extra = {"stack_id": names["stack"], "acquisition": job["plan"].kind, "frames_planned": part["rounds"],
                 "file_of_recording": f"{part['index'] + 1} of {len(job['plan'].files)}",
                 "first_stack_id": job["parts"][0]["names"]["stack"], "first_frame_in_recording": part["first"],
                 "wavelength_nm": now["imaging_laser"].get("wavelength_nm", "not known"),
                 **({} if photons(cfg) == 2 else {"excitation_photons": photons(cfg)}),
                 "laser_power_percent": now["power"].get("percent", "not known"),
                 "laser_power_mw": now["power_mw"] if now["power_mw"] is not None else "not measured",
                 **({} if now.get("pulse_nj") is None else {"laser_pulse_nj": round(now["pulse_nj"], 4), "laser_pulse_mhz": cfg["imaging_laser"]["pulse_mhz"]}),
                 **({} if now.get("focus_nj") is None else {"laser_pulse_nj_at_focus": round(now["focus_nj"], 4), "attenuation_um": cfg["imaging_laser"]["attenuation_um"]}),
                 **({} if now.get("depth_um") is None else {"depth_below_surface_um": round(now["depth_um"], 1)}),
                 "laser_power_measured": (self.sample_power.log.last(now["imaging_laser"].get("wavelength_nm") or 0) or {}).get("measured", "never")}
        if now.get("pinhole"):
            um, airy = now["pinhole"].get("um"), now["pinhole"].get("airy")
            extra.update(pinhole_um="not known" if um is None else "none" if um == OUT else um, pinhole_airy_units="not known" if airy is None else round(airy, 3))
        if not cfg["storage"].get("record_nwb") and (own := said(raw_ending(cfg, ".bin"), ".bin")):
            extra["raw_ending"] = own
        extra.update({f"fpga_{k}": v for k, v in self._fpga(cfg).items()})
        extra.update({f"stage_{a}_{'deg' if a == 'rotation' else 'um'}": round(v, 3) for a, v in now["stage"]["position"].items()})
        if job["place"]:
            p = job["place"]
            extra.update(location=p["name"], location_number=f"{p['number']} of {p['of']}", location_round=f"{p['round']} of {p['of_rounds']}",
                         location_first_stack_id=p["first_stack_id"], location_x_um=round(p["at"].get("x", 0.0), 3),
                         location_y_um=round(p["at"].get("y", 0.0), 3), location_z_um=round(depth(p["at"]), 3))
        if job["plan"].uses_z:
            at = 0
            for first in job["plan"].segments:  # the one with which this file begins
                at += first.rounds
                if at > part["first"]:
                    break
            if first.power is not None:
                extra.update(laser_power_percent=round(first.power, 3), laser_power_mw="differs with depth")
                extra.update({k: "differs with depth" for k in ("laser_pulse_nj", "laser_pulse_nj_at_focus") if k in extra})
            now = {**now, "detector": {"gain": first.gains or now["detector"].get("gain")}}
            extra.update(z_start_um=job["plan"].depths[0], z_stop_um=job["plan"].depths[-1], z_depths=len(job["plan"].depths))
        if self.flim and self.flim.record and self.flim.connected:
            extra["photon_file"] = f"{job['parts'][0]['names']['base']}_photons.ptu"
        if cfg["fret"]["offered"]:
            part["fret"] = fret.for_file(cfg["fret"], self.channels, now["detector"].get("gain") or [], now["imaging_laser"].get("wavelength_nm") or 0,
                                         [float(now["power"].get(k) or 0) for k in ("percent", "second")] if scan.lasers > 1 else None)
            extra.update(part["fret"])
        block = scan_block(cfg, scan, job["plan"], job["channels"], job["at_start"], self.finder.um_per_px() or cfg["scan"]["um_per_px"])
        block.update({f"pyris.scan.{k}": v for k, v in self.distortion.block().items()})
        ini = []
        numbers = [self.channels.index(s) for s in job["channels"]]
        for k, path, suffix in zip(numbers, names["ini"], job["channels"]):
            gains = now["detector"].get("gain") or []
            values = ini_values(cfg, scan, suffix, started, {**extra, "pmt_gain_percent": gains[k] if k < len(gains) else 0})
            if job["plan"].uses_z:
                rounds = job["plan"].segments[0].rounds
                values.update({"FPGA.framesperzstep": rounds, "FPGA.framesperlayer": rounds * scan.layers})
            values.update(block)
            ini.append({"path": str(path), "values": values, "time_now": job["plan"].uses_z or job["restarts"] and part["index"] > 0})
        a, b, _ = self._reference_of(job["plan"], part)
        return {"index": part["index"], "unit": part["unit"], "frames": part["rounds"] * scan.layers, "mean_of": (a * scan.layers, b * scan.layers), "bin": [str(p) for p in names["bin"]],
                "lost_file": str(self._lost_file(names)), "records": str(names["records"]),
                "ini": ini, "channels": numbers}

    @staticmethod
    def _wants_details(job) -> bool:
        return bool(job["cfg"]["storage"]["frame_details"] and job["channels"])

    def _details_of(self, job, part) -> FrameDetails:
        if part.get("details") is None:
            part["details"] = FrameDetails(part["names"]["details"], self.cfg, self.links, job["scan"], job["plan"], job["channels"],
                                           [self.channels.index(s) for s in job["channels"]], part["first"],
                                           lambda: set(job.get("dark_pulses", ())))
        return part["details"]

    def _lost_file(self, names) -> Path:
        return resolve_path(self.cfg, self.cfg["lost_frames_folder"]) / f"{names['base']}.txt"

    @staticmethod
    def _fpga(cfg) -> dict:
        """The program of the FPGA card: another one gives other numbers for the same light."""
        if drivers.is_simulated(cfg, "digitizer"):
            return {"bitfile": "simulated", "signature": ""}
        d = cfg["digitizer"]
        return {"bitfile": PureWindowsPath(d["bitfile"]).name, "signature": d["signature"]}

    @staticmethod
    def _reference_of(plan, part) -> tuple:
        """Which rounds of a file are averaged for its reference image, and their depth: all of a time series, the middle depth
        of a z series."""
        if not plan.uses_z:
            return 0, part["rounds"], None
        middle, at, found = plan.depths[len(plan.depths) // 2], 0, []
        for s in plan.segments:
            a, b = max(at, part["first"]), min(at + s.rounds, part["first"] + part["rounds"])
            at += s.rounds
            if a < b:
                found.append((abs(s.z_um - middle), a - part["first"], b - part["first"], s.z_um))
        return min(found)[1:]

    LATE_S = 1.0  # so long the frames wait in memory for a stack ID; then the recording goes on in the same file

    def _reserve_next(self, job, stayed=False) -> None:
        """The stack ID of the next file, early and in a thread: the file server may be slow. Called when a file begins, or stayed: when it goes on
        because there was none."""
        led, index, r = job["led"], len(job["parts"]), {}
        job["reserve"] = r

        def over():
            return job["stop"].is_set() or job["reserve"] is not r

        def get():
            number, attempt = None, 0
            if led and stayed:
                led.stayed(index)
            if led and led.shares:  # that of the main program, which comes later: a minute before the next file, or half a file
                number = led.number(index, 60 * led.minutes - min(60, 30 * led.minutes) / 2, over)
            while not over():
                try:
                    r["names"] = self._new_files(job["cfg"], job["channels"], None if attempt else number)
                    return
                except Exception as error:
                    if attempt == 0:
                        self._msg(f"No stack ID for the next file yet: {error}", "WARN")
                    attempt += 1
                    job["stop"].wait(1)
        threading.Thread(target=get, name="next stack ID", daemon=True).start()

    def _next_file(self, job) -> None:
        """Tells the writer how it goes on after this file: in the next one, or in the same one if there is no stack ID in time. A recording never ends
        because of a stack ID."""
        r = job["reserve"]
        if r and "names" in r and len(job["parts"]) < len(job["plan"].files):
            job["reserve"] = job["wanted"] = None
            part = self._add_part(job, r["names"])
            self.commands.put(("part", self._part_spec(job, part)))
            if not job["led"] and not job["restarts"]:  # else once the shutter is closed: see "between"
                numbers = [p["names"]["stack"] for p in job["parts"]]
                threading.Thread(target=self._tell_auxiliary, args=(job["cfg"], job["parts"][0]["names"]["base"], numbers),
                                 name="tell the stack IDs", daemon=True).start()
        elif job["wanted"] and (job["stop"].is_set() or time.monotonic() - job["wanted"] > self.LATE_S):
            self._stay_in_file(job)

    def _stay_in_file(self, job) -> None:
        """There is no stack ID for the next file: the present one gets its frames too."""
        part, files = job["parts"][-1], job["plan"].files
        i, job["wanted"] = part["index"], None
        if i + 1 >= len(files):
            return
        files[i] += files.pop(i + 1)
        part["rounds"] = files[i]
        self.commands.put(("part", {**self._part_spec(job, part), "unit": job["units"], "goes_on": True}))
        job["units"] += 1
        if job["stop"].is_set():
            return
        self._msg(f"There is no stack ID for the next file. The recording goes on in {part['names']['base']}.", "WARN")
        if i + 1 < len(files) and (job["led"] or not job["reserve"]):  # what comes now from the main program is the number of a file that runs already
            self._reserve_next(job, stayed=True)

    def _settings_now(self) -> dict:
        out = {k: dict(link.state) for k, link in self.links.items() if link.connected}
        for k in ("imaging_laser", "power", "detector"):
            out.setdefault(k, {})
        percent = self.percent if out["power"] else 0.0
        out["power_mw"] = self.power_mw(percent)
        out.update({k: v for k, v in (("pulse_nj", self.pulse_nj(percent)), ("focus_nj", self.focus_nj(percent)), ("depth_um", self.depth_um)) if v is not None})
        out["stage"] = self._stage_info()
        out["monitor_flicker"] = {"mode": self.flicker["mode"], "lit_dark_lit_dark_us": list(self.flicker["times"])}
        return out

    def _write_pulses(self, job, part, frames: int) -> int:
        """Those that began in this file with so many frames, and the plan behind them."""
        names, scan = part["names"], job["scan"]
        n = write_stim(names["stim"], job["pulses"], scan, part["first"] * scan.layers, frames, job.get("dark_pulses", ()))
        job["opto_plan"].save(names["opto"])
        if self.calibration and not self.same_beam:
            self.calibration.save(names["calibration"])
        return n

    def _write_planned(self, job, part) -> None:
        """As planned, when a file begins: for the case that the program crashes and the recording goes on without it (../alone.py). Anew when it is saved."""
        if job["pulses"] is None:
            return

        def write():
            try:
                with job["writing"]:
                    if not part.get("given"):
                        self._write_pulses(job, part, (job["plan"].rounds - part["first"]) * job["scan"].layers)
            except OSError as error:
                self._msg(f"The planned pulses are not written yet: {error}. They are written at the end of the file.", "WARN")
        threading.Thread(target=write, name="planned pulses", daemon=True).start()

    def _save_part(self, job, part, ended: bool) -> None:
        cfg, scan, plan, names, r = job["cfg"], job["scan"], job["plan"], part["names"], part["result"]
        written = r["written"] // scan.layers
        problems = []
        if written < part["rounds"]:
            problems.append(f"{written} of {part['rounds']} frames saved" + (" (stopped)" if job.get("stopped") else ""))
        if r["lost"]:
            problems.append(f"{r['lost']} frames lost; blank ones are in their place (marked in the frames csv)")
        if r["error"]:
            problems.append(f"write error: {r['error']}")
        if part.get("details") is not None and (missing := part["details"].close()):
            self._msg(missing, "WARN")  # the images are not affected
        problems += job["errors"] if ended else []
        images = None if r["mean"] is None else {
            s: r["mean"][:, self.channels.index(s), scan.flyback_lines:] for s in job["channels"]}
        try:
            stage, z = job["at_start"]["stage"], self._reference_of(plan, part)[2]
            if z is not None:
                stage = {**stage, "position": {**stage["position"], "z_fine": z - float(stage["position"].get("z_coarse", 0.0))}}
            save_rois(names["rois"], scan.shown, scan.full, images, stage,
                      "The reference images are the mean of " + ("this file." if z is None else f"the frames at z {z:g} µm (fine + coarse)."))
        except OSError as error:
            problems.append(f"Reference images and position: {error}")
        segments, at = [], 0  # which frames of this file were recorded where
        for s in plan.segments:
            a, b = max(at, part["first"]), min(at + s.rounds, part["first"] + part["rounds"])
            at += s.rounds
            if a < b and a - part["first"] < written:
                segments.append({"first_frame": a - part["first"], "frames": min(b - part["first"], written) - (a - part["first"]),
                                 "z_um": s.z_um, "depth": s.depth + 1, "stack": s.stack + 1, "power_percent": s.power,
                                 "gain_percent": s.gains})
        opto = None
        if job["pulses"] is not None:
            p = job["pulses"]
            opto = {"events": len(job["opto_plan"].events), "pulses": len(p.on), "pulses_in_this_file": None,
                    "laser": cfg["laser"]["name"], "wavelength_nm": job["at_start"]["imaging_laser"].get("wavelength_nm") if self.same_beam else cfg["laser"]["wavelength_nm"], "power_mw": p.power_mw,
                    "only_in_turn_round": p.turn_us is not None, "turn_round_us": p.turn_us, "mean_power_in_pulse_mw": p.mean_mw,
                    "lines_per_s": p.line_rate_hz,
                    "scan_head": self.has_scan_head and not self.same_beam and (not self.holograms or bool(cfg["hardware"]["opto_scan_head"])), "with_imaging_beam": self.same_beam, "calibration": self.calibration.summary() if self.calibration else None}
            if p.patterns:
                opto["holograms"] = [{"targets": h.names, "x_y_z_um": h.um, "z_um": h.z_um, "mw_wanted": h.mw, "mw": h.got, "laser_mw": h.laser_mw} for h in p.patterns]
            try:
                with job["writing"]:
                    part["given"] = True
                    opto["pulses_in_this_file"] = self._write_pulses(job, part, r["written"])
            except OSError as error:
                problems.append(f"times of the opto pulses: {error}")
        meta = {
            "rig": rig_name(cfg), "engine": "twophoton", "devices": dict(cfg.get("_devices") or {}),
            "simulated": [k for k in self.kinds if drivers.is_simulated(cfg, k)],
            "stack_id": names["stack"], "base": names["base"], "notes": job["notes"], "session": job["session"],
            "profile": cfg.get("_profile", ""),
            "started": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(part["started"] or job["started"])),
            "duration_s": round(part["rounds"] / scan.rate_hz, 6), "frames_per_channel": part["rounds"],
            "recording": {"file": part["index"] + 1, "of": len(plan.files), "first_stack_id": job["parts"][0]["names"]["stack"],
                          "first_frame": part["first"], "frames_per_channel": plan.rounds, "scan_of_its_own": job["restarts"],
                          "dark_at_start": part.get("dark", 0)},  # frames that began before the shutter was open
            "fpga": self._fpga(cfg),
            "location": job["place"],  # one of several, see tour.py
            "acquisition": plan.kind, "scan": {**scan.to_dict(), "line_offset": cfg["acquisition"]["line_offset"]}, "um_per_px": self.finder.um_per_px() or cfg["scan"]["um_per_px"],
            "files": {s: str(p) for s, p in zip(job["channels"], names["bin"])},
            "channels_not_recorded": [s for s in self.channels if s not in job["channels"]],  # ticked off by the user
            "segments": segments, "opto_from": cfg["hardware"]["opto_from"] if self.has_opto or self.opto_on_aux else None, "opto": opto, "zseries": cfg["zseries"] if plan.uses_z else None,
            "at_start": job["at_start"], "changes": [{k: v for k, v in c.items() if k != "key"} for c in job["changes"]],
            "laser_power_measured": self.sample_power.log.for_recording(job["at_start"]["imaging_laser"].get("wavelength_nm")),
            **({"fret": part["fret"]} if part.get("fret") else {}),
            "psf": self.psf.log.for_recording(job["at_start"]["imaging_laser"].get("wavelength_nm")),
            "distortion": self.distortion.saved.to_dict() if self.distortion.usable else None,  # how to correct the images (distortion.py)
            "stage_locations": self.map.to_dict()["locations"],
            "result": {"channels": {s: {"written": written, "lost": r["lost"]} for s in job["channels"]}, "problems": problems},
        }
        if cfg["storage"]["save_details"]:
            with open(names["json"], "w", encoding="utf-8") as f:
                json.dump(meta, f, indent=2, default=str)
        self._msg((f"Saved {names['base']}" if job["channels"] else f"{names['base']} has ended")
                  + (": " + "; ".join(problems) if problems else ": all frames saved" if job["channels"] else ", without images"),
                  "WARN" if problems else "INFO")
        self.recordings.append({
            "base": names["base"], "folder": str(names["folder"]), "started": meta["started"],
            "duration_s": meta["duration_s"], "channels": list(job["channels"]), "frames": written,
            "frames_planned": part["rounds"], "mouse": job["session"].get("subject_id", ""),
            "status": "Problem" if problems else "Saved" if job["channels"] else "No images", "problems": problems})
        self.notes.sign_out(cfg, names["stack"], names["base"], [names["folder"], names["records"]], problems, self.test_numbers, started=meta["started"],
                            seconds=meta["duration_s"])
        part["saved"], part["problems"] = time.time(), problems

    def finished_files(self) -> list[dict]:
        """Finished files of the running recording, newest first."""
        if self.job is None or self.job["kind"] != "record":
            return []
        return [{"base": p["names"]["base"], "folder": str(p["names"]["folder"]), "modified": p["saved"],
                 "meta": str(p["names"]["json"]), "channels": {s: str(b) for s, b in zip(self.job["channels"], p["names"]["bin"])}}
                for p in reversed(self.job["parts"]) if p["saved"]]

    def _playback_waits(self) -> bool:
        if self.state != "recording":
            return False
        return time.time() < self._reading_from or not any(p["saved"] for p in (self.job or {}).get("parts", []))

    # ------------------------------------------------------------------ messages
    def poll(self) -> None:
        """To be called regularly (the GUI does it 30 times a second)."""
        self._read_messages()
        self._count_piezo()
        self._check_hangs()
        if self.flim:
            self.flim.poll()
        if self.job is not None and self.job["kind"] == "record" and "ended" not in self.job:
            self._next_file(self.job)
            self.job["saved_later"].look()
        if self.job is not None and "ended" in self.job:
            leader = self.job.get("leader")
            if leader is None or not leader.is_alive():  # it puts stage, power and gain back first
                self._run_done(self.job["ended"])
        for link in self.links.values():
            for text in link.take_errors():
                self._msg(text, "ERROR")
            for text in link.take_alarms():
                self.critical(text)
        self.head.poll()
        self.tour.poll()
        self.focus_finder.poll()
        self.sample_power.poll()
        self.by_hand.poll()
        self._follow_focus()
        self._watch_focus()
        if self.state == "starting":
            self._check_start()
        elif not self.process.is_alive() and "digitizer" in self.scan_state and "error" not in self.scan_state["digitizer"]:
            for k in ("scanner", "digitizer"):
                self.scan_state[k] = {"error": "the acquisition process has ended"}
            self.shutter_open = None
            self._msg("The acquisition process ended unexpectedly. Check that the shutter is closed, then restart the "
                      "program.", "ERROR")
            self.links["imaging_laser"].do(lambda d: d.set_shutter(False), "shutter")
            self.make_safe()
            self._parking = threading.Thread(target=self._park_scanner, name="park scanner", daemon=True)
            self._parking.start()
            if self.job is not None and "ended" not in self.job:
                self.job["errors"].append("the acquisition process ended")
                self.job["stop"].set()
                self.job["ended"] = {"run": self.job["run"], "saved": self._from_disk(self.job), "error": "the acquisition process ended"}
                self.job["ended"]["lost"] = sum(p["result"]["lost"] for p in self.job.get("parts", []) if p["result"])

    def _check_hangs(self) -> None:
        """A process that hangs leaves its shutter open. It is ended, and poll() then closes the shutter and parks the galvo without it."""
        job, now = self.job, time.monotonic()
        if job is None or "ended" in job or not job.get("scans") or not self.process.is_alive():
            return
        limit, stopped = self.HANGS_S
        if now - self._heard > limit or job.get("stopped") and now - max(self._heard, self._stop_asked) > stopped:
            self._msg("The acquisition process does not answer: it is ended. The last file may be incomplete.", "ERROR")
            self.process.kill()
            self.process.join(1)

    def _read_messages(self) -> None:
        while True:
            try:
                _, kind, data = self.status_q.get_nowait()
            except queue.Empty:
                return
            self._handle(kind, data)

    def _read_the_last(self) -> None:
        """While the acquisition process ends: it does so only when all that it has said was read, also the images that no job of the stage waits for any more."""
        self._read_messages()
        try:
            while True:
                self._steps.get_nowait()
        except queue.Empty:
            pass

    def _from_disk(self, job) -> int:
        """After the acquisition process has ended: what is in the files that it was writing, so that they are described. Returns
        the frames per channel of all files."""
        saved = 0
        for part in job.get("parts", []):
            if part["result"] is None and all(p.exists() for p in part["names"]["bin"]):
                file, error = self._lost_file(part["names"]), ""
                nwb = [p for p in part["names"]["bin"] if p.suffix == ".nwb"]
                try:
                    frames = min([recover(p, LostFrames.read(file)) for p in nwb] or [(p.stat().st_size - 4) // job["scan"].frame_bytes for p in part["names"]["bin"]])
                except (OSError, ValueError, KeyError) as e:
                    frames, error = 0, str(e)
                if nwb and not frames and not error:  # it was made ahead
                    continue
                frames = max(0, frames)
                lost = [k for k in LostFrames.read(file) if k < frames]
                try:
                    if not nwb:
                        write_frames_csv(part["names"]["bin"], lost, frames, part["names"]["records"])
                    remove(file)
                except OSError as e:
                    error = f"{e} (the lost frames are listed in {file})"
                part["result"] = {"index": part["index"], "written": frames, "lost": len(lost), "mean": None, "error": error}
            saved += part["result"]["written"] if part["result"] else 0
        return saved

    def _park_scanner(self) -> None:
        """Instead of the process that ended: opening and closing the scanner closes its shutter and parks the galvo."""
        try:
            drivers.connect(self.cfg, "scanner", world=self.world)[0].close()
            self._parked = True
            self._msg("Shutter closed and galvo parked")
        except Exception as error:
            self._msg(f"The shutter could not be closed: {error}", "ERROR")

    def _check_start(self) -> None:
        if not self.process.is_alive():
            for k in ("scanner", "digitizer"):
                self.scan_state.setdefault(k, {"error": "the acquisition process did not start"})
        told = self.__dict__.setdefault("_told", set())
        for k in self.kinds:
            s = self.device_state(k)
            if s["connected"] is not None and k not in told:
                told.add(k)
                self._msg(f"{NAMES[k]}: {s['label']}" if s["connected"] else f"{NAMES[k]} not connected: {s['error']}",
                          "INFO" if s["connected"] else "ERROR")
                if k == "detector" and s["connected"] and self.pmts_by_hand:
                    self._msg("pyRIS cannot see whether the detectors are on. Switch them off by hand before the room light goes on, and before a new sample.", "WARN")
                elif k == "detector" and s["connected"]:
                    for i, d in enumerate(self.cfg["detectors"]):  # the gain is ready, the PMT stays off
                        self.set_gain(i, float(d["default_percent"]))
        if len(told) == len(self.kinds):
            self.state = "idle"

    def _handle(self, kind, data) -> None:
        job = self.job
        self._heard = time.monotonic()
        if kind == "closed":
            self._closed = data
        elif kind == "opened":
            self.scan_state[data["kind"]] = {"label": data["label"]}
            drivers.apply(self.cfg, data["device"])
        elif kind == "ready":
            for k, error in data.items():
                self.scan_state[k] = {"error": error}
        elif kind == "progress":
            self.progress = data
            if data["queue"] > self.READING_MAX_WAITING:
                self._reading_from = time.time() + 10
        elif kind == "traces":
            self.traces.add(data["key"], data["rows"])
        elif kind == "error":
            self._msg(data, "ERROR")
            if job is not None:
                job["errors"].append(data)
                job["stop"].set()
                self.make_safe()
        elif kind == "problem":  # to be told with the results. The recording goes on
            self._msg(data, "ERROR")
            if job is not None:
                job["errors"].append(data)
        elif kind == "note":
            self._msg(data, "WARN")
        elif kind == "resonance":
            self._swings(data)
        elif kind == "shutter":
            self.shutter_open = data
        elif kind == "tested":
            self.by_hand.ended(data)
        elif kind == "flicker":
            if data["error"]:
                self.flicker = {"mode": "off", "times": []}
                self._note("Monitor flicker stopped, lit all the time")
                self._msg(f"Monitor flicker: {data['error']}", "ERROR")
        elif kind == "laser_clock":
            entered = float(self.cfg["imaging_laser"]["pulse_mhz"])
            if abs(data / entered - 1) > 0.001:
                self._msg(f"The laser gives {data:.6g} MHz, and {entered:g} MHz are entered (imaging_laser.pulse_mhz). The times of the frames are calculated with "
                          "what is entered, so enter the counted value.", "WARN")
        elif kind == "running":
            if job is not None and job["run"] == data["run"]:
                job["scans"] = True
            if self.flim and self.flim.run and self.flim.run["run"] == data["run"]:
                self.flim.run["dark"] = data["dark"]
        elif kind == "no_light" and job is not None and data["run"] == job["run"]:
            job.setdefault("dark_pulses", set()).update(data["pulses"])
            which = ", ".join(str(k + 1) for k in data["pulses"][:5]) + (" and others" if len(data["pulses"]) > 5 else "")
            text = f"Pulses without light, because the pattern was not on the light modulator in time: {which}"
            job["errors"].append(text)
            self._msg(text, "ERROR")
        elif kind == "display_failed":
            self._msg(f"The live images and traces stopped, the scan goes on: {data}", "ERROR")
        elif kind == "display_paused":
            journal.write("TIME", f"Live {data['what']} paused for {data['seconds']:.1f} s: up to {data['unread']} frames waited to be read and "
                                  f"{data['unwritten']} to be written")
        elif kind == "part_started" and job is not None:
            part = job["parts"][data["index"]]
            part["started"] = time.time()
            self._write_planned(job, part)
            self.notes.sign_in(job["cfg"], part["names"]["stack"], part["names"]["base"], self.test_numbers, role="listener" if job["given"] else "main",
                               file=part["index"] + 1, first_stack_id=job["parts"][0]["names"]["stack"])
            if part["index"]:
                self._msg(f"Recording goes on in {part['names']['base']} (file {part['index'] + 1} of {len(job['plan'].files)})")
                if len(job["parts"]) < len(job["plan"].files):
                    self._reserve_next(job)
        elif kind == "between" and job is not None and data["run"] == job["run"]:
            names = next(p["names"] for p in job["parts"] if p["unit"] == data["unit"])  # for those who record along a recording of its own
            threading.Thread(target=self._tell_auxiliary, args=(job["cfg"], names["base"], [names["stack"]]), name="tell the stack ID", daemon=True).start()
        elif kind == "light" and job is not None and data["run"] == job["run"]:
            for part in job.get("parts", []):
                if part["unit"] == data["unit"]:
                    part["dark"] = data["dark"]
        elif kind == "frame_details" and job is not None:
            details = self._details_of(job, job["parts"][data["index"]])
            for note in data["notes"]:
                details.put(note)
        elif kind == "part_wanted" and job is not None:
            if data["unit"] == job["units"]:
                job["wanted"] = time.monotonic()
        elif kind == "part_kept" and job is not None:
            last = job["parts"][-1]
            if last["unit"] == data["unit"] and not last["started"]:  # it was announced too late
                job["parts"].pop()
                job["units"] -= 1
                self._msg(f"Stack ID {last['names']['stack']} was taken for a next file that was not needed.")
            if data["unit"] == job["units"]:
                self._stay_in_file(job)
        elif kind == "part_done" and job is not None:
            part = job["parts"][data["index"]]
            part["result"] = data
            if part.get("details") is not None:
                part["details"].close(wait=False)  # it is written while the rest goes on
            last = data["index"] == len(job["plan"].files) - 1
            if last or data["written"] < part["rounds"] * job["scan"].layers:
                return  # saved when the run has ended, with what went wrong
            job["saved_later"].add(part, (part["names"]["records"], part["names"]["folder"]))
            lost, limit = 100 * data["lost"] / max(1, data["written"]), float(job["cfg"]["storage"]["max_lost_percent"])
            if lost > limit:
                self._end_after(job, part, f"{data['lost']} frames were lost ({lost:.2g} %, limit {limit:g} %)")
        elif kind == "run_done" and job is not None and data["run"] == job["run"]:
            job["ended"] = data
            if job["kind"] == "record":
                journal.write("TIME", f"Recording: at most {data['max_unread']} frames waited to be read and {data['max_waiting']} to be written")
            if job["kind"] != "record" or data["error"] or data["saved"] < job["plan"].rounds * job["scan"].layers:
                job["stop"].set()  # else the thread of a z series still has to take note of its last depth

    def _end_after(self, job, part, why) -> None:
        text = f"Recording stopped after {part['names']['base']}: {why}"
        job["errors"].append(text)
        self._msg(text, "ERROR")
        self.stop()

    def _run_done(self, data) -> None:
        job = self.job
        job["stop"].set()
        if job.get("pulses") is not None:
            self.make_safe()
        if self.flim:
            self.flim.finish(job if job["kind"] == "record" else None)
        self.job, self.state = None, "idle"
        if job["kind"] != "record":
            return
        for part in job["parts"]:
            if part["result"] is not None and not part["saved"]:
                try:
                    self._save_part(job, part, ended=True)
                except Exception as error:
                    self._msg(f"The details of {part['names']['base']} could not be saved: {error}", "ERROR")
                    job["errors"].append(str(error))
        for part in job["parts"]:
            if part.get("details") is not None:
                part["details"].close(wait=False)
        saved = [p for p in job["parts"] if p["saved"]]
        problems = [f"{p['names']['base']}: {x}" for p in saved for x in p["problems"]]
        if not saved:
            problems.append("nothing was saved")
        self.last_result = {"files": [p["names"]["base"] for p in saved], "problems": problems, "lost": data["lost"],
                            "lost_in": {p["names"]["base"]: p["result"]["lost"] for p in saved if p["result"]["lost"]},
                            "frames": data["saved"] // job["scan"].layers, "frames_planned": job["plan"].rounds,
                            "stopped": bool(job.get("stopped"))}
        if saved:
            try:
                self.mouse.recorded(job["at_start"]["stage"]["position"], saved[0]["names"]["stack"])
            except OSError as error:
                self._msg(f"The stack ID could not be saved with the place of the subject: {error}", "WARN")

    # ------------------------------------------------------------------ waiting (scripts), end
    def wait_ready(self, timeout_s: float = 60) -> None:
        end = time.time() + timeout_s
        while self.state == "starting":
            self.poll()
            if time.time() > end:
                raise TimeoutError("The devices did not answer.")
            time.sleep(0.02)

    def wait_idle(self, timeout_s: float | None = None) -> dict | None:
        end = time.time() + (timeout_s or 1e9)
        while self.state != "idle" or self.tour.busy or self.flim and self.flim.run:
            self.poll()
            if time.time() > end:
                raise TimeoutError("Still running.")
            time.sleep(0.02)
        return self.last_result

    def save_settings(self) -> None:
        save_session(self.cfg)

    # ---- the check at the start (../startup.py)
    def _startup_steps(self) -> list:
        """The scanner first: its shutter keeps the light from the sample. The check sends nothing to the stage."""
        steps = [(k, do) for k, do in (("scanner", self._start_scanner), ("imaging_laser", self._start_imaging_laser),
                                       ("power", self._start_power), ("detector", self._start_detector),
                                       ("laser", self._start_opto_laser), ("digitizer", self._start_digitizer),
                                       ("lifetime", lambda item: self._opened("lifetime")),
                                       ("stage", self._start_stage), ("pinhole", lambda item: self._opened("pinhole")),
                                       ("slm", lambda item: f"{self._opened('slm')}: nothing is bent")) if k in self.kinds]
        return [(NAMES[k], do) for k, do in steps]

    def _opened(self, kind: str, look: str = "") -> str:
        """Its label, once it is there."""
        self._await(lambda: self.device_state(kind)["connected"] is not None, self.READY_S, f"It does not answer. {look}".strip())
        s = self.device_state(kind)
        if not s["connected"]:
            raise RuntimeError(f"Not connected: {s['error']}. {look}".strip())
        return s["label"]

    def _told_to(self, kind: str, do, look: str):
        """do(driver) in the thread of the device, and what it gave."""
        done = self.links[kind].do(do, quiet=True)
        self._await(done.done, self.ANSWER_S, f"It does not answer. {look}")
        try:
            return done.result()
        except Exception as error:
            raise RuntimeError(f"Not confirmed: {str(error) or type(error).__name__}. {look}") from error

    def _start_scanner(self, item) -> str:
        """Its driver switches everything off when it opens, and does not open if that fails."""
        return f"{self._opened('scanner', 'Check that the shutter is closed and the scanner is off.')}: shutter closed, " \
               + self._parked_words

    def _start_digitizer(self, item) -> str:
        return self._opened("digitizer")

    def _start_imaging_laser(self, item) -> str:
        look = "Check that its shutter is closed."
        label = self._opened("imaging_laser", look)

        def close(d):
            d.set_shutter(False)
            return d.status()
        s = self._told_to("imaging_laser", close, look)
        nm = f"{s['wavelength_nm']:.0f} nm" if s.get("wavelength_nm") else "wavelength not entered"
        if s["shutter"] is None:
            if not self.cfg["scanner"]["shutter_line"]:
                self._msg("pyRIS cannot close the shutter of the imaging laser, and the microscope has none (scanner.shutter_line): between scans only the "
                          "laser power control keeps the light from the sample.", "WARN")
            return f"{label}, {nm}. pyRIS cannot close its shutter"
        return f"{label}: shutter closed, {nm}. {s['text']}"

    def _start_power(self, item) -> str:
        """The driver goes to 0 when it opens; a rotation stage needs a moment for it."""
        look = "Check the laser power before the first scan."
        label, link = self._opened("power", look), self.links["power"]
        if self.percent is None:
            lost = link.state["steps"]["lost"]
            self._msg(f"{lost + ' ' if lost else ''}{UNKNOWN}", "WARN")
            return f"{label}: how much light it lets through is not known yet"
        self._await(lambda: not link.connected or link.state.get("percent") == 0 and link.state.get("arrived"), self.ANSWER_S,
                    f"It did not arrive at 0 %. {look}")
        if not link.connected:
            raise RuntimeError(f"The connection was lost: {link.error}. {look}")
        return f"{label}: 0 %"

    def _start_detector(self, item) -> str:
        look = "Check that the PMTs are off before the room light goes on."
        label = self._opened("detector", look)
        if self.pmts_by_hand:
            return f"{label}: pyRIS cannot see whether they are on"
        self._told_to("detector", lambda d: d.dark(), look)
        return f"{label}: all off"

    def _start_opto_laser(self, item) -> str:
        look = "Check that it is off."
        label = self._opened("laser", look)
        self._told_to("laser", lambda d: d.off(), look)
        return f"{label}: emission off"

    def _start_stage(self, item) -> str:
        return f"{self._opened('stage')}: connected, it was not moved" + (". Moving it with pyRIS is locked" if self.stage_locked else "")

    def shutdown(self, checklist: Checklist | None = None) -> Checklist:
        """Everything off, step by step (../shutdown.py): shutters closed, PMTs off, laser power 0, galvo parked, stage
        standing. Dark first, the files may take longer."""
        c = checklist if checklist is not None else Checklist()
        if self._closing.is_set():
            return c
        self._closing.set()
        self.image_watch.close()
        self._end_startup()
        self._was_recording = self.state == "recording"

        def link(kind, done, look):
            return NAMES[kind], lambda item: self._end_link(self.links[kind], done, look)
        steps = [("Scan", self._end_scan)]
        shutter = ("As it was: pyRIS cannot close its shutter. Close it by hand" if shutter_words(self.links["imaging_laser"].state) == "by hand" else
                   "Its shutter is closed; the laser itself stays on, warm")
        steps += [link(kind, done, look) for kind, done, look in (
            ("imaging_laser", shutter, "Check that its shutter is closed."),
            ("power", "0 %" if self.percent is not None else "Its wave plate stays where it is: no place with the least light is known", "Check the laser power before the next scan."),
            ("detector", "As they were: switch them off by hand before the room light goes on" if self.pmts_by_hand else "Off, gain 0", "Check that the PMTs are off before the room light goes on."),
            ("laser", "Emission off", "Check that it is off."),
            ("slm", "Nothing is bent", "")) if kind in self.links]
        if self.sample_power.meter is not None:
            steps.append((NAMES["power_meter"], lambda item: self._end_link(self.sample_power.meter, "Connection closed", "")))
        steps += [("Recording", self._end_files), link("stage", "Standing, connection closed", "Check that it stands still."),
                  *([("Subject folder", lambda item: self.mouse.close())] if self.mouse.mouse or self.mouse.folders.waiting() else []),
                  ("Scanner and digitizer", self._end_scanner), *([(NAMES["lifetime"], self.flim.shutdown)] if self.flim else []), ("Data viewer", lambda item: self.player.shutdown() or "Files closed"),
                  ("Processes and memory", self._end_processes)]
        c.work(*steps)
        for item in c.failed:
            self._msg(f"Closing, {item.name}: {item.text}", "ERROR")
        if not c.failed:
            self.guard.close()
        return c

    def _end_scan(self, item) -> str:
        self._cancel_jobs()
        self.by_hand.off()
        self._way = None
        if self.job is None:
            return "None was running"
        leader = self.job.get("leader")
        self.stop()
        if leader is not None:
            leader.join(timeout=10)
            if leader.is_alive():
                raise RuntimeError("The z series did not end: it waits for a device.")
        return "Stopped"

    def _end_link(self, link, done: str, look: str) -> str:
        try:
            if not link.close():
                raise NotUsed("Not connected")
        except RuntimeError as error:
            raise RuntimeError(f"Not confirmed: {error}. {look}".strip()) from error
        return done

    def _end_files(self, item) -> str:
        """The files are finished, however long the disk takes, as long as it goes on."""
        for link in self.links.values():  # told in the step of that device
            for text in (*link.take_errors(), *link.take_alarms()):
                self._msg(text, "ERROR")
        told, self._heard = len(self.log), time.monotonic()
        while self.job is not None:
            self.poll()
            item.text = f"Writing, {self.progress.get('queue', 0)} frames wait for the disk"
            if time.monotonic() - self._heard > self.SILENT_S:
                self._msg("The acquisition process does not answer: it is ended. The last file may be incomplete.", "ERROR")
                self.process.terminate()
                self.process.join(timeout=5)
                self._heard = time.monotonic()
            time.sleep(0.02)
        if not self._was_recording:
            return "None was running"
        return files_told(self.last_result, [text for _, level, text in self.log[told:] if level == "ERROR"])

    def _end_scanner(self, item) -> str:
        look = "Check that the shutter is closed and the scanner is off."
        used = [k for k in ("scanner", "digitizer") if "label" in self.scan_state.get(k, {})]
        self.commands.put(("quit",))
        if self._parking is None and self.process.exitcode is None:
            if end_process(self.process, 10, self._read_the_last):
                wait_for(lambda: self._closed is not None, 1, self._read_messages)
                if self._closed is None:
                    raise RuntimeError(f"The acquisition process did not say that they are closed. {look}")
                if self._closed:
                    raise RuntimeError("; ".join(f"{NAMES[k]}: {v}" for k, v in self._closed.items()) + f". {look}")
                if not used:
                    raise NotUsed("Not connected")
                return "Digitizer closed" if "scanner" not in used else f"Shutter closed, {self._parked_words}"
            self._park_scanner()
            how = "did not answer and was ended"
        elif self._parking is None and not used:  # it did not even start
            raise NotUsed("Not connected")
        else:
            if self._parking is None:  # it has ended since the last look
                self._park_scanner()
            else:
                self._parking.join(timeout=10)
            how = "had ended before"
        raise RuntimeError(f"The acquisition process {how}. " + (
            "The shutter was closed and the galvo parked without it. " if self._parked else "The shutter could not be closed. ") + look)

    def _end_processes(self, item) -> str:
        for p in self.previews:
            p.close(unlink=True)
        if self.process.is_alive():
            raise RuntimeError("Still running: pyris-scan. End it in the Task Manager before the next start.")
        return "None left behind"
