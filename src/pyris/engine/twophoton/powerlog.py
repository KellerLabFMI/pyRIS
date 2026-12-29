"""Laser power at the sample: measured in steps with a power meter under the objective, and the log of all measurements.

It is done once on a day of recordings. The laser power goes up in steps (5 %) while the microscope scans as in a recording, and at each
step the reading of the meter is taken, or the user types it. With a connected meter the light of the room is measured first, with
the shutter closed, and taken away.

<power_meter.folder>/<date>_<time>.json   one measurement
<power_meter.folder>/laser_power_log.csv  a line for every reading of all of them, written anew each time

The newest usable measurement of a wavelength then says how many mW a percentage is (devices.mw_at): on the screen, in the files of the
recordings, and for the limits power.max_power_mw and max_pulse_nj. During a measurement these limits do not hold, because the light goes into the
sensor and no animal is there; the limit then is what the sensor takes.

A wave plate that is turned in steps (plate.py) knows no percentages at first. Then the measurement begins by looking for them, with a connected meter: it turns
the plate step by step over more than one wave of the light, and marks the places with the least and the most light.
"""

from __future__ import annotations

import csv
import json
import queue
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from ... import drivers
from ..config import resolve_path, rig_name
from ..journal import commands
from ..savefile import replace as replace_file, write_text
from .beam import lit, timed
from .devices import NEAR_NM, shutter_words
from .plate import find, share
from .stagejob import Cancelled, StageJob

LOG = ("measured", "wavelength_nm", "percent", "mw", "source", "meter", "laser_w", "experimenter", "note", "usable", "why_not", "id")
FIRST_MAX = 20.0  # %: the first step above 0 while no measurement says how much light that is
SILICON_NM = 1100.0  # the usual sensors (S121C and others) measure up to here: beyond, they show too little or nothing
MOST_STEPS = 150  # to look for the marks of a wave plate
MAX_OFF = 0.03  # of the highest reading: farther off a straight line is said


@commands(name="power.log", but=("read", "last", "curves", "lit", "for_recording"))
class PowerLog:
    """All measurements of one setup, the newest first."""

    def __init__(self, folder: Path, rig: str = ""):
        self.folder, self.rig, self.unreadable = Path(folder), rig, []
        self.entries: list[dict] = []
        self.read()

    def read(self) -> None:
        self.entries, self.unreadable = [], []
        for p in self.folder.glob("*.json"):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                datetime.fromisoformat(d["measured"])
                if d["rig"] == self.rig and d["points"]:
                    self.entries.append({**d, "id": p.stem})
            except (OSError, ValueError, KeyError, TypeError):
                self.unreadable.append(p.name)
        self.entries.sort(key=lambda d: d["measured"], reverse=True)

    def add(self, entry: dict) -> dict:
        self.folder.mkdir(parents=True, exist_ok=True)
        name, n = datetime.fromisoformat(entry["measured"]).strftime("%Y%m%d_%H%M%S"), 1
        while (self.folder / f"{name}.json").exists():
            name, n = f"{name.split('-')[0]}-{n}", n + 1
        self.save({**entry, "id": name})
        return next(d for d in self.entries if d["id"] == name)

    def save(self, entry: dict) -> None:
        write_text(self.folder / f"{entry['id']}.json", json.dumps(entry, indent=2, default=float))
        self.read()
        self._write_csv()

    def set_usable(self, name: str, usable: bool, why: str = "") -> None:
        """One that went wrong stays in the log, but nothing is calculated with it."""
        self.save({**next(d for d in self.entries if d["id"] == name), "usable": usable, "why_not": "" if usable else why})

    def _write_csv(self) -> None:
        new = self.folder / "laser_power_log.tmp"
        with open(new, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, LOG, extrasaction="ignore")
            w.writeheader()
            for d in reversed(self.entries):
                for p in d["points"]:
                    w.writerow({**d, "percent": p["percent"], "mw": p["mw"]})
        replace_file(new, self.folder / "laser_power_log.csv")  # fails while Excel has it open

    def last(self, nm: float | None = None) -> dict | None:
        """The newest usable one, with nm: at this wavelength."""
        return next((d for d in self.entries if d["usable"] and (nm is None or abs(d["wavelength_nm"] - nm) <= NEAR_NM)), None)

    def curves(self) -> dict:
        """{wavelength: [[percent, mW], ...]}, the newest of each."""
        out = {}
        for d in self.entries:
            if d["usable"] and not any(abs(d["wavelength_nm"] - nm) <= NEAR_NM for nm in out):
                out[d["wavelength_nm"]] = [[p["percent"], p["mw"]] for p in d["points"]]
        return out

    def lit(self) -> dict:
        """{wavelength: share of the time in which there was light}, for the same measurements: less than 1 if a modulator was dark in the turns of the mirrors."""
        out = {}
        for nm in self.curves():
            out[nm] = float(next(d for d in self.entries if d["usable"] and d["wavelength_nm"] == nm).get("lit") or 1.0)
        return out

    def for_recording(self, nm: float | None) -> dict | None:
        d = self.last(nm) if nm else None
        if d is None:
            return None
        return {**{k: d[k] for k in ("id", "measured", "wavelength_nm", "source", "meter", "points")}, "today": is_today(d["measured"])}


def is_today(measured: str) -> bool:
    return datetime.fromisoformat(measured).date() == datetime.now().date()


def deviation(points: list[dict]) -> float | None:
    """How far the readings are at most from a straight line, as a share of the highest. The percentages of the laser power are
    those of the light, so a large value says that the angle or the voltage with the least light is not right any more."""
    x, y = (np.array([p[k] for p in points], float) for k in ("percent", "mw"))
    if len(x) < 4 or y.max() <= 0 or np.ptp(x) == 0:
        return None
    return float(np.abs(y - np.polyval(np.polyfit(x, y, 1), x)).max() / y.max())


@commands(name="sample_power", but=("missing_today", "plan", "problems", "poll", "expected", "sensor_nm"))
class PowerMeasurement(StageJob):
    TITLE = "Measuring the laser power"

    def __init__(self, engine):
        super().__init__(engine)
        self.meter = None  # the Link to the power meter, while it is used
        self.points: list[dict] = []  # {"percent", "mw", "sd"} of the measurement that runs, or of the last one
        self.steps: list[float] = []
        self.waits_for: float | None = None  # the user is to type the reading at this percentage
        self.result: dict | None = None
        self._typed: queue.Queue = queue.Queue()
        self._finish = self.with_meter = False
        self._live = ""  # wanted, on, end, or "error: ..."; see poll()
        self._lit = 1.0  # share of the time with light, in the scan of the measurement
        self._log = None

    @property
    def log(self) -> PowerLog:
        """In the folder that is set now. Measurements with simulated devices are kept apart."""
        cfg = self.e.cfg
        folder = resolve_path(cfg, cfg["power_meter"]["folder"])
        folder = folder / "simulated" if self.e.simulated else folder
        if self._log is None or self._log.folder != folder:
            self._log = PowerLog(folder, rig_name(cfg))
            for name in self._log.unreadable:
                self.e._msg(f"The measurement of the laser power {name} cannot be read", "WARN")
            self.use()
        return self._log

    def use(self) -> None:
        """What the log says holds from now on."""
        self.e.cfg["_power_curves"], self.e.cfg["_power_lit"] = self._log.curves(), self._log.lit()

    def set_usable(self, name: str, usable: bool, why: str = "") -> None:
        try:
            self.log.set_usable(name, usable, why)
        finally:
            self.use()

    # ------------------------------------------------------------------ the meter
    def connect(self) -> None:
        if self.meter is None:
            self.meter = self.e._link("power_meter")
        else:
            self.meter.reopen()

    def disconnect(self) -> None:
        """Other programs can use it again."""
        if self.busy:
            raise RuntimeError(f"{self.busy}: wait, or press Stop.")
        if self.meter is not None:
            self.meter.close()
            self.meter = None

    @property
    def connected(self) -> bool:
        return self.meter is not None and self.meter.connected

    def sensor_nm(self) -> tuple[float, float] | None:
        """The wavelengths that the sensor measures: what the meter says of it, else what was entered."""
        if self.connected and self.meter.driver.nm_range:
            return tuple(map(float, self.meter.driver.nm_range))
        entered = self.e.cfg["power_meter"].get("sensor_nm")
        return tuple(map(float, entered)) if entered and entered[0] < entered[1] else None

    def _sensor_misses(self, nm: float) -> str:
        """Outside of its range a sensor shows too little: the animal would get more light than the measurement says."""
        covers = self.sensor_nm()
        if covers is None:
            return "" if nm <= SILICON_NM else (f"Enter which wavelengths the sensor measures: many end at {SILICON_NM:.0f} nm, and the laser is at "
                                                f"{nm:.0f} nm.")
        if covers[0] <= nm <= covers[1]:
            return ""
        return f"The sensor measures {covers[0]:.0f} to {covers[1]:.0f} nm, not the {nm:.0f} nm of the laser: use another one, such as a thermal sensor."

    # ------------------------------------------------------------------ before the start
    def missing_today(self) -> str:
        """When the power at this wavelength was measured last, in words. Empty: today, or the laser is not there."""
        nm = self.e.wavelength_nm
        if not nm or not self.e.links["imaging_laser"].connected:
            return ""
        d = self.log.last(nm)
        if d is None:
            return f"never at {nm:.0f} nm"
        if is_today(d["measured"]):
            return ""
        days = (datetime.now().date() - datetime.fromisoformat(d["measured"]).date()).days
        return "yesterday" if days == 1 else f"{days} days ago"

    def plan(self) -> list[float]:
        """The percentages. Only those that the device takes: up to 10 %, for example, until its checks are done, and nothing below its least light."""
        s, top, power = self.e.cfg["power_meter"], float(self.e.cfg["power"]["max_percent"]), self.e.links["power"].driver
        if (first := getattr(power, "first_use", None)) and (most := first.most("percent")) is not None:
            top = min(top, most)
        a, b, step = float(s["from_percent"]), min(float(s["to_percent"]), top), float(s["step_percent"])
        if step <= 0 or b < a:
            return []
        out = [round(a + i * step, 3) for i in range(int((b - a) / step + 1e-6) + 1)]
        least = getattr(power, "least_percent", 0.0)
        return [p for p in (out if b - out[-1] < 1e-6 else [*out, b]) if not 0 < p < least]

    def problems(self) -> list[str]:
        e, s = self.e, self.e.cfg["power_meter"]
        laser, power, out = e.links["imaging_laser"], e.links["power"], []
        steps = self.plan()
        if self.looks_first and not self.connected:
            out.append("The places of the wave plate with the least and the most light are not known. Connect the power meter: pyRIS then finds them. Or turn the plate "
                       "yourself and mark them.")
        if not steps:
            out.append("The last step has to be above the first.")
        first = next((p for p in steps if p > 0), 0)
        if first > FIRST_MAX and laser.connected and e.power_mw(first) is None and not self.looks_first:  # looking for the marks shows how much light there is at most
            out.append(f"Nothing is known yet about the power at this wavelength: start with {FIRST_MAX:g} % or less, so that the "
                       "sensor does not get too much.")
        if not s["sensor_max_mw"]:
            out.append("Enter what the sensor takes at most (it is written on it).")
        if not power.connected:
            out.append("The laser power control is not connected.")
        if not laser.connected:
            out.append("The imaging laser is not connected.")
        elif shutter_words(laser.state) == "closed":
            out.append("Open the shutter of the laser.")
        elif not laser.state.get("ready"):
            out.append("The laser is not ready.")
        if laser.connected and not e.wavelength_nm:
            out.append("Enter the wavelength of the laser: the measurement holds for this one.")
        if laser.connected and e.wavelength_nm:
            out += filter(None, [self._sensor_misses(float(e.wavelength_nm))])
        if "laser" in e.links and e.links["laser"].state.get("emission"):
            out.append("Switch off the opto laser: its light would be measured, too.")
        return out

    @property
    def looks_first(self) -> bool:
        """For the marks of the wave plate."""
        return self.e.links["power"].connected and self.e.percent is None

    # ------------------------------------------------------------------ run
    def start(self, note: str = "") -> None:
        """With the meter if it is connected, else with typed readings. The sensor has to be under the objective."""
        e = self.e
        e._require_idle()
        e._require_light()
        e._not_finding()
        e._not_calibrating()
        e._need("scanner", "digitizer", "power", "imaging_laser")
        wrong = self.problems()
        if wrong:
            raise ValueError(" ".join(wrong))
        self.steps, self.points, self.result, self.waits_for, self._finish = self.plan(), [], None, None, False
        self.with_meter, self._typed, self._live = self.connected, queue.Queue(), ""
        self._start("Preparing", self._measure, note)
        self._job = None  # the scan starts later

    def poll(self) -> None:
        """Scans are started and stopped in the thread that does it everywhere else."""
        if self._live == "wanted":
            try:
                scan, plan = self.e.plan()
                if scan is None:
                    raise RuntimeError(" ".join(plan.errors))
                self._job = self.e._start_live(scan)
                self._lit = float(lit(scan, self.e.cfg)[0].mean()) if timed(self.e.cfg) else 1.0
                self._live = "on"
            except Exception as error:
                self._live = f"error: {error}"
        elif self._live == "end":
            self._live = ""
            if self._job is not None and self.e.job is self._job:
                self.e.stop()

    def _check(self) -> None:
        if self._cancel.is_set() or (self._job is not None and self._job["stop"].is_set()):
            raise Cancelled
        if self._live.startswith("error"):
            raise RuntimeError(self._live[7:])
        if self._live == "on" and (self.e.job is not self._job or "ended" in self._job or self._job["errors"]):
            raise RuntimeError("the scan ended")

    def _pause(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        self._check()
        while time.monotonic() < end:
            time.sleep(0.02)
            self._check()

    def _settle(self) -> None:
        self._pause(float(self.e.cfg["power_meter"]["settle_s"]) / (float(self.e.cfg["simulation"]["speed"]) if self.e.simulated else 1.0))

    def enter(self, mw: float) -> None:
        """The reading at waits_for."""
        if self.waits_for is None:
            raise RuntimeError("No reading is asked for now.")
        self._typed.put(float(mw))

    def back(self) -> None:
        """The reading before was wrong: once more."""
        if self.waits_for is not None:
            self._typed.put(None)

    def finish(self) -> None:
        """The steps so far are enough."""
        self._finish = True

    def expected(self, percent: float) -> float | None:
        """On a line through the last two steps; at the start from the last measurement, or in proportion to the first step."""
        if len(self.points) < 2:
            seen = [p["mw"] * percent / p["percent"] for p in self.points if p["percent"] > 0]
            return max([v for v in (self.e.power_mw(percent), *seen) if v is not None], default=None)
        a, b = self.points[-2:]
        return b["mw"] + (b["mw"] - a["mw"]) * (percent - b["percent"]) / (b["percent"] - a["percent"])

    def _read(self) -> tuple[float, float]:
        n = max(1, int(self.e.cfg["power_meter"]["readings"]))
        got = []
        for _ in range(n):
            got.append(self.meter.do(lambda d: d.read_mw(), quiet=True).result(timeout=10))
            self._pause(0.05)
        return float(np.mean(got)), float(np.std(got))

    def _ask(self, percent: float):
        """(mW, 0) that the user typed, None: the step before again, (): enough."""
        self.waits_for = percent
        try:
            while not self._finish:
                self._check()
                try:
                    mw = self._typed.get(timeout=0.05)
                    return None if mw is None else (mw, 0.0)
                except queue.Empty:
                    continue
            return ()
        finally:
            self.waits_for = None

    def _pmts(self, on: list) -> None:
        for k, v in enumerate(on):
            self.e.links["detector"].do(lambda d, k=k, v=v: d.set_on(k, v), quiet=True).result(timeout=10)

    def _measure(self, note: str) -> None:
        e, top = self.e, float(self.e.cfg["power_meter"]["sensor_max_mw"])
        if self.with_meter and self.meter.driver.max_mw:  # another sensor than the one that was entered
            top = min(top, float(self.meter.driver.max_mw))
        laser, before = dict(e.links["imaging_laser"].state), e.percent
        stood = e.links["power"].state["steps"]["count"] if before is None else None  # where the plate stood, without marks
        nm, room, ended = float(laser["wavelength_nm"]), 0.0, ""
        pmt = e.links["detector"]
        on = [bool(v) for v in pmt.state.get("on", [])] if pmt.connected else []
        started = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            if before is not None:
                e._set_power(0.0, self._cancel)
            self._pmts([False] * len(on))  # the sensor reflects, and the room may be lit
            if self.with_meter:
                self.busy = "Measuring the light of the room"
                self.meter.do(lambda d: d.set_wavelength(nm), quiet=True).result(timeout=10)
                self._settle()
                room = self._read()[0]
            self.busy, self._live = "Starting the scan", "wanted"
            while self._live == "wanted":
                self._pause(0.02)
            self._check()
            self._grab_halves(2)  # images come, so the scanner runs and the shutter is open
            if before is None:
                self._find_marks(room, top)
            i = 0
            while i < len(self.steps) and not self._finish:
                p = self.steps[i]
                mw = self.expected(p)
                if mw is not None and mw + room > top:
                    ended = f"Ended before {p:g} %: about {mw:.0f} mW, more than the {top:g} mW that the sensor takes"
                    break
                self.busy = f"Laser power {p:g} %, step {i + 1} of {len(self.steps)}"
                e._set_power(p, self._cancel)
                if self.with_meter:
                    self._settle()
                got = self._read() if self.with_meter else self._ask(p)
                self._check()
                if got == ():
                    break
                if got is None:
                    i = max(0, i - 1)
                    self.points = self.points[:i]
                    continue
                self.points = [*self.points, {"percent": p, "mw": round(got[0] - room, 4), "sd": round(got[1], 4)}]
                if got[0] > top:
                    ended = f"Ended at {p:g} %: the sensor takes {top:g} mW"
                    break
                i += 1
            self._dark(on)
            self._store(note, started, nm, laser, room, ended)
        except BaseException:
            self._dark(on)
            raise
        finally:
            self._power_as_before(before, stood)

    # ---- the marks of a wave plate that is turned in steps
    def _turn(self, do) -> None:
        """Until it stands. do(driver): the order."""
        link = self.e.links["power"]
        link.do(do, quiet=True).result(timeout=10)
        end = time.monotonic() + 20
        while not link.do(lambda d: d.arrived() and d.still(), quiet=True).result(timeout=10):
            self._check()
            if time.monotonic() > end:
                raise RuntimeError("the wave plate did not get to where it was sent")
            time.sleep(0.02)

    def _light_at_plate(self, room: float, top: float) -> tuple[int, float]:
        self._settle()
        count = self.e.links["power"].do(lambda d: d.status()["steps"]["count"], quiet=True).result(timeout=10)
        mw = self._read()[0]
        if mw > top:
            raise RuntimeError(f"the meter shows {mw:.0f} mW, more than the {top:g} mW that the sensor takes. Lower the power at the laser")
        return count, mw - room

    def _find_marks(self, room: float, top: float) -> None:
        """Forwards only, so that the counter does not come to its end."""
        step, seen, got = int(self.e.cfg["power"]["step_counts"]), [], None
        for i in range(MOST_STEPS):
            if i:
                near = 2 * seen[-1][1] - seen[-2][1] if i > 1 else seen[-1][1]
                if near + room > top:
                    raise RuntimeError(f"the next step would give about {near:.0f} mW, more than the {top:g} mW that the sensor takes. Lower the power at the laser")
                self._turn(lambda d: d.turn(step))
            self.busy = f"Looking for the least and the most light, reading {i + 1}"
            seen.append(self._light_at_plate(room, top))
            got = find(*zip(*seen), step)
            if got:
                break
        if got is None:
            raise RuntimeError(f"the light does not go up and down as behind a wave plate, in {len(seen)} steps of {step} counts. Does light reach the sensor? Else choose "
                               "larger steps if the light hardly changed, or smaller ones if it jumped")
        dark, bright, _ = got
        # steps that are too large make a slow wave out of a quick one: so it has to be right between the readings, too
        least, most = (f(v for _, v in seen) for f in (min, max))
        for part in (0.27, 0.5, 0.81, 0.0):
            count = round(dark + (bright - dark) * part)
            self.busy = "Checking the places with the least and the most light"
            self._turn(lambda d, count=count: d.back_to(count))
            mw = self._light_at_plate(room, top)[1]
            wanted = least + (most - least) * share(count, dark, bright)
            if abs(mw - wanted) > 0.1 * (most - least):
                raise RuntimeError(f"the places that were found are not right: {mw:.1f} mW instead of {wanted:.1f} mW between them. Choose smaller steps")
        self._turn(lambda d: d.set_marks(dark, bright))
        self.e._msg(f"Wave plate: least light at {dark}, most light at {bright} counts. The laser power is set in % from now on")

    def _dark(self, on: list) -> None:
        """Power 0, shutter closed, and only then the PMTs on again."""
        e = self.e
        try:
            e.links["power"].do(lambda d: d.leave(), quiet=True).result(timeout=10)
        finally:
            job, self._live = self._job, "end"
            end = time.monotonic() + 20
            while job is not None and e.job is job and time.monotonic() < end and not e._closing.is_set():
                time.sleep(0.02)
            if not e._closing.is_set() and (job is None or e.job is not job):
                self._pmts(on)

    def _power_as_before(self, percent: float | None, stood: int | None = None) -> None:
        """If the limit in mW, which may only be known now, allows it. The shutter is closed. A wave plate without marks goes back to where it stood; if they were
        found now it stays at the least light."""
        if self.e._closing.is_set():
            return
        try:
            if percent is None:
                self.e.links["power"].do(lambda d: None if d.marks else d.back_to(stood), quiet=True).result(timeout=10)
                return
            self.e._check_light(percent)
            self.e.links["power"].do(lambda d: d.set_percent(percent), quiet=True).result(timeout=10)
        except Exception as error:
            self.e._msg(f"The laser power stays at 0 %. {str(error) or 'No answer'}" if percent is not None else
                        f"The wave plate did not go back to where it stood: look at the light before the next scan. {str(error) or 'No answer'}", "WARN")

    def _store(self, note, started, nm, laser, room, ended) -> None:
        e, points = self.e, self.points
        if len(points) < 2:
            raise RuntimeError("at least two steps are needed, nothing is stored" + (f". {ended}" if ended else ""))
        dark = max(p["mw"] for p in points) < max(0.05, 1.5 * points[0]["mw"])
        off = deviation(points)
        entry = {"measured": started, "rig": rig_name(e.cfg), "simulated": [k for k in e.kinds if drivers.is_simulated(e.cfg, k)],
                 "wavelength_nm": round(nm, 1), "points": points, "source": "power meter" if self.with_meter else "typed",
                 "meter": self.meter.label if self.with_meter else "", "room_mw": round(room, 4), "ended": ended, "lit": round(self._lit, 4),
                 "laser_w": laser.get("output_w"), "off_line": None if off is None else round(off, 4),
                 "experimenter": e.session.get("experimenter", ""), "note": note, "usable": not dark,
                 "why_not": "no light reached the sensor" if dark else ""}
        try:
            self.result = self.log.add(entry)
        except OSError as error:
            self.result = next((d for d in self.log.entries if d["measured"] == started), None)
            if self.result is None:
                raise RuntimeError(f"the measurement could not be stored in {self.log.folder}: {error}") from None
            e._msg(f"laser_power_log.csv could not be written (is it open in another program?): {error}", "WARN")
        self.use()
        last = points[-1]
        e._msg(f"Laser power at the sample measured at {nm:.0f} nm, {len(points)} steps: {last['mw']:.1f} mW at {last['percent']:g} %"
               + (f". {ended}" if ended else ""))
        if dark:
            e._msg("No light reached the sensor: the measurement is in the log, but not used.", "WARN")
        elif off is not None and off > MAX_OFF:
            e._msg(f"The readings are up to {100 * off:.0f} % off a straight line. Check the angle or voltage with the least light.", "WARN")
